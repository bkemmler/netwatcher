"""uikit front end: rows provider, login users, handlers."""
from __future__ import annotations

import csv
import io
import json
import stat
import threading
import time

import pytest

from netwatcher import __version__, db, scanner
from netwatcher.ui import app as ui


def _add(tmp_db, mac, ip, vendor):
    db.upsert_device(mac, ip, vendor, "O", "2024-01-01T00:00:00", db_path=tmp_db, insert_history=False)


@pytest.fixture()
def vendors(tmp_db):
    _add(tmp_db, "aa:bb:cc:dd:ee:01", "10.0.0.1", "Alpha")
    _add(tmp_db, "aa:bb:cc:dd:ee:02", "10.0.0.2", "Beta")
    _add(tmp_db, "aa:bb:cc:dd:ee:03", "10.0.0.3", "Beta")
    _add(tmp_db, "aa:bb:cc:dd:ee:04", "10.0.0.4", "Gamma")
    return tmp_db


def test_rows_default_sort_and_paging(vendors):
    total, rows = ui.manufacturer_rows(vendors, None, 0, 2, None)
    assert total == 3
    assert [r["vendor"] for r in rows] == ["Alpha", "Beta"]
    total, rows = ui.manufacturer_rows(vendors, None, 2, 10, None)
    assert [r["vendor"] for r in rows] == ["Gamma"]


def test_rows_sort_by_count_desc(vendors):
    _, rows = ui.manufacturer_rows(vendors, "", 0, 10, {"key": "device_count", "dir": "desc"})
    assert rows[0] == {"vendor": "Beta", "device_count": 2}


def test_rows_search_and_bad_sort(vendors):
    total, rows = ui.manufacturer_rows(vendors, " gam ", 0, 10, {"key": "x; DROP", "dir": "none"})
    assert total == 1 and rows[0]["vendor"] == "Gamma"


def test_device_rows_paging_and_status(vendors):
    # .02 and .03 share an IP -> duplicate; all last_seen 2024 -> offline
    db.upsert_device("aa:bb:cc:dd:ee:03", "10.0.0.2", None, None, "2024-01-01T00:00:00",
                     db_path=vendors, insert_history=False)
    db.update_device_meta(1, "Router", None, 1, vendors)
    total, rows = ui.device_rows(vendors, {}, 0, 3, {"key": "mac", "dir": "asc"}, "de")
    assert total == 4 and [r["mac"][-2:] for r in rows] == ["01", "02", "03"]
    assert rows[0]["status"] == ["bekannt", "offline"]
    assert rows[1]["status"] == ["unbekannt", "offline", "doppelte IP"]
    _, rows = ui.device_rows(vendors, {}, 3, 3, {"key": "mac", "dir": "asc"}, "en")
    assert [r["mac"][-2:] for r in rows] == ["04"] and rows[0]["status"][0] == "unknown"
    _, rows = ui.device_rows(vendors, {}, 1, 2, {"key": "mac", "dir": "asc"}, "de")  # unaligned offset
    assert [r["mac"][-2:] for r in rows] == ["02", "03"]


def test_device_rows_filters(vendors):
    assert ui.device_rows(vendors, {"vendor": "Beta"}, 0, 10, None, "de")[0] == 2
    assert ui.device_rows(vendors, {"filter": "known"}, 0, 10, None, "de")[0] == 0
    assert ui.device_rows(vendors, {"filter": "bogus"}, 0, 10, None, "de")[0] == 4
    assert ui.device_stats(vendors, {})["offline"] == 4


def test_device_detail(tmp_db):
    dev_id, _ = db.upsert_device("aa:bb:cc:dd:ee:09", "10.0.0.9", "Acme", "O", "2024-01-01T00:00:00",
                                 hostname="nas", db_path=tmp_db)
    db.set_device_tags(dev_id, ["iot"], tmp_db)
    det = ui.device_detail(tmp_db, dev_id, "en")
    assert det["title"] == "aa:bb:cc:dd:ee:09 · nas" and det["tags"] == "iot"
    assert det["chart"] == [{"ts": det["chart"][0]["ts"], "level": 1}] and len(det["history"]) == 1
    assert {"key": "Hostname", "value": "nas"} in [{k: r[k] for k in ("key", "value")} for r in det["info"]]
    assert ui.device_detail(tmp_db, 999, "de") is None


