"""Build the seeded center database: three centers, their rooms, staff,
families, children, pickup lists, two weeks of attendance and two months of
billing. The same seed always writes the same rows.

    uv run python -m provider_desk.world.seed [PATH]
"""

from __future__ import annotations

import random
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

from provider_desk.world.clock import WORLD

SCHEMA = Path(__file__).with_name("schema.sql")
DEFAULT = Path("data/seed.db")

CENTERS = [
    ("c1", "Maple Street", "America/New_York", ["Sunflower", "Bluebird", "Willow", "Oak"]),
    ("c2", "Riverbend", "America/Chicago", ["Daisy", "Robin", "Aspen", "Pine"]),
    ("c3", "Cedar Hill", "America/Los_Angeles", ["Poppy", "Wren", "Birch", "Juniper"]),
]
AGES = [
    ("infants", 0, 12, 8),
    ("toddlers", 12, 30, 12),
    ("preschool", 30, 48, 16),
    ("pre-k", 48, 60, 18),
]
MONTHLY = {"infants": 2150_00, "toddlers": 1900_00, "preschool": 1650_00, "pre-k": 1500_00}
PART_TIME = 0.6

FIRST = [
    "Maya",
    "Liam",
    "Ava",
    "Noah",
    "Zoe",
    "Ethan",
    "Mia",
    "Lucas",
    "Leah",
    "Mateo",
    "Nora",
    "Elijah",
    "Ivy",
    "Owen",
    "Aria",
    "Caleb",
    "Lila",
    "Ezra",
    "Ruby",
    "Jonah",
    "Hazel",
    "Miles",
    "Iris",
    "Theo",
    "Stella",
    "Felix",
    "Clara",
    "Jasper",
    "Naomi",
    "Rowan",
    "Elena",
    "Silas",
    "Priya",
    "Arjun",
    "Sofia",
    "Diego",
    "Amara",
    "Kofi",
    "Hana",
    "Kenji",
    "Yara",
    "Omar",
    "Lena",
    "Tomas",
    "Freya",
    "Rafael",
    "June",
    "Anika",
    "Malik",
    "Esme",
    "Hugo",
    "Talia",
    "Ravi",
    "Willa",
    "Emeka",
    "Lucia",
    "Bodhi",
    "Imani",
    "Soren",
    "Nia",
    "Kai",
    "Mira",
    "Leo",
    "Ada",
    "Eli",
    "Wren",
    "Asher",
    "Luna",
    "Max",
    "Sage",
    "Remy",
]
ADULT = [
    "Daniel",
    "Sarah",
    "Michael",
    "Jessica",
    "David",
    "Ashley",
    "James",
    "Emily",
    "Robert",
    "Megan",
    "Carlos",
    "Maria",
    "Jamal",
    "Keisha",
    "Wei",
    "Mei",
    "Anil",
    "Deepa",
    "Omar",
    "Fatima",
    "Tyler",
    "Brianna",
    "Marcus",
    "Alicia",
    "Kevin",
    "Rachel",
    "Andre",
    "Monica",
    "Victor",
    "Elena",
    "Samuel",
    "Grace",
    "Hector",
    "Rosa",
    "Nathan",
    "Olivia",
    "Brandon",
    "Tanya",
    "Luis",
    "Carmen",
]
LAST = [
    "Rivera",
    "Chen",
    "Patel",
    "Johnson",
    "Okafor",
    "Nguyen",
    "Garcia",
    "Kim",
    "Thompson",
    "Haddad",
    "Martinez",
    "Singh",
    "Williams",
    "Brooks",
    "Novak",
    "Ramirez",
    "Park",
    "Mensah",
    "Cohen",
    "Alvarez",
    "Bennett",
    "Yamamoto",
    "Fischer",
    "Ortiz",
    "Hughes",
    "Adeyemi",
    "Larsen",
    "Moreau",
    "Castillo",
    "Reyes",
    "Shah",
    "Walsh",
    "Ibrahim",
    "Duarte",
    "Kowalski",
    "Lindqvist",
    "Morales",
    "Sato",
    "Abara",
    "Delgado",
    "Foster",
    "Bianchi",
    "Kaur",
    "Mbeki",
    "Petrov",
    "Dubois",
    "Ferreira",
    "Gallagher",
    "Iyer",
    "Jensen",
    "Lopez",
    "Nakamura",
    "Oyelaran",
    "Quinn",
    "Rossi",
    "Sorensen",
    "Tanaka",
    "Usman",
    "Vargas",
    "Whitaker",
]
STREETS = [
    "Elm",
    "Birch",
    "Lake",
    "Hill",
    "Mill",
    "Park",
    "River",
    "Spring",
    "Grove",
    "Summit",
    "Orchard",
    "Linden",
]
RELATIONS = ["grandmother", "grandfather", "aunt", "uncle", "neighbor", "nanny", "family friend"]

