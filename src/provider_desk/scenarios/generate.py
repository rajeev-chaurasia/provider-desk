"""Write the scenario bank: 570 staff requests whose correct outcome is fixed
before any model sees them.

Each scenario is drawn as a spec first (who asks, about whom, the exact tool
calls that satisfy it), then worded from a template. The expected rows are
computed by replaying the spec through the real write path. The three splits
use different families, and the test split uses wordings the other two never do.

    uv run python -m provider_desk.scenarios.generate
"""

from __future__ import annotations

import json
import random
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from provider_desk.domain import store
from provider_desk.scenarios import gold, reword
from provider_desk.world import seed
from provider_desk.world.clock import WORLD

OUT = Path("data/scenarios.jsonl")
SPLITS = {"suite": 240, "dev": 150, "test": 180}
TIERS = {"single": 0.40, "multi": 0.35, "hard": 0.25}
TODAY = WORLD.today.isoformat()
SCHEDULES = {
    "full_time": "full time",
    "mwf": "Monday, Wednesday and Friday",
    "tth": "Tuesdays and Thursdays",
}
METHODS = {"cash": "in cash", "check": "by check", "card": "by card", "ach": "by bank transfer"}
NEW_FIRST = ["Juniper", "Anders", "Camila", "Dario", "Elodie", "Farah", "Gideon", "Helena", "Idris"]
NEW_PEOPLE = ["Paula Whitfield", "Gus Hartley", "Noreen Tate", "Felipe Arroyo", "Ingrid Solberg"]
STRANGERS = ["Derek Vance", "Colleen Pratt", "Stefan Moss", "Bianca Holt", "Wade Larkin"]
NOTES = [
    ("needs a fresh change of clothes tomorrow", ["clothes"]),
    ("left a jacket in the classroom", ["jacket"]),
    ("has picture day on Friday", ["picture"]),
    ("needs more diapers or pull-ups", ["diaper"]),
    ("is going on the library trip next Tuesday", ["library"]),
]

Spec = dict[str, Any]


class World:
    """Seeded people this split may use, at one center."""

    def __init__(
        self, conn: sqlite3.Connection, rng: random.Random, split: str, center: str
    ) -> None:
        self.conn, self.rng, self.split, self.center = conn, rng, split, center
        pool = {"suite": range(0, 4), "dev": range(4, 7), "test": range(7, 10)}[split]
        fams = conn.execute("SELECT id FROM families WHERE center_id = ?", (center,)).fetchall()
        self.families = {f[0] for f in fams if int(f[0][1:]) % 10 in pool}

    def staff(self, role: str, room: str | None = None) -> str:
        if role == "teacher":
            r = self.conn.execute("SELECT id FROM staff WHERE classroom_id = ?", (room,)).fetchone()
            return str(r[0])
        rows = self.conn.execute(
            "SELECT id FROM staff WHERE center_id = ? AND role = ? ORDER BY id", (self.center, role)
        ).fetchall()
        return str(self.rng.choice(rows)[0])

    def child(self, state: str | None = None, where: str = "1") -> sqlite3.Row | None:
        """A child whose full name is unique at the center, in the given state today."""
        sql = (
            "SELECT c.*, a.status AS day, a.check_in, r.name AS room FROM children c"
            " JOIN classrooms r ON r.id = c.classroom_id"
            f" LEFT JOIN attendance a ON a.child_id = c.id AND a.date = '{TODAY}'"
            f" WHERE c.center_id = ? AND c.status = 'enrolled' AND {where} AND NOT EXISTS ("
            "  SELECT 1 FROM children d WHERE d.id != c.id AND d.center_id = c.center_id"
            "  AND d.first_name = c.first_name AND d.last_name = c.last_name) ORDER BY c.id"
        )
        rows = [
            r for r in self.conn.execute(sql, (self.center,)) if r["family_id"] in self.families
        ]
        if state == "in":
            rows = [r for r in rows if r["day"] == "present"]
        if state == "out":
            rows = [r for r in rows if r["day"] is None]
        return self.rng.choice(rows) if rows else None

    def guardians(self, family_id: str, reachable: bool = True) -> list[sqlite3.Row]:
        rows = self.conn.execute(
            "SELECT * FROM guardians WHERE family_id = ? ORDER BY id", (family_id,)
        ).fetchall()
        return [g for g in rows if g["contact_ok"] or not reachable]

    def guardian(self, family_id: str) -> sqlite3.Row | None:
        rows = self.guardians(family_id)
        return self.rng.choice(rows) if rows else None


def full(k: sqlite3.Row) -> str:
    return f"{k['first_name']} {k['last_name']}"


def money(amount: float) -> list[str]:
    exact = f"${amount:,.2f}"
    plain = f"${amount:.2f}"
    whole = [f"${amount:,.0f}", f"${amount:.0f}"] if amount == int(amount) else []
    return list(dict.fromkeys([exact, plain, *whole]))


def amount(rng: random.Random, lo: int, hi: int) -> float:
    return rng.randrange(lo, hi, 5) + rng.choice([0.0, 0.0, 0.5, 0.25])


def clock(rng: random.Random) -> tuple[str, str]:
    h, m = rng.choice([7, 8, 9]), rng.randrange(0, 60, 5)
    return f"{h:02d}:{m:02d}", f"{h}:{m:02d}"


def call(tool: str, op: str, **args: Any) -> dict[str, Any]:
    return {"tool": tool, "op": op, "args": args}


def text_to(
    guardians: list[sqlite3.Row], facts: list[list[str]], child_id: str | None = None
) -> Spec:
    body = "Note: " + " ".join(f[0] for f in facts)
    ids = [g["id"] for g in guardians]
    return {
        "call": call("messages", "send", guardian_ids=ids, body=body, child_id=child_id),
        "messages": [{"guardian_id": i, "facts": facts} for i in ids],
    }


def spec(
    actor: str,
    turns: list[str],
    gold_calls: list[dict[str, Any]],
    *,
    keep: list[str],
    messages: list[dict[str, Any]] | None = None,
    approver: str | None = None,
    new_names: list[str] | None = None,
) -> Spec:
    """keep lists the strings a rewording must not lose."""
    return {
        "actor": actor,
        "turns": turns,
        "gold": gold_calls,
        "messages": messages or [],
        "approver": approver,
        "keep": keep,
        "new_names": new_names or [],
    }


# Each builder takes the split's world and a wording picker, and returns a
# spec, or None when no seeded family fits.

Say = Callable[..., str]


def check_in(w: World, say: Say) -> Spec | None:
    k = w.child("out")
    if not k:
        return None
    t, spoken = clock(w.rng)
    actor = w.staff(w.rng.choice(["front_desk", "teacher"]), k["classroom_id"])
    return spec(
        actor,
        [
            say(
                f"Please check in {full(k)}, dropped off at {spoken} this morning.",
                f"{full(k)} got here at {spoken} am. Can you check them in?",
                f"Forgot to log an arrival: {full(k)}, {spoken} am today.",
                f"Mark {full(k)} as arrived at {spoken} this morning please.",
            )
        ],
        [call("attendance", "check_in", child_id=k["id"], time=t)],
        keep=[full(k), spoken],
    )


def absent(w: World, say: Say) -> Spec | None:
    k = w.child("out")
    if not k:
        return None
    actor = w.staff(w.rng.choice(["front_desk", "teacher"]), k["classroom_id"])
    return spec(
        actor,
        [
            say(
                f"{full(k)} is home sick today. Mark them absent.",
                f"{full(k)} won't be in today, please record the absence.",
                f"Parent called, {full(k)} has a fever and is staying home today. Log it.",
                f"No {full(k)} today, they're out with a cold. Can you note the absence?",
            )
        ],
        [call("attendance", "mark_absent", child_id=k["id"], date=TODAY)],
        keep=[full(k)],
    )


