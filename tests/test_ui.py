"""uikit front end: rows provider, token file, Flask /ui gate, handlers."""
from __future__ import annotations

import stat

import pytest

from netwatcher import db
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


def test_write_token_is_private(tmp_path):
    path = tmp_path / "ui.token"
    path.write_text("old")
    path.chmod(0o644)
    ui.write_token(path, "secret")
    assert path.read_text() == "secret"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_ui_gate_requires_login(app):
    with app.test_client() as c:
        resp = c.get("/ui")
        assert resp.status_code == 302 and "/login" in resp.headers["Location"]


def test_ui_gate_without_running_ui(client):
    resp = client.get("/ui")
    assert resp.status_code == 302
    assert "#token=" not in resp.headers["Location"]


def test_ui_gate_redirects_with_token(client, tmp_db):
    ui.write_token(ui.token_path(tmp_db), "tok123")
    resp = client.get("/ui")  # test client host is localhost; a Host header would drop the session cookie
    assert resp.headers["Location"] == "http://localhost:5001/#token=tok123"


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


def test_export_links():
    assert ui.export_links("", {}, None) == {"export_csv": "", "export_json": ""}
    links = ui.export_links("http://w:5000/", {"vendor": "A B", "filter": "known"}, {"key": "mac", "dir": "asc"})
    assert links["export_csv"].startswith("http://w:5000/export?format=csv&")
    assert "vendor=A+B" in links["export_json"] and "sort=mac&dir=asc" in links["export_json"]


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
    assert state["gotify_token"] == "" and "s3cret" not in str(state)
    state["gotify_url"] = "http://g"
    ui.save_config(tmp_db, state)
    cfg = db.get_config(tmp_db)
    assert cfg["gotify_token"] == "s3cret" and cfg["gotify_url"] == "http://g"
    ui.save_config(tmp_db, {**state, "gotify_token": "new"})
    assert db.get_config(tmp_db)["gotify_token"] == "new"


def test_add_user_validates(tmp_db):
    assert ui.add_user(tmp_db, "", "x" * 12)
    assert ui.add_user(tmp_db, "bob", "short") == "Passwort zu kurz (min. 12 Zeichen)"
    assert ui.add_user(tmp_db, "bob", "x" * 12) is None
    assert db.get_user("bob", tmp_db)["pw_hash"].startswith("$2")
    assert ui.add_user(tmp_db, "bob", "x" * 12) == "Benutzer existiert bereits"


def test_ui_gate_stores_public_url(client, tmp_db):
    ui.write_token(ui.token_path(tmp_db), "tok123")
    client.get("/ui")
    assert db.get_config(tmp_db)["web_public_url"] == "http://localhost"


def test_export_honours_vendor_filter(client, vendors):
    body = client.get("/export?format=json&vendor=Beta").get_data(as_text=True)
    assert "ee:02" in body and "ee:01" not in body


def test_handlers(vendors):
    if not ui.UIKIT.is_dir():
        pytest.skip(".uikit not cloned")
    app = ui.build_app(vendors, host="127.0.0.1", port=0)
    toasts = []
    app.notify = lambda text, level="info", timeout=None: toasts.append((text, level))
    h = app._handlers
    total, rows = app._rows["manufacturers"](0, 10, None)
    assert total == 3
    app.set("mf.search", "alp")
    h["mf.search"]({"value": "alp"})
    assert app._rows["manufacturers"](0, 10, None)[0] == 1
    assert app.get("dev.stats.all") == 4 and app.get("dev.vendors") == ["Alpha", "Beta", "Gamma"]

    h["mf.open"]({"row_key": "Beta"})
    assert app.get("dev.vendor") == "Beta" and app.get("ui.tab") == 0
    assert app._rows["devices"](0, 10, None)[0] == 2
    h["dev.stat_offline"]({})
    assert app.get("dev.filter") == "offline"
    h["dev.stat_offline"]({})
    assert app.get("dev.filter") == ""

    h["dev.open"]({"row_key": 2})
    assert app.get("ui.tab") == 2 and app.get("det.id") == 2
    app.update({"det.name": "Printer", "det.tags": "iot, office", "det.known": True})
    h["det.save"]({})
    assert db.get_device(2, vendors)["name"] == "Printer" and db.get_device_tags(2, vendors) == ["iot", "office"]
    h["dev.open"]({"row_key": 999})
    assert toasts[-1][1] == "warning" and app.get("det.id") == 2

    app.update({"user.name": "eve", "user.password": "short"})
    h["user.add"]({})
    assert app.get("user.password") == "" and toasts[-1][1] == "error"

    h["cfg.new_api_token"]({})
    tok = db.get_config(vendors)["api_token"]
    assert tok and app.get("cfg.api_token") == "" and app.get("cfg.api_token_set") is True
    assert tok in toasts[-1][0]

    h["lang.en"]({})
    assert app.lang == "en" and app.get("det.info")[0]["key"] == "IP (last)"
