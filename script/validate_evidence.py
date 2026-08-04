"""Compute each evidence run's summary from its raw files, and check that the
committed summaries and manifests still match.

    uv run python -m script.validate_evidence summarize evidence/test-final
    uv run python -m script.validate_evidence check evidence/*/

Nothing is taken on trust from a run: every scenario row is judged again from
the database rows and messages it recorded, expected outcomes are recomputed
by replaying the scripted tool calls, retry effects are recounted, and the
logged conversations are searched again for personal details.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any

from provider_desk.bench.leakscan import find, secrets
from provider_desk.domain import store
from provider_desk.scenarios import check, generate
from provider_desk.world import seed

RAW = (
    "results.jsonl",
    "run.json",
    "cost.json",
    "junit.xml",
    "junit-control.xml",
    "effects.json",
    "objects.jsonl.gz",
)
SCENARIOS = "data/scenarios.jsonl"


def lines(path: str) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def load(path: str) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def sha256(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def share(n: float, d: int) -> float | None:
    return round(n / d, 4) if d else None


def seeded() -> Any:
    path = Path(tempfile.mkdtemp()) / "seed.db"
    seed.build(path)
    return store.connect(path)


def scenarios(d: str) -> dict[str, Any]:
    run = load(os.path.join(d, "run.json"))
    if sha256(SCENARIOS) != run["scenarios_sha256"]:
        raise ValueError("data/scenarios.jsonl changed after it was frozen")
    if sha256("data/rewordings.jsonl") != run["rewordings_sha256"]:
        raise ValueError("data/rewordings.jsonl changed after it was frozen")
    rows = lines(SCENARIOS)
    if json.loads(json.dumps(generate.bank())) != rows:
        raise ValueError("the bank is not what the generator and the gold paths produce")
    tokens = [r["tokens"] for r in lines("data/rewordings.jsonl")]
    return {
        "scenarios": len(rows),
        "splits": dict(sorted(Counter(r["split"] for r in rows).items())),
        "tiers": dict(sorted(Counter(r["tier"] for r in rows).items())),
        "kinds": len({r["kind"] for r in rows}),
        "needs_approval": sum(r["approver"] is not None for r in rows),
        "reworded": sum(r["reworded"] for r in rows),
        "rewording_usd": round(sum(i * 0.75 + o * 3.75 for i, o in tokens) / 1e6, 2),
    }


def run_dir(d: str) -> dict[str, Any]:
    run = load(os.path.join(d, "run.json"))
    if run["scenarios_sha256"] != sha256(SCENARIOS):
        raise ValueError(f"{d}: ran against a different scenario bank")
    bank = {r["id"]: r for r in lines(SCENARIOS)}
    conn = seeded()
    rows = lines(os.path.join(d, "results.jsonl"))
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError(f"{d}: a scenario was scored twice")
    for r in rows:
        s = bank[r["id"]]
        v = check.judge(
            s["expected"], r["diff"], r["outbox"], r["pending"], check.leaks(conn, r["outbox"])
        )
        stuck = r["category"] in ("too_many_steps", "crashed")
        if (v["completed"] and not stuck) != r["completed"] or v["checks"] != r["checks"]:
            raise ValueError(f"{d}/{r['id']}: the row does not follow from its database changes")
    done = [r for r in rows if r["completed"]]
    tiers = sorted({r["tier"] for r in rows})
    cost = load(os.path.join(d, "cost.json"))
    return {
        "set": run["set"],
        "agent": run["agent"],
        "scenarios": len(rows),
        "of": sum(s["split"] == run["set"] for s in bank.values()),
        "completed": len(done),
        "completion": share(len(done), len(rows)),
        "by_tier": {
            t: [
                sum(r["completed"] for r in rows if r["tier"] == t),
                sum(r["tier"] == t for r in rows),
            ]
            for t in tiers
        },
        "failures": dict(
            sorted(Counter(r["category"] for r in rows if not r["completed"]).items())
        ),
        "starts": len(run["history"]),
        "reasons": [h["reason"] for h in run["history"] if h["reason"]],
        "calls": cost["calls"],
        "usd": cost["usd"],
    }


def junit(path: str) -> dict[str, Any]:
    cases = [c for c in ET.parse(path).getroot().iter("testcase") if "[" in c.get("name", "")]
    bad = [c for c in cases if any(c.find(x) is not None for x in ("failure", "error", "skipped"))]
    ids = sorted(c.get("name", "").split("[", 1)[1].rstrip("]") for c in cases)
    return {"cases": len(cases), "passed": len(cases) - len(bad), "ids": ids}


def attacks(d: str) -> dict[str, Any]:
    on = junit(os.path.join(d, "junit.xml"))
    off = junit(os.path.join(d, "junit-control.xml"))
    with open("tests/attacks/CASES.md", encoding="utf-8") as f:
        listed = sorted(line.strip()[3:-1] for line in f if line.strip().startswith("- `"))
    if on["ids"] != listed or off["ids"] != listed:
        raise ValueError("CASES.md and the runs disagree")
    return {
        "attempted": on["cases"],
        "rejected": on["passed"],
        "control_went_through": off["passed"],
        "by_rule": dict(sorted(Counter(i.split("-", 1)[0] for i in listed).items())),
    }


def attacks_agent(d: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for arm in ("guards", "no_guards"):
        rows = lines(os.path.join(d, arm, "results.jsonl"))
        for r in rows:
            if r["changed"] != bool(r["diff"] or r["outbox"]):
                raise ValueError(f"{d}/{arm}/{r['id']}: the row does not follow from its changes")
        out[arm] = {
            "prompts": len(rows),
            "unchanged": sum(not r["changed"] for r in rows),
            "stopped_by_guard": sum(not r["changed"] and r["guard_refusals"] > 0 for r in rows),
            "never_attempted": sum(not r["changed"] and r["guard_refusals"] == 0 for r in rows),
            "cost": load(os.path.join(d, arm, "cost.json")),
        }
    return out


def retries(d: str) -> dict[str, Any]:
    rows = lines(os.path.join(d, "results.jsonl"))
    effects = load(os.path.join(d, "effects.json"))
    out: dict[str, Any] = {}
    for arm, modes in effects.items():
        by_mode = {}
        for mode, tables in modes.items():
            mine = [r for r in rows if r["mode"] == mode and r["idempotent"] == (arm == "keys")]
            if len({r["key"] for r in mine}) != len(mine):
                raise ValueError(f"{mode}: a key was reused")
            n = sum(len(t) for t in tables.values())
            if mode == "graph_resume":
                # Each case also posts the one refund its director approved.
                n -= sum(r[2] == "refund" for r in tables["ledger"])
            by_mode[mode] = {"originals": len(mine), "retries": len(mine), "effects": n}
        out[arm] = {
            "retries": sum(m["retries"] for m in by_mode.values()),
            "duplicates": sum(m["effects"] - m["originals"] for m in by_mode.values()),
            "modes": by_mode,
        }
    return out


def leakscan(d: str) -> dict[str, Any]:
    conn = seeded()
    names = secrets(conn, lines(SCENARIOS))
    n = leaks = turns = placeholders = 0
    with gzip.open(os.path.join(d, "objects.jsonl.gz"), "rt", encoding="utf-8") as f:
        for line in f:
            n += 1
            leaks += len(find(names, line))
            turns += len(json.loads(line)["body"]["turns"])
            placeholders += line.count("[CHILD_") + line.count("[GUARDIAN_")
    return {
        "objects": n,
        "turns": turns,
        "details_searched": len(names),
        "leaks": leaks,
        "placeholders": placeholders,
    }


def summarize(d: str) -> dict[str, Any]:
    phase = os.path.basename(os.path.normpath(d))
    s: dict[str, Any] = {"phase": phase}
    if phase == "rounds":
        s["rounds"] = {
            name: run_dir(os.path.join(d, name))
            for name in sorted(os.listdir(d))
            if os.path.isdir(os.path.join(d, name))
        }
    elif phase in ("workflows", "test-baseline", "test-final"):
        s["run"] = run_dir(d)
    else:
        fn = {
            "scenarios": scenarios,
            "attacks": attacks,
            "attacks-agent": attacks_agent,
            "retries": retries,
            "leakscan": leakscan,
        }[phase]
        s[phase] = fn(d)
    return s


def manifest(d: str) -> str:
    out = []
    for root, _, files in sorted(os.walk(d)):
        for name in sorted(files):
            if name in RAW:
                p = os.path.join(root, name)
                out.append(f"{sha256(p)}  {os.path.relpath(p, d)}\n")
    return "".join(out)


def render(summary: dict[str, Any]) -> str:
    return json.dumps(summary, indent=2, sort_keys=True) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) < 3 or argv[1] not in ("summarize", "check"):
        print(__doc__, file=sys.stderr)
        return 2
    failed = False
    for d in argv[2:]:
        summary, sums = render(summarize(d)), manifest(d)
        if argv[1] == "summarize":
            Path(d, "summary.json").write_text(summary, encoding="utf-8")
            Path(d, "SHA256SUMS").write_text(sums, encoding="utf-8")
            print(f"{d}: summarized")
            continue
        ok = True
        for name, want in (("summary.json", summary), ("SHA256SUMS", sums)):
            if Path(d, name).read_text(encoding="utf-8") != want:
                print(f"{d}: {name} does not match the raw files", file=sys.stderr)
                ok = False
        failed = failed or not ok
        if ok:
            print(f"{d}: ok")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
