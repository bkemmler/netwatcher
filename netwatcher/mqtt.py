"""MQTT publishing for Home Assistant discovery."""
from __future__ import annotations

import json
import logging
from typing import Any

from . import db

log = logging.getLogger(__name__)

_PA_HO_LOGGED = False

def _paho_available() -> bool:
    global _PA_HO_LOGGED
    try:
        import importlib.util
        if importlib.util.find_spec("paho") is None:
            if not _PA_HO_LOGGED:
                log.info("paho-mqtt not installed – MQTT publishing disabled (pip install -r requirements.txt oder install.sh --update ausführen)")
                _PA_HO_LOGGED = True
            return False
        return True
    except Exception:
        return False

def _mqtt_config(db_path: str | None = None) -> dict[str, str]:
    cfg = db.get_config(db_path)
    return {
        "enabled": cfg.get("mqtt_enabled", "0"),
        "broker": cfg.get("mqtt_broker", "").strip(),
        "port": cfg.get("mqtt_port", "1883").strip(),
        "username": cfg.get("mqtt_username", "").strip(),
        "password": cfg.get("mqtt_password", ""),
        "topic_prefix": cfg.get("mqtt_topic_prefix", "netwatcher").strip() or "netwatcher",
        "discovery_prefix": cfg.get("mqtt_discovery_prefix", "homeassistant").strip(),
        "client_id": cfg.get("mqtt_client_id", "netwatcher").strip() or "netwatcher",
    }

def is_configured(db_path: str | None = None) -> bool:
    cfg = _mqtt_config(db_path)
    return cfg["enabled"] == "1" and bool(cfg["broker"])

def _unique_client_id(base: str) -> str:
    import os
    import uuid
    base = (base or "netwatcher").strip() or "netwatcher"
    return f"{base}-{os.getpid()}-{uuid.uuid4().hex[:8]}"


def _connect_client(cfg: dict[str, str]):
    import paho.mqtt.client as mqtt
    port = int(cfg["port"] or "1883")
    client = mqtt.Client(client_id=_unique_client_id(cfg.get("client_id", "netwatcher")),
                         protocol=mqtt.MQTTv311)
    if cfg["username"]:
        client.username_pw_set(cfg["username"], cfg["password"])
    client.connect(cfg["broker"], port, keepalive=60)
    try:
        client.loop_start()
    except Exception:
        pass
    return client


def _disconnect_client(client) -> None:
    try:
        try:
            client.loop_stop()
        except Exception:
            pass
        client.disconnect()
    except Exception:
        pass


def _publish(topic: str, payload: str | dict, retain: bool = True, db_path: str | None = None) -> bool:
    cfg = _mqtt_config(db_path)
    if cfg["enabled"] != "1" or not cfg["broker"]:
        return False
    if not _paho_available():
        return False
    try:
        client = _connect_client(cfg)
    except ModuleNotFoundError:
        # already logged via _paho_available, silent
        return False
    except Exception as exc:
        log.warning("mqtt connect failed: %s", exc)
        return False
    try:
        payload_str = json.dumps(payload, ensure_ascii=False) if isinstance(payload, dict) else str(payload)
        info = client.publish(topic, payload_str, qos=0, retain=retain)
        info.wait_for_publish(timeout=5)
        return True
    except Exception as exc:
        log.warning("mqtt publish failed %s: %s", topic, exc)
        return False
    finally:
        _disconnect_client(client)


def _publish_via(client, topic: str, payload: str | dict, retain: bool = True) -> bool:
    payload_str = json.dumps(payload, ensure_ascii=False) if isinstance(payload, dict) else str(payload)
    info = client.publish(topic, payload_str, qos=0, retain=retain)
    info.wait_for_publish(timeout=5)
    return True

def _sanitize_mac(mac: str) -> str:
    return mac.replace(":", "").replace("-", "").lower()

def publish_device(device: dict[str, Any], is_online: bool = True, db_path: str | None = None) -> bool:
    cfg = _mqtt_config(db_path)
    if cfg["enabled"] != "1" or not cfg["broker"]:
        return False
    mac = device.get("mac", "")
    if not mac:
        return False
    mac_id = _sanitize_mac(mac)
    prefix = cfg["topic_prefix"]
    disc_prefix = cfg["discovery_prefix"]
    name = device.get("name") or device.get("hostname") or mac
    vendor = device.get("vendor") or "unknown"
    # state topic
    state_topic = f"{prefix}/{mac_id}/state"
    attrs_topic = f"{prefix}/{mac_id}/attributes"
    state_payload = "online" if is_online else "offline"
    # attributes payload
    attrs = {
        "mac": mac,
        "ip": device.get("ip_last", ""),
        "hostname": device.get("hostname", ""),
        "vendor": vendor,
        "name": device.get("name", ""),
        "known": bool(device.get("known")),
        "tags": device.get("tags", []),
        "last_seen": device.get("last_seen", ""),
        "first_seen": device.get("first_seen", ""),
    }
    ok1 = _publish(state_topic, state_payload, retain=True, db_path=db_path)
    ok2 = _publish(attrs_topic, attrs, retain=True, db_path=db_path)
    # Home Assistant discovery: skip if discovery_prefix empty
    disc_prefix = (disc_prefix or "").strip().strip("/")
    if not disc_prefix:
        return ok1 and ok2
    # Home Assistant discovery: device_tracker
    discovery_topic = f"{disc_prefix}/device_tracker/{prefix}_{mac_id}/config"
    discovery_payload = {
        "name": name,
        "unique_id": f"{prefix}_{mac_id}",
        "state_topic": state_topic,
        "json_attributes_topic": attrs_topic,
        "payload_home": "online",
        "payload_not_home": "offline",
        "device": {
            "identifiers": [mac],
            "name": name,
            "manufacturer": vendor,
            "model": device.get("os_info", "")[:100] if device.get("os_info") else "Netwatcher Device",
            "via_device": "netwatcher",
        },
        "source_type": "router",
    }
    ok3 = _publish(discovery_topic, discovery_payload, retain=True, db_path=db_path)
    return ok1 and ok2 and ok3

