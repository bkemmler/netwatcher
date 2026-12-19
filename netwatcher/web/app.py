"""Flask web UI for Netwatcher."""
from __future__ import annotations

import csv
import io
import json
import os
import secrets
from collections import Counter
from functools import wraps
from typing import Any
from urllib.parse import urlsplit

import bcrypt
from flask import (
    Flask,
    Response,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from .. import db, notifications, scanner

DB_PATH = os.environ.get("NETWATCHER_DB")


def create_app() -> Flask:
    from datetime import timedelta
    import sys
    app = Flask(__name__)
    _secret = os.environ.get("NETWATCHER_SECRET", "")
    if not _secret:
        # Fail closed in production, allow ephemeral only for tests
        if "pytest" in sys.modules or os.environ.get("NETWATCHER_ALLOW_EPHEMERAL_SECRET") == "1":
            import logging
            logging.getLogger(__name__).warning(
                "NETWATCHER_SECRET missing - using ephemeral secret (tests only)"
            )
            _secret = secrets.token_hex(32)
        else:
            raise RuntimeError(
                "NETWATCHER_SECRET missing - set env or /etc/default/netwatcher"
            )
    if len(_secret) < 32:
        raise RuntimeError("NETWATCHER_SECRET too short (min 32 chars)")
    app.secret_key = _secret
    app.config.update(
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        # Secure only behind TLS reverse proxy; plain HTTP LAN keeps False
        SESSION_COOKIE_SECURE=os.environ.get("NETWATCHER_COOKIE_SECURE", "0") == "1",
        SESSION_REFRESH_EACH_REQUEST=True,
    )
    app.permanent_session_lifetime = timedelta(hours=12)

    # ensure db exists
    db.init_db(DB_PATH)

    # --- i18n ---
    from flask import g

    def get_locale() -> str:
        # 1. query param ?lang=de|en (switch)
        lang = request.args.get("lang", "").strip().lower()
        if lang in ("de", "en"):
            return lang
        # 2. cookie
        lang = request.cookies.get("language", "").strip().lower()
        if lang in ("de", "en"):
            return lang
        # 3. DB config (user-config for notifications)
        try:
            cfg_lang = db.get_config(DB_PATH).get("language", "").strip().lower()
            if cfg_lang in ("de", "en"):
                return cfg_lang
        except Exception:
            pass
        # 4. browser
        best = request.accept_languages.best_match(["de", "en"])
        if best:
            return best
        return "de"

    def t(msgid: str) -> str:
        loc = getattr(g, "locale", "de") if hasattr(g, "locale") else get_locale()
        from ..translations import gettext as _tr
        return _tr(msgid, loc)

    @app.before_request
    def before_locale():
        lang_q = request.args.get("lang", "").strip().lower()
        if lang_q in ("de", "en"):
            g.locale = lang_q
            # also persist to DB if user is logged in? Keep cookie only for now
        else:
            g.locale = get_locale()
        g.t = t
        g.get_locale = get_locale

    @app.after_request
    def after_locale(response):
        # persist language in cookie (1 year)
        loc = getattr(g, "locale", None)
        if loc in ("de", "en"):
            # only set if ?lang was used or cookie not set
            if request.args.get("lang") in ("de", "en") or request.cookies.get("language") != loc:
                response.set_cookie(
                    "language", loc, max_age=365*24*3600, samesite="Lax",
                    httponly=True, path="/",
                    secure=os.environ.get("NETWATCHER_COOKIE_SECURE", "0") == "1",
                )
        # baseline security headers (CDN Bootstrap still allowed)
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline' cdn.jsdelivr.net; "
            "script-src 'self' cdn.jsdelivr.net; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'",
        )
        # never cache config page (contains secrets)
        if request.path.startswith("/config"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.context_processor
    def inject_i18n():
        return {"t": t, "get_locale": get_locale, "current_locale": getattr(g, "locale", "de") if hasattr(g, "locale") else "de"}

    @app.context_processor
    def inject_version():
        from .. import __version__
        return {
            "netwatcher_version": __version__,
            "remote_integrations_enabled": os.environ.get(
                "NETWATCHER_REMOTE_INTEGRATIONS", "0"
            ) == "1",
        }

    @app.context_processor
    def inject_format_date():
        from datetime import datetime, timedelta, timezone as tz

        def _stale(iso: str | None) -> bool:
            if not iso:
                return False
            try:
                dt = datetime.fromisoformat(
                    iso.replace("Z", "+00:00").split("+")[0].split("[")[0]
                ).replace(tzinfo=tz.utc)
                return datetime.now(tz.utc) - dt > timedelta(hours=24)
            except ValueError:
                return False

        def _fmt(iso: str | None, fallback: str = "—") -> str:
            if not iso:
                return fallback
            try:
                dt = datetime.fromisoformat(iso.replace("Z", "+00:00").split("+")[0].split("[")[0])
                dt = dt.replace(tzinfo=tz.utc)
                tz_name = db.get_config(DB_PATH).get("timezone", "Europe/Berlin")
                from zoneinfo import ZoneInfo
                dt = dt.astimezone(ZoneInfo(tz_name))
            except (ValueError, Exception):
                return iso[:19] if len(iso) >= 19 else iso
            # auto from language
            try:
                from flask import g as _g
                loc = getattr(_g, "locale", get_locale())
            except Exception:
                loc = get_locale()
            if loc == "en":
                return dt.strftime("%Y-%m-%d %H:%M")
            else:
                # also respect explicit date_format if user set en manually
                fmt_key = db.get_config(DB_PATH).get("date_format", "de")
                if fmt_key == "en":
                    return dt.strftime("%Y-%m-%d %H:%M")
                return dt.strftime("%d.%m.%Y %H:%M")

        import json as _json

        def _ips(raw: str | None) -> str:
            if not raw:
                return ""
            try:
                lst = _json.loads(raw)
                return ", ".join(lst) if isinstance(lst, list) else str(raw)
            except (_json.JSONDecodeError, TypeError):
                return str(raw)

        return {"format_date": _fmt, "format_ips": _ips, "is_stale": _stale}

    @app.context_processor
    def inject_render_detail():
        import json
        from markupsafe import escape as _esc

        def _render(raw: str | None, key: str) -> str:
            if not raw:
                return f'<span class="text-muted">{t("keine Daten")}</span>'
            try:
                data = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                return f'<pre class="mb-0 small">{_esc(raw[:500])}</pre>'
            if not data:
                return f'<span class="text-muted">{t("keine Daten")}</span>'

            lines: list[str] = []

            if key == "os":
                lines.append('<table class="table table-sm mb-0 small">')
                lines.append('<thead><tr><th>Name</th><th>Accuracy</th></tr></thead>')
                lines.append("<tbody>")
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    name = item.get("name", "?")
                    acc = item.get("accuracy", "")
                    lines.append(f'<tr><td>{_esc(name)}</td><td>{_esc(acc)}%</td></tr>')
                lines.append("</tbody></table>")

            elif key == "services":
                lines.append('<table class="table table-sm mb-0 small">')
                lines.append(f'<thead><tr><th>{t("Port")}</th><th>{t("Protokoll")}</th><th>{t("Dienst")}</th><th>{t("Produkt")}</th><th>{t("Version")}</th></tr></thead>')
                lines.append("<tbody>")
                for s in data:
                    if not isinstance(s, dict):
                        continue
                    lines.append(
                        f'<tr><td>{_esc(s.get("port",""))}</td><td>{_esc(s.get("proto",""))}</td>'
                        f'<td>{_esc(s.get("service","") or "—")}</td>'
                        f'<td>{_esc(s.get("product","") or "—")}</td>'
                        f'<td>{_esc(s.get("version","") or "—")}</td></tr>'
                    )
                lines.append("</tbody></table>")

            elif key == "http":
                rows = [
                    ("Status", str(data.get("status", ""))),
                    ("Server", str(data.get("server", ""))),
                    ("Title", str(data.get("title", ""))),
                ]
                lines.append('<dl class="row mb-0 small">')
                for label, val in rows:
                    if val:
                        lines.append(f'<dt class="col-sm-3">{_esc(label)}</dt><dd class="col-sm-9">{_esc(val)}</dd>')
                lines.append("</dl>")

            elif key == "tls":
                rows = [
                    ("Subject", str(data.get("subject", ""))),
                    ("Issuer", str(data.get("issuer", ""))),
                    (t("Gültig ab"), str(data.get("not_before", ""))),
                    (t("Gültig bis"), str(data.get("not_after", ""))),
                ]
                lines.append('<dl class="row mb-0 small">')
                for label, val in rows:
                    if val:
                        lines.append(f'<dt class="col-sm-3">{_esc(label)}</dt><dd class="col-sm-9">{_esc(val)}</dd>')
                lines.append("</dl>")

            elif key == "network":
                lines.append('<dl class="row mb-0 small">')
                if "upnp" in data and isinstance(data.get("upnp"), dict):
                    upnp = data["upnp"]
                    server = upnp.get("server", "")
                    usn = upnp.get("usn", "")
                    loc = upnp.get("location", "")
                    lines.append('<dt class="col-sm-3">UPnP</dt><dd class="col-sm-9">')
                    if server:
                        lines.append(f"Server: {_esc(server)}<br>")
                    if usn:
                        lines.append(f"USN: {_esc(usn)}<br>")
                    if loc:
                        lines.append(f"Location: {_esc(loc)}")
                    lines.append("</dd>")
                if "smb" in data and isinstance(data.get("smb"), dict):
                    smb = data["smb"]
                    cn = smb.get("computer_name", "")
                    wg = smb.get("workgroup", "")
                    lines.append('<dt class="col-sm-3">SMB</dt><dd class="col-sm-9">')
                    if cn:
                        lines.append(f"Computer: {_esc(cn)}<br>")
                    if wg:
                        lines.append(f"Workgroup: {_esc(wg)}")
                    names = smb.get("names", [])
                    if isinstance(names, list):
                        for n in names:
                            if not isinstance(n, dict):
                                continue
                            lines.append(f'{_esc(n.get("name",""))} {_esc(n.get("flags",""))}<br>')
                    lines.append("</dd>")
                lines.append("</dl>")

            elif key == "external":
                lines.append('<dl class="row mb-0 small">')
                if isinstance(data, dict):
                    for source, value in data.items():
                        rendered = json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value)
                        lines.append(f'<dt class="col-sm-3">{_esc(source)}</dt><dd class="col-sm-9"><code>{_esc(rendered)}</code></dd>')
                lines.append("</dl>")

            else:
                return f'<pre class="mb-0 small">{_esc(raw[:1000])}</pre>'

            return "\n".join(lines) if lines else f'<span class="text-muted">{t("keine Daten")}</span>'

        return {"render_detail": _render}

    # --- auth ---


    def login_required(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if not session.get("user"):
                return redirect(url_for("login", next=request.path))
            return fn(*a, **kw)

        return wrapper

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = request.form.get("username", "")
            password = request.form.get("password", "")
            user = db.get_user(username, DB_PATH)
            if user and bcrypt.checkpw(
                password.encode(), user["pw_hash"].encode()
            ):
                session.clear()
                session.permanent = True
                session["user"] = username
                nxt = request.args.get("next") or url_for("devices")
                # open-redirect guard: only internal paths
                if not nxt.startswith("/") or nxt.startswith("//"):
                    nxt = url_for("devices")
                return redirect(nxt)
            return render_template("login.html", error=t("Login fehlgeschlagen"))
        return render_template("login.html")

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.route("/favicon.ico")
    def favicon():
        # 16x16 transparent icon -> vermeidet 404-Rauschen im Access-Log
        return Response(
            b"\x00\x00\x01\x00\x01\x00\x10\x10\x00\x00\x01\x00\x20\x00"
            b"\x30\x04\x00\x00\x16\x00\x00\x00",
            mimetype="image/x-icon",
        )

    @app.route("/healthz", methods=["GET"])
    def healthz():
        # unauthenticated liveness: kein init_db-Side-Effect, kurzer SELECT 1
        from .. import __version__ as _ver
        try:
            path = db.get_db_path(DB_PATH)
            if not path.exists():
                return jsonify({"status": "degraded", "db": "missing", "version": _ver}), 503
            import sqlite3
            conn = sqlite3.connect(str(path), timeout=2.0)
            try:
                conn.execute("SELECT 1").fetchone()
            finally:
                conn.close()
            return jsonify({"status": "ok", "db": "ok", "version": _ver})
        except Exception as exc:
            return jsonify({"status": "error", "db": "error", "version": _ver, "error": str(exc)[:200]}), 503

    # --- devices ---


    @app.route("/")
    @login_required
    def devices():
        search = request.args.get("q", "").strip() or None
        known_filter = request.args.get("known", "")
        vendor_filter = request.args.get("vendor", "").strip() or None
        tag_filter = request.args.get("tag", "").strip() or None
        status_filter = request.args.get("filter", "").strip()  # all,known,unknown,offline,new,duplicate
        known_only = None
        if known_filter == "1":
            known_only = True
        elif known_filter == "0":
            known_only = False
        # status_filter overrides known for single-select cards
        if status_filter == "known":
            known_only = True
        elif status_filter == "unknown":
            known_only = False
        stale_only = status_filter == "offline"
        new_only = status_filter == "new"
        duplicate_only = status_filter == "duplicate"
        if status_filter in ("known", "unknown"):
            # ensure other dashboard flags off
            stale_only = False
            new_only = False
            duplicate_only = False
        sort = request.args.get("sort", "first_seen")
        dirn = request.args.get("dir", "desc")
        page = max(1, int(request.args.get("page", "1")))
        try:
            page_size = int(request.args.get("page_size", "20"))
        except ValueError:
            page_size = 20
        if page_size not in (20, 50, 100, 200):
            page_size = 20

        # offline threshold from config
        _cfg_tmp = db.get_config(DB_PATH)
        try:
            _stale_hours = int(_cfg_tmp.get("offline_threshold_hours", "24") or 24)
        except ValueError:
            _stale_hours = 24
        items, total = db.list_devices(
            search=search,
            known_only=known_only,
            vendor_filter=vendor_filter,
            tag_filter=tag_filter,
            stale_only=stale_only,
            new_only=new_only,
            duplicate_only=duplicate_only,
            stale_hours=_stale_hours,
            sort=sort,
            sort_dir=dirn,
            page=page,
            page_size=page_size,
            db_path=DB_PATH,
        )
        all_devices_list = db.all_devices(DB_PATH)
        all_ips = Counter(
            d["ip_last"] for d in all_devices_list if d.get("ip_last")
        )
        duplicate_ips = {ip for ip, count in all_ips.items() if count > 1}
        # dashboard stats (global, not filtered) – stale uses config threshold
        from datetime import datetime, timedelta, timezone as tz
        now_utc = datetime.now(tz.utc)
        stale_cutoff = now_utc - timedelta(hours=_stale_hours)
        new_cutoff = now_utc - timedelta(hours=24)
        stale_count = 0
        new_24h = 0
        known_count = 0
        for d in all_devices_list:
            if d.get("known"):
                known_count += 1
            try:
                ls = d.get("last_seen")
                if ls:
                    dt = datetime.fromisoformat(ls.replace("Z", "+00:00").split("+")[0].split("[")[0]).replace(tzinfo=tz.utc)
                    if dt < stale_cutoff:
                        stale_count += 1
            except Exception:
                pass
            try:
                fs = d.get("first_seen")
                if fs:
                    dt2 = datetime.fromisoformat(fs.replace("Z", "+00:00").split("+")[0].split("[")[0]).replace(tzinfo=tz.utc)
                    if dt2 >= new_cutoff:
                        new_24h += 1
            except Exception:
                pass
        stats = {
            "total_global": len(all_devices_list),
            "known": known_count,
            "unknown": len(all_devices_list) - known_count,
            "stale": stale_count,
            "new_24h": new_24h,
            "duplicate_ips": len(duplicate_ips),
        }
        pages = max(1, (total + page_size - 1) // page_size)
        all_tags = db.list_tags(DB_PATH)
        vendors_list = db.list_manufacturers(db_path=DB_PATH)
        return render_template(
            "devices.html",
            devices=items,
            total=total,
            pages=pages,
            page=page,
            search=search or "",
            known_filter=known_filter,
            vendor_filter=vendor_filter or "",
            tag_filter=tag_filter or "",
            status_filter=status_filter or "",
            all_tags=all_tags,
            vendors_list=vendors_list,
            sort=sort,
            dir=dirn,
            page_size=page_size,
            duplicate_ips=duplicate_ips,
            stats=stats,
            stale_hours=_stale_hours,
        )

    @app.route("/manufacturers")
    @login_required
    def manufacturers():
        search = request.args.get("q", "").strip() or None
        sort = request.args.get("sort", "vendor")
        direction = request.args.get("dir", "asc")
        items = db.list_manufacturers(
            search=search, sort=sort, sort_dir=direction, db_path=DB_PATH
        )
        return render_template(
            "manufacturers.html", manufacturers=items,
            search=search or "", sort=sort, dir=direction,
        )

    @app.route("/ui")
    @login_required
    def ui():
        """Gate to the uikit front end: only logged-in users get its token."""
        from ..ui.app import token_path

        try:
            token = token_path(DB_PATH).read_text(encoding="utf-8").strip()
        except OSError:
            token = ""
        if not token:
            flash(t("Neue Oberfläche läuft nicht (python -m netwatcher ui)"), "error")
            return redirect(url_for("manufacturers"))
        host = urlsplit("//" + request.host).hostname or "localhost"
        if ":" in host:
            host = f"[{host}]"
        port = db.get_config(DB_PATH).get("ui_bind_port", "5001")
        # the uikit process needs this origin for its export links (G7 workaround)
        db.set_config("web_public_url", request.host_url.rstrip("/"), DB_PATH)
        return redirect(f"http://{host}:{port}/#token={token}")

    @app.route("/devices/<int:id>", methods=["GET", "POST"])
    @login_required
    def device_detail(id: int):
        device = db.get_device(id, DB_PATH)
        if not device:
            abort(404)
        if request.method == "POST":
            name = request.form.get("name") or None
            notes = request.form.get("notes") or None
            known = 1 if request.form.get("known") else 0
            db.update_device_meta(id, name, notes, known, DB_PATH)
            tags_raw = request.form.get("tags", "")
            tag_list = [t.strip() for t in tags_raw.split(",") if t.strip()]
            db.set_device_tags(id, tag_list, DB_PATH)
            flash(t("Gerät aktualisiert"), "success")
            return redirect(url_for("device_detail", id=id))
        history = db.device_history(id, db_path=DB_PATH)
        all_tags = db.list_tags(DB_PATH)
        # timeline data: last 50 entries sorted asc for chart
        with db.connect(DB_PATH) as conn:
            rows = conn.execute(
                "SELECT ts, scan_type FROM scan_history WHERE device_id=? ORDER BY ts DESC LIMIT 50",
                (id,),
            ).fetchall()
            chart_data = [{"ts": r["ts"], "type": r["scan_type"] or "arp"} for r in rows]
            chart_data.reverse()
        return render_template(
            "device_detail.html", device=device, history=history, all_tags=all_tags, chart_data=chart_data
        )

    @app.route("/devices/bulk-update", methods=["POST"])
    @login_required
    def bulk_update():
        device_ids = set()
        for key in request.form:
            if key.startswith("name_"):
                device_ids.add(int(key.split("_", 1)[1]))
            elif key.startswith("notes_"):
                device_ids.add(int(key.split("_", 1)[1]))
            elif key.startswith("tags_"):
                device_ids.add(int(key.split("_", 1)[1]))

        updated = 0
        for did in sorted(device_ids):
            name = request.form.get(f"name_{did}") or None
            notes = request.form.get(f"notes_{did}") or None
            known = 1 if request.form.get(f"known_{did}") == "1" else 0
            db.update_device_meta(did, name, notes, known, DB_PATH)
            tags_raw = request.form.get(f"tags_{did}", "")
            if f"tags_{did}" in request.form:
                tag_list = [t.strip() for t in tags_raw.split(",") if t.strip()]
                db.set_device_tags(did, tag_list, DB_PATH)
            updated += 1

        flash(f"{updated} {t('Geräte aktualisiert')}", "success")
        return redirect(url_for(
            "devices",
            q=request.form.get("q", ""),
            known=request.form.get("known", ""),
            vendor=request.form.get("vendor", ""),
            tag=request.form.get("tag", ""),
            filter=request.form.get("filter", ""),
            sort=request.form.get("sort", "first_seen"),
            dir=request.form.get("dir", "desc"),
            page=request.form.get("page", "1"),
            page_size=request.form.get("page_size", "20"),
        ))

    # --- export ---


    @app.route("/export")
    @login_required
    def export():
        fmt = request.args.get("format", "csv").lower()
        search = request.args.get("q", "").strip() or None
        known_filter = request.args.get("known", "")
        status_filter = request.args.get("filter", "").strip()
        known_only = None
        if known_filter == "1":
            known_only = True
        elif known_filter == "0":
            known_only = False
        if status_filter == "known":
            known_only = True
        elif status_filter == "unknown":
            known_only = False
        stale_only = status_filter == "offline"
        new_only = status_filter == "new"
        duplicate_only = status_filter == "duplicate"
        _cfg_exp = db.get_config(DB_PATH)
        try:
            _stale_h = int(_cfg_exp.get("offline_threshold_hours", "24") or 24)
        except ValueError:
            _stale_h = 24
        sort = request.args.get("sort", "first_seen")
        dirn = request.args.get("dir", "desc")
        # fetch all (paging disabled)
        items, _ = db.list_devices(
            search=search,
            known_only=known_only,
            stale_only=stale_only,
            new_only=new_only,
            duplicate_only=duplicate_only,
            stale_hours=_stale_h,
            vendor_filter=request.args.get("vendor", "").strip() or None,
            tag_filter=request.args.get("tag", "").strip() or None,
            sort=sort,
            sort_dir=dirn,
            page=1,
            page_size=10**9,
            db_path=DB_PATH,
        )
        if fmt == "json":
            resp = Response(
                json.dumps(items, indent=2, ensure_ascii=False),
                mimetype="application/json",
            )
            resp.headers["Content-Disposition"] = "attachment; filename=netwatcher-devices.json"
            return resp
        out = io.StringIO()
        writer = csv.DictWriter(
            out,
            fieldnames=[
                "id", "mac", "ip_last", "hostname", "vendor", "oui",
                "first_seen", "last_seen", "name", "notes", "known",
                "os_info", "services", "last_detail_scan",
            ],
        )
        writer.writeheader()
        for d in items:
            writer.writerow({k: d.get(k, "") for k in writer.fieldnames})
        resp = Response(out.getvalue(), mimetype="text/csv")
        resp.headers["Content-Disposition"] = "attachment; filename=netwatcher-devices.csv"
        return resp

    # --- config ---


    @app.route("/config", methods=["GET", "POST"])
    @login_required
    def config_page():
        if request.method == "POST":
            # checkbox handling
            def checkbox(key: str) -> str:
                return "1" if key in request.form else "0"

            keys = [
                "scan_range", "scan_interface", "scan_interval_seconds",
                "detail_scan_interval_hours",
                "offline_threshold_hours",
                "history_retention_days",
                "api_token",
                "mqtt_broker", "mqtt_port", "mqtt_username", "mqtt_password",
                "mqtt_topic_prefix", "mqtt_discovery_prefix", "mqtt_client_id",
                "arpwatch_path",
                "gotify_url", "gotify_token", "web_bind_host", "web_bind_port",
                "date_format",
                "timezone",
                "opnsense_url", "opnsense_api_key", "opnsense_api_secret",
                "opnsense_timeout", "opnsense_interval_hours",
            ]
            if os.environ.get("NETWATCHER_REMOTE_INTEGRATIONS", "0") == "1":
                keys += [
                    "librenms_url", "librenms_token",
                    "librenms_timeout", "greenbone_report_url",
                    "greenbone_username", "greenbone_password", "greenbone_timeout",
                ]
            SECRET_KEYS = {
                "api_token", "mqtt_password", "gotify_token",
                "opnsense_api_key", "opnsense_api_secret",
                "librenms_token", "greenbone_password",
            }
            for k in keys:
                val = request.form.get(k, "")
                if val is not None:
                    # Maskierung: leere Secrets behalten (nie mit "" überschreiben)
                    if k in SECRET_KEYS and not val.strip():
                        continue
                    db.set_config(k, val, DB_PATH)
            db.set_config("notify_on_new", checkbox("notify_on_new"), DB_PATH)
            db.set_config("notify_on_offline", checkbox("notify_on_offline"), DB_PATH)
            db.set_config("notify_on_port_change", checkbox("notify_on_port_change"), DB_PATH)
            db.set_config("api_enabled", checkbox("api_enabled"), DB_PATH)
            db.set_config("mqtt_enabled", checkbox("mqtt_enabled"), DB_PATH)
            if request.form.get("generate_api_token"):
                new_tok = secrets.token_hex(24)
                db.set_config("api_token", new_tok, DB_PATH)
                flash(t("Neues API-Token generiert:") + f" {new_tok} — {t('sofort kopieren!')}", "success")
                return redirect(url_for("config_page"))
            db.set_config(
                "detail_interval_enabled",
                checkbox("detail_interval_enabled"),
                DB_PATH,
            )
            for ck in ("detail_dns_enabled", "detail_mdns_enabled",
                       "detail_ipv6_enabled", "detail_http_tls_enabled",
                       "detail_upnp_enabled", "detail_smb_enabled"):
                db.set_config(ck, checkbox(ck), DB_PATH)
            db.set_config("opnsense_enabled", checkbox("opnsense_enabled"), DB_PATH)
            db.set_config("opnsense_verify_tls", checkbox("opnsense_verify_tls"), DB_PATH)
            db.set_config("arpwatch_enabled", checkbox("arpwatch_enabled"), DB_PATH)
            if os.environ.get("NETWATCHER_REMOTE_INTEGRATIONS", "0") == "1":
                db.set_config("librenms_enabled", checkbox("librenms_enabled"), DB_PATH)
                db.set_config("librenms_verify_tls", checkbox("librenms_verify_tls"), DB_PATH)
                db.set_config("greenbone_enabled", checkbox("greenbone_enabled"), DB_PATH)
                db.set_config("greenbone_verify_tls", checkbox("greenbone_verify_tls"), DB_PATH)
            if request.form.get("test_gotify"):
                ok = notifications.send(
                    title="Netwatcher Test",
                    message="Test-Benachrichtigung – Gotify ist korrekt konfiguriert.",
                    priority=4,
                    db_path=DB_PATH,
                )
                if ok:
                    flash(t("Test-Nachricht verschickt"), "success")
                else:
                    flash(t("Test-Nachricht fehlgeschlagen (URL/Token prüfen)"), "error")
            else:
                flash(t("Konfiguration gespeichert"), "success")
            return redirect(url_for("config_page"))
        cfg = db.get_config(DB_PATH)
        return render_template("config.html", cfg=cfg)

    @app.route("/config/users", methods=["POST"])
    @login_required
    def add_user():
        username = request.form.get("new_username", "").strip()
        password = request.form.get("new_password", "")
        if not username or not password:
            flash(t("Benutzername und Passwort erforderlich"), "error")
            return redirect(url_for("config_page"))
        if len(password) < 12:
            flash(t("Passwort zu kurz (min. 12 Zeichen)"), "error")
            return redirect(url_for("config_page"))
        if db.get_user(username, DB_PATH):
            flash(t("Benutzer existiert bereits"), "error")
            return redirect(url_for("config_page"))
        pw_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
        db.add_user(username, pw_hash, DB_PATH)
        flash(f"{t('Benutzer angelegt')} '{username}'", "success")
        return redirect(url_for("config_page"))

# --- scan trigger ---


    @app.route("/scan-now", methods=["POST"])
    @login_required
    def scan_now():
        """Trigger a scan in the background (non-blocking).

        We spawn `python -m netwatcher scan` as a detached subprocess so the
        HTTP worker returns immediately — arp-scan over a /24 with --retry=3
        can take 30+ seconds, which would otherwise exceed gunicorn's worker
        timeout and kill the worker mid-scan.
        """
        import subprocess
        import sys

        try:
            env = os.environ.copy()
            env["NETWATCHER_DB"] = DB_PATH or ""
            env["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
            subprocess.Popen(
                [sys.executable, "-m", "netwatcher", "scan"],
                cwd=None,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                start_new_session=True,  # detach: survives the request
            )
            flash(t("Scan im Hintergrund gestartet — in ~1 Minute aktualisieren"), "success")
        except Exception as exc:
            flash(f"{t('Scan-Start fehlgeschlagen:')} {exc}", "error")
        return redirect(url_for("devices"))

    @app.route("/detail-scan-now", methods=["POST"])
    @login_required
    def detail_scan_now():
        import subprocess
        import sys

        try:
            env = os.environ.copy()
            env["NETWATCHER_DB"] = DB_PATH or ""
            env["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
            subprocess.Popen(
                [sys.executable, "-m", "netwatcher", "detail-scan"],
                cwd=None,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
            flash(t("Detail-Scan im Hintergrund gestartet"), "success")
        except Exception as exc:
            flash(f"{t('Detail-Scan-Start fehlgeschlagen:')} {exc}", "error")
        return redirect(url_for("devices"))

    @app.route("/profile-scan-now", methods=["POST"])
    @login_required
    def profile_scan_now():
        import subprocess
        import sys

        profile = request.form.get("profile", "detail")
        if profile not in scanner.SCAN_PROFILES:
            flash(t("Unbekanntes Scan-Profil"), "error")
            return redirect(url_for("devices"))
        env = os.environ.copy()
        env["NETWATCHER_DB"] = DB_PATH or ""
        env["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
        try:
            subprocess.Popen(
                [sys.executable, "-m", "netwatcher", "profile-scan", "--profile", profile],
                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL, start_new_session=True,
            )
            flash(f"{scanner.SCAN_PROFILES[profile]} {t('im Hintergrund gestartet')}", "success")
        except Exception as exc:
            flash(f"{t('Scan-Start fehlgeschlagen:')} {exc}", "error")
        return redirect(url_for("devices"))

    @app.route("/config/cleanup-history", methods=["POST"])
    @login_required
    def cleanup_history():
        import subprocess
        import sys

        try:
            env = os.environ.copy()
            env["NETWATCHER_DB"] = DB_PATH or ""
            env["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
            subprocess.Popen(
                [sys.executable, "-m", "netwatcher", "cleanup-history"],
                cwd=None,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
            flash(t("Verlaufsbereinigung im Hintergrund gestartet"), "success")
        except Exception as exc:
            flash(f"{t('Bereinigung fehlgeschlagen:')} {exc}", "error")
        return redirect(url_for("config_page"))

    @app.route("/config/opnsense-sync", methods=["POST"])
    @login_required
    def opnsense_sync():
        try:
            cfg = db.get_config(DB_PATH)
            enabled = cfg.get("opnsense_enabled", "0") == "1"
            if not enabled:
                flash(t("OPNsense-Synchronisierung ist deaktiviert"), "error")
                return redirect(url_for("config_page"))
            url = cfg.get("opnsense_url", "").strip()
            if not url:
                flash(t("OPNsense-URL nicht konfiguriert"), "error")
                return redirect(url_for("config_page"))
            synced = scanner.sync_opnsense(DB_PATH)
            if synced > 0:
                flash(f"OPNsense-Sync: {synced} {t('Geräte synchronisiert')}", "success")
            else:
                flash(t("OPNsense-Sync abgeschlossen — keine neuen Daten zugeordnet. API-URL und Zugangsdaten prüfen."), "warning")
        except Exception as exc:
            flash(f"{t('OPNsense-Sync fehlgeschlagen:')} {exc}", "error")
        return redirect(url_for("config_page"))

    @app.route("/config/integrations-sync", methods=["POST"])
    @login_required
    def integrations_sync():
        try:
            if os.environ.get("NETWATCHER_REMOTE_INTEGRATIONS", "0") != "1":
                flash(t("LibreNMS/Greenbone-Integrationen sind serverseitig deaktiviert"), "warning")
                return redirect(url_for("config_page"))
            counts = scanner.sync_external_integrations(DB_PATH)
            flash(t("Integrationen synchronisiert: ") + ", ".join(
                f"{key}={value}" for key, value in counts.items()
            ), "success")
        except Exception as exc:
            flash(f"{t('Integrations-Sync fehlgeschlagen:')} {exc}", "error")
        return redirect(url_for("config_page"))

    # --- REST API ---
    def _api_auth():
        import hmac
        cfg = db.get_config(DB_PATH)
        if cfg.get("api_enabled", "0") != "1":
            return False, jsonify({"error": t("unauthorized")}), 401
        token = cfg.get("api_token", "")
        if not token:
            return False, jsonify({"error": t("unauthorized")}), 401
        # header only (query ?token= deprecated, logs leak)
        req_token = request.headers.get("X-API-Token") or request.headers.get("X-Api-Token") or ""
        if not req_token:
            auth = request.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                req_token = auth[7:]
        if not req_token:
            q = request.args.get("token", "") or request.args.get("api_token", "")
            if q:
                import logging
                logging.getLogger(__name__).warning("API token via query deprecated")
                req_token = q
        if not req_token or not hmac.compare_digest(req_token, token):
            return False, jsonify({"error": t("unauthorized")}), 401
        return True, None, None

    @app.route("/api/v1/devices", methods=["GET"])
    def api_devices():
        ok, resp, code = _api_auth()
        if not ok:
            return resp, code
        search = request.args.get("q", "").strip() or None
        known_filter = request.args.get("known", "")
        known_only = None
        if known_filter == "1":
            known_only = True
        elif known_filter == "0":
            known_only = False
        vendor_filter = request.args.get("vendor", "").strip() or None
        tag_filter = request.args.get("tag", "").strip() or None
        sort = request.args.get("sort", "last_seen")
        dirn = request.args.get("dir", "desc")
        try:
            page = max(1, int(request.args.get("page", "1")))
            page_size = int(request.args.get("page_size", "50"))
            if page_size > 1000:
                page_size = 1000
        except ValueError:
            page = 1
            page_size = 50
        items, total = db.list_devices(
            search=search, known_only=known_only, vendor_filter=vendor_filter, tag_filter=tag_filter,
            sort=sort, sort_dir=dirn, page=page, page_size=page_size, db_path=DB_PATH,
        )
        return jsonify({"total": total, "page": page, "page_size": page_size, "devices": items})

    @app.route("/api/v1/devices/<int:device_id>", methods=["GET"])
    def api_device_detail(device_id: int):
        ok, resp, code = _api_auth()
        if not ok:
            return resp, code
        dev = db.get_device(device_id, DB_PATH)
        if not dev:
            return jsonify({"error": t("not found")}), 404
        dev["history"] = db.device_history(device_id, limit=5, db_path=DB_PATH)
        return jsonify(dev)

    @app.route("/api/v1/history/<int:device_id>", methods=["GET"])
    def api_history(device_id: int):
        ok, resp, code = _api_auth()
        if not ok:
            return resp, code
        try:
            limit = int(request.args.get("limit", "20"))
            if limit > 100:
                limit = 100
        except ValueError:
            limit = 20
        hist = db.device_history(device_id, limit=limit, db_path=DB_PATH)
        return jsonify({"device_id": device_id, "history": hist})

    @app.route("/api/v1/stats", methods=["GET"])
    def api_stats():
        ok, resp, code = _api_auth()
        if not ok:
            return resp, code
        all_dev = db.all_devices(DB_PATH)
        manu = db.list_manufacturers(db_path=DB_PATH)
        return jsonify({"total": len(all_dev), "manufacturers": manu})

    @app.route("/config/mqtt-sync", methods=["POST"])
    @login_required
    def mqtt_sync():
        from .. import mqtt as _mqtt
        if not _mqtt.is_configured(DB_PATH):
            flash(t("MQTT ist deaktiviert oder nicht konfiguriert (Broker fehlt)"), "error")
            return redirect(url_for("config_page"))
        result = _mqtt.publish_all(DB_PATH)
        flash(f"{t('MQTT publiziert:')} {result.get('published',0)}/{result.get('total',0)} {t('Geräte')}", "success")
        return redirect(url_for("config_page"))

    @app.route("/config/mqtt-test", methods=["POST"])
    @login_required
    def mqtt_test():
        from .. import mqtt as _mqtt
        ok = _mqtt.test_connection(DB_PATH)
        if ok:
            flash(t("MQTT Verbindung erfolgreich"), "success")
        else:
            flash(t("MQTT Verbindung fehlgeschlagen – Broker/Port/Credentials prüfen"), "error")
        return redirect(url_for("config_page"))

    @app.errorhandler(404)
    def not_found(e):
        return render_template("404.html"), 404

    return app


# WSGI entrypoint
app = create_app()


if __name__ == "__main__":
    cfg = db.get_config(DB_PATH)
    host = cfg.get("web_bind_host", "0.0.0.0")
    port = int(cfg.get("web_bind_port", "5000"))
    app.run(host=host, port=port, debug=False)
