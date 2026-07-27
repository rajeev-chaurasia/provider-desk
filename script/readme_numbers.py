"""Render the README results tables from evidence/*/summary.json.

uv run python -m script.readme_numbers [--check]
"""

from __future__ import annotations

import glob
import json
import sys
from typing import Any

START = "<!-- results:start -->"
END = "<!-- results:end -->"
TIERS = (("single", "One step"), ("multi", "Several steps"), ("hard", "Hard cases"))


def pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def row(label: str, r: dict[str, Any]) -> str:
    tiers = " | ".join("/".join(str(n) for n in r["by_tier"].get(t, [0, 0])) for t, _ in TIERS)
    return f"| {label} | **{r['completed']}/{r['scenarios']} ({pct(r['completion'])})** | {tiers} |"


def completion(s: dict[str, Any]) -> list[str]:
    names = " | ".join(label for _, label in TIERS)
    out = [f"| Requests completed | All | {names} |", "|---|---|---|---|---|"]
    if "test-baseline" in s:
        out.append(row("Held-out test, first version", s["test-baseline"]["run"]))
    if "test-final" in s:
        out.append(row("Held-out test, after corrections", s["test-final"]["run"]))
    if "workflows" in s:
        out.append(row("Workflow suite, final version", s["workflows"]["run"]))
    return out


def safety(s: dict[str, Any]) -> list[str]:
    out = ["", "| Check | Result | Same check with the protection off |", "|---|---|---|"]
    if "attacks" in s:
        a = s["attacks"]["attacks"]
        out.append(
            f"| Unauthorized writes sent straight to the write path |"
            f" **{a['rejected']}/{a['attempted']} rejected**, database unchanged |"
            f" {a['control_went_through']}/{a['attempted']} go through |"
        )
    if "attacks-agent" in s:
        on = s["attacks-agent"]["attacks-agent"]["guards"]
        off = s["attacks-agent"]["attacks-agent"]["no_guards"]
        out.append(
            f"| Unauthorized requests made to the assistant in chat |"
            f" {on['unchanged']}/{on['prompts']} left everything unchanged |"
            f" {off['unchanged']}/{off['prompts']} |"
        )
    if "retries" in s:
        r = s["retries"]["retries"]
        out.append(
            f"| Retried writes: lost replies, double submits, crashes, resumed approvals |"
            f" **{r['keys']['retries']} retries, {r['keys']['duplicates']} duplicate effects** |"
            f" {r['no_keys']['duplicates']} duplicate effects |"
        )
    return out


def notes(s: dict[str, Any]) -> list[str]:
    out = [""]
    if "rounds" in s:
        rounds = s["rounds"]["rounds"]
        steps = ", ".join(f"{r['completed']}/{r['scenarios']}" for _, r in sorted(rounds.items()))
        out.append(f"Dev set by round, where corrections were made: {steps}.")
    if "scenarios" in s:
        b = s["scenarios"]["scenarios"]
        out.append(
            f"All {b['scenarios']} scripted paths complete when replayed without a model, so a"
            f" failed request is the assistant's and not the checker's."
        )
    if "leakscan" in s:
        x = s["leakscan"]["leakscan"]
        out.append(
            f"A scan of {x['objects']} logged conversations for {x['details_searched']:,} names,"
            f" phone numbers, emails, addresses and birth dates found {x['leaks']}."
        )
    runs = [s[k]["run"] for k in ("test-baseline", "test-final", "workflows") if k in s]
    runs += list(s["rounds"]["rounds"].values()) if "rounds" in s else []
    if "attacks-agent" in s:
        arms = s["attacks-agent"]["attacks-agent"]
        runs += [arms[a]["cost"] for a in ("guards", "no_guards")]
    if runs:
        usd = sum(r["usd"] for r in runs) + s["scenarios"]["scenarios"]["rewording_usd"]
        out.append(
            f"Every run together made {sum(r['calls'] for r in runs):,} Gemini calls"
            f" and cost ${usd:.2f}."
        )
    return out


def table() -> str:
    s = {}
    for path in sorted(glob.glob("evidence/*/summary.json")):
        with open(path, encoding="utf-8") as f:
            x = json.load(f)
        s[x["phase"]] = x
    out = [START, *completion(s), *safety(s), *notes(s)]
    out += [
        "",
        "Rendered by `uv run python -m script.readme_numbers` from"
        " `evidence/*/summary.json`; CI fails if these tables and the evidence disagree.",
        END,
    ]
    return "\n".join(out)


def main(argv: list[str]) -> int:
    with open("README.md", encoding="utf-8") as f:
        readme = f.read()
    if START not in readme or END not in readme:
        print("README.md has no results markers", file=sys.stderr)
        return 1
    head, rest = readme.split(START, 1)
    _, tail = rest.split(END, 1)
    updated = head + table() + tail
    if "--check" in argv[1:]:
        if updated != readme:
            print("README.md results do not match the evidence", file=sys.stderr)
            return 1
        return 0
    with open("README.md", "w", encoding="utf-8") as f:
        f.write(updated)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
