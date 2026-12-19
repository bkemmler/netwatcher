"""Regression tests for Security+Reliability hardening."""
from __future__ import annotations

from unittest import mock

from netwatcher import db


def test_healthz_unauth(app):
    with app.test_client() as c:
        r = c.get("/healthz")
        assert r.status_code == 200
        assert r.get_json()["status"] == "ok"


def test_api_auth_uniform_401(client, tmp_db):
    db.set_config("api_enabled", "0", tmp_db)
    r = client.get("/api/v1/devices")
    assert r.status_code == 401
    assert r.get_json() == {"error": "unauthorized"}


def test_api_with_token(client, tmp_db):
    db.set_config("api_enabled", "1", tmp_db)
    db.set_config("api_token", "t" * 24, tmp_db)
    db.upsert_device("aa:bb:cc:dd:ee:01", "10.0.0.1", "Alpha", "O", "2024-01-01T00:00:00", db_path=tmp_db)
    r = client.get("/api/v1/devices", headers={"Authorization": "Bearer " + "t" * 24})
    assert r.status_code == 200 and r.get_json()["total"] == 1
    assert client.get("/api/v1/devices", headers={"X-API-Token": "wrong"}).status_code == 401
    assert client.get("/api/v1/stats", headers={"X-API-Token": "t" * 24}).get_json()["total"] == 1


def test_old_pages_are_gone(client):
    # the web UI is the uikit process now; Flask serves API and /healthz only
    for path in ("/", "/login", "/config", "/export", "/ui"):
        r = client.get(path)
        assert r.status_code == 404 and r.is_json


def test_mqtt_persistent_single_connect(tmp_db):
    from netwatcher import mqtt
    db.set_config("mqtt_enabled", "1", tmp_db)
    db.set_config("mqtt_broker", "dummy", tmp_db)
    db.upsert_device("aa:bb:cc:dd:ee:01", "10.0.0.1", "V", "O",
                     "2024-01-01T00:00:00", db_path=tmp_db, insert_history=False)
    db.upsert_device("aa:bb:cc:dd:ee:02", "10.0.0.2", "V", "O",
                     "2024-01-01T00:00:00", db_path=tmp_db, insert_history=False)
    calls = {"n": 0}

    class FakeClient:
        def publish(self, *a, **k):
            class I:
                def wait_for_publish(self, timeout=None):
                    return True
            return I()
        def loop_start(self):
            pass
        def loop_stop(self):
            pass
        def disconnect(self):
            pass

    def fake_connect(cfg):
        calls["n"] += 1
        return FakeClient()

    with mock.patch.object(mqtt, "_connect_client", side_effect=fake_connect):
        res = mqtt.publish_all(tmp_db)
    assert calls["n"] == 1
    assert res["published"] == 2


def test_devices_by_macs_chunking(tmp_db):
    macs = [f"aa:bb:cc:dd:ee:{i:02x}" for i in range(600)]
    for i, mac in enumerate(macs):
        db.upsert_device(mac, f"10.0.0.{(i % 250) + 1}", "V", "O",
                         "2024-01-01T00:00:00", db_path=tmp_db, insert_history=False)
    res = db.devices_by_macs(macs, tmp_db)
    assert len(res) == 600


def test_cfg_float_and_opnsense_throttle(tmp_db):
    from netwatcher import scanner
    from datetime import datetime, timezone
    db.set_config("opnsense_enabled", "1", tmp_db)
    db.set_config("opnsense_url", "https://example.com", tmp_db)
    db.set_config("opnsense_api_key", "k", tmp_db)
    db.set_config("opnsense_api_secret", "s", tmp_db)
    db.set_config("opnsense_last_sync", datetime.now(timezone.utc).isoformat(), tmp_db)
    # interval default 1h -> throttled
    assert scanner.sync_opnsense(tmp_db) == 0
    # invalid timeout falls back instead of crashing
    db.set_config("opnsense_timeout", "not-a-number", tmp_db)
    assert scanner._cfg_float(db.get_config(tmp_db), "opnsense_timeout", 10.0) == 10.0
