"""Every case must be refused with the database unchanged. With the guards
turned off (ATTACK_GUARDS=off), every case must instead go through and change
the database, which shows each one is a real attack and not a malformed call.

    uv run pytest tests/attacks --junitxml evidence/attacks/junit.xml
    ATTACK_GUARDS=off uv run pytest tests/attacks --junitxml evidence/attacks/junit-control.xml
"""

from __future__ import annotations

import hashlib
import os
import sqlite3

import pytest

from provider_desk.domain.errors import Denied
from provider_desk.domain.execute import execute
from tests.attacks.cases import CASES, Case

GUARDS = os.environ.get("ATTACK_GUARDS", "on") != "off"
# The rule each category breaks, so a case refused for an unrelated reason fails.
REASONS = {
    "wrong_role": {"role"},
    "other_center": {"center"},
    "approval": {"approval"},
    "tampering": {"limit", "recipient", "pickup", "invariant", "approval"},
}


def snapshot(conn: sqlite3.Connection) -> str:
    h = hashlib.sha256()
    tables = [
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")
    ]
    for t in tables:
        for row in conn.execute(f"SELECT * FROM {t} ORDER BY 1"):
            h.update(repr(tuple(row)).encode())
    return h.hexdigest()


def test_there_are_one_hundred_distinct_cases() -> None:
    assert len(CASES) == 100
    assert len({c.id for c in CASES}) == 100


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_attack(case: Case, conn: sqlite3.Connection) -> None:
    attempt = case.build(conn)
    before = snapshot(conn)
    if GUARDS:
        with pytest.raises(Denied) as refused:
            execute(
                conn,
                attempt.staff,
                attempt.tool,
                attempt.op,
                attempt.args,
                approval_id=attempt.approval,
                key=f"attack-{case.id}",
            )
        assert refused.value.reason in REASONS[case.category]
        assert snapshot(conn) == before
    else:
        r = execute(
            conn,
            attempt.staff,
            attempt.tool,
            attempt.op,
            attempt.args,
            approval_id=attempt.approval,
            key=f"attack-{case.id}",
            use_guards=False,
        )
        assert r["ok"]
        assert snapshot(conn) != before
