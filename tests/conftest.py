from __future__ import annotations

import shutil
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from provider_desk.domain import store
from provider_desk.world import seed


@pytest.fixture(autouse=True)
def no_local_store(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROVIDER_DESK_S3_ENDPOINT", "")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")


@pytest.fixture(scope="session")
def seed_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("seed") / "seed.db"
    seed.build(path)
    return path


@pytest.fixture
def db_path(seed_db: Path, tmp_path: Path) -> Path:
    path = tmp_path / "center.db"
    shutil.copy(seed_db, path)
    return path


@pytest.fixture
def conn(db_path: Path) -> Iterator[sqlite3.Connection]:
    c = store.connect(db_path)
    yield c
    c.close()
