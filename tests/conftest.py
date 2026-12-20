"""Shared pytest fixtures."""
from __future__ import annotations

import pytest

from netwatcher import db


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    path = tmp_path / "nw.db"
    monkeypatch.setenv("NETWATCHER_DB", str(path))
    db.init_db(str(path))
    return str(path)
