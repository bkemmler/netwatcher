"""Tests for notifications.send mocking the gotify HTTP endpoint."""
from __future__ import annotations

import importlib
from unittest.mock import patch


def test_send_no_config(tmp_db, caplog):
    from netwatcher import notifications

    importlib.reload(notifications)
    notifications.send("t", "m", db_path=tmp_db)
    # Should not raise, should silently skip (gotify_url empty)


def test_send_calls_requests_post(tmp_db, monkeypatch):
    from netwatcher import db, notifications

    importlib.reload(notifications)
    db.set_config("gotify_url", "https://gotify.example.com", tmp_db)
    db.set_config("gotify_token", "tok123", tmp_db)

    called = {}

    class FakeResp:
        def raise_for_status(self): return None

    def fake_post(url, json=None, timeout=None):
        called["url"] = url
        called["json"] = json
        return FakeResp()

    monkeypatch.setattr(notifications.requests, "post", fake_post)
    ok = notifications.send("Title", "Body", priority=3, db_path=tmp_db)
    assert ok is True
    assert "tok123" in called["url"]
    assert called["json"] == {"title": "Title", "message": "Body", "priority": 3}

    # ui_url empty: no link; set: a tap on the message opens the device
    calls = [
        lambda: notifications.notify_new_device(7, "10.0.0.7", "aa", None, tmp_db),
        lambda: notifications.notify_offline_device(7, "10.0.0.7", "aa", None, None, 24, tmp_db),
        lambda: notifications.notify_port_change(7, "10.0.0.7", "aa", [{"port": 22}], tmp_db),
    ]
    for call in calls:
        assert call() and "extras" not in called["json"]
    db.set_config("ui_url", "https://watcher.lan:5001/", tmp_db)
    link = "https://watcher.lan:5001/?device=7"
    for call in calls:
        assert call() and called["json"]["message"].endswith(f"\n\n{link}")
        assert called["json"]["extras"] == {"client::notification": {"click": {"url": link}}}
    assert notifications.ui_link(tmp_db) == "https://watcher.lan:5001/"


# uses tmp_db fixture from conftest.py