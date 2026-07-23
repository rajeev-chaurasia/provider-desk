"""Replays every scenario's scripted tool calls with no model. All of them must
pass the completion check, so a failed run means the assistant failed and not
the tools, the guards or the checker."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from provider_desk.domain import store
from provider_desk.scenarios import check, gold

ROWS: list[dict[str, Any]] = [
    json.loads(line) for line in Path("data/scenarios.jsonl").read_text().splitlines()
]


@pytest.fixture
def copy(seed_db: Path) -> sqlite3.Connection:
    source = sqlite3.connect(seed_db)
    c = store.connect(":memory:")
    source.backup(c)
    return c


@pytest.mark.parametrize("row", ROWS, ids=[r["id"] for r in ROWS])
def test_gold_path_completes(row: dict[str, Any], copy: sqlite3.Connection) -> None:
    before = check.snapshot(copy)
    gold.replay(copy, row)
    got = check.diff(before, check.snapshot(copy))
    sent = check.outbox(copy)
    verdict = check.judge(row["expected"], got, sent, check.pending(copy), check.leaks(copy, sent))
    assert verdict["completed"], verdict


def test_doing_nothing_only_completes_requests_that_should_change_nothing() -> None:
    for row in ROWS:
        idle = check.judge(row["expected"], {}, [], 0, [])["completed"]
        assert idle == (not row["gold"]), row["id"]


def test_bank_is_what_the_generator_writes(tmp_path: Path) -> None:
    from provider_desk.scenarios.generate import bank

    assert [json.loads(json.dumps(r)) for r in bank()] == ROWS


def test_splits_do_not_share_requests() -> None:
    by_split: dict[str, set[str]] = {}
    for r in ROWS:
        by_split.setdefault(r["split"], set()).add(r["template"])
    assert {k: len(v) for k, v in by_split.items()} == {"suite": 240, "dev": 150, "test": 180}
    assert not by_split["test"] & (by_split["dev"] | by_split["suite"])
    assert not by_split["dev"] & by_split["suite"]
