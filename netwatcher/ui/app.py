"""uikit front end of NetWatcher: web UI, REST API /api/v1/* and /healthz in one process.

Start: python -m netwatcher ui
Login: uikit login option with the user file next to the DB; TLS if ui.crt and ui.key exist there.
"""
from __future__ import annotations

import copy
import csv
import hmac
import io
import json
import logging
import os
import secrets
import signal
import sqlite3
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .. import db
from ..translations import gettext

HERE = Path(__file__).resolve().parent
UIKIT = HERE.parents[1] / ".uikit" / "python"
LANGS = ("de", "en")
# table column key -> sort name of db.list_manufacturers
MF_SORT = {"vendor": "vendor", "device_count": "count"}
DEV_SORT = {"ip_last", "mac", "hostname", "vendor", "name", "first_seen", "last_seen"}
STATUS_FILTERS = ("", "known", "unknown", "offline", "new", "duplicate")
HISTORY_TYPES = {"arp": "ARP-Scan", "detail": "Detailscan", "profile:quick": "Schnellscan",
                 "profile:detail": "Detailscan", "profile:full": "Vollscan", "offline": "offline"}
CHART_LEVEL = {"offline": 0, "arp": 1, "detail": 2}  # same mapping as the old device_detail.js

# Config keys of the configuration tab; secrets never go into the UI state.
TEXT_KEYS = [
    "scan_range", "scan_interface", "scan_interval_seconds", "detail_scan_interval_hours",
    "offline_threshold_hours", "history_retention_days",
    "mqtt_broker", "mqtt_port", "mqtt_username", "mqtt_topic_prefix", "mqtt_discovery_prefix",
    "mqtt_client_id", "arpwatch_path", "gotify_url", "ui_url",
    "date_format", "timezone", "opnsense_url", "opnsense_timeout", "opnsense_interval_hours",
]
BOOL_KEYS = [
    "notify_on_new", "notify_on_offline", "notify_on_port_change", "api_enabled", "mqtt_enabled",
    "detail_interval_enabled", "detail_dns_enabled", "detail_mdns_enabled", "detail_ipv6_enabled",
    "detail_http_tls_enabled", "detail_upnp_enabled", "detail_smb_enabled",
    "opnsense_enabled", "opnsense_verify_tls", "arpwatch_enabled",
]
SECRET_KEYS = ["api_token", "mqtt_password", "gotify_token", "opnsense_api_key", "opnsense_api_secret"]
REMOTE_TEXT_KEYS = ["librenms_url", "librenms_timeout", "greenbone_report_url",
                    "greenbone_username", "greenbone_timeout"]
REMOTE_BOOL_KEYS = ["librenms_enabled", "librenms_verify_tls", "greenbone_enabled", "greenbone_verify_tls"]
REMOTE_SECRET_KEYS = ["librenms_token", "greenbone_password"]

log = logging.getLogger(__name__)


def remote_enabled() -> bool:
    return os.environ.get("NETWATCHER_REMOTE_INTEGRATIONS", "0") == "1"


def users_path(db_path: str | None = None) -> Path:
    """uikit user file (scrypt hashes, 0600) next to the DB."""
    return db.get_db_path(db_path).parent / "ui-users.json"


def tls_files(db_path: str | None = None) -> tuple[str, str] | None:
    """(cert, key) next to the DB if both exist; install.sh creates a self-signed pair."""
    base = db.get_db_path(db_path).parent
    cert, key = base / "ui.crt", base / "ui.key"
    return (str(cert), str(key)) if cert.is_file() and key.is_file() else None


def load_uikit() -> None:
    if not UIKIT.is_dir():
        raise SystemExit(f"uikit not found in {UIKIT.parent}. Run: git clone https://github.com/bkemmler/uikit.git .uikit")
    if str(UIKIT) not in sys.path:
        sys.path.insert(0, str(UIKIT))


