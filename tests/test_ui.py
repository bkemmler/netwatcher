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


def test_handlers(vendors):
    if not ui.UIKIT.is_dir():
        pytest.skip(".uikit not cloned")
    app = ui.build_app(vendors, host="127.0.0.1", port=0)
    total, rows = app._rows["manufacturers"](0, 10, None)
    assert total == 3
    app.set("mf.search", "alp")
    app._handlers["mf.search"]({"value": "alp"})
    assert app._rows["manufacturers"](0, 10, None)[0] == 1
    app._handlers["lang.en"]({})
    assert app.lang == "en"