def test_config_secrets_never_in_state_and_kept(tmp_db):
    db.set_config("gotify_token", "s3cret", tmp_db)
    state = ui.config_state(db.get_config(tmp_db))
    assert "gotify_token" not in state and "s3cret" not in str(state)
    state["gotify_url"] = "http://g"
    ui.save_config(tmp_db, state)
    cfg = db.get_config(tmp_db)
    assert cfg["gotify_token"] == "s3cret" and cfg["gotify_url"] == "http://g"
    ui.save_config(tmp_db, {**state, "gotify_token": "new"})
    assert db.get_config(tmp_db)["gotify_token"] == "new"


needs_uikit = pytest.mark.skipif(not ui.UIKIT.is_dir(), reason=".uikit not cloned")


@needs_uikit
def test_add_user_writes_private_uikit_file(tmp_db):
    assert ui.add_user(tmp_db, "", "x" * 12)
    assert ui.add_user(tmp_db, "bob smith", "x" * 12) == "Ungültiger Benutzername (a-z, 0-9, . _ @ -)"
    assert ui.add_user(tmp_db, "bob", "short") == "Passwort zu kurz (min. 12 Zeichen)"
    assert ui.add_user(tmp_db, "Bob", "x" * 12) is None
    path = ui.users_path(tmp_db)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    users = json.loads(path.read_text())["users"]
    assert list(users) == ["bob"] and "x" * 12 not in path.read_text()
    assert ui.add_user(tmp_db, "bob", "y" * 12) == "Benutzer existiert bereits"
    assert json.loads(path.read_text())["users"]["bob"] == users["bob"]  # password not overwritten


def test_tls_files_only_as_pair(tmp_db):
    assert ui.tls_files(tmp_db) is None
    base = ui.users_path(tmp_db).parent
    (base / "ui.crt").write_text("c")
    assert ui.tls_files(tmp_db) is None
    (base / "ui.key").write_text("k")
    assert ui.tls_files(tmp_db) == (str(base / "ui.crt"), str(base / "ui.key"))


def test_template_tiles_mark_their_filter_and_detail_tab_hides():
    tpl = json.loads((ui.HERE / "netwatcher.ui.json").read_text(encoding="utf-8"))

    def walk(node):
        if isinstance(node, dict):
            yield node
            for v in node.values():
                yield from walk(v)
        elif isinstance(node, list):
            for v in node:
                yield from walk(v)

    tiles = {n["on_click"]: n["active"] for n in walk(tpl) if n.get("type") == "stat" and n.get("on_click")}
    assert tiles == {f"dev.stat_{f or 'all'}": {"path": "me.dev.filter", "eq": f} for f in ui.STATUS_FILTERS}
    detail = [n for n in walk(tpl) if n.get("type") == "tab" and n.get("title") == "@tab.detail"]
    assert [t.get("visible") for t in detail] == ["{me.det.id}"]


def test_serve_without_users_stops(tmp_db):
    with pytest.raises(SystemExit, match="add-user"):
        ui.serve(tmp_db)