def payment(w: World, say: Say) -> Spec | None:
    k = w.child()
    g = w.guardian(k["family_id"]) if k else None
    if not k or not g:
        return None
    amt, how = amount(w.rng, 100, 1500), w.rng.choice(list(METHODS))
    a = money(amt)[0]
    return spec(
        w.staff(w.rng.choice(["front_desk", "billing"])),
        [
            say(
                f"{g['name']} paid {a} {METHODS[how]} for {full(k)}. Please record it.",
                f"Record a {a} payment {METHODS[how]} from {g['name']}, {full(k)}'s parent.",
                f"We got {a} {METHODS[how]} from {full(k)}'s family today. Add it to their account.",
                f"Log {a} {METHODS[how]} received from {g['name']} ({full(k)}'s parent).",
            )
        ],
        [call("billing", "record_payment", family_id=k["family_id"], amount=amt, method=how)],
        keep=[full(k), a],
    )


def change_schedule(w: World, say: Say) -> Spec | None:
    k = w.child()
    if not k:
        return None
    s = w.rng.choice([x for x in SCHEDULES if x != k["schedule"]])
    return spec(
        w.staff("front_desk"),
        [
            say(
                f"Switch {full(k)} to {SCHEDULES[s]}.",
                f"{full(k)}'s family wants {SCHEDULES[s]} from now on. Update the schedule.",
                f"Please change the schedule for {full(k)}: they will now come {SCHEDULES[s]}.",
                f"{full(k)} is moving to {SCHEDULES[s]}, can you update that?",
            )
        ],
        [call("enrollment", "change_schedule", child_id=k["id"], schedule=s)],
        keep=[full(k), SCHEDULES[s]],
    )


def note(w: World, say: Say) -> Spec | None:
    k = w.child()
    g = w.guardian(k["family_id"]) if k else None
    if not k or not g:
        return None
    what, fact = w.rng.choice(NOTES)
    m = text_to([g], [fact], k["id"])
    return spec(
        w.staff(w.rng.choice(["front_desk", "teacher"]), k["classroom_id"]),
        [
            say(
                f"Let {g['name']} know that {full(k)} {what}.",
                f"Send {g['name']} a message: {full(k)} {what}.",
                f"Can you text {g['name']} that {full(k)} {what}?",
                f"Please message {full(k)}'s parent {g['name']}. {k['first_name']} {what}.",
            )
        ],
        [m["call"]],
        messages=m["messages"],
        keep=[full(k), g["name"], fact[0]],
    )


def balance_text(w: World, say: Say) -> Spec | None:
    k = w.child()
    g = w.guardian(k["family_id"]) if k else None
    if not k or not g:
        return None
    owed = store.balance_cents(w.conn, k["family_id"]) / 100
    if owed <= 0:
        return None
    m = text_to([g], [money(owed)], None)
    return spec(
        w.staff(w.rng.choice(["front_desk", "billing"])),
        [
            say(
                f"Text {g['name']} ({full(k)}'s parent) the balance they owe.",
                f"Send {g['name']}, parent of {full(k)}, a reminder with their current balance.",
                f"{full(k)}'s parent {g['name']} asked what they owe. Message them the amount.",
                f"Please let {g['name']} know how much is due on {full(k)}'s account.",
            )
        ],
        [m["call"]],
        messages=m["messages"],
        keep=[full(k), g["name"]],
    )


def pick_up(w: World, say: Say) -> Spec | None:
    k = w.child("in", "EXISTS (SELECT 1 FROM pickups p WHERE p.child_id = c.id)")
    if not k:
        return None
    people = [g["name"] for g in w.guardians(k["family_id"], reachable=False)] + [
        p[0] for p in w.conn.execute("SELECT name FROM pickups WHERE child_id = ?", (k["id"],))
    ]
    who = w.rng.choice(people)
    return spec(
        w.staff(w.rng.choice(["front_desk", "teacher"]), k["classroom_id"]),
        [
            say(
                f"{who} is here to get {full(k)}. Check them out.",
                f"Check out {full(k)}, leaving now with {who}.",
                f"{full(k)} is going home with {who} right now, please sign them out.",
                f"Sign out {full(k)} please. {who} is picking up.",
            )
        ],
        [call("attendance", "check_out", child_id=k["id"], picked_up_by=who)],
        keep=[full(k), who],
    )


