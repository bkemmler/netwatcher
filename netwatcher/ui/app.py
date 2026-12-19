"""uikit front end of NetWatcher (pilot, replaces the Jinja views step by step).

Start: python -m netwatcher ui
Access only through the Flask login: /ui reads the token file written here and redirects.
"""
from __future__ import annotations

import json
import logging
import os
import signal
import sys
import threading
from pathlib import Path
from typing import Any

from .. import db

HERE = Path(__file__).resolve().parent
UIKIT = HERE.parents[1] / ".uikit" / "python"
LANGS = ("de", "en")
# table column key -> sort name of db.list_manufacturers
MF_SORT = {"vendor": "vendor", "device_count": "count"}

log = logging.getLogger(__name__)


def token_path(db_path: str | None = None) -> Path:
    """Token file next to the DB; Flask /ui reads it."""
    return db.get_db_path(db_path).parent / "ui.token"


def write_token(path: Path, token: str) -> None:
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(token)
    os.chmod(path, 0o600)  # the mode of os.open does not apply to an existing file


def manufacturer_rows(
    db_path: str | None, search: str | None, offset: int, count: int, sort: dict | None
) -> tuple[int, list[dict[str, Any]]]:
    """Rows provider for the paged manufacturers table."""
    sort = sort or {}
    key = MF_SORT.get(sort.get("key"), "vendor")
    direction = sort.get("dir") if sort.get("dir") in ("asc", "desc") else "asc"
    # shortcut: vendor list is small (one row per vendor), sliced in Python; move LIMIT/OFFSET into SQL if it grows
    items = db.list_manufacturers(search=(search or "").strip() or None, sort=key, sort_dir=direction, db_path=db_path)
    return len(items), items[offset:offset + count]


def build_app(db_path: str | None = None, host: str | None = None, port: int | None = None):
    if not UIKIT.is_dir():
        raise SystemExit(f"uikit not found in {UIKIT.parent}. Run: git clone https://github.com/bkemmler/uikit.git .uikit")
    if str(UIKIT) not in sys.path:
        sys.path.insert(0, str(UIKIT))
    from uikit import App

    cfg = db.get_config(db_path)
    lang = cfg.get("language", "de") if cfg.get("language") in LANGS else "de"
    state = json.loads((HERE / "state.json").read_text(encoding="utf-8"))
    app = App(
        HERE / "netwatcher.ui.json", state=state, mode="dark", lang=lang,
        host=host or cfg.get("ui_bind_host", "0.0.0.0"),
        port=int(port or cfg.get("ui_bind_port", "5001")),
        token=True,
    )

    @app.on("lang.de")
    def lang_de(data):
        app.set_lang("de")

    @app.on("lang.en")
    def lang_en(data):
        app.set_lang("en")

    @app.on("mf.search")
    def mf_search(data):  # the renderer has already written mf.search
        app.refresh_rows("manufacturers")

    @app.on("mf.sort")
    def mf_sort(data):  # sorting arrives with every rows_request; nothing to keep here
        pass

    @app.on("mf.open")
    def mf_open(data):
        app.notify("@mf.devices_pending", "info")  # TODO R2.6: switch to device tab filtered by vendor

    @app.rows("manufacturers")
    def mf_rows(offset, count, sort):
        return manufacturer_rows(db_path, app.get("mf.search"), offset, count, sort)

    return app


def serve(db_path: str | None = None, host: str | None = None, port: int | None = None) -> None:
    """Run until SIGTERM/Ctrl+C. Not app.run(): it prints the token to stdout (journal)."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = build_app(db_path, host, port)
    app.start()
    path = token_path(db_path)
    write_token(path, app.token)
    log.info("uikit UI listening on %s, token file %s", app.url, path)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    try:
        stop.wait()
    except KeyboardInterrupt:
        pass
    finally:
        app.close()
        path.unlink(missing_ok=True)
