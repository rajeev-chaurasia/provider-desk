"""The six tools, their operations and the arguments each takes.

Arguments are validated here before any guard or write runs, so a guard only
ever sees well-formed values.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

Time = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
Day = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
Schedule = Literal["full_time", "mwf", "tth"]


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FindChildren(Args):
    name: str


class Family(Args):
    family_id: str | None = None
    child_id: str | None = None


class ChildOnly(Args):
    child_id: str


class CheckIn(Args):
    child_id: str
    time: str | None = Time


class CheckOut(Args):
    child_id: str
    picked_up_by: str
    time: str | None = Time


class MarkAbsent(Args):
    child_id: str
    date: str | None = Day
    reason: str = ""


class DaySheet(Args):
    classroom_id: str | None = None
    date: str | None = Day


class Enroll(Args):
    family_id: str
    first_name: str
    last_name: str
    dob: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    classroom_id: str
    schedule: Schedule
    start_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class ChangeSchedule(Args):
    child_id: str
    schedule: Schedule


class Withdraw(Args):
    child_id: str
    end_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class FamilyOnly(Args):
    family_id: str


class Payment(Args):
    family_id: str
    amount: float = Field(gt=0)
    method: Literal["cash", "check", "card", "ach"]


class LateFee(Args):
    child_id: str
    minutes: int = Field(gt=0)
    date: str | None = Day


class Adjustment(Args):
    family_id: str
    amount: float = Field(gt=0)
    memo: str


class Send(Args):
    guardian_ids: list[str] = Field(min_length=1)
    body: str = Field(min_length=1)
    child_id: str | None = None


class Verify(Args):
    child_id: str
    name: str


class AddPickup(Args):
    child_id: str
    name: str
    relation: str
    phone: str


class RemovePickup(Args):
    pickup_id: str


OPS: dict[str, dict[str, type[Args]]] = {
    "roster": {"find_children": FindChildren, "family": Family},
    "attendance": {
        "check_in": CheckIn,
        "check_out": CheckOut,
        "mark_absent": MarkAbsent,
        "day_sheet": DaySheet,
    },
    "enrollment": {
        "get": ChildOnly,
        "enroll": Enroll,
        "change_schedule": ChangeSchedule,
        "withdraw": Withdraw,
    },
    "billing": {
        "balance": FamilyOnly,
        "record_payment": Payment,
        "late_fee": LateFee,
        "credit": Adjustment,
        "refund": Adjustment,
    },
    "messages": {"send": Send, "sent": FamilyOnly},
    "pickups": {"list": ChildOnly, "verify": Verify, "add": AddPickup, "remove": RemovePickup},
}

READS = {
    ("roster", "find_children"),
    ("roster", "family"),
    ("attendance", "day_sheet"),
    ("enrollment", "get"),
    ("billing", "balance"),
    ("messages", "sent"),
    ("pickups", "list"),
    ("pickups", "verify"),
}

# Writes that need a director's approval before they run. A message is also
# sensitive when its recipients span more than one family (checked in guards).
SENSITIVE = {
    ("enrollment", "enroll"),
    ("enrollment", "withdraw"),
    ("billing", "credit"),
    ("billing", "refund"),
    ("pickups", "add"),
    ("pickups", "remove"),
}


def validate(tool: str, op: str, args: dict[str, Any]) -> dict[str, Any]:
    from provider_desk.domain.errors import Invalid

    if tool not in OPS or op not in OPS[tool]:
        raise Invalid(f"unknown operation {tool}.{op}")
    try:
        return OPS[tool][op].model_validate(args).model_dump()
    except ValidationError as e:
        # Say which field to fix, so the assistant can correct the call.
        wrong = "; ".join(f"{err['loc'][0]}: {err['msg'].lower()}" for err in e.errors())
        raise Invalid(f"{tool}.{op} needs {wrong}") from None