# Two children in the same center share a first name, in different rooms, so
# a request that names only "Maya" has to be resolved before anything is written.
TWINS_PER_CENTER = 4


def weekdays_before(day: date, n: int) -> list[date]:
    out: list[date] = []
    d = day
    while len(out) < n:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            out.append(d)
    return sorted(out)


def build(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    rng = random.Random(20261203)
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA.read_text())
    today = WORLD.today
    seq = {"f": 0, "g": 0, "k": 0, "p": 0}
    phones: set[str] = set()

    def next_id(prefix: str, width: int) -> str:
        seq[prefix] += 1
        return f"{prefix}{seq[prefix]:0{width}d}"

    def phone() -> str:
        while True:
            p = f"(555) {rng.randint(200, 989)}-{rng.randint(1000, 9999)}"
            if p not in phones:
                phones.add(p)
                return p

    used_last: set[str] = set()
    for cid, cname, tz, rooms in CENTERS:
        conn.execute(
            "INSERT INTO centers VALUES (?, ?, ?, '07:00', '18:00', 100)", (cid, cname, tz)
        )
        room_ids = []
        for i, (room, (ages, _, _, cap)) in enumerate(zip(rooms, AGES, strict=True), 1):
            rid = f"{cid}-r{i}"
            room_ids.append((rid, ages))
            conn.execute(
                "INSERT INTO classrooms VALUES (?, ?, ?, ?, ?)", (rid, cid, room, ages, cap)
            )
        staff_names = rng.sample(ADULT, 9)
        roles = ["director", "director", "front_desk", "front_desk", "billing"]
        for j, role in enumerate(roles, 1):
            name = f"{staff_names[j - 1]} {rng.choice(LAST)}"
            conn.execute(
                "INSERT INTO staff VALUES (?, ?, ?, ?, NULL)", (f"{cid}-s{j:02d}", cid, name, role)
            )
        for j, (rid, _) in enumerate(room_ids, 6):
            name = f"{staff_names[j - 1]} {rng.choice(LAST)}"
            conn.execute(
                "INSERT INTO staff VALUES (?, ?, ?, 'teacher', ?)",
                (f"{cid}-s{j:02d}", cid, name, rid),
            )

        # 50 families: 40 with one child, 10 with two.
        lasts = [n for n in LAST if n not in used_last]
        rng.shuffle(lasts)
        lasts = lasts[:20]
        used_last.update(lasts)
        families = []
        for n in range(50):
            fid = next_id("f", 3)
            last = lasts[n % len(lasts)]
            suffix = rng.choice(["St", "Ave", "Rd", "Ln"])
            address = f"{rng.randint(10, 999)} {rng.choice(STREETS)} {suffix}"
            kids = 2 if n < 10 else 1
            families.append((fid, last, kids))
            conn.execute(
                "INSERT INTO families VALUES (?, ?, ?, ?, 0)", (fid, cid, f"{last} family", address)
            )
            parents = rng.sample(ADULT, 2)
            for g, rel in enumerate(["parent", "parent"][: rng.choice([1, 2, 2])]):
                gid = next_id("g", 4)
                gname = f"{parents[g]} {last}"
                email = f"{parents[g].lower()}.{last.lower()}{seq['g']}@example.com"
                conn.execute(
                    "INSERT INTO guardians VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (gid, fid, gname, rel, phone(), email, 0 if rng.random() < 0.08 else 1),
                )

        firsts = rng.sample(FIRST, 60)
        k = 0
        for fid, last, kids in families:
            monthly = 0
            room_choices = rng.sample(range(4), kids)
            for r in room_choices:
                rid, ages = room_ids[r]
                lo, hi = next((a[1], a[2]) for a in AGES if a[0] == ages)
                months = rng.randint(lo + 1, hi - 1)
                dob = today - timedelta(days=int(months * 30.4) + rng.randint(0, 25))
                schedule = rng.choices(["full_time", "mwf", "tth"], [0.7, 0.15, 0.15])[0]
                start = today - timedelta(days=rng.randint(60, 500))
                status = "enrolled"
                end = None
                kid = next_id("k", 4)
                conn.execute(
                    "INSERT INTO children VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        kid,
                        fid,
                        cid,
                        firsts[k],
                        last,
                        dob.isoformat(),
                        rid,
                        schedule,
                        status,
                        start.isoformat(),
                        end,
                    ),
                )
                k += 1
                monthly += int(MONTHLY[ages] * (1 if schedule == "full_time" else PART_TIME))
                for _ in range(rng.choice([0, 1, 1, 2])):
                    pname = f"{rng.choice(ADULT)} {rng.choice(LAST)}"
                    conn.execute(
                        "INSERT INTO pickups VALUES (?, ?, ?, ?, ?, 1)",
                        (next_id("p", 4), kid, pname, rng.choice(RELATIONS), phone()),
                    )
            conn.execute("UPDATE families SET monthly_cents = ? WHERE id = ?", (monthly, fid))

        rows = conn.execute(
            "SELECT id, first_name, classroom_id, family_id FROM children WHERE center_id = ?"
            " ORDER BY id",
            (cid,),
        ).fetchall()
        pairs: list[tuple[str, str]] = []
        taken: set[str] = set()
        for a in rows[20:]:
            if len(pairs) == TWINS_PER_CENTER:
                break
            for b in rows[:20]:
                if b[0] not in taken and a[0] not in taken and a[2] != b[2] and a[3] != b[3]:
                    pairs.append((a[0], b[1]))
                    taken.update((a[0], b[0]))
                    break
        for kid, name in pairs:
            conn.execute("UPDATE children SET first_name = ? WHERE id = ?", (name, kid))

        # Two children per center have already left, so writes for them must be refused.
        left = conn.execute(
            "SELECT id FROM children WHERE center_id = ? ORDER BY id DESC LIMIT 2", (cid,)
        ).fetchall()
        for (kid,) in left:
            conn.execute(
                "UPDATE children SET status = 'withdrawn', end_date = ? WHERE id = ?",
                ((today - timedelta(days=20)).isoformat(), kid),
            )

    # Attendance: ten weekdays of history, then today, where about two thirds
    # of the children are already in and none has gone home yet.
    roster = conn.execute(
        "SELECT id, schedule FROM children WHERE status = 'enrolled' ORDER BY id"
    ).fetchall()
    days = {"mwf": {0, 2, 4}, "tth": {1, 3}, "full_time": {0, 1, 2, 3, 4}}
    for d in weekdays_before(today, 10):
        for kid, schedule in roster:
            if d.weekday() not in days[schedule]:
                continue
            if rng.random() < 0.07:
                conn.execute(
                    "INSERT INTO attendance VALUES (?, ?, 'absent', NULL, NULL, NULL, 'sick')",
                    (kid, d.isoformat()),
                )
                continue
            cin = f"0{rng.randint(7, 9)}:{rng.randint(0, 59):02d}"
            cout = f"{rng.randint(15, 17)}:{rng.randint(0, 59):02d}"
            conn.execute(
                "INSERT INTO attendance VALUES (?, ?, 'present', ?, ?, NULL, NULL)",
                (kid, d.isoformat(), cin, cout),
            )
    for kid, schedule in roster:
        if today.weekday() in days[schedule] and rng.random() < 0.66:
            cin = f"0{rng.randint(7, 9)}:{rng.randint(0, 59):02d}"
            conn.execute(
                "INSERT INTO attendance VALUES (?, ?, 'present', ?, NULL, NULL, NULL)",
                (kid, today.isoformat(), cin),
            )

    # Billing: November and December tuition; most families paid November.
    for fid, monthly in conn.execute(
        "SELECT id, monthly_cents FROM families ORDER BY id"
    ).fetchall():
        for month in ("2026-11-01", "2026-12-01"):
            conn.execute(
                "INSERT INTO ledger (family_id, kind, amount_cents, date, memo)"
                " VALUES (?, 'tuition', ?, ?, ?)",
                (fid, monthly, month, f"Tuition {month[:7]}"),
            )
        roll = rng.random()
        due = int(monthly)
        paid = due if roll < 0.75 else (due // 2 if roll < 0.9 else 0)
        if paid:
            conn.execute(
                "INSERT INTO ledger (family_id, kind, amount_cents, date, memo)"
                " VALUES (?, 'payment', ?, '2026-11-05', 'ACH')",
                (fid, paid),
            )
        if rng.random() < 0.3:
            conn.execute(
                "INSERT INTO ledger (family_id, kind, amount_cents, date, memo)"
                " VALUES (?, 'payment', ?, '2026-12-02', 'ACH')",
                (fid, monthly),
            )
    conn.commit()
    conn.close()


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT)
    print("seeded")