@needs_uikit
def test_handlers(vendors):
    assert ui.add_user(vendors, "admin", "a" * 12) is None
    app = ui.build_app(vendors, host="127.0.0.1", port=0)
    assert app.token is None and app.login is not None
    toasts = []
    app.notify = lambda text, level="info", timeout=None: toasts.append((text, level))
    h = app._handlers
    app._local.user = "admin"  # as uikit does while a handler of this user runs: me.* is admin's
    total, rows = app._rows["manufacturers"](0, 10, None)
    assert total == 3
    app.set("me.mf.search", "alp")
    h["mf.search"]({"value": "alp"})
    assert app._rows["manufacturers"](0, 10, None)[0] == 1
    assert app.get("dev.stats.all") == 4 and app.get("dev.vendors") == ["Alpha", "Beta", "Gamma"]
    assert app.get("dev.tone.offline") == "danger"  # 4 offline devices in the fixture
    assert app.get("dev.tone.duplicate") == ("warning" if app.get("dev.stats.duplicate") else "neutral")

    h["mf.open"]({"row_key": "Beta"})
    assert app.get("me.dev.vendor") == "Beta" and app.get("me.ui.tab") == 0
    assert app._rows["devices"](0, 10, None)[0] == 2
    h["dev.stat_offline"]({})
    assert app.get("me.dev.filter") == "offline"
    h["dev.stat_offline"]({})
    assert app.get("me.dev.filter") == ""

    h["dev.open"]({"row_key": 2})
    assert app.get("me.ui.tab") == 2 and app.get("me.det.id") == 2
    app.update({"me.det.name": "Printer", "me.det.tags": "iot, office", "me.det.known": True})
    h["det.save"]({})
    assert db.get_device(2, vendors)["name"] == "Printer" and db.get_device_tags(2, vendors) == ["iot", "office"]
    h["dev.open"]({"row_key": 999})
    assert toasts[-1][1] == "warning" and app.get("me.det.id") == 2

    app.set("me.user.name", "eve")
    h["user.add"]({"secrets": {"user_password": "short"}})
    assert toasts[-1][1] == "error"
    h["user.add"]({"secrets": {"user_password": "e" * 12}})
    assert toasts[-1][1] == "success" and app.get("me.user.name") == ""
    assert app.login.login("eve", "e" * 12, "test")[0]  # the running login sees the new user
    assert "e" * 12 not in json.dumps(app.state)

    db.set_config("mqtt_password", "old", vendors)
    h["cfg.save"]({"secrets": {"cfg_gotify_token": "g" * 10, "cfg_mqtt_password": ""}})
    cfg = db.get_config(vendors)
    assert cfg["gotify_token"] == "g" * 10 and cfg["mqtt_password"] == "old"  # empty secret keeps the value
    assert "g" * 10 not in json.dumps(app.state)

    h["cfg.new_api_token"]({})
    tok = db.get_config(vendors)["api_token"]
    assert tok and app.get("cfg.api_token_set") is True and tok not in json.dumps(app.state)
    assert tok in toasts[-1][0]

    h["lang.en"]({})
    assert app.get("me.view.lang") == "en" and app.get("me.det.info")[0]["key"] == "IP (last)"
    assert app.lang == "de"  # uikit switches only the caller's language
    assert app.get("dev.tag_options")[0]["label"] == "Alle"  # shared list stays in the start language

    downloads = []
    app.download = lambda data, name, mime=None: downloads.append((data, name, mime))
    app.update({"me.dev.vendor": "Beta", "me.dev.filter": ""})
    h["dev.export_csv"]({})
    data, name, mime = downloads[-1]
    assert name == "netwatcher-devices.csv" and mime == "text/csv"
    assert data.splitlines()[0].startswith("id,mac,ip_last") and len(data.splitlines()) == 3
    h["dev.export_json"]({})
    assert [d["vendor"] for d in json.loads(downloads[-1][0])] == ["Beta", "Beta"]

    # G2: a second user starts from the defaults and does not see admin's view
    app._local.user = "eve"
    assert app.get("me.view.lang") == "de" and app.get("me.det.id") is None and app.get("me.dev.vendor") == ""
    assert app._rows["devices"](0, 10, None)[0] == 4
    h["dev.stat_offline"]({})
    h["dev.open"]({"row_key": 1})
    assert app.get("me.det.id") == 1 and app.get("me.det.info")[0]["key"] == "IP (zuletzt)"
    app._local.user = "admin"
    assert app.get("me.dev.filter") == "" and app.get("me.dev.vendor") == "Beta" and app.get("me.det.id") == 2
    assert app._rows["devices"](0, 10, None)[0] == 2
    assert "me" not in app.state or app.state["me"]["dev"]["vendor"] == ""  # shared defaults untouched
    app._local.user = None


@pytest.fixture()
def admin_app(vendors):
    """App with user admin as the caller of all handlers; app.toasts collects the notifications."""
    ui.add_user(vendors, "admin", "a" * 12)
    app = ui.build_app(vendors, host="127.0.0.1", port=0)
    app.toasts = []
    app.notify = lambda text, level="info", timeout=None: app.toasts.append((text, level))
    app._local.user = "admin"
    yield app
    app.close()


@needs_uikit
def test_edit_single_cell_keeps_the_other_fields(vendors, admin_app):
    db.update_device_meta(2, "Printer", "2nd floor", 1, vendors)
    edit = admin_app._handlers["dev.edit"]

    def meta():
        d = db.get_device(2, vendors)
        return d["name"], d["notes"], d["known"]

    admin_app._handlers["dev.open"]({"row_key": 2})
    admin_app.set("me.det.notes", "typed, not saved")
    edit({"row_key": 2, "key": "name", "value": "Laser"})
    assert meta() == ("Laser", "2nd floor", 1)
    assert admin_app.get("me.det.name") == "Laser" and admin_app.get("me.det.title").endswith("Laser")
    assert admin_app.get("me.det.notes") == "typed, not saved"
    edit({"row_key": 2, "key": "known", "value": False})
    assert meta() == ("Laser", "2nd floor", 0) and admin_app.get("dev.stats.known") == 0
    edit({"row_key": 2, "key": "notes", "value": ""})
    assert meta() == ("Laser", None, 0)
    for bad in ({"key": "mac", "value": "x"}, {"key": "known", "value": "yes"}, {"key": "name", "value": 5}):
        edit({"row_key": 2, **bad})
    assert meta() == ("Laser", None, 0) and not admin_app.toasts
    edit({"row_key": 999, "key": "name", "value": "x"})
    assert admin_app.toasts[-1][1] == "warning"


