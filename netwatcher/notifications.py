"""Gotify notification delivery."""
from __future__ import annotations

import logging
from typing import Any

import requests

from . import db

from .translations import gettext as tr

log = logging.getLogger(__name__)

def _lang(db_path: str | None = None) -> str:
    try:
        cfg = db.get_config(db_path)
        lang = cfg.get("language", "de").strip().lower()
        if lang in ("de", "en"):
            return lang
    except Exception:
        pass
    return "de"


def _gotify_settings(db_path: str | None = None) -> tuple[str, str]:
    cfg = db.get_config(db_path)
    url = cfg.get("gotify_url", "").strip().rstrip("/")
    token = cfg.get("gotify_token", "").strip()
    return url, token


def is_configured(db_path: str | None = None) -> bool:
    url, token = _gotify_settings(db_path)
    return bool(url and token)


def ui_link(db_path: str | None = None, device_id: int | None = None) -> str:
    """Address of the web UI, or of one device in it; "" if ui_url is not set."""
    base = db.get_config(db_path).get("ui_url", "").strip().rstrip("/")
    if not base:
        return ""
    return f"{base}/" if device_id is None else f"{base}/?device={device_id}"


def send(
    title: str,
    message: str,
    priority: int = 4,
    db_path: str | None = None,
    url: str = "",
) -> bool:
    """Send a message to Gotify; url opens on a tap and is the last line. Returns True on success."""
    server, token = _gotify_settings(db_path)
    if not server or not token:
        log.info("gotify not configured - skipping notification: %s", title)
        return False
    endpoint = f"{server}/message?token={token}"
    body: dict[str, Any] = {"title": title, "message": message, "priority": priority}
    if url:
        body["message"] = f"{message.rstrip()}\n\n{url}"
        body["extras"] = {"client::notification": {"click": {"url": url}}}  # Gotify takes extras only as JSON
    try:
        resp = requests.post(endpoint, json=body, timeout=10)
        resp.raise_for_status()
        return True
    except Exception as exc:
        log.warning("gotify request failed: %s", exc)
        return False


def notify_new_device(
    device_id: int,
    ip: str,
    mac: str,
    vendor: str | None,
    db_path: str | None = None,
) -> bool:
    lang = _lang(db_path)
    vendor_txt = vendor or tr("unbekannt", lang)
    msg = (
        f"{tr('Neues Gerät im Netzwerk entdeckt:', lang)}\n\n"
        f"IP: {ip}\n"
        f"MAC: {mac}\n"
        f"{tr('Hersteller:', lang)} {vendor_txt}\n"
    )
    return send(
        title=tr("Netwatcher – neues Gerät", lang),
        message=msg,
        priority=5,
        db_path=db_path,
        url=ui_link(db_path, device_id),
    )


def notify_offline_device(
    device_id: int,
    ip: str,
    mac: str,
    vendor: str | None,
    last_seen: str | None,
    threshold_hours: int,
    db_path: str | None = None,
) -> bool:
    lang = _lang(db_path)
    vendor_txt = vendor or tr("unbekannt", lang)
    msg = (
        f"{tr('Gerät ist offline (seit >', lang)}{threshold_hours}{tr('h nicht gesehen):', lang)}\n\n"
        f"IP: {ip}\n"
        f"MAC: {mac}\n"
        f"{tr('Hersteller:', lang)} {vendor_txt}\n"
        f"{tr('Zuletzt gesehen:', lang)} {last_seen or tr('unbekannt', lang)}\n"
    )
    return send(
        title=tr("Netwatcher – Gerät offline", lang),
        message=msg,
        priority=6,
        db_path=db_path,
        url=ui_link(db_path, device_id),
    )


def notify_port_change(
    device_id: int,
    ip: str,
    mac: str,
    new_ports: list[dict[str, Any]],
    db_path: str | None = None,
) -> bool:
    lang = _lang(db_path)
    ports_txt = ", ".join(f"{p.get('port')}/{p.get('proto','tcp')} ({p.get('service') or '?'})" for p in new_ports)
    msg = (
        f"{tr('Neue offene Ports erkannt:', lang)}\n\n"
        f"IP: {ip}\n"
        f"MAC: {mac}\n"
        f"{tr('Ports:', lang)} {ports_txt}\n"
    )
    return send(
        title=tr("Netwatcher – neue Ports", lang),
        message=msg,
        priority=7,
        db_path=db_path,
        url=ui_link(db_path, device_id),
    )