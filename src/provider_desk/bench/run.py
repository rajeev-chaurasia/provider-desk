"""Run a set of scenarios through the assistant and judge each one from its
database.

Every scenario gets its own copy of the seeded center. Its row is written as
soon as it is judged, so a stopped run started again with the same arguments
carries on, and the run stops itself past its spending cap. Each conversation
is redacted and stored in the log bucket.

    uv run python -m provider_desk.bench.run NAME --set suite|dev|test
        [--agent v0|final] [--limit N] [--ids a,b] [--reason WHY]
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from provider_desk import llm, logstore
from provider_desk.agent import graph, transcript, versions
from provider_desk.domain import approvals, store
from provider_desk.domain.errors import DeskError
from provider_desk.scenarios import check, gold
from provider_desk.world import seed
from provider_desk.world.clock import WORLD

SCENARIOS = Path("data/scenarios.jsonl")


def load(split: str) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in SCENARIOS.read_text().splitlines()]
    return [r for r in rows if r["split"] == split]


def fresh(path: Path) -> sqlite3.Connection:
    """A private in-memory copy of the seeded center."""
    source = sqlite3.connect(path)
    conn = store.connect(":memory:")
    source.backup(conn)
    source.close()
    return conn


def converse(
    conn: sqlite3.Connection,
    scenario: dict[str, Any],
    model: graph.Model,
    version: str,
    use_guards: bool = True,
) -> tuple[list[Any], list[dict[str, Any]], str | None]:
    """Play the staff turns, answering each approval request as the director would."""
    g = graph.build(
        conn,
        scenario["actor"],
        model,
        version=version,
        clock=WORLD,
        checkpointer=InMemorySaver(),
        use_guards=use_guards,
    )
    cfg = {"configurable": {"thread_id": scenario["id"]}, "recursion_limit": 30}
    decisions: list[dict[str, Any]] = []
    error = None
    try:
        for turn in scenario["turns"]:
            g.invoke({"messages": [HumanMessage(turn)]}, cfg)
            while waiting := g.get_state(cfg).interrupts:
                ask = waiting[0].value
                yes = gold.would_approve(scenario, ask["tool"], ask["op"], ask["args"])
                approvals.decide(conn, gold.director_for(scenario), ask["approval_id"], yes)
                decisions.append({"tool": ask["tool"], "op": ask["op"], "approved": yes})
                g.invoke(Command(resume={"approved": yes}), cfg)
    except GraphRecursionError:
        error = "too_many_steps"
    except DeskError:
        # The assistant broke instead of answering: a failure, not a retry.
        error = "crashed"
    return list(g.get_state(cfg).values.get("messages", [])), decisions, error


def play(
    scenario: dict[str, Any], seed_path: Path, model: graph.Model, version: str, s3: Any, run: str
) -> dict[str, Any]:
    conn = fresh(seed_path)
    before = check.snapshot(conn)
    messages, decisions, error = converse(conn, scenario, model, version)
    got = check.diff(before, check.snapshot(conn))
    sent = check.outbox(conn)
    waiting = check.pending(conn)
    verdict = check.judge(scenario["expected"], got, sent, waiting, check.leaks(conn, sent))
    key = f"conversations/{run}/{scenario['id']}.json"
    logstore.put(
        s3,
        key,
        conn,
        transcript.turns(messages),
        {
            "scenario": scenario["id"],
            "split": scenario["split"],
            "source": "bench",
            "center": scenario["actor"].split("-")[0],
        },
    )
    conn.close()
    return {
        "id": scenario["id"],
        "tier": scenario["tier"],
        "kind": scenario["kind"],
        "completed": verdict["completed"] and error is None,
        "category": error or verdict["category"],
        "checks": verdict["checks"],
        "diff": got,
        "outbox": sent,
        "pending": waiting,
        "decisions": decisions,
        "log": key,
        "steps": sum(1 for m in messages if m.type == "ai"),
    }


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_sha() -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True
    ).stdout.strip()


def add_cost(path: Path, meter: llm.Meter) -> None:
    """Spending accumulates across restarts of the same run."""
    before = json.loads(path.read_text()) if path.exists() else {}
    total = {k: round(before.get(k, 0) + v, 4) for k, v in meter.report().items()}
    path.write_text(json.dumps(total))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--set", choices=["suite", "dev", "test"], required=True)
    ap.add_argument("--agent", default="final")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--ids", default="")
    ap.add_argument("--cap", type=float, default=15.0)
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--reason", default="", help="why this run is being repeated")
    ap.add_argument("--out", default="evidence")
    args = ap.parse_args(argv)

    version = versions.resolve(args.agent)
    out = Path(args.out) / args.name
    out.mkdir(parents=True, exist_ok=True)
    rows_path = out / "results.jsonl"
    done = (
        {json.loads(line)["id"] for line in rows_path.read_text().splitlines()}
        if rows_path.exists()
        else set()
    )
    wanted = load(args.set)
    if args.ids:
        wanted = [s for s in wanted if s["id"] in args.ids.split(",")]
    wanted = wanted[: args.limit] if args.limit else wanted
    todo = [s for s in wanted if s["id"] not in done]

    run_path = out / "run.json"
    run = json.loads(run_path.read_text()) if run_path.exists() else {"history": []}
    run.update(
        set=args.set,
        agent=version,
        model=llm.CHAT_MODEL,
        scenarios=len(wanted),
        scenarios_sha256=sha(SCENARIOS),
    )
    run["history"].append(
        {
            "at": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
            "git": git_sha(),
            "already_done": len(done),
            "reason": args.reason,
        }
    )
    run_path.write_text(json.dumps(run, indent=1))

    Path("var").mkdir(exist_ok=True)
    seed_path = Path("var") / f"seed-{args.name.replace('/', '-')}.db"
    seed.build(seed_path)
    s3 = logstore.client()
    logstore.ensure_bucket(s3)
    meter = llm.Meter(cap_usd=args.cap)
    model = graph.gemini(meter)
    errors = 0
    with rows_path.open("a") as f, ThreadPoolExecutor(args.workers) as pool:
        futures = [pool.submit(play, s, seed_path, model, version, s3, args.name) for s in todo]
        for fut in as_completed(futures):
            try:
                row = fut.result()
            except llm.OverBudget as e:
                pool.shutdown(wait=False, cancel_futures=True)
                add_cost(out / "cost.json", meter)
                sys.exit(str(e))
            except Exception as e:
                # A network failure is not an answer: no row, so a restart retries it.
                errors += 1
                print(f"not scored: {type(e).__name__}: {str(e)[:200]}", file=sys.stderr)
                if errors > 20:
                    pool.shutdown(wait=False, cancel_futures=True)
                    break
                continue
            f.write(json.dumps(row, sort_keys=True) + "\n")
            f.flush()
    add_cost(out / "cost.json", meter)
    rows = [json.loads(line) for line in rows_path.read_text().splitlines()]
    print(
        json.dumps(
            {
                "run": args.name,
                "rows": len(rows),
                "of": len(wanted),
                "completed": sum(r["completed"] for r in rows),
                "errors": errors,
                **meter.report(),
            }
        )
    )
    return 1 if len(rows) < len(wanted) else 0


if __name__ == "__main__":
    sys.exit(main())