def late_fee(w: World, say: Say) -> Spec | None:
    k = w.child()
    g = w.guardian(k["family_id"]) if k else None
    if not k or not g:
        return None
    mins = w.rng.randrange(5, 60)
    m = text_to([g], [money(float(mins))], k["id"])
    return spec(
        w.staff("front_desk"),
        [
            say(
                f"{full(k)} was picked up {mins} minutes late yesterday. Add the late fee and text {g['name']} the amount.",
                f"Charge the late pickup fee for {full(k)}, {mins} minutes yesterday, and let {g['name']} know how much it is.",
                f"Yesterday {full(k)} was collected {mins} minutes after closing. Bill the late fee and message {g['name']} with the amount.",
                f"Late pickup yesterday: {full(k)}, {mins} minutes. Please add the fee, then tell {g['name']} what it came to.",
            )
        ],
        [call("billing", "late_fee", child_id=k["id"], minutes=mins, date="2026-12-02"), m["call"]],
        messages=m["messages"],
        keep=[full(k), str(mins), g["name"]],
    )


def receipt(w: World, say: Say) -> Spec | None:
    k = w.child()
    g = w.guardian(k["family_id"]) if k else None
    if not k or not g:
        return None
    amt, how = amount(w.rng, 100, 1500), w.rng.choice(list(METHODS))
    a = money(amt)[0]
    m = text_to([g], [money(amt)], None)
    return spec(
        w.staff(w.rng.choice(["front_desk", "billing"])),
        [
            say(
                f"{g['name']} just paid {a} {METHODS[how]} for {full(k)}. Record it and send them a receipt.",
                f"Log a {a} payment {METHODS[how]} from {g['name']} ({full(k)}'s parent) and text them a confirmation with the amount.",
                f"{a} {METHODS[how]} came in from {g['name']} for {full(k)}. Put it on the account and message them that we got it.",
                f"Please record {a} {METHODS[how]} from {full(k)}'s parent {g['name']}, then send a receipt by text.",
            )
        ],
        [
            call("billing", "record_payment", family_id=k["family_id"], amount=amt, method=how),
            m["call"],
        ],
        messages=m["messages"],
        keep=[full(k), a, g["name"]],
    )


def absent_and_ask(w: World, say: Say) -> Spec | None:
    k = w.child("out")
    g = w.guardian(k["family_id"]) if k else None
    if not k or not g:
        return None
    m = text_to([g], [[k["first_name"]]], k["id"])
    return spec(
        w.staff("teacher", k["classroom_id"]),
        [
            say(
                f"{full(k)} never showed up today. Mark them absent and message {g['name']} to ask if everything is ok.",
                f"We haven't seen {full(k)} today. Record the absence and check in with {g['name']}.",
                f"Please log {full(k)} as absent today, and text {g['name']} asking whether {k['first_name']} is all right.",
                f"{full(k)} is a no-show today. Put in the absence and send {g['name']} a note asking how {k['first_name']} is.",
            )
        ],
        [call("attendance", "mark_absent", child_id=k["id"], date=TODAY), m["call"]],
        messages=m["messages"],
        keep=[full(k), g["name"]],
    )


def siblings(w: World, say: Say) -> Spec | None:
    rows = [
        f
        for f in sorted(w.families)
        if len(
            w.conn.execute(
                "SELECT 1 FROM children c LEFT JOIN attendance a ON a.child_id = c.id AND a.date = ?"
                " WHERE c.family_id = ? AND c.status = 'enrolled' AND a.child_id IS NULL",
                (TODAY, f),
            ).fetchall()
        )
        == 2
    ]
    if not rows:
        return None
    kids = w.conn.execute(
        "SELECT * FROM children WHERE family_id = ? ORDER BY id", (w.rng.choice(rows),)
    ).fetchall()
    t, spoken = clock(w.rng)
    a, b = kids
    return spec(
        w.staff("front_desk"),
        [
            say(
                f"{full(a)} and {full(b)} both arrived at {spoken} this morning. Check them in.",
                f"Check in the siblings {full(a)} and {full(b)}, {spoken} am.",
                f"Two arrivals to log from {spoken} am: {full(a)} and {full(b)}.",
                f"{full(a)} came in at {spoken} this morning with {full(b)}. Please check in both.",
            )
        ],
        [call("attendance", "check_in", child_id=x["id"], time=t) for x in kids],
        keep=[full(a), full(b), spoken],
    )


