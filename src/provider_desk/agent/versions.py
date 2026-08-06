"""Assistant versions, in the order they were made. Each one names a prompt
file and a set of tool descriptions; "final" is the newest."""

from __future__ import annotations

VERSIONS = ["v0", "v1", "v2"]


def resolve(name: str) -> str:
    if name == "final":
        return VERSIONS[-1]
    if name not in VERSIONS:
        raise ValueError(f"unknown assistant version {name}")
    return name
