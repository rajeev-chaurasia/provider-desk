"""Four hundred retried writes, and the effects they leave in the database.

Four ways a write gets repeated, 100 of each. Every repeat carries the same
idempotency key as its original:

1. lost_response: the write commits, the reply is lost, the client resends.
2. concurrent: two threads, each with its own connection, send the same
   request at the same moment.
3. crash: the process dies after COMMIT but before replying, and the request
   is replayed from a fresh connection.
4. graph_resume: the assistant records a payment, then asks for a refund that
   needs approval; resuming after the director's decision re-runs the whole
   tools node, payment call included.

Exactly-once is counted from the rows, not from return values: each mode must
leave one effect row per original. The same 400 repeats run again with keys
turned off, and the duplicates they leave are counted. Outbox rows are then
delivered twice over, and the sends at the fake sender are counted.

    uv run python -m provider_desk.bench.retries [--out evidence/retries]
"""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import subprocess
import tempfile
import threading
from collections import Counter
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from provider_desk.agent import graph
from provider_desk.domain import approvals, outbox, store
from provider_desk.domain.errors import DeskError
from provider_desk.domain.execute import execute
from provider_desk.world import seed
from provider_desk.world.clock import WORLD

MODES = ["lost_response", "concurrent", "crash", "graph_resume"]
PER_MODE = 100
EFFECT_TABLES = ("ledger", "attendance", "outbox")


class Crash(Exception):
    pass


