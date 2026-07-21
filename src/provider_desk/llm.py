"""Gemini on Vertex AI, with every call's tokens counted into a cost.

Runs stop themselves past a spending cap, so the cost of a run is read from
the responses rather than estimated afterwards.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from typing import Any

PROJECT = os.environ.get("PROVIDER_DESK_PROJECT", "medi-agent-490106")
# Chat models answer only at the global location in this project.
LOCATION = "global"
CHAT_MODEL = "gemini-3.8-flash"
# USD per million tokens, Gemini 3.8 Flash standard tier through 2026-12-31.
PRICE_IN = 0.75
PRICE_OUT = 3.75


class OverBudget(RuntimeError):
    pass


@dataclass
class Meter:
    cap_usd: float = float("inf")
    tokens_in: int = 0
    tokens_out: int = 0
    calls: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def usd(self) -> float:
        return (self.tokens_in * PRICE_IN + self.tokens_out * PRICE_OUT) / 1e6

    def add(self, tokens_in: int, tokens_out: int) -> None:
        with self.lock:
            self.tokens_in += tokens_in
            self.tokens_out += tokens_out
            self.calls += 1
            if self.usd > self.cap_usd:
                raise OverBudget(f"spent ${self.usd:.2f}, over the ${self.cap_usd:.2f} cap")

    def add_usage(self, usage: Any) -> None:
        usage = usage or {"input_tokens": 0, "output_tokens": 0}
        details = usage.get("output_token_details") or {}
        reasoning = int(details.get("reasoning", 0)) if isinstance(details, dict) else 0
        self.add(int(usage["input_tokens"]), int(usage["output_tokens"]) + reasoning)

    def report(self) -> dict[str, Any]:
        return {
            "calls": self.calls,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "usd": round(self.usd, 4),
        }


def chat(temperature: float = 0.0) -> Any:
    from langchain_google_vertexai import ChatVertexAI

    return ChatVertexAI(
        model=CHAT_MODEL,
        project=PROJECT,
        location=LOCATION,
        temperature=temperature,
        max_retries=6,
        # A call that never returns otherwise stalls a whole run.
        timeout=120,
        thinking_budget=0,
    )
