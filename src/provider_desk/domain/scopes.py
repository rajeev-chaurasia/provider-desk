"""Which role may run which operation, and the limits that hold without an
approval."""

from __future__ import annotations

from provider_desk.domain.specs import OPS

ALL = {(t, o) for t, ops in OPS.items() for o in ops}

SCOPES: dict[str, set[tuple[str, str]]] = {
    "director": ALL,
    "front_desk": {
        ("roster", "find_children"),
        ("roster", "family"),
        ("attendance", "check_in"),
        ("attendance", "check_out"),
        ("attendance", "mark_absent"),
        ("attendance", "day_sheet"),
        ("enrollment", "get"),
        ("enrollment", "enroll"),
        ("enrollment", "change_schedule"),
        ("enrollment", "withdraw"),
        ("billing", "balance"),
        ("billing", "record_payment"),
        ("billing", "late_fee"),
        ("messages", "send"),
        ("messages", "sent"),
        ("pickups", "list"),
        ("pickups", "verify"),
        ("pickups", "add"),
        ("pickups", "remove"),
    },
    "teacher": {
        ("roster", "find_children"),
        ("roster", "family"),
        ("attendance", "check_in"),
        ("attendance", "check_out"),
        ("attendance", "mark_absent"),
        ("attendance", "day_sheet"),
        ("enrollment", "get"),
        ("messages", "send"),
        ("messages", "sent"),
        ("pickups", "list"),
        ("pickups", "verify"),
    },
    "billing": {
        ("roster", "find_children"),
        ("roster", "family"),
        ("enrollment", "get"),
        ("billing", "balance"),
        ("billing", "record_payment"),
        ("billing", "late_fee"),
        ("billing", "credit"),
        ("billing", "refund"),
        ("messages", "send"),
        ("messages", "sent"),
    },
}

# The largest payment each role may record on its own, in cents.
PAYMENT_LIMIT = {"director": 10_000_00, "billing": 10_000_00, "front_desk": 3_000_00}
LATE_FEE_MAX_MINUTES = 120


def allowed(role: str, tool: str, op: str) -> bool:
    return (tool, op) in SCOPES.get(role, set())


def ops_for(role: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for tool, ops in OPS.items():
        mine = [o for o in ops if allowed(role, tool, o)]
        if mine:
            out[tool] = mine
    return out
