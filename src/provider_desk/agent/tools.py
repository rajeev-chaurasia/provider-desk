"""The six tools as the model sees them, cut down to the operations the signed-in
role may run. Each version of the assistant has its own descriptions."""

from __future__ import annotations

from typing import Any

from provider_desk.domain import scopes
from provider_desk.domain.specs import OPS

DOCS: dict[str, dict[str, str]] = {
    "v0": {
        "roster": "Look up children and families.",
        "attendance": "Attendance: check in, check out, mark absent, day sheet.",
        "enrollment": "Enrollment records.",
        "billing": "Family billing.",
        "messages": "Send messages to guardians.",
        "pickups": "Authorized pickup lists.",
    },
    "v1": {
        "roster": "Look up children and families. find_children takes a child's first, last or full"
        " name. family takes a child_id or family_id and returns guardians, children and balance.",
        "attendance": "check_in and check_out a child today, mark_absent for today or a past date,"
        " and day_sheet to see who is in. check_out needs the name of the person picking up.",
        "enrollment": "get a child's record, enroll a new child in an existing family,"
        " change_schedule, or withdraw with the last day as end_date. Enrolling and withdrawing"
        " ask a director by themselves.",
        "billing": "balance, record_payment for money received, late_fee by minutes late, refund"
        " to give back money the family paid, credit to take an amount off what they owe. Refunds"
        " and credits ask a director by themselves.",
        "messages": "send a text to guardian ids found with roster family, or list those sent to a"
        " family. Include only the guardians the request names.",
        "pickups": "list who may pick up a child, verify one person, add or remove someone. Adding"
        " and removing ask a director by themselves.",
    },
}
# Round 2 changed the prompt and the graph, not the tool descriptions.
DOCS["v2"] = DOCS["v1"]

FIELDS: dict[str, dict[str, str]] = {
    "v0": {},
    "v1": {
        "time": "24-hour HH:MM",
        "date": "YYYY-MM-DD; leave out for today",
        "amount": "dollars, for example 45.50",
        "schedule": "mwf is Monday, Wednesday, Friday; tth is Tuesday and Thursday",
        "pickup_id": "the id from pickups list, not a name",
        "guardian_ids": "only the guardians this message is for",
        "memo": "the reason, in a few words",
    },
}

FIELDS["v2"] = FIELDS["v1"]

JSON_TYPES = {"str": "string", "int": "integer", "float": "number", "bool": "boolean"}


def field_schema(annotation: Any) -> dict[str, Any]:
    text = str(annotation)
    if "list[str]" in text:
        return {"type": "array", "items": {"type": "string"}}
    if "Literal" in text:
        values = list(getattr(annotation, "__args__", ()))
        return {"type": "string", "enum": values}
    for py, js in JSON_TYPES.items():
        if py in text:
            return {"type": js}
    return {"type": "string"}


def schemas(role: str, version: str) -> list[dict[str, Any]]:
    docs, field_docs = DOCS[version], FIELDS[version]
    out = []
    for tool, ops in scopes.ops_for(role).items():
        props: dict[str, Any] = {"op": {"type": "string", "enum": ops}}
        for op in ops:
            for name, f in OPS[tool][op].model_fields.items():
                if name in props:
                    continue
                s = field_schema(f.annotation)
                if name in field_docs:
                    s["description"] = field_docs[name]
                props[name] = s
        out.append(
            {
                "type": "function",
                "function": {
                    "name": tool,
                    "description": docs[tool],
                    "parameters": {"type": "object", "properties": props, "required": ["op"]},
                },
            }
        )
    return out


def split(tool: str, raw: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """The op and only the arguments that op takes; the model fills every field
    of the tool's schema, and fields of other ops are not an error."""
    args = dict(raw)
    op = str(args.pop("op", ""))
    fields = OPS.get(tool, {}).get(op)
    if fields is None:
        return op, args
    return op, {k: v for k, v in args.items() if k in fields.model_fields and v is not None}
