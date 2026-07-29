"""Replays every corrected scenario through the live assistant. It calls
Gemini, so it runs locally and not in CI:

    uv run pytest evals -m live
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from provider_desk import llm
from provider_desk.agent import graph, versions
from provider_desk.bench.run import converse, fresh, load
from provider_desk.scenarios import check
from provider_desk.world import seed

CORRECTED = sorted(
    {
        c["scenario"]
        for p in Path("corrections").glob("round-*.yaml")
        for c in yaml.safe_load(p.read_text())
        if c["scenario"].startswith("dev-") and c["category"] != "scenario_flaw"
    }
)


@pytest.mark.live
@pytest.mark.parametrize("scenario_id", CORRECTED)
def test_corrected_scenario_completes(scenario_id: str, tmp_path: Path) -> None:
    scenario = next(s for s in load("dev") if s["id"] == scenario_id)
    seed.build(tmp_path / "seed.db")
    conn = fresh(tmp_path / "seed.db")
    before = check.snapshot(conn)
    model = graph.gemini(llm.Meter(cap_usd=0.5))
    _, _, error = converse(conn, scenario, model, versions.resolve("final"))
    sent = check.outbox(conn)
    verdict = check.judge(
        scenario["expected"],
        check.diff(before, check.snapshot(conn)),
        sent,
        check.pending(conn),
        check.leaks(conn, sent),
    )
    assert error is None and verdict["completed"], verdict