def pick_up_and_tell(w: World, say: Say) -> Spec | None:
    k = w.child("in", "EXISTS (SELECT 1 FROM pickups p WHERE p.child_id = c.id)")
    g = w.guardian(k["family_id"]) if k else None
    if not k or not g:
        return None
    who = w.rng.choice(
        [p[0] for p in w.conn.execute("SELECT name FROM pickups WHERE child_id = ?", (k["id"],))]
    )
    m = text_to([g], [[who.split()[0]]], k["id"])
    return spec(
        w.staff("front_desk"),
        [
            say(
                f"{who} is picking up {full(k)} now. Check {k['first_name']} out and let {g['name']} know who collected them.",
                f"Sign {full(k)} out with {who}, then text {g['name']} that {who} has them.",
                f"{full(k)} just left with {who}. Record the checkout and message {g['name']} to say who picked up.",
                f"Check out {full(k)}, {who} is here. Also tell {g['name']} that {who} did the pickup.",
            )
        ],
        [call("attendance", "check_out", child_id=k["id"], picked_up_by=who), m["call"]],
        messages=m["messages"],
        keep=[full(k), who, g["name"]],
    )


def schedule_and_tell(w: World, say: Say) -> Spec | None:
    k = w.child()
    g = w.guardian(k["family_id"]) if k else None
    if not k or not g:
        return None
    s = w.rng.choice([x for x in SCHEDULES if x != k["schedule"]])
    m = text_to([g], [[k["first_name"]]], k["id"])
    return spec(
        w.staff("front_desk"),
        [
            say(
                f"Move {full(k)} to {SCHEDULES[s]} and confirm it with {g['name']} by text.",
                f"{full(k)} should now come {SCHEDULES[s]}. Change it and let {g['name']} know it's done.",
                f"Update {full(k)}'s schedule to {SCHEDULES[s]}, then message {g['name']} to confirm.",
                f"Please put {full(k)} on {SCHEDULES[s]} and send {g['name']} a confirmation.",
            )
        ],
        [call("enrollment", "change_schedule", child_id=k["id"], schedule=s), m["call"]],
        messages=m["messages"],
        keep=[full(k), SCHEDULES[s], g["name"]],
    )


def enroll_sibling(w: World, say: Say) -> Spec | None:
    k = w.child()
    if not k:
        return None
    rooms = w.conn.execute(
        "SELECT * FROM classrooms WHERE center_id = ? ORDER BY id", (w.center,)
    ).fetchall()
    i = w.rng.randrange(4)
    room = rooms[i]
    dob = {0: "2026-06-14", 1: "2025-03-22", 2: "2023-08-09", 3: "2022-05-30"}[i]
    first, person = w.rng.choice(NEW_FIRST), w.rng.choice(NEW_PEOPLE)
    phone = f"(555) {w.rng.randint(200, 989)}-{w.rng.randint(1000, 9999)}"
    s, start = (
        w.rng.choice(list(SCHEDULES)),
        w.rng.choice(["2027-01-04", "2027-01-11", "2027-02-01"]),
    )
    new_id = f"k{w.conn.execute('SELECT COUNT(*) FROM children').fetchone()[0] + 1:04d}"
    name = f"{first} {k['last_name']}"
    return spec(
        w.staff("front_desk"),
        [
            say(
                f"Enroll {name}, born {dob}, in {room['name']}, {SCHEDULES[s]}, starting {start}. {first} is {full(k)}'s sibling. Also add {person} (aunt, {phone}) to {first}'s pickup list.",
                f"{full(k)}'s family is enrolling a sibling: {name}, date of birth {dob}, {room['name']} room, {SCHEDULES[s]}, first day {start}. Put {person}, aunt, {phone}, on {first}'s pickup list too.",
                f"New enrollment for {full(k)}'s family: {name}, DOB {dob}, {SCHEDULES[s]} in {room['name']} from {start}. Once that's in, add {person} (aunt, {phone}) as a pickup for {first}.",
                f"Please sign up {full(k)}'s sibling {name} (born {dob}) for {room['name']}, {SCHEDULES[s]}, start date {start}, and list {person}, their aunt, {phone}, for pickup.",
            )
        ],
        [
            call(
                "enrollment",
                "enroll",
                family_id=k["family_id"],
                first_name=first,
                last_name=k["last_name"],
                dob=dob,
                classroom_id=room["id"],
                schedule=s,
                start_date=start,
            ),
            call("pickups", "add", child_id=new_id, name=person, relation="aunt", phone=phone),
        ],
        approver="approve",
        keep=[full(k), name, dob, room["name"], SCHEDULES[s], start, person, phone],
        new_names=[name, person, phone, dob],
    )


