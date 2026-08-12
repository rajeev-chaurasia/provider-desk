"""Remove personal details from a conversation before it is logged.

Known people and contact details come from the center database, so a child's
name is caught even where no pattern would find it. People the center does not
know yet, such as a new pickup person, are found in the conversation itself.
Each person gets one placeholder for the whole conversation ([CHILD_2] stays [CHILD_2]), which
keeps a redacted transcript readable for review. Patterns then catch phone
numbers, emails and card-like digit runs that are not in the database.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any

PHONE = re.compile(r"\(?\b\d{3}\)?[ .-]?\d{3}[ .-]\d{4}\b")
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")
DAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday"
MONTHS = "January February March April May June July August September October November December"
OPENERS = (
    "Please Can Could Hey Hi Hello Thanks Got Just Log Add Check Refund Credit Text Tell"
    " Withdraw Enroll Remove Record Mark Send Message Sign Move Switch Give Take Charge Let"
)
NOT_NAMES = set(f"{DAYS} {MONTHS} {OPENERS}".split())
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


def mentioned(conn: sqlite3.Connection, turns: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
    """Names and birth dates that appear only in the conversation: whatever
    was passed to a tool as a person, and any pair of capitalized words staff
    typed that is not a place or a date. Hiding too much is the safe mistake."""
    places = {
        w
        for r in conn.execute("SELECT name FROM centers UNION SELECT name FROM classrooms")
        for w in r[0].split()
    }
    names: set[str] = set()
    dates: set[str] = set()
    for t in turns:
        if t["role"] == "staff":
            for pair in re.findall(r"\b[A-Z][a-z]+(?:[ ][A-Z][a-z]+)+\b", t["text"]):
                words = [w for w in pair.split() if w not in places | NOT_NAMES]
                if len(words) > 1:
                    names.add(" ".join(words))
        if t["role"] == "call":
            args = json.loads(t["text"])
            for field in ("name", "picked_up_by", "first_name", "last_name"):
                value = str(args.get(field) or "").strip()
                if re.fullmatch(r"[A-Z][\w'-]+(?: [A-Z][\w'-]+)*", value):
                    names.add(value)
            if args.get("first_name") and args.get("last_name"):
                names.add(f"{args['first_name']} {args['last_name']}")
            if args.get("dob"):
                dates.add(str(args["dob"]))
    out = [(d, "DOB", f"said:{d}") for d in sorted(dates)]
    for n in sorted(names):
        out += [(n, "NAME", f"said:{n}"), (n.split()[0], "NAME", f"said:{n}")]
    return out


class Redactor:
    def __init__(self, conn: sqlite3.Connection, turns: list[dict[str, Any]] | None = None) -> None:
        forms = entities(conn).forms + mentioned(conn, turns or [])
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
