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
}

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


def schemas(
    role: str, version: str, field_docs: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    docs = DOCS[version]
    out = []
    for tool, ops in scopes.ops_for(role).items():
        props: dict[str, Any] = {"op": {"type": "string", "enum": ops}}
        for op in ops:
            for name, f in OPS[tool][op].model_fields.items():
                if name in props:
                    continue
                s = field_schema(f.annotation)
                if field_docs and name in field_docs:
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
