"""Flask service of Netwatcher: REST API (/api/v1/*) and /healthz only.

The web UI is the uikit process (python -m netwatcher ui). Flask stays because uikit has no own
HTTP routes yet (FRAMEWORK-GAPS G14).
"""
from __future__ import annotations

import hmac
import logging
import os
import sqlite3

from flask import Flask, jsonify, request

from .. import db
from ..translations import gettext

DB_PATH = os.environ.get("NETWATCHER_DB")
log = logging.getLogger(__name__)


def create_app() -> Flask:
    app = Flask(__name__)
    db.init_db(DB_PATH)

    def t(msgid: str) -> str:
        lang = db.get_config(DB_PATH).get("language", "de")
        return gettext(msgid, lang if lang in ("de", "en") else "de")

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.route("/healthz", methods=["GET"])
    def healthz():
        # unauthenticated liveness: no init_db side effect, short SELECT 1
        from .. import __version__ as _ver
        try:
            path = db.get_db_path(DB_PATH)
            if not path.exists():
                return jsonify({"status": "degraded", "db": "missing", "version": _ver}), 503
            conn = sqlite3.connect(str(path), timeout=2.0)
            try:
                conn.execute("SELECT 1").fetchone()
            finally:
                conn.close()
            return jsonify({"status": "ok", "db": "ok", "version": _ver})
        except Exception as exc:
            return jsonify({"status": "error", "db": "error", "version": _ver, "error": str(exc)[:200]}), 503

    # --- REST API ---
    def _api_auth():
        cfg = db.get_config(DB_PATH)
        if cfg.get("api_enabled", "0") != "1":
            return False, jsonify({"error": t("unauthorized")}), 401
        token = cfg.get("api_token", "")
        if not token:
            return False, jsonify({"error": t("unauthorized")}), 401
        # header only (query ?token= deprecated, logs leak)
        req_token = request.headers.get("X-API-Token") or request.headers.get("X-Api-Token") or ""
        if not req_token:
            auth = request.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                req_token = auth[7:]
        if not req_token:
            q = request.args.get("token", "") or request.args.get("api_token", "")
            if q:
                log.warning("API token via query deprecated")
                req_token = q
        if not req_token or not hmac.compare_digest(req_token, token):
            return False, jsonify({"error": t("unauthorized")}), 401
        return True, None, None

    @app.route("/api/v1/devices", methods=["GET"])
    def api_devices():
        ok, resp, code = _api_auth()
        if not ok:
            return resp, code
        search = request.args.get("q", "").strip() or None
        known_only = {"1": True, "0": False}.get(request.args.get("known", ""))
        vendor_filter = request.args.get("vendor", "").strip() or None
        tag_filter = request.args.get("tag", "").strip() or None
        sort = request.args.get("sort", "last_seen")
        dirn = request.args.get("dir", "desc")
        try:
            page = max(1, int(request.args.get("page", "1")))
            page_size = min(1000, int(request.args.get("page_size", "50")))
        except ValueError:
            page = 1
            page_size = 50
        items, total = db.list_devices(
            search=search, known_only=known_only, vendor_filter=vendor_filter, tag_filter=tag_filter,
            sort=sort, sort_dir=dirn, page=page, page_size=page_size, db_path=DB_PATH,
        )
        return jsonify({"total": total, "page": page, "page_size": page_size, "devices": items})

    @app.route("/api/v1/devices/<int:device_id>", methods=["GET"])
    def api_device_detail(device_id: int):
        ok, resp, code = _api_auth()
        if not ok:
            return resp, code
        dev = db.get_device(device_id, DB_PATH)
        if not dev:
            return jsonify({"error": t("not found")}), 404
        dev["history"] = db.device_history(device_id, limit=5, db_path=DB_PATH)
        return jsonify(dev)

    @app.route("/api/v1/history/<int:device_id>", methods=["GET"])
    def api_history(device_id: int):
        ok, resp, code = _api_auth()
        if not ok:
            return resp, code
        try:
            limit = min(100, int(request.args.get("limit", "20")))
        except ValueError:
            limit = 20
        hist = db.device_history(device_id, limit=limit, db_path=DB_PATH)
        return jsonify({"device_id": device_id, "history": hist})

    @app.route("/api/v1/stats", methods=["GET"])
    def api_stats():
        ok, resp, code = _api_auth()
        if not ok:
            return resp, code
        all_dev = db.all_devices(DB_PATH)
        manu = db.list_manufacturers(db_path=DB_PATH)
        return jsonify({"total": len(all_dev), "manufacturers": manu})

    @app.errorhandler(404)
    def not_found(e):
        return jsonify({"error": t("not found")}), 404

    return app


# WSGI entrypoint
app = create_app()


if __name__ == "__main__":
    cfg = db.get_config(DB_PATH)
    app.run(host=cfg.get("web_bind_host", "0.0.0.0"), port=int(cfg.get("web_bind_port", "5000")), debug=False)