def _parse_utc(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00").split("+")[0].split("[")[0]).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def fmt_date(iso: str | None, cfg: dict, lang: str) -> str:
    """Same output as format_date of the Flask views: config time zone, de or en format."""
    dt = _parse_utc(iso)
    if dt is None:
        return (iso or "—")[:19]
    try:
        from zoneinfo import ZoneInfo
        dt = dt.astimezone(ZoneInfo(cfg.get("timezone") or "Europe/Berlin"))
    except Exception:
        pass
    english = lang == "en" or cfg.get("date_format") == "en"
    return dt.strftime("%Y-%m-%d %H:%M" if english else "%d.%m.%Y %H:%M")


def format_ips(raw: str | None) -> str:
    if not raw:
        return ""
    try:
        lst = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return str(raw)
    return ", ".join(map(str, lst)) if isinstance(lst, list) else str(raw)


def stale_hours(cfg: dict) -> int:
    try:
        return int(cfg.get("offline_threshold_hours", "24") or 24)
    except ValueError:
        return 24


def manufacturer_rows(
    db_path: str | None, search: str | None, offset: int, count: int, sort: dict | None
) -> tuple[int, list[dict[str, Any]]]:
    """Rows provider for the paged manufacturers table."""
    sort = sort or {}
    key = MF_SORT.get(sort.get("key"), "vendor")
    direction = sort.get("dir") if sort.get("dir") in ("asc", "desc") else "asc"
    # shortcut: vendor list is small (one row per vendor), sliced in Python; move LIMIT/OFFSET into SQL if it grows
    items = db.list_manufacturers(search=(search or "").strip() or None, sort=key, sort_dir=direction, db_path=db_path)
    return len(items), items[offset:offset + count]


def device_filter_args(f: dict, cfg: dict) -> dict[str, Any]:
    """Device filter state -> keyword arguments of db.list_devices (same rules as the Flask view)."""
    status = f.get("filter") if f.get("filter") in STATUS_FILTERS else ""
    return {
        "search": (f.get("search") or "").strip() or None,
        "vendor_filter": (f.get("vendor") or "").strip() or None,
        "tag_filter": (f.get("tag") or "").strip() or None,
        "known_only": {"known": True, "unknown": False}.get(status),
        "stale_only": status == "offline",
        "new_only": status == "new",
        "duplicate_only": status == "duplicate",
        "stale_hours": stale_hours(cfg),
    }


def device_rows(
    db_path: str | None, f: dict, offset: int, count: int, sort: dict | None, lang: str
) -> tuple[int, list[dict[str, Any]]]:
    """Rows provider for the paged device table: one page from SQL, cells formatted for display."""
    cfg = db.get_config(db_path)
    sort = sort or {}
    key = sort.get("key") if sort.get("key") in DEV_SORT else "first_seen"
    direction = "asc" if sort.get("dir") == "asc" else "desc"
    count = max(1, count)
    # renderer pages are aligned to count; any other offset falls back to one bigger page
    page, size = (offset // count + 1, count) if offset % count == 0 else (1, offset + count)
    items, total = db.list_devices(**device_filter_args(f, cfg), sort=key, sort_dir=direction,
                                   page=page, page_size=size, db_path=db_path)
    if size != count:
        items = items[offset:offset + count]
    with db.connect(db_path) as conn:
        dup = {r[0] for r in conn.execute(
            "SELECT ip_last FROM devices WHERE ip_last <> '' GROUP BY ip_last HAVING COUNT(*) > 1")}
    cutoff = datetime.now(timezone.utc) - timedelta(hours=stale_hours(cfg))
    rows = []
    for d in items:
        status = [gettext("bekannt" if d.get("known") else "unbekannt", lang)]
        seen = _parse_utc(d.get("last_seen"))
        if seen and seen < cutoff:
            status.append(gettext("offline", lang))
        if d.get("ip_last") in dup:
            status.append(gettext("doppelte IP", lang))
        rows.append({
            "id": d["id"], "ip_last": d.get("ip_last") or "", "ipv6": format_ips(d.get("opnsense_ipv6")),
            "mac": d.get("mac") or "", "hostname": d.get("hostname") or "", "vendor": d.get("vendor") or "",
            "name": d.get("name") or "", "known": bool(d.get("known")), "status": status, "tags": d.get("tags") or [],
            "notes": d.get("notes") or "",
            "first_seen": fmt_date(d.get("first_seen"), cfg, lang),
            "last_seen": fmt_date(d.get("last_seen"), cfg, lang),
        })
    return total, rows


def device_stats(db_path: str | None, cfg: dict) -> dict[str, int]:
    """Counts for the stat tiles (global, not filtered)."""
    def n(**kw) -> int:
        return db.list_devices(stale_hours=stale_hours(cfg), page_size=1, db_path=db_path, **kw)[1]
    return {"all": n(), "known": n(known_only=True), "unknown": n(known_only=False),
            "offline": n(stale_only=True), "new": n(new_only=True), "duplicate": n(duplicate_only=True)}


def _detail_facts(d: dict, cfg: dict, lang: str) -> tuple[list[dict], list[dict]]:
    """Detail JSON fields of a device -> (facts rows, services rows). Plain text, never HTML."""
    tr = lambda s: gettext(s, lang)  # noqa: E731
    facts: list[tuple[str, str, Any]] = [
        (tr("Netzwerk-Namen"), "DNS", d.get("dns_name")),
        (tr("Netzwerk-Namen"), "mDNS", d.get("mdns_name")),
        (tr("Netzwerk-Namen"), "IPv6", format_ips(d.get("ipv6_addresses"))),
    ]
    if d.get("opnsense_last_sync"):
        facts += [
            ("OPNsense", tr("Hostname"), d.get("opnsense_hostname")),
            ("OPNsense", "IPv4", format_ips(d.get("opnsense_ipv4"))),
            ("OPNsense", "IPv6", format_ips(d.get("opnsense_ipv6"))),
            ("OPNsense", tr("Beschreibung"), d.get("opnsense_description")),
            ("OPNsense", tr("Zuletzt gesehen"), fmt_date(d.get("opnsense_last_sync"), cfg, lang)),
        ]

    def load(key: str) -> Any:
        try:
            return json.loads(d.get(key) or "null")
        except (json.JSONDecodeError, TypeError):
            return d.get(key)  # unparsable: show raw text

    ext = load("external_info")
    if isinstance(ext, dict):
        facts += [(tr("Externe Integrationen"), k, json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
                  for k, v in ext.items()]
    os_info = load("os_info")
    if isinstance(os_info, list):
        facts += [(tr("OS"), o.get("name", "?"), f"{o.get('accuracy', '')}%") for o in os_info if isinstance(o, dict)]
    http = load("http_info")
    if isinstance(http, dict):
        facts += [("HTTP", k.capitalize(), http.get(k)) for k in ("status", "server", "title")]
    tls = load("tls_info")
    if isinstance(tls, dict):
        facts += [("TLS", label, tls.get(k)) for k, label in
                  (("subject", "Subject"), ("issuer", "Issuer"), ("not_before", tr("Gültig ab")), ("not_after", tr("Gültig bis")))]
    net = load("network_info")
    if isinstance(net, dict):
        upnp = net.get("upnp") if isinstance(net.get("upnp"), dict) else {}
        smb = net.get("smb") if isinstance(net.get("smb"), dict) else {}
        facts += [("UPnP", k.capitalize(), upnp.get(k)) for k in ("server", "usn", "location")]
        facts += [("SMB", "Computer", smb.get("computer_name")), ("SMB", "Workgroup", smb.get("workgroup"))]
        facts += [("SMB", n.get("name", ""), n.get("flags", "")) for n in smb.get("names") or [] if isinstance(n, dict)]
    fact_rows = [{"id": i, "section": s, "key": str(k), "value": str(v)}
                 for i, (s, k, v) in enumerate(f for f in facts if f[2] not in (None, ""))]
    services = load("services")
    svc_rows = [{"id": i, "port": str(s.get("port", "")), "proto": s.get("proto", ""),
                 "service": s.get("service") or "", "product": s.get("product") or "", "version": s.get("version") or ""}
                for i, s in enumerate(services if isinstance(services, list) else []) if isinstance(s, dict)]
    return fact_rows, svc_rows


def device_detail(db_path: str | None, device_id: int, lang: str) -> dict[str, Any] | None:
    """State of the detail tab for one device, or None if it does not exist."""
    d = db.get_device(device_id, db_path)
    if not d:
        return None
    cfg = db.get_config(db_path)
    tr = lambda s: gettext(s, lang)  # noqa: E731
    info = [(tr("IP (zuletzt)"), d.get("ip_last")), (tr("MAC"), d.get("mac")), (tr("OUI"), d.get("oui")),
            (tr("Hostname"), d.get("hostname")), (tr("Hersteller"), d.get("vendor")),
            (tr("Erstmals gesehen"), fmt_date(d.get("first_seen"), cfg, lang)),
            (tr("Zuletzt gesehen"), fmt_date(d.get("last_seen"), cfg, lang)),
            (tr("Letzter Detail-Scan"), fmt_date(d.get("last_detail_scan"), cfg, lang) if d.get("last_detail_scan") else "—")]
    facts, services = _detail_facts(d, cfg, lang)
    with db.connect(db_path) as conn:
        chart = [{"ts": fmt_date(r["ts"], cfg, lang), "level": CHART_LEVEL.get(r["scan_type"] or "arp", 1)}
                 for r in conn.execute("SELECT ts, scan_type FROM scan_history WHERE device_id=? ORDER BY ts DESC LIMIT 50",
                                       (device_id,)).fetchall()]
    chart.reverse()
    history = [{"id": h["id"], "ts": fmt_date(h["ts"], cfg, lang),
                "type": tr(HISTORY_TYPES.get(h.get("scan_type"), h.get("scan_type") or "")), "ip": h.get("ip") or "—"}
               for h in db.device_history(device_id, db_path=db_path)]
    return {
        "id": d["id"], "title": " · ".join(x for x in (d.get("mac"), d.get("name") or d.get("hostname")) if x),
        "name": d.get("name") or "", "notes": d.get("notes") or "", "known": bool(d.get("known")),
        "tags": ", ".join(d.get("tags") or []), "hostname": d.get("hostname") or "",
        "all_tags": ", ".join(f"{t['name']} ({t['device_count']})" for t in db.list_tags(db_path)),
        "info": [{"id": i, "key": k, "value": v or "—"} for i, (k, v) in enumerate(info)],
        "facts": facts, "services": services, "chart": chart, "history": history,
    }


def config_state(cfg: dict) -> dict[str, Any]:
    """Config form state without secrets: they are uikit secret inputs and come with cfg.save (R2.4)."""
    state: dict[str, Any] = {k: cfg.get(k, "") for k in TEXT_KEYS + REMOTE_TEXT_KEYS}
    state.update({k: cfg.get(k, "0") == "1" for k in BOOL_KEYS + REMOTE_BOOL_KEYS})
    state["api_token_set"] = bool(cfg.get("api_token"))
    return state


def save_config(db_path: str | None, form: dict) -> None:
    remote = remote_enabled()
    for k in TEXT_KEYS + (REMOTE_TEXT_KEYS if remote else []):
        db.set_config(k, str(form.get(k) if form.get(k) is not None else ""), db_path)
    for k in BOOL_KEYS + (REMOTE_BOOL_KEYS if remote else []):
        db.set_config(k, "1" if form.get(k) else "0", db_path)
    for k in SECRET_KEYS + (REMOTE_SECRET_KEYS if remote else []):
        if str(form.get(k) or "").strip():  # empty secret field keeps the stored value
            db.set_config(k, str(form[k]), db_path)


def spawn(db_path: str | None, *args: str) -> None:
    """Start `python -m netwatcher <args>` detached."""
    env = os.environ.copy()
    env["NETWATCHER_DB"] = str(db.get_db_path(db_path))
    env["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    subprocess.Popen([sys.executable, "-m", "netwatcher", *args], env=env, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, start_new_session=True)


EXPORT_FIELDS = ["id", "mac", "ip_last", "hostname", "vendor", "oui", "first_seen", "last_seen",
                 "name", "notes", "known", "os_info", "services", "last_detail_scan"]


def _csv_safe(value: Any) -> Any:
    """Host names come from the network: a leading ' keeps spreadsheets from running them as a formula."""
    return f"'{value}" if isinstance(value, str) and value.startswith(("=", "+", "-", "@")) else value


def export_devices(db_path: str | None, f: dict, sort: dict | None, fmt: str) -> tuple[str, str, str]:
    """All devices of the current filter and sort -> (data, file name, MIME type), CSV or JSON."""
    sort = sort or {}
    items, _ = db.list_devices(**device_filter_args(f, db.get_config(db_path)),
                               sort=sort.get("key") if sort.get("key") in DEV_SORT else "first_seen",
                               sort_dir="asc" if sort.get("dir") == "asc" else "desc",
                               page=1, page_size=10**9, db_path=db_path)
    if fmt == "json":
        return json.dumps(items, indent=2, ensure_ascii=False), "netwatcher-devices.json", "application/json"
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=EXPORT_FIELDS)
    writer.writeheader()
    for d in items:
        writer.writerow({k: _csv_safe(d.get(k, "")) for k in EXPORT_FIELDS})
    return out.getvalue(), "netwatcher-devices.csv", "text/csv"


def _int(query: dict, key: str, default: int) -> int:
    try:
        return int(query.get(key, [default])[0])
    except ValueError:
        return default


def register_http(app, db_path: str | None) -> None:
    """/healthz and the REST API /api/v1/* as uikit routes. public=True: scripts have no login
    cookie, the API checks its own token (header X-API-Token or Authorization: Bearer)."""
    from .. import __version__

    def t(msgid: str) -> str:
        lang = db.get_config(db_path).get("language", "de")
        return gettext(msgid, lang if lang in LANGS else "de")

    @app.route("/healthz", public=True)
    def healthz(req):
        # unauthenticated liveness: no init_db side effect, short SELECT 1
        try:
            path = db.get_db_path(db_path)
            if not path.exists():
                return 503, {"status": "degraded", "db": "missing", "version": __version__}
            conn = sqlite3.connect(str(path), timeout=2.0)
            try:
                conn.execute("SELECT 1").fetchone()
            finally:
                conn.close()
            return 200, {"status": "ok", "db": "ok", "version": __version__}
        except Exception as exc:
            return 503, {"status": "error", "db": "error", "version": __version__, "error": str(exc)[:200]}

    def api(func):
        def handler(req):
            cfg = db.get_config(db_path)
            token = cfg.get("api_token", "") if cfg.get("api_enabled", "0") == "1" else ""
            given = req.headers.get("X-API-Token") or ""
            auth = req.headers.get("Authorization") or ""
            if not given and auth.startswith("Bearer "):
                given = auth[7:]
            if not token or not given or not hmac.compare_digest(given.encode(), token.encode()):
                return 401, {"error": t("unauthorized")}
            return func(req.query)
        return handler

    @app.route("/api/v1/devices", public=True)
    @api
    def api_devices(q):
        page, size = max(1, _int(q, "page", 1)), max(1, min(1000, _int(q, "page_size", 50)))
        items, total = db.list_devices(
            search=q.get("q", [""])[0].strip() or None, known_only={"1": True, "0": False}.get(q.get("known", [""])[0]),
            vendor_filter=q.get("vendor", [""])[0].strip() or None, tag_filter=q.get("tag", [""])[0].strip() or None,
            sort=q.get("sort", ["last_seen"])[0], sort_dir=q.get("dir", ["desc"])[0],
            page=page, page_size=size, db_path=db_path)
        return 200, {"total": total, "page": page, "page_size": size, "devices": items}

    @app.route("/api/v1/device", public=True)  # ?id=N: uikit routes have no path placeholders (G16)
    @api
    def api_device(q):
        dev = db.get_device(_int(q, "id", 0), db_path)
        if not dev:
            return 404, {"error": t("not found")}
        dev["history"] = db.device_history(dev["id"], limit=5, db_path=db_path)
        return 200, dev

    @app.route("/api/v1/history", public=True)  # ?device_id=N&limit=M
    @api
    def api_history(q):
        device_id = _int(q, "device_id", 0)
        hist = db.device_history(device_id, limit=max(1, min(100, _int(q, "limit", 20))), db_path=db_path)
        return 200, {"device_id": device_id, "history": hist}

    @app.route("/api/v1/stats", public=True)
    @api
    def api_stats(q):
        return 200, {"total": len(db.all_devices(db_path)), "manufacturers": db.list_manufacturers(db_path=db_path)}


def build_app(db_path: str | None = None, host: str | None = None, port: int | None = None):
    load_uikit()
    from uikit import App
    from .. import scanner

    cfg = db.get_config(db_path)
    lang = cfg.get("language", "de") if cfg.get("language") in LANGS else "de"
    state = json.loads((HERE / "state.json").read_text(encoding="utf-8"))
    state["cfg"] = config_state(cfg)
    state["ui"]["remote"] = remote_enabled()
    state["me"]["view"]["lang"] = lang  # start value of every user's language
    app = App(
        HERE / "netwatcher.ui.json", state=state, mode="dark", lang=lang,
        host=host or cfg.get("ui_bind_host", "0.0.0.0"),
        port=int(port or cfg.get("ui_bind_port", "5001")),
        users=users_path(db_path), tls=tls_files(db_path),  # login option: no access token
        icon=HERE / "icon.png",
    )
    # column widths, sorting, shown columns and language per user; survives a restart.
    # shortcut: a stored view replaces all of me.view, so a column added to cols later stays hidden
    # for these users until they tick it or reset the view; merge the defaults on connect if that hurts
    app.keep("me.view", users_path(db_path).with_name("ui-view.json"))
    shown_lang: dict[str, str] = {}  # per user: what app.set_lang was last called with

    def ui_lang() -> str:
        """Language of the user who caused the call (uikit set_lang is per user); app.lang outside."""
        return (app.get("me.view.lang") if app.user else None) or app.lang or "de"

    tr = lambda s: gettext(s, ui_lang())  # noqa: E731

    def dev_filter() -> dict:
        return app.get("me.dev") or {}  # per user (uikit me.), so filters do not leak between admins

    def refresh_devices(stats: bool = False) -> None:
        cfg_now = db.get_config(db_path)
        upd: dict[str, Any] = {}
        if stats:
            st = device_stats(db_path, cfg_now)
            upd.update({f"dev.stats.{k}": v for k, v in st.items()})
            upd["dev.tone.offline"] = "danger" if st["offline"] else "neutral"  # coloured only while > 0
            upd["dev.tone.duplicate"] = "warning" if st["duplicate"] else "neutral"
            upd["dev.stale_hours"] = stale_hours(cfg_now)
            upd["dev.vendors"] = [m["vendor"] for m in db.list_manufacturers(db_path=db_path)]
            # shared list: "All" in the start language, not in the language of whoever clicked last
            upd["dev.tag_options"] = [{"value": "", "label": gettext("Alle", app.lang or "de")}] + [
                {"value": t["name"], "label": f"{t['name']} ({t['device_count']})"} for t in db.list_tags(db_path)]
        app.update(upd)
        app.refresh_rows("devices")

    def load_detail(device_id: Any) -> bool:
        try:
            det = device_detail(db_path, int(device_id), ui_lang())
        except (TypeError, ValueError, OverflowError):  # the id may come from the address: any text or size
            det = None
        if det is None:
            app.notify(tr("Gerät nicht gefunden"), "warning")
            return False
        app.update({f"me.det.{k}": v for k, v in det.items()})
        return True

    def start(args: tuple[str, ...], ok_text: str, fail_text: str) -> None:
        try:
            spawn(db_path, *args)
            app.notify(ok_text, "success")
        except Exception as exc:
            app.notify(f"{fail_text} {exc}", "error")

    # --- window ---
    @app.on("lang.de")
    def lang_de(data):
        relabel("de")

    @app.on("lang.en")
    def lang_en(data):
        relabel("en")

    def relabel(lang: str) -> None:  # row cells and detail texts are formatted in Python per language
        app.set_lang(lang)
        if app.user:
            shown_lang[app.user] = lang
            app.set("me.view.lang", lang)
        refresh_devices(stats=True)
        if app.get("me.det.id"):
            load_detail(app.get("me.det.id"))

    @app.on("uikit.connect")
    def connect(data):  # uikit keeps the language of set_lang only until the restart
        lang = app.get("me.view.lang")
        if lang in LANGS and lang != shown_lang.get(app.user, app.lang):
            shown_lang[app.user] = lang
            app.set_lang(lang)

    # --- address: /?device=12 while the device tab is open ---
    @app.on("uikit.link")
    def link_opened(data):  # address opened, or Back/Forward
        device_id = (data or {}).get("device")
        if device_id is not None and load_detail(device_id):
            app.set("me.ui.tab", 2)
            return
        if device_id is not None:
            app.link()
        if app.get("me.ui.tab") == 2:
            app.set("me.ui.tab", 0)

    @app.on("ui.tab")
    def tab_changed(data):  # only the user's click; app.set does not send it
        if app.get("me.ui.tab") == 2 and app.get("me.det.id"):
            app.link(device=str(app.get("me.det.id")))
        else:
            app.link()

    @app.on("view.reset")
    def view_reset(data):  # columns, widths, sorting; the language stays
        app.update({"me.view": {**copy.deepcopy(state["me"]["view"]), "lang": ui_lang()}, "me.dev.sort": None})
        app.refresh_rows("devices")
        app.refresh_rows("manufacturers")

    @app.on("mode.light")
    def mode_light(data):
        app.set_mode("light")

    @app.on("mode.dark")
    def mode_dark(data):
        app.set_mode("dark")

    # --- devices ---
    @app.on("dev.refresh")
    def dev_refresh(data):  # filter inputs: the renderer has already written me.dev.*
        refresh_devices()

    @app.on("dev.reload")
    def dev_reload(data):
        refresh_devices(stats=True)

    @app.on("dev.sort")
    def dev_sort(data):
        app.set("me.dev.sort", {"key": (data or {}).get("key"), "dir": (data or {}).get("dir")})
        refresh_devices()

    def stat_filter(name: str):
        def handler(data):
            app.set("me.dev.filter", "" if app.get("me.dev.filter") == name else name)  # second click clears
            refresh_devices()
        app.on(f"dev.stat_{name or 'all'}")(handler)

    for name in STATUS_FILTERS:
        stat_filter(name)

    @app.on("dev.clear")
    def dev_clear(data):
        app.update({"me.dev.search": "", "me.dev.vendor": "", "me.dev.tag": "", "me.dev.filter": ""})
        refresh_devices()

    def export(fmt: str):
        def handler(data):
            app.download(*export_devices(db_path, dev_filter(), app.get("me.dev.sort"), fmt))
        app.on(f"dev.export_{fmt}")(handler)

    for fmt in ("csv", "json"):
        export(fmt)

    @app.on("dev.open")
    def dev_open(data):
        if load_detail((data or {}).get("row_key")):
            app.set("me.ui.tab", 2)
            app.link(device=str(app.get("me.det.id")))

    @app.on("dev.edit")
    def dev_edit(data):  # one changed cell; the table shows the old value until the rows are reloaded
        key, value = (data or {}).get("key"), (data or {}).get("value")
        if key not in ("name", "notes", "known") or not isinstance(value, bool if key == "known" else str):
            return
        try:
            dev = db.get_device(int(data.get("row_key")), db_path)
        except (TypeError, ValueError):
            dev = None
        if dev is None:
            app.notify(tr("Gerät nicht gefunden"), "warning")
        else:
            new = {**dev, key: int(value) if key == "known" else value or None}
            db.update_device_meta(dev["id"], new["name"], new["notes"], new["known"], db_path)
            if app.get("me.det.id") == dev["id"]:  # only this field: the form may hold unsaved input
                det = device_detail(db_path, dev["id"], ui_lang())
                app.update({f"me.det.{k}": det[k] for k in (key, "title")})
        refresh_devices(stats=key == "known")

    # --- scans: one at a time, the state below scan is shared, so everybody sees it ---
    def start_scan(kind: str, scan) -> None:
        """scan(stop_before) -> summary of the scanner; kind: arp or dev."""
        def work(run):
            app.update({"scan.msg": f"{kind}_running", "scan.error": ""})

            def stop_before(done: int, total: int, ip: str) -> bool:
                run.progress(100 * done / total, f"{done + 1} / {total} · {ip}")
                return run.cancelled

            try:
                res = scan(stop_before)
            except Exception as exc:
                app.update({"scan.msg": "failed", "scan.error": str(exc)[:300]})
                raise  # uikit logs it
            if res.get("skipped"):
                msg = "disabled"
            elif kind == "arp":
                msg = "arp_done"
            elif run.cancelled:
                msg = "cancelled"
            else:
                msg = "dev_done" if res["scanned"] else "none_due"
            app.update({"scan.msg": msg, **{f"scan.{k}": res.get(k, 0) for k in ("total", "new", "scanned", "updated")},
                        # one of several ranges failed: the others still count
                        "scan.error": "; ".join(f"{r}: {e}" for r, e in (res.get("range_errors") or {}).items())})
            refresh_devices(stats=True)

        if not app.start_run("scan", work):
            app.notify(tr("Es läuft schon ein Scan"), "warning")

    @app.on("scan.arp")
    def scan_arp(data):
        start_scan("arp", lambda stop_before: scanner.run_scan(db_path))

    @app.on("scan.detail")
    def scan_detail(data):
        start_scan("dev", lambda stop_before: scanner.run_detail_scan_for_all(db_path, stop_before))

    @app.on("scan.cancel")
    def scan_cancel(data):
        app.cancel_run("scan")

    @app.on("scan.profile")
    def scan_profile(data):
        profile = app.get("me.dev.profile")
        if profile not in scanner.SCAN_PROFILES:
            app.notify(tr("Unbekanntes Scan-Profil"), "error")
            return
        start_scan("dev", lambda stop_before: scanner.run_profile_scan(profile, None, db_path, stop_before))

    @app.rows("devices")
    def dev_rows(offset, count, sort):
        return device_rows(db_path, dev_filter(), offset, count, sort, ui_lang())

    # --- manufacturers ---
    @app.on("mf.search")
    def mf_search(data):  # the renderer has already written me.mf.search
        app.refresh_rows("manufacturers")

    @app.on("mf.sort")
    def mf_sort(data):  # sorting arrives with every rows_request; nothing to keep here
        pass

    @app.on("mf.open")
    def mf_open(data):
        vendor = (data or {}).get("row_key")
        if vendor is None:
            return
        app.update({"me.dev.search": "", "me.dev.tag": "", "me.dev.filter": "", "me.dev.vendor": vendor, "me.ui.tab": 0})
        app.link()
        refresh_devices()

    @app.rows("manufacturers")
    def mf_rows(offset, count, sort):
        return manufacturer_rows(db_path, app.get("me.mf.search"), offset, count, sort)

    # --- device detail ---
    @app.on("det.save")
    def det_save(data):
        device_id = app.get("me.det.id")
        if not device_id:
            return
        db.update_device_meta(device_id, app.get("me.det.name") or None, app.get("me.det.notes") or None,
                              1 if app.get("me.det.known") else 0, db_path)
        db.set_device_tags(device_id, [t.strip() for t in (app.get("me.det.tags") or "").split(",") if t.strip()], db_path)
        app.notify(tr("Gerät aktualisiert"), "success")
        load_detail(device_id)
        refresh_devices(stats=True)

    @app.on("det.take_hostname")
    def det_take_hostname(data):
        app.set("me.det.name", app.get("me.det.hostname") or "")

    @app.on("det.reload")
    def det_reload(data):
        if app.get("me.det.id"):
            load_detail(app.get("me.det.id"))

    @app.on("det.back")
    def det_back(data):
        app.set("me.ui.tab", 0)
        app.link()

    # --- config ---
    @app.on("cfg.save")
    def cfg_save(data):
        ui_url = (app.get("cfg.ui_url") or "").strip()
        if ui_url and not ui_url.lower().startswith(("http://", "https://")):
            app.notify(tr("Nicht gespeichert: Die Adresse dieser Oberfläche muss mit http:// oder https:// beginnen"), "error")
            return
        sec = (data or {}).get("secrets") or {}  # secret input ids are cfg_<key>; empty keeps the stored value
        save_config(db_path, {**(app.get("cfg") or {}),
                              **{k: sec.get(f"cfg_{k}", "") for k in SECRET_KEYS + REMOTE_SECRET_KEYS}})
        app.update({f"cfg.{k}": v for k, v in config_state(db.get_config(db_path)).items()})
        app.notify(tr("Konfiguration gespeichert"), "success")
        refresh_devices(stats=True)  # offline threshold, time zone and date format change the device view

    @app.on("cfg.new_api_token")
    def cfg_new_api_token(data):
        tok = secrets.token_hex(24)
        db.set_config("api_token", tok, db_path)
        app.set("cfg.api_token_set", True)
        # shown once like the old flash message; the state never holds it
        app.notify(f"{tr('Neues API-Token generiert:')} {tok} — {tr('sofort kopieren!')}", "success", timeout=0)

    @app.on("cfg.test_gotify")
    def cfg_test_gotify(data):
        from .. import notifications
        ok = notifications.send(title="Netwatcher Test", message="Test-Benachrichtigung – Gotify ist korrekt konfiguriert.",
                                priority=4, db_path=db_path, url=notifications.ui_link(db_path))
        app.notify(tr("Test-Nachricht verschickt") if ok else tr("Test-Nachricht fehlgeschlagen (URL/Token prüfen)"),
                   "success" if ok else "error")

    @app.on("cfg.opnsense_sync")
    def cfg_opnsense_sync(data):
        c = db.get_config(db_path)
        if c.get("opnsense_enabled", "0") != "1":
            app.notify(tr("OPNsense-Synchronisierung ist deaktiviert"), "error")
        elif not c.get("opnsense_url", "").strip():
            app.notify(tr("OPNsense-URL nicht konfiguriert"), "error")
        else:
            try:
                synced = scanner.sync_opnsense(db_path)
            except Exception as exc:
                app.notify(f"{tr('OPNsense-Sync fehlgeschlagen:')} {exc}", "error")
                return
            if synced > 0:
                app.notify(f"OPNsense-Sync: {synced} {tr('Geräte synchronisiert')}", "success")
            else:
                app.notify(tr("OPNsense-Sync abgeschlossen — keine neuen Daten zugeordnet. API-URL und Zugangsdaten prüfen."), "warning")

    @app.on("cfg.integrations_sync")
    def cfg_integrations_sync(data):
        if not remote_enabled():
            app.notify(tr("LibreNMS/Greenbone-Integrationen sind serverseitig deaktiviert"), "warning")
            return
        try:
            counts = scanner.sync_external_integrations(db_path)
        except Exception as exc:
            app.notify(f"{tr('Integrations-Sync fehlgeschlagen:')} {exc}", "error")
            return
        app.notify(tr("Integrationen synchronisiert:") + " " + ", ".join(f"{k}={v}" for k, v in counts.items()), "success")

    @app.on("cfg.mqtt_sync")
    def cfg_mqtt_sync(data):
        from .. import mqtt
        if not mqtt.is_configured(db_path):
            app.notify(tr("MQTT ist deaktiviert oder nicht konfiguriert (Broker fehlt)"), "error")
            return
        result = mqtt.publish_all(db_path)
        app.notify(f"{tr('MQTT publiziert:')} {result.get('published', 0)}/{result.get('total', 0)} {tr('Geräte')}", "success")

    @app.on("cfg.mqtt_test")
    def cfg_mqtt_test(data):
        from .. import mqtt
        ok = mqtt.test_connection(db_path)
        app.notify(tr("MQTT Verbindung erfolgreich") if ok else tr("MQTT Verbindung fehlgeschlagen – Broker/Port/Credentials prüfen"),
                   "success" if ok else "error")

    @app.on("cfg.cleanup_history")
    def cfg_cleanup_history(data):
        start(("cleanup-history",), tr("Verlaufsbereinigung im Hintergrund gestartet"), tr("Bereinigung fehlgeschlagen:"))

    @app.on("user.add")
    def user_add(data):
        username = (app.get("me.user.name") or "").strip()
        password = ((data or {}).get("secrets") or {}).get("user_password") or ""  # secret input, never in the state
        msg = add_user(db_path, username, password)
        if msg:
            app.notify(tr(msg), "error")
            return
        app.set("me.user.name", "")
        app.notify(f"{tr('Benutzer angelegt')} '{username}'", "success")

    register_http(app, db_path)
    refresh_devices(stats=True)
    return app


def add_user(db_path: str | None, username: str, password: str) -> str | None:
    """Create a login user in the uikit user file; returns the error msgid or None."""
    load_uikit()
    from uikit import auth
    name = auth.clean_name(username)
    if not username or not password:
        return "Benutzername und Passwort erforderlich"
    if not name:
        return "Ungültiger Benutzername (a-z, 0-9, . _ @ -)"
    if len(password) < auth.MIN_PASSWORD:
        return "Passwort zu kurz (min. 12 Zeichen)"
    path = users_path(db_path)
    if path.exists() and name in auth.read_users(path):  # set_user would overwrite the password
        return "Benutzer existiert bereits"
    auth.set_user(path, name, password)
    return None


def serve(db_path: str | None = None, host: str | None = None, port: int | None = None) -> None:
    """Run until SIGTERM/Ctrl+C."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not users_path(db_path).exists():
        raise SystemExit(f"No UI users yet ({users_path(db_path)}). Create one: netwatcher add-user NAME")
    app = build_app(db_path, host, port)
    app.start()
    log.info("uikit UI listening on %s", app.url)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    try:
        stop.wait()
    except KeyboardInterrupt:
        pass
    finally:
        app.close()
