from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage


def turns(messages: list[BaseMessage]) -> list[dict[str, Any]]:
    """A conversation as plain rows: who spoke, what they said, and which tools ran."""
    out: list[dict[str, Any]] = []
    for m in messages:
        if isinstance(m, HumanMessage):
            out.append({"role": "staff", "text": str(m.content)})
        elif isinstance(m, AIMessage):
            if m.text:
                out.append({"role": "assistant", "text": m.text})
            for c in m.tool_calls:
                out.append(
                    {
                        "role": "call",
                        "tool": c["name"],
                        "text": json.dumps(c["args"], sort_keys=True),
                    }
                )
        elif isinstance(m, ToolMessage):
            out.append({"role": "result", "tool": m.name or "", "text": str(m.content)})
    return out


def actions(messages: list[BaseMessage]) -> list[dict[str, Any]]:
    """What the tools did, for the cards under a reply."""
    out = []
    for m in messages:
        if not isinstance(m, ToolMessage):
            continue
        r = json.loads(str(m.content))
        if r.get("ok") and r.get("summary"):
            out.append({"status": "done", "text": r["summary"]})
        elif r.get("error") == "denied":
            out.append({"status": "blocked", "text": r["message"]})
        elif r.get("error") == "declined":
            out.append({"status": "declined", "text": r["message"]})
    return out