def _build_messages(device: dict[str, Any], is_online: bool, cfg: dict[str, str]) -> list[tuple[str, str | dict]]:
    mac = device.get("mac", "")
    mac_id = _sanitize_mac(mac)
    prefix = cfg["topic_prefix"]
    disc_prefix = (cfg.get("discovery_prefix", "") or "").strip().strip("/")
    name = device.get("name") or device.get("hostname") or mac
    vendor = device.get("vendor") or "unknown"
    state_topic = f"{prefix}/{mac_id}/state"
    attrs_topic = f"{prefix}/{mac_id}/attributes"
    attrs = {
        "mac": mac,
        "ip": device.get("ip_last", ""),
        "hostname": device.get("hostname", ""),
        "vendor": vendor,
        "name": device.get("name", ""),
        "known": bool(device.get("known")),
        "tags": device.get("tags", []),
        "last_seen": device.get("last_seen", ""),
        "first_seen": device.get("first_seen", ""),
    }
    msgs: list[tuple[str, str | dict]] = [
        (state_topic, "online" if is_online else "offline"),
        (attrs_topic, attrs),
    ]
    if disc_prefix:
        discovery_topic = f"{disc_prefix}/device_tracker/{prefix}_{mac_id}/config"
        discovery_payload = {
            "name": name,
            "unique_id": f"{prefix}_{mac_id}",
            "state_topic": state_topic,
            "json_attributes_topic": attrs_topic,
            "payload_home": "online",
            "payload_not_home": "offline",
            "device": {
                "identifiers": [mac],
                "name": name,
                "manufacturer": vendor,
                "model": device.get("os_info", "")[:100] if device.get("os_info") else "Netwatcher Device",
                "via_device": "netwatcher",
            },
            "source_type": "router",
        }
        msgs.append((discovery_topic, discovery_payload))
    return msgs


def publish_all(db_path: str | None = None, online_map: dict[str, bool] | None = None) -> dict[str, int]:
    cfg = _mqtt_config(db_path)
    if cfg["enabled"] != "1" or not cfg["broker"]:
        return {"published": 0, "skipped": 0}
    if not _paho_available():
        return {"published": 0, "skipped": 0, "reason": "paho_missing"}
    devices = db.all_devices(db_path)
    # enrich tags for each device (batch-friendly: single loop, no per-device config read)
    for d in devices:
        if "tags" not in d:
            try:
                d["tags"] = db.get_device_tags(d["id"], db_path)
            except Exception:
                d["tags"] = []
    # persistent client pro Run (1x connect statt 3xN)
    try:
        client = _connect_client(cfg)
    except Exception as exc:
        log.warning("mqtt connect failed, skip run: %s", exc)
        try:
            db.set_config("mqtt_last_error", str(exc)[:500], db_path)
        except Exception:
            pass
        return {"published": 0, "failed": len(devices), "total": len(devices), "error": str(exc)[:200]}
    published = 0
    failed = 0
    first_err: str | None = None
    try:
        for d in devices:
            mac = d.get("mac", "")
            if not mac:
                failed += 1
                continue
            if online_map is not None:
                is_online = online_map.get(mac, True)
            else:
                try:
                    from datetime import datetime, timedelta, timezone as tz
                    ls = d.get("last_seen")
                    if ls:
                        dt = datetime.fromisoformat(ls.replace("Z", "+00:00").split("+")[0].split("[")[0]).replace(tzinfo=tz.utc)
                        is_online = (datetime.now(tz.utc) - dt) < timedelta(hours=24)
                    else:
                        is_online = False
                except Exception:
                    is_online = False
            try:
                for topic, payload in _build_messages(d, is_online, cfg):
                    _publish_via(client, topic, payload, retain=True)
                published += 1
            except Exception as exc:
                failed += 1
                if first_err is None:
                    first_err = str(exc)[:200]
                log.debug("mqtt publish failed %s: %s", mac, exc)
    finally:
        _disconnect_client(client)
    if failed:
        log.warning("mqtt publish run: %d ok, %d failed, first_err=%s", published, failed, first_err)
        try:
            db.set_config("mqtt_last_error", first_err or "unknown", db_path)
        except Exception:
            pass
    else:
        try:
            db.set_config("mqtt_last_error", "", db_path)
        except Exception:
            pass
    result: dict[str, int] = {"published": published, "failed": failed, "total": len(devices)}
    if first_err:
        result["error"] = first_err  # type: ignore[assignment]
    return result

def test_connection(db_path: str | None = None) -> bool:
    cfg = _mqtt_config(db_path)
    if not cfg["broker"]:
        return False
    if not _paho_available():
        log.warning("mqtt test connection failed: paho-mqtt not installed")
        return False
    try:
        client = _connect_client({**cfg, "client_id": cfg["client_id"] + "_test"})
        _disconnect_client(client)
        return True
    except Exception as exc:
        log.warning("mqtt test connection failed: %s", exc)
        return False
