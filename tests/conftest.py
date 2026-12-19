"""Shared pytest fixtures."""
from __future__ import annotations

import pytest

from netwatcher import db
from netwatcher.web.app import create_app


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    path = tmp_path / "nw.db"
    monkeypatch.setenv("NETWATCHER_DB", str(path))
    db.init_db(str(path))
    return str(path)


@pytest.fixture()
def app(tmp_db, monkeypatch):
    monkeypatch.setattr("netwatcher.web.app.DB_PATH", tmp_db)
    app = create_app()
    app.config["TESTING"] = True
    return app


@pytest.fixture()
def client(app):
    with app.test_client() as c:
        yield c