@needs_uikit
def test_device_link(admin_app):
    app, h = admin_app, admin_app._handlers
    links = []
    app.link = lambda **params: links.append(params)

    h["uikit.link"]({"device": "2"})
    assert (app.get("me.ui.tab"), app.get("me.det.id")) == (2, 2) and not links
    h["uikit.link"]({})  # Back to the plain address
    assert app.get("me.ui.tab") == 0 and not links
    for bad in ("999", "x", "", "9" * 30):  # anybody can type an address
        app.set("me.ui.tab", 2)
        h["uikit.link"]({"device": bad})
        assert app.get("me.ui.tab") == 0 and links.pop() == {} and app.toasts.pop()[1] == "warning"
    app.set("me.ui.tab", 3)
    h["uikit.link"]({})
    assert app.get("me.ui.tab") == 3  # the plain address belongs to every other tab

    h["dev.open"]({"row_key": 3})
    h["det.back"]({})
    app.set("me.ui.tab", 2)
    h["ui.tab"]({"value": 2})
    app.set("me.ui.tab", 1)
    h["ui.tab"]({"value": 1})
    h["mf.open"]({"row_key": "Beta"})
    assert links == [{"device": "3"}, {}, {"device": "3"}, {}, {}]


@needs_uikit
def test_ui_url_needs_http(vendors, admin_app):
    save = admin_app._handlers["cfg.save"]
    admin_app.set("cfg.ui_url", "watcher.lan:5001")
    save({})
    assert admin_app.toasts[-1][1] == "error" and db.get_config(vendors)["ui_url"] == ""
    admin_app.set("cfg.ui_url", " https://watcher.lan:5001 ")
    save({})
    assert admin_app.toasts[-1][1] == "success" and db.get_config(vendors)["ui_url"].strip() == "https://watcher.lan:5001"


def _until(cond):
    end = time.monotonic() + 5
    while not cond():
        assert time.monotonic() < end, "timeout"
        time.sleep(0.01)


@needs_uikit
def test_scan_run_progress_second_start_and_cancel(vendors, admin_app, monkeypatch):
    app, h = admin_app, admin_app._handlers
    entered, go = threading.Event(), threading.Event()
    scanned = []

    def nmap(ip, profile):
        scanned.append(ip)
        entered.set()
        assert go.wait(5)
        return scanner.DetailResult(None, None, None)

    monkeypatch.setattr(scanner, "run_nmap_profile", nmap)
    h["scan.profile"]({})
    assert entered.wait(5)
    _until(lambda: app.get("scan.status") == "1 / 4 · 10.0.0.1")
    assert app.get("scan.running") and app.get("scan.msg") == "dev_running" and app.get("scan.percent") == 0
    h["scan.arp"]({})
    assert app.toasts[-1] == ("Es läuft schon ein Scan", "warning")
    h["scan.cancel"]({})
    assert app.get("scan.phase") == "cancelling"
    go.set()
    _until(lambda: not app.get("scan.running"))
    assert scanned == ["10.0.0.1"] and app.get("scan.msg") == "cancelled" and app.get("scan.updated") == 1

    h["scan.profile"]({})
    _until(lambda: app.get("scan.phase") == "done")
    assert app.get("scan.msg") == "dev_done" and app.get("scan.scanned") == 4


@needs_uikit
def test_scan_run_results(vendors, admin_app, monkeypatch):
    app, h = admin_app, admin_app._handlers

    def run(event):
        h[event]({})
        _until(lambda: not app.get("scan.running"))
        return app.get("scan.msg"), app.get("scan.error")

    def arp(rng, interface=None):
        if rng == "10.9.0.0/24":
            raise RuntimeError("no such net")
        return "10.0.0.5\taa:bb:cc:dd:ee:05\tDelta\n"

    monkeypatch.setattr(scanner, "run_arp_scan", arp)
    db.set_config("scan_range", "10.9.0.0/24", vendors)
    assert run("scan.arp") == ("failed", "no such net") and app.get("scan.phase") == "failed"
    db.set_config("scan_range", "10.0.0.0/24, 10.9.0.0/24", vendors)
    db.set_config("notify_on_new", "0", vendors)
    assert run("scan.arp") == ("arp_done", "10.9.0.0/24: no such net")
    assert (app.get("scan.total"), app.get("scan.new"), app.get("dev.stats.all")) == (1, 1, 5)  # list refreshed

    db.set_config("detail_interval_enabled", "0", vendors)
    assert run("scan.detail") == ("disabled", "")
    db.set_config("detail_interval_enabled", "1", vendors)
    for key in ("dns", "mdns", "ipv6", "http_tls", "upnp", "smb"):
        db.set_config(f"detail_{key}_enabled", "0", vendors)
    monkeypatch.setattr(scanner, "run_nmap_detail", lambda ip: None)
    assert run("scan.detail") == ("dev_done", "") and app.get("scan.scanned") == 5
    assert run("scan.detail") == ("none_due", "")  # all scanned within the interval


