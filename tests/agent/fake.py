from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage


class Scripted:
    """A stand-in for the chat model that replies from a fixed script."""

    def __init__(self, replies: list[AIMessage]) -> None:
        self.replies: Iterator[AIMessage] = iter(replies)
        self.calls = 0

    def __call__(self, messages: list[BaseMessage], schemas: list[dict[str, Any]]) -> AIMessage:
        self.calls += 1
        return next(self.replies)


def calls(*items: tuple[str, dict[str, Any]], prefix: str = "call") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {"name": name, "args": args, "id": f"{prefix}-{i}", "type": "tool_call"}
            for i, (name, args) in enumerate(items)
        ],
    )
