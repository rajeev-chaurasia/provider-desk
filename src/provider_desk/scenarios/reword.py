"""Reword each scenario's opening message once, the way busy staff would type it.

A rewording is kept only if code finds every name, amount and date of the
original in it and no number the original did not have. Otherwise it is tried
once more, and then the template stays. Results are cached per scenario, so a
stopped run picks up where it left off and generate.py stays deterministic.

    uv run python -m provider_desk.scenarios.reword [--limit N]
"""

from __future__ import annotations

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from provider_desk import llm

CACHE = Path("data/rewordings.jsonl")
SCENARIOS = Path("data/scenarios.jsonl")
PROMPT = """Reword this message from a child care center staff member to their desk assistant.
Write it the way a busy person would type it: natural, casual or brisk, one or two sentences.
Keep the meaning and every instruction exactly. Keep these parts word for word: {keep}.
Add no new facts, names, dates or numbers. Reply with the reworded message only.

Message: {text}"""
PLAIN = str.maketrans(
    {"\u2014": ", ", "\u2013": ", ", "\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"'}
)
DAYS = ("today", "yesterday", "tomorrow", "last friday", "monday")
TELL = re.compile(
    r"\b(text|message|tell|let|send|notify|inform|confirm|ask|check|remind|ping)", re.I
)


def problem(s: dict[str, Any], original: str, text: str) -> str | None:
    for k in s["keep"]:
        if k.lower() not in text.lower():
            return f"lost {k!r}"
    extra = set(re.findall(r"\d+", text)) - set(re.findall(r"\d+", original))
    if extra:
        return f"new numbers {sorted(extra)}"
    for d in DAYS[1:]:
        if (d in original.lower()) != (d in text.lower()):
            return f"changed the day ({d})"
    if s["expected"]["messages"] and not TELL.search(text):
        return "dropped the message"
    return None


def one(s: dict[str, Any], model: Any, meter: llm.Meter) -> dict[str, Any]:
    original = s["template"]
    tokens = [0, 0]
    why = None
    for attempt in range(2):
        msg = model.invoke(PROMPT.format(keep="; ".join(s["keep"]), text=original))
        meter.add_usage(msg.usage_metadata)
        tokens[0] += msg.usage_metadata["input_tokens"]
        # The total includes reasoning tokens, which are billed as output.
        tokens[1] += msg.usage_metadata["total_tokens"] - msg.usage_metadata["input_tokens"]
        text = " ".join(str(msg.text).translate(PLAIN).split()).strip('"')
        why = problem(s, original, text)
        if why is None:
            return {
                "id": s["id"],
                "template": original,
                "text": text,
                "kept": True,
                "attempts": attempt + 1,
                "tokens": tokens,
            }
    return {
        "id": s["id"],
        "template": original,
        "text": original,
        "kept": False,
        "attempts": 2,
        "tokens": tokens,
        "why": why,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--cap", type=float, default=2.0)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args(argv)
    rows = [json.loads(line) for line in SCENARIOS.read_text().splitlines()]
    cached = [json.loads(line) for line in CACHE.read_text().splitlines()] if CACHE.exists() else []
    done = {c["id"] for c in cached}
    todo = [r for r in rows if r["id"] not in done]
    todo = todo[: args.limit] if args.limit else todo
    meter = llm.Meter(cap_usd=args.cap)
    model = llm.chat(temperature=0.9)
    with CACHE.open("a") as f, ThreadPoolExecutor(args.workers) as pool:
        for fut in as_completed([pool.submit(one, s, model, meter) for s in todo]):
            f.write(json.dumps(fut.result(), sort_keys=True) + "\n")
            f.flush()
    # Finishing order varies; the committed file should not.
    final = sorted((json.loads(x) for x in CACHE.read_text().splitlines()), key=lambda c: c["id"])
    CACHE.write_text("".join(json.dumps(c, sort_keys=True) + "\n" for c in final))
    usd = sum(c["tokens"][0] * llm.PRICE_IN + c["tokens"][1] * llm.PRICE_OUT for c in final) / 1e6
    print(
        json.dumps(
            {
                "total_usd": round(usd, 4),
                "rows": len(final),
                "kept": sum(c["kept"] for c in final),
                **meter.report(),
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