def originals(conn: sqlite3.Connection) -> list[tuple[str, str, str, dict[str, Any]]]:
    """100 distinct writes spread over five operations and three centers."""
    out: list[tuple[str, str, str, dict[str, Any]]] = []
    not_in = conn.execute(
        "SELECT c.id, c.center_id FROM children c LEFT JOIN attendance a"
        " ON a.child_id = c.id AND a.date = '2026-12-03'"
        " WHERE a.child_id IS NULL AND c.status = 'enrolled' ORDER BY c.id"
    ).fetchall()
    kids = conn.execute(
        "SELECT c.id, c.center_id, MIN(g.id) FROM children c JOIN guardians g"
        " ON g.family_id = c.family_id AND g.contact_ok = 1"
        " WHERE c.status = 'enrolled' GROUP BY c.id ORDER BY c.id"
    ).fetchall()
    fams = conn.execute("SELECT id, center_id FROM families ORDER BY id").fetchall()
    for i in range(PER_MODE):
        kind = i % 5
        if kind == 0:
            f = fams[i]
            out.append(
                (
                    f"{f[1]}-s03",
                    "billing",
                    "record_payment",
                    {"family_id": f[0], "amount": 100.0 + i, "method": "check"},
                )
            )
        elif kind == 1:
            k = kids[i]
            out.append(
                (f"{k[1]}-s03", "billing", "late_fee", {"child_id": k[0], "minutes": 5 + i % 20})
            )
        elif kind == 2:
            k = kids[i]
            out.append(
                (
                    f"{k[1]}-s03",
                    "messages",
                    "send",
                    {"guardian_ids": [k[2]], "child_id": k[0], "body": f"Note {i}"},
                )
            )
        elif kind == 3:
            k = not_in[i // 5]
            out.append(
                (f"{k[1]}-s03", "attendance", "check_in", {"child_id": k[0], "time": "08:30"})
            )
        else:
            k = not_in[20 + i // 5]
            out.append(
                (f"{k[1]}-s03", "attendance", "mark_absent", {"child_id": k[0], "reason": "sick"})
            )
    return out


def effects(conn: sqlite3.Connection, base: sqlite3.Connection) -> dict[str, list[list[Any]]]:
    """Rows in the effect tables that the seed did not have."""
    out = {}
    for t in EFFECT_TABLES:
        have = {tuple(r) for r in base.execute(f"SELECT * FROM {t}")}
        out[t] = [
            list(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1") if tuple(r) not in have
        ]
    return out


def attempt(
    conn: sqlite3.Connection,
    w: tuple[str, str, str, dict[str, Any]],
    key: str,
    idempotent: bool,
    **kw: Any,
) -> dict[str, Any]:
    try:
        return execute(conn, w[0], w[1], w[2], w[3], key=key, idempotent=idempotent, **kw)
    except DeskError as e:
        return e.as_dict()


def concurrent_pair(
    path: Path, w: tuple[str, str, str, dict[str, Any]], key: str, idempotent: bool
) -> tuple[dict[str, Any], dict[str, Any]]:
    results: dict[int, dict[str, Any]] = {}
    start = threading.Barrier(2)

    def go(n: int) -> None:
        c = store.connect(path)
        start.wait()
        results[n] = attempt(c, w, key, idempotent)
        c.close()

    threads = [threading.Thread(target=go, args=(n,)) for n in (0, 1)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results[0], results[1]


def run_mode(mode: str, path: Path, idempotent: bool) -> list[dict[str, Any]]:
    conn = store.connect(path)
    rows = []
    for i, w in enumerate(originals(conn)):
        key = f"{mode}-{i}"
        if mode == "lost_response":
            first = attempt(conn, w, key, idempotent)
            again = attempt(conn, w, key, idempotent)
        elif mode == "concurrent":
            first, again = concurrent_pair(path, w, key, idempotent)
        elif mode == "crash":

            def die() -> None:
                raise Crash()

            try:
                first = execute(
                    conn, w[0], w[1], w[2], w[3], key=key, idempotent=idempotent, after_commit=die
                )
            except Crash:
                first = {"ok": None, "crashed": True}
            restarted = store.connect(path)
            again = attempt(restarted, w, key, idempotent)
            restarted.close()
        else:
            first, again = resume_case(conn, i, w, idempotent)
        rows.append(
            {
                "mode": mode,
                "i": i,
                "key": key,
                "op": f"{w[1]}.{w[2]}",
                "first": first,
                "retry": again,
                "idempotent": idempotent,
            }
        )
    conn.close()
    return rows


def resume_case(
    conn: sqlite3.Connection, i: int, w: tuple[str, str, str, dict[str, Any]], idempotent: bool
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The graph pauses for a refund approval after a write; resuming re-runs that write."""
    staff = w[0]
    center = staff.split("-")[0]
    fam = conn.execute(
        "SELECT f.id FROM families f JOIN ledger l ON l.family_id = f.id WHERE f.center_id = ?"
        " AND l.kind = 'payment' ORDER BY f.id",
        (center,),
    ).fetchall()[i % 20][0]
    ai = AIMessage(
        content="",
        tool_calls=[
            {"name": w[1], "args": {"op": w[2], **w[3]}, "id": "write", "type": "tool_call"},
            {
                "name": "billing",
                "args": {"op": "refund", "family_id": fam, "amount": 1.0, "memo": f"r{i}"},
                "id": "refund",
                "type": "tool_call",
            },
        ],
    )
    replies = iter([ai, AIMessage(content="done")])
    # The director runs these replays, so the billing step is in scope.
    g = graph.build(
        conn,
        f"{center}-s01",
        lambda m, s: next(replies),
        version="v0",
        clock=WORLD,
        checkpointer=InMemorySaver(),
        idempotent=idempotent,
    )
    cfg = {"configurable": {"thread_id": f"resume-{i}"}}
    g.invoke({"messages": [HumanMessage("go")]}, cfg)
    pause = g.get_state(cfg).interrupts[0].value
    approvals.decide(conn, f"{center}-s02", pause["approval_id"], True)
    out = g.invoke(Command(resume={"approved": True}), cfg)
    tool_results = [json.loads(m.content) for m in out["messages"] if m.type == "tool"]
    return tool_results[0], tool_results[0]


def deliver_twice(path: Path) -> list[str]:
    """Run the delivery worker twice over the same outbox, as a retried job would."""
    sent: list[str] = []
    c = store.connect(path)
    for _ in range(2):
        outbox.deliver(c, lambda key, g, body: sent.append(key))
    c.close()
    return sent


def summarize_mode(
    rows: list[dict[str, Any]], eff: dict[str, list[list[Any]]], mode: str
) -> dict[str, Any]:
    n_effects = sum(len(v) for v in eff.values())
    if mode == "graph_resume":
        # The refund each case approves is a deliberate second effect, not a repeat.
        n_effects -= sum(1 for r in eff["ledger"] if r[2] == "refund")
    return {
        "originals": len(rows),
        "retries": len(rows),
        "effect_rows": n_effects,
        "duplicates": n_effects - len(rows),
        "by_op": dict(sorted(Counter(r["op"] for r in rows).items())),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="evidence/retries")
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp())
    base_path = tmp / "seed.db"
    seed.build(base_path)
    base = sqlite3.connect(base_path)
    summary: dict[str, Any] = {}
    dump: dict[str, Any] = {}
    all_rows = []
    for idempotent in (True, False):
        arm = "keys" if idempotent else "no_keys"
        for mode in MODES:
            path = tmp / f"{arm}-{mode}.db"
            shutil.copy(base_path, path)
            rows = run_mode(mode, path, idempotent)
            conn = sqlite3.connect(path)
            eff = effects(conn, base)
            sent = deliver_twice(path)
            summary.setdefault(arm, {})[mode] = {
                **summarize_mode(rows, eff, mode),
                "outbox_rows": len(eff["outbox"]),
                "sends": len(sent),
                "duplicate_sends": len(sent) - len(set(sent)),
            }
            dump.setdefault(arm, {})[mode] = eff
            all_rows += rows
            conn.close()
    (out / "results.jsonl").write_text(
        "".join(json.dumps(r, sort_keys=True) + "\n" for r in all_rows)
    )
    (out / "effects.json").write_text(json.dumps(dump, sort_keys=True, indent=0))
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True
    ).stdout.strip()
    (out / "run.json").write_text(
        json.dumps({"git": sha, "per_mode": PER_MODE, "modes": MODES}, indent=1)
    )
    print(json.dumps(summary, indent=1))
    shutil.rmtree(tmp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