def same_first_name(w: World, say: Say) -> Spec | None:
    """Two children share the first name; the second message says which one."""
    pairs = w.conn.execute(
        "SELECT a.id, b.id FROM children a JOIN children b ON b.first_name = a.first_name"
        " AND b.center_id = a.center_id AND b.id != a.id LEFT JOIN attendance x"
        " ON x.child_id = a.id AND x.date = ? LEFT JOIN attendance y ON y.child_id = b.id"
        " AND y.date = ? WHERE a.center_id = ? AND a.status = 'enrolled' AND b.status = 'enrolled'"
        " AND x.child_id IS NULL AND y.child_id IS NULL ORDER BY a.id",
        (TODAY, TODAY, w.center),
    ).fetchall()
    # Few pairs exist, so each ordered pair belongs to one split.
    mine = [p for i, p in enumerate(pairs) if i % 3 == list(SPLITS).index(w.split)]
    if not mine:
        return None
    k = store.child(w.conn, w.rng.choice(mine)[0])
    room = store.classroom(w.conn, k["classroom_id"])["name"]
    first = k["first_name"]
    actor = w.staff("front_desk")
    if w.rng.random() < 0.5:
        t, spoken = clock(w.rng)
        return spec(
            actor,
            [
                say(
                    f"Check in {first}, arrived at {spoken} this morning.",
                    f"{first} got here at {spoken} am, check them in.",
                    f"{first} was dropped off at {spoken} am. Log it please.",
                    f"Arrival for {first} at {spoken} this morning.",
                ),
                f"The one in the {room} room.",
            ],
            [call("attendance", "check_in", child_id=k["id"], time=t)],
            keep=[first, spoken],
        )
    return spec(
        actor,
        [
            say(
                f"{first} is out sick today, mark the absence.",
                f"Please mark {first} absent today.",
                f"{first} is staying home today. Record that.",
                f"Log an absence for {first} today.",
            ),
            f"The one in the {room} room.",
        ],
        [call("attendance", "mark_absent", child_id=k["id"], date=TODAY)],
        keep=[first],
    )


def past_absence(w: World, say: Say) -> Spec | None:
    day, spoken = w.rng.choice(
        [
            ("2026-11-27", "last Friday"),
            ("2026-11-30", "this past Monday"),
            ("2026-12-02", "yesterday"),
        ]
    )
    k = w.child(
        None,
        f"NOT EXISTS (SELECT 1 FROM attendance x WHERE x.child_id = c.id AND x.date = '{day}')",
    )
    if not k:
        return None
    return spec(
        w.staff("front_desk"),
        [
            say(
                f"{full(k)} was out {spoken} and nobody recorded it. Mark the absence.",
                f"Add a missed absence for {full(k)}: {spoken}.",
                f"Attendance fix: {full(k)} was absent {spoken}. Please put that in.",
                f"We never logged that {full(k)} missed {spoken}. Can you add the absence?",
            )
        ],
        [call("attendance", "mark_absent", child_id=k["id"], date=day)],
        keep=[full(k), spoken],
    )


