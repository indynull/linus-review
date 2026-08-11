from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from store import connect, init_db


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "corpus.sqlite3"


@pytest.fixture
def conn(db_path: Path) -> sqlite3.Connection:
    connection = connect(db_path)
    init_db(connection)
    return connection
