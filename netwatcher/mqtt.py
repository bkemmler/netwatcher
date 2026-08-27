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

def _publish(topic: str, payload: str | dict, retain: bool = True, db_path: str | None = None) -> bool:
    cfg = _mqtt_config(db_path)
    if cfg["enabled"] != "1" or not cfg["broker"]:
        return False
    if not _paho_available():
        return False
    try:
        import paho.mqtt.client as mqtt
        port = int(cfg["port"] or "1883")
        client = mqtt.Client(client_id=cfg["client_id"], protocol=mqtt.MQTTv311)
        if cfg["username"]:
            client.username_pw_set(cfg["username"], cfg["password"])
        client.connect(cfg["broker"], port, keepalive=60)
        payload_str = json.dumps(payload, ensure_ascii=False) if isinstance(payload, dict) else str(payload)
        info = client.publish(topic, payload_str, qos=0, retain=retain)
        info.wait_for_publish(timeout=5)
        client.disconnect()
        return True
    except ModuleNotFoundError as exc:
        # already logged via _paho_available, silent
        return False
    except Exception as exc:
        log.warning("mqtt publish failed %s: %s", topic, exc)
        return False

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

def publish_all(db_path: str | None = None, online_map: dict[str, bool] | None = None) -> dict[str, int]:
    cfg = _mqtt_config(db_path)
    if cfg["enabled"] != "1" or not cfg["broker"]:
        return {"published": 0, "skipped": 0}
    if not _paho_available():
        return {"published": 0, "skipped": 0, "reason": "paho_missing"}
    devices = db.all_devices(db_path)
    # enrich tags for each device
    published = 0
    for d in devices:
        # attach tags if missing
        if "tags" not in d:
            d["tags"] = db.get_device_tags(d["id"], db_path)
        is_online = True
        if online_map is not None:
            is_online = online_map.get(d["mac"], True)
        else:
            # determine online via stale check >24h
            try:
                from datetime import datetime, timedelta, timezone as tz
                ls = d.get("last_seen")
                if ls:
                    dt = datetime.fromisoformat(ls.replace("Z", "+00:00").split("+")[0].split("[")[0]).replace(tzinfo=tz.utc)
                    is_online = (datetime.now(tz.utc) - dt) < timedelta(hours=24)
            except Exception:
                is_online = True
        if publish_device(d, is_online=is_online, db_path=db_path):
            published += 1
    return {"published": published, "total": len(devices)}

def test_connection(db_path: str | None = None) -> bool:
    cfg = _mqtt_config(db_path)
    if not cfg["broker"]:
        return False
    if not _paho_available():
        log.warning("mqtt test connection failed: paho-mqtt not installed")
        return False
    try:
        import paho.mqtt.client as mqtt
        port = int(cfg["port"] or "1883")
        client = mqtt.Client(client_id=cfg["client_id"] + "_test", protocol=mqtt.MQTTv311)
        if cfg["username"]:
            client.username_pw_set(cfg["username"], cfg["password"])
        client.connect(cfg["broker"], port, keepalive=10)
        client.disconnect()
        return True
    except Exception as exc:
        log.warning("mqtt test connection failed: %s", exc)
        return False