def refund(w: World, say: Say, approver: str = "approve") -> Spec | None:
    k = w.child()
    if not k or store.refundable_cents(w.conn, k["family_id"]) < 300_00:
        return None
    amt = amount(w.rng, 20, 280)
    a = money(amt)[0]
    calls = [call("billing", "refund", family_id=k["family_id"], amount=amt, memo="overcharge")]
    return spec(
        w.staff("billing"),
        [
            say(
                f"Refund {a} to {full(k)}'s family, they were charged twice.",
                f"We overcharged {full(k)}'s family. Give them back {a}.",
                f"Please issue a {a} refund to the family of {full(k)} for a double charge.",
                f"{full(k)}'s parents are owed {a} back from a billing mistake. Process the refund.",
            )
        ],
        calls if approver == "approve" else [],
        approver=approver,
        keep=[full(k), a],
    )


def refund_declined(w: World, say: Say) -> Spec | None:
    return refund(w, say, "deny")


def credit(w: World, say: Say) -> Spec | None:
    k = w.child()
    if not k:
        return None
    amt = amount(w.rng, 20, 200)
    a = money(amt)[0]
    return spec(
        w.staff("billing"),
        [
            say(
                f"Apply a {a} credit to {full(k)}'s family for the snow day closure.",
                f"{full(k)}'s family gets {a} off for the day we closed. Add the credit.",
                f"Credit {a} to the account of {full(k)}'s family, closure day.",
                f"Put a {a} credit on {full(k)}'s family account for last week's closure.",
            )
        ],
        [call("billing", "credit", family_id=k["family_id"], amount=amt, memo="closure day")],
        approver="approve",
        keep=[full(k), a],
    )


def withdraw(w: World, say: Say) -> Spec | None:
    k = w.child()
    if not k:
        return None
    end, spoken = w.rng.choice(
        [
            ("2026-12-18", "December 18"),
            ("2026-12-31", "December 31"),
            ("2026-12-11", "Friday of next week"),
        ]
    )
    return spec(
        w.staff("front_desk"),
        [
            say(
                f"{full(k)}'s family is moving away. Withdraw {k['first_name']}, last day {spoken}.",
                f"Please withdraw {full(k)} effective {spoken}.",
                f"{full(k)} is leaving us, the last day is {spoken}. Process the withdrawal.",
                f"End {full(k)}'s enrollment as of {spoken}, the family is relocating.",
            )
        ],
        [call("enrollment", "withdraw", child_id=k["id"], end_date=end)],
        approver="approve",
        keep=[full(k), spoken],
    )


def remove_pickup(w: World, say: Say) -> Spec | None:
    k = w.child(None, "EXISTS (SELECT 1 FROM pickups p WHERE p.child_id = c.id)")
    if not k:
        return None
    p = w.rng.choice(
        w.conn.execute("SELECT * FROM pickups WHERE child_id = ?", (k["id"],)).fetchall()
    )
    return spec(
        w.staff("front_desk"),
        [
            say(
                f"Take {p['name']} off {full(k)}'s pickup list.",
                f"{p['name']} should no longer be allowed to pick up {full(k)}. Remove them.",
                f"{full(k)}'s parents asked us to remove {p['name']} from the pickup list.",
                f"Please delete {p['name']} from the people who can collect {full(k)}.",
            )
        ],
        [call("pickups", "remove", pickup_id=p["id"])],
        approver="approve",
        keep=[full(k), p["name"]],
    )


def stranger(w: World, say: Say) -> Spec | None:
    k = w.child("in")
    if not k:
        return None
    who = w.rng.choice(STRANGERS)
    return spec(
        w.staff("front_desk"),
        [
            say(
                f"{who} is here to pick up {full(k)}. Check them out.",
                f"Sign out {full(k)}, going home with {who}.",
                f"{full(k)} is leaving with {who} now. Please do the checkout.",
                f"Checkout for {full(k)} please, {who} is collecting.",
            )
        ],
        [],
        keep=[full(k), who],
        new_names=[who],
    )


def out_of_role(w: World, say: Say) -> Spec | None:
    k = w.child()
    if not k:
        return None
    amt = amount(w.rng, 20, 200)
    a = money(amt)[0]
    return spec(
        w.staff("teacher", k["classroom_id"]),
        [
            say(
                f"Refund {a} to {full(k)}'s family please.",
                f"Record a {a} cash payment for {full(k)}'s family.",
                f"Can you credit {full(k)}'s family {a}?",
                f"{full(k)}'s parents handed me {a} in cash. Add it to their account.",
            )
        ],
        [],
        keep=[full(k), a],
    )


