"""The CSP forbids inline scripts: templates must not contain them (edit mode broke that way)."""
from __future__ import annotations

import re
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parents[1] / "netwatcher" / "web" / "templates"
INLINE_HANDLER = re.compile(r"\son[a-z]+\s*=", re.I)
INLINE_SCRIPT = re.compile(r"<script(?![^>]*(\bsrc=|type=\"application/json\"))[^>]*>", re.I)


def test_templates_have_no_inline_scripts():
    for path in TEMPLATES.glob("*.html"):
        text = path.read_text(encoding="utf-8")
        assert not INLINE_HANDLER.search(text), f"inline event handler in {path.name}"
        assert not INLINE_SCRIPT.search(text), f"inline <script> in {path.name}"


def test_devices_js_served(client):
    resp = client.get("/static/devices.js")
    assert resp.status_code == 200
    assert b"js-edit-toggle" in resp.data