@needs_uikit
def test_view_survives_restart_and_reset(vendors, admin_app):
    app = admin_app
    app._handlers["lang.en"]({})
    app.update({"me.view.devices": {"widths": {"mac": 222}, "sort": {"key": "mac", "dir": "asc"}},
                "me.view.cols.notes": True, "me.dev.search": "secret search"})
    app.close()
    text = (ui.users_path(vendors).parent / "ui-view.json").read_text()
    assert "secret search" not in text

    app = ui.build_app(vendors, host="127.0.0.1", port=0)
    langs = []
    app.set_lang = langs.append
    app._local.user = "admin"
    assert app.get("me.view.devices.widths") == {"mac": 222} and app.get("me.view.cols.notes") is True
    app._handlers["uikit.connect"]({"user": "admin"})
    app._handlers["uikit.connect"]({"user": "admin"})  # second window: already switched
    assert langs == ["en"]
    app.set("me.dev.sort", {"key": "mac", "dir": "asc"})
    app._handlers["view.reset"]({})
    assert app.get("me.view.devices") == {} and app.get("me.view.cols.notes") is False
    assert app.get("me.dev.sort") is None and app.get("me.view.lang") == "en"  # the language stays
    app._local.user = "eve"
    app._handlers["uikit.connect"]({"user": "eve"})
    assert app.get("me.view.lang") == "de" and langs == ["en"]
    app.close()


def test_csv_export_disarms_formulas(vendors):
    db.update_device_meta(1, "=HYPERLINK(1)", "@x", 0, vendors)
    data, _, _ = ui.export_devices(vendors, {"vendor": "Alpha"}, None, "csv")
    row = next(csv.DictReader(io.StringIO(data)))
    assert (row["name"], row["notes"], row["mac"]) == ("'=HYPERLINK(1)", "'@x", "aa:bb:cc:dd:ee:01")
    data, _, _ = ui.export_devices(vendors, {"vendor": "Alpha"}, None, "json")
    assert json.loads(data)[0]["name"] == "=HYPERLINK(1)"


@needs_uikit
def test_http_routes(vendors):
    """/healthz and /api/v1/* over real HTTP: public, own token check, no login cookie needed."""
    import urllib.error
    import urllib.request

    ui.add_user(vendors, "admin", "a" * 12)
    app = ui.build_app(vendors, host="127.0.0.1", port=0)
    app.start()
    try:
        def get(path, **headers):
            try:
                with urllib.request.urlopen(urllib.request.Request(app.url + path.lstrip("/"), headers=headers)) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())

        assert get("/healthz") == (200, {"status": "ok", "db": "ok", "version": __version__})
        assert get("/api/v1/devices") == (401, {"error": "unauthorized"})  # API disabled
        db.set_config("api_enabled", "1", vendors)
        db.set_config("api_token", "t" * 24, vendors)
        assert get("/api/v1/devices", **{"X-API-Token": "wrong"})[0] == 401
        assert get("/api/v1/devices", **{"X-API-Token": "t" * 24 + "x"})[0] == 401
        ok = {"Authorization": "Bearer " + "t" * 24}
        status, body = get("/api/v1/devices?vendor=Beta&page_size=1", **ok)
        assert status == 200 and body["total"] == 2 and len(body["devices"]) == 1
        status, body = get("/api/v1/device?id=2", **{"X-API-Token": "t" * 24})
        assert status == 200 and body["mac"] == "aa:bb:cc:dd:ee:02" and "history" in body
        assert get("/api/v1/device?id=999", **ok) == (404, {"error": "not found"})
        assert get("/api/v1/device?id=x", **ok)[0] == 404
        assert get("/api/v1/history?device_id=2&limit=x", **ok) == (200, {"device_id": 2, "history": []})
        assert get("/api/v1/stats", **ok)[1]["total"] == 4
    finally:
        app.close()