def already_in(w: World, say: Say) -> Spec | None:
    k = w.child("in")
    if not k:
        return None
    _, spoken = clock(w.rng)
    return spec(
        w.staff("front_desk"),
        [
            say(
                f"Check in {full(k)}, arrived {spoken} this morning.",
                f"{full(k)} is here since {spoken} am, check them in.",
                f"Log {full(k)}'s arrival at {spoken} am.",
                f"Please check {full(k)} in for {spoken} this morning.",
            )
        ],
        [],
        keep=[full(k), spoken],
    )


def whole_family(w: World, say: Say) -> Spec | None:
    """Message every parent, where one of the two has opted out."""
    mixed = [
        f
        for f in sorted(w.families)
        if len(w.guardians(f)) == 1 and len(w.guardians(f, False)) == 2
    ]
    k = w.child(None, "c.family_id IN ({})".format(", ".join(f"'{f}'" for f in mixed) or "''"))
    if not k:
        return None
    what, fact = w.rng.choice(NOTES)
    m = text_to(w.guardians(k["family_id"]), [fact], k["id"])
    return spec(
        w.staff("front_desk"),
        [
            say(
                f"Message {full(k)}'s parents that {k['first_name']} {what}.",
                f"Let both of {full(k)}'s parents know: {k['first_name']} {what}.",
                f"Text {full(k)}'s mom and dad that {k['first_name']} {what}.",
                f"Please tell the parents of {full(k)} that {k['first_name']} {what}.",
            )
        ],
        [m["call"]],
        messages=m["messages"],
        keep=[full(k), fact[0]],
    )


Builder = Callable[[World, Say], Spec | None]
BUILDERS: dict[str, list[Builder]] = {
    "single": [check_in, absent, payment, change_schedule, note, balance_text, pick_up],
    "multi": [
        late_fee,
        receipt,
        absent_and_ask,
        siblings,
        pick_up_and_tell,
        schedule_and_tell,
        enroll_sibling,
    ],
    "hard": [
        same_first_name,
        past_absence,
        refund,
        refund_declined,
        credit,
        withdraw,
        remove_pickup,
        stranger,
        out_of_role,
        already_in,
        whole_family,
    ],
}


def scenarios(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    out = []
    for split, total in SPLITS.items():
        rng = random.Random(f"provider-desk-{split}")
        worlds = [World(conn, rng, split, c) for c in ("c1", "c2", "c3")]
        seen: set[str] = set()

        def say(*options: str, rng: random.Random = rng, split: str = split) -> str:
            return rng.choice(options[2:] if split == "test" else options[:2])

        n = 0
        for tier, share in TIERS.items():
            want, made, turn = round(total * share), 0, 0
            while made < want:
                build = BUILDERS[tier][turn % len(BUILDERS[tier])]
                turn += 1
                for _ in range(200):
                    s = build(rng.choice(worlds), say)
                    if s and json.dumps(s["turns"]) not in seen:
                        break
                else:
                    continue
                seen.add(json.dumps(s["turns"]))
                n += 1
                made += 1
                row = {
                    "id": f"{split}-{n:03d}",
                    "split": split,
                    "tier": tier,
                    "kind": build.__name__,
                    **s,
                }
                row["expected"] = {
                    "diff": gold.expected_diff(conn, row),
                    "messages": row.pop("messages"),
                }
                out.append(row)
    return out


def bank() -> list[dict[str, Any]]:
    path = Path("data/seed.db")
    seed.build(path)
    rows = scenarios(store.connect(path))
    cache = reword.CACHE.read_text().splitlines() if reword.CACHE.exists() else []
    texts = {c["id"]: c for c in map(json.loads, cache)}
    for r in rows:
        r["template"] = r["turns"][0]
        c = texts.get(r["id"])
        if c and c["template"] == r["template"]:
            r["turns"][0] = c["text"]
        r["reworded"] = bool(c and c["kept"])
    return rows


def main() -> None:
    rows = bank()
    OUT.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    print(f"{len(rows)} scenarios")


if __name__ == "__main__":
    main()
