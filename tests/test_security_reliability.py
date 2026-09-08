"""Regression tests for Security+Reliability hardening."""
from __future__ import annotations

from unittest import mock

from netwatcher import db


def test_healthz_unauth(app):
    with app.test_client() as c:
        r = c.get("/healthz")
        assert r.status_code == 200
        assert r.get_json()["status"] == "ok"


def test_open_redirect_guard(client):
    r = client.post("/login?next=https://evil.com",
                    data={"username": "admin", "password": "testpw"},
                    follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["Location"] == "/"
    r = client.post("/login?next=//evil.com",
                    data={"username": "admin", "password": "testpw"},
                    follow_redirects=False)
    assert r.headers["Location"] == "/"


def test_state_changing_gets_are_post_only(client):
    assert client.get("/scan-now").status_code == 405
    assert client.get("/detail-scan-now").status_code == 405
    assert client.get("/logout").status_code == 405


def test_api_auth_uniform_401(client, tmp_db):
    db.set_config("api_enabled", "0", tmp_db)
    r = client.get("/api/v1/devices")
    assert r.status_code == 401
    assert r.get_json() == {"error": "unauthorized"}


def test_secrets_blank_keeps_value(client, tmp_db):
    db.set_config("gotify_token", "SECRET123", tmp_db)
    client.post("/config", data={
        "scan_range": "192.168.1.0/24", "scan_interface": "",
        "scan_interval_seconds": "300", "detail_scan_interval_hours": "6",
        "offline_threshold_hours": "24", "history_retention_days": "30",
        "api_token": "", "mqtt_broker": "", "mqtt_port": "1883",
        "mqtt_username": "", "mqtt_password": "",
        "mqtt_topic_prefix": "netwatcher", "mqtt_discovery_prefix": "homeassistant",
        "mqtt_client_id": "netwatcher", "arpwatch_path": "/var/lib/arpwatch/arp.dat",
        "gotify_url": "", "gotify_token": "",
        "web_bind_host": "0.0.0.0", "web_bind_port": "5000",
        "date_format": "de", "timezone": "Europe/Berlin",
        "opnsense_url": "", "opnsense_api_key": "", "opnsense_api_secret": "",
        "opnsense_timeout": "10", "opnsense_interval_hours": "1",
    }, follow_redirects=True)
    assert db.get_config(tmp_db).get("gotify_token") == "SECRET123"


def test_render_detail_escapes_xss(app):
    with app.test_request_context("/?lang=en"):
        from flask import g
        g.locale = "en"
        # pull render_detail from context processors
        render = None
        for fn in app.template_context_processors[None]:
            try:
                ctx = fn()
            except Exception:
                continue
            if isinstance(ctx, dict) and "render_detail" in ctx:
                render = ctx["render_detail"]
                break
        assert render is not None
        out = render('[{"name": "<script>alert(1)</script>", "accuracy": "90"}]', "os")
        assert "<script>" not in out
        assert "&lt;script&gt;" in out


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
