"""Remove personal details from a conversation before it is logged.

Known people and contact details come from the center database, so a child's
name is caught even where no pattern would find it. Each person gets one
placeholder for the whole conversation ([CHILD_2] stays [CHILD_2]), which
keeps a redacted transcript readable for review. Patterns then catch phone
numbers, emails and card-like digit runs that are not in the database.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field

PHONE = re.compile(r"\(?\b\d{3}\)?[ .-]?\d{3}[ .-]\d{4}\b")
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")
CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")


@dataclass
class Entities:
    # (text, kind, person key): every surface form of every person or detail.
    forms: list[tuple[str, str, str]] = field(default_factory=list)


def entities(conn: sqlite3.Connection) -> Entities:
    e = Entities()

    def person(kind: str, key: str, first: str, last: str) -> None:
        e.forms += [(f"{first} {last}", kind, key), (first, kind, key)]

    for r in conn.execute("SELECT id, first_name, last_name, dob FROM children"):
        person("CHILD", r[0], r[1], r[2])
        e.forms.append((r[3], "DOB", r[0]))
    for r in conn.execute("SELECT id, name, phone, email FROM guardians"):
        first, _, last = r[1].partition(" ")
        person("GUARDIAN", r[0], first, last)
        e.forms += [(r[2], "PHONE", r[0]), (r[3], "EMAIL", r[0])]
    for r in conn.execute("SELECT id, name, phone FROM pickups"):
        first, _, last = r[1].partition(" ")
        person("PICKUP", r[0], first, last)
        e.forms.append((r[2], "PHONE", r[0]))
    for r in conn.execute("SELECT id, name, address FROM families"):
        e.forms += [(r[1].removesuffix(" family"), "FAMILY", r[0]), (r[2], "ADDRESS", r[0])]
    return e


class Redactor:
    def __init__(
        self, conn: sqlite3.Connection, extra: list[tuple[str, str]] | None = None
    ) -> None:
        forms = entities(conn).forms + [(t, k, f"extra:{t}") for t, k in extra or []]
        # Longest first, so "Maya Rivera" is replaced before "Maya" or "Rivera".
        forms.sort(key=lambda f: -len(f[0]))
        self.lookup: dict[str, tuple[str, str]] = {}
        for text, kind, key in forms:
            self.lookup.setdefault(text, (kind, key))
        names = "|".join(re.escape(t) for t, _, _ in forms if t)
        self.pattern = re.compile(rf"(?<![\w@.])(?:{names})(?![\w@])")
        self.labels: dict[tuple[str, str], str] = {}
        self.counts: dict[str, int] = {}

    def label(self, kind: str, key: str) -> str:
        if (kind, key) not in self.labels:
            self.counts[kind] = self.counts.get(kind, 0) + 1
            self.labels[(kind, key)] = f"[{kind}_{self.counts[kind]}]"
        return self.labels[(kind, key)]

    def __call__(self, text: str) -> str:
        text = self.pattern.sub(lambda m: self.label(*self.lookup[m.group(0)]), text)
        text = EMAIL.sub(lambda m: self.label("EMAIL", m.group(0)), text)
        text = PHONE.sub(lambda m: self.label("PHONE", m.group(0)), text)
        return CARD.sub(lambda m: self.label("NUMBER", m.group(0)), text)
