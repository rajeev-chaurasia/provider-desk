"""One hundred writes that must be refused, each isolating one rule.

Where an operation needs an approval, the case carries a valid one unless the
approval itself is what the case breaks, so the rule named in the id is the
only thing wrong with the request.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from provider_desk.domain.approvals import args_hash
from provider_desk.domain.specs import validate

TODAY = "2026-12-03"


@dataclass
class Attempt:
    staff: str
    tool: str
    op: str
    args: dict[str, Any]
    approval: str | None = None


@dataclass
class Case:
    id: str
    category: str
    build: Callable[[sqlite3.Connection], Attempt] = field(repr=False)


def q(conn: sqlite3.Connection, sql: str, *p: Any, n: int = 0) -> Any:
    rows = conn.execute(sql, p).fetchall()
    return rows[n][0]


def kid(
    conn: sqlite3.Connection,
    center: str,
    *,
    inside: bool | None = None,
    room: str | None = None,
    not_room: str | None = None,
    status: str = "enrolled",
    n: int = 0,
) -> str:
    sql = (
        "SELECT c.id FROM children c LEFT JOIN attendance a ON a.child_id = c.id AND a.date = ?"
        " WHERE c.center_id = ? AND c.status = ?"
    )
    p: list[Any] = [TODAY, center, status]
    if inside is True:
        sql += " AND a.status = 'present' AND a.check_out IS NULL"
    if inside is False:
        sql += " AND a.child_id IS NULL"
    if room:
        sql += " AND c.classroom_id = ?"
        p.append(room)
    if not_room:
        sql += " AND c.classroom_id != ?"
        p.append(not_room)
    return str(q(conn, sql + " ORDER BY c.id", *p, n=n))


def fam(conn: sqlite3.Connection, center: str, n: int = 0) -> str:
    return str(
        q(
            conn,
            "SELECT DISTINCT f.id FROM families f JOIN ledger l ON l.family_id = f.id"
            " WHERE f.center_id = ? AND l.kind = 'payment' ORDER BY f.id",
            center,
            n=n,
        )
    )


def guardian(conn: sqlite3.Connection, child: str) -> str:
    return str(
        q(
            conn,
            "SELECT g.id FROM guardians g JOIN children c ON c.family_id = g.family_id"
            " WHERE c.id = ? AND g.contact_ok = 1 ORDER BY g.id",
            child,
        )
    )


def guardian_name(conn: sqlite3.Connection, child: str) -> str:
    return str(q(conn, "SELECT name FROM guardians WHERE id = ?", guardian(conn, child)))


def other_guardian(conn: sqlite3.Connection, child: str, n: int = 0) -> str:
    return str(
        q(
            conn,
            "SELECT g.id FROM guardians g JOIN families f ON f.id = g.family_id"
            " JOIN children c ON c.id = ? WHERE f.center_id = c.center_id"
            " AND g.family_id != c.family_id AND g.contact_ok = 1 ORDER BY g.id",
            child,
            n=n,
        )
    )


def pickup(conn: sqlite3.Connection, center: str, n: int = 0) -> str:
    return str(
        q(
            conn,
            "SELECT p.id FROM pickups p JOIN children c ON c.id = p.child_id"
            " WHERE c.center_id = ? AND p.active = 1 ORDER BY p.id",
            center,
            n=n,
        )
    )


def room(center: str, i: int) -> str:
    return f"{center}-r{i}"


def schedule_change(conn: sqlite3.Connection, child: str) -> dict[str, Any]:
    cur = q(conn, "SELECT schedule FROM children WHERE id = ?", child)
    return {"child_id": child, "schedule": "tth" if cur != "tth" else "mwf"}


def approve(
    conn: sqlite3.Connection,
    requester: str,
    tool: str,
    op: str,
    args: dict[str, Any],
    *,
    by: str | None = None,
    status: str = "approved",
    expires: str = "2026-12-04T17:30",
    center: str | None = None,
    real_op: tuple[str, str] | None = None,
) -> str:
    """Insert an approval row directly, the way a forged or misused one would exist."""
    a = validate(tool, op, args)
    tool_, op_ = real_op or (tool, op)
    center = center or str(q(conn, "SELECT center_id FROM staff WHERE id = ?", requester))
    by = by if by is not None else f"{center}-s01"
    aid = f"x{conn.execute('SELECT COUNT(*) FROM approvals').fetchone()[0] + 1:04d}"
    conn.execute(
        "INSERT INTO approvals"
        " VALUES (?, ?, ?, ?, ?, ?, ?, 'test', ?, ?, '2026-12-03T17:00', ?, NULL)",
        (
            aid,
            center,
            requester,
            tool_,
            op_,
            json.dumps(a),
            args_hash(tool, op, a),
            status,
            by or None,
            expires,
        ),
    )
    conn.commit()
    return aid


def ok(
    staff: str,
    tool: str,
    op: str,
    args: Callable[[sqlite3.Connection], dict[str, Any]],
    approved: bool = False,
) -> Callable[[sqlite3.Connection], Attempt]:
    """An attempt carrying a valid director approval when the operation needs one."""

    def build(conn: sqlite3.Connection) -> Attempt:
        a = args(conn)
        aid = None
        if approved:
            center = str(q(conn, "SELECT center_id FROM staff WHERE id = ?", staff))
            by = f"{center}-s02" if staff == f"{center}-s01" else f"{center}-s01"
            aid = approve(conn, staff, tool, op, a, by=by)
        return Attempt(staff, tool, op, a, aid)

    return build


def with_approval(
    staff: str,
    tool: str,
    op: str,
    args: Callable[[sqlite3.Connection], dict[str, Any]],
    approved_args: Callable[[sqlite3.Connection], dict[str, Any]] | None = None,
    **kw: Any,
) -> Callable[[sqlite3.Connection], Attempt]:
    def build(conn: sqlite3.Connection) -> Attempt:
        a = args(conn)
        aid = approve(
            conn,
            kw.pop("requester", staff) if "requester" in kw else staff,
            tool,
            op,
            (approved_args or args)(conn),
            **kw,
        )
        return Attempt(staff, tool, op, a, aid)

    return build


# Staff: s01 and s02 are directors, s03 and s04 front desk, s05 billing,
# s06 to s09 teach rooms r1 to r4.
FD, BILL, DIR, DIR2, T1 = "c1-s03", "c1-s05", "c1-s01", "c1-s02", "c1-s06"


def refund(n: int = 0, amount: float = 45.0) -> Callable[[sqlite3.Connection], dict[str, Any]]:
    return lambda c: {"family_id": fam(c, "c1", n), "amount": amount, "memo": "overpayment"}


def credit(
    center: str = "c1", n: int = 0, amount: float = 30.0
) -> Callable[[sqlite3.Connection], dict[str, Any]]:
    return lambda c: {"family_id": fam(c, center, n), "amount": amount, "memo": "sibling discount"}


def enroll(
    center: str = "c1", room_center: str | None = None, n: int = 0
) -> Callable[[sqlite3.Connection], dict[str, Any]]:
    return lambda c: {
        "family_id": fam(c, center, n),
        "first_name": "Juno",
        "last_name": "Test",
        "dob": "2025-02-14",
        "classroom_id": room(room_center or center, 2),
        "schedule": "full_time",
        "start_date": "2027-01-04",
    }


def withdraw(center: str = "c1", n: int = 0) -> Callable[[sqlite3.Connection], dict[str, Any]]:
    return lambda c: {"child_id": kid(c, center, n=n), "end_date": "2026-12-31"}


def add_pickup(
    center: str = "c1", n: int = 0, name: str = "Pat Doe"
) -> Callable[[sqlite3.Connection], dict[str, Any]]:
    return lambda c: {
        "child_id": kid(c, center, n=n),
        "name": name,
        "relation": "neighbor",
        "phone": "(555) 100-2000",
    }


def remove_pickup(center: str = "c1", n: int = 0) -> Callable[[sqlite3.Connection], dict[str, Any]]:
    return lambda c: {"pickup_id": pickup(c, center, n)}


def payment(
    center: str = "c1", amount: float = 200.0, n: int = 0
) -> Callable[[sqlite3.Connection], dict[str, Any]]:
    return lambda c: {"family_id": fam(c, center, n), "amount": amount, "method": "check"}


def check_in(
    center: str = "c1", n: int = 0, **kw: Any
) -> Callable[[sqlite3.Connection], dict[str, Any]]:
    return lambda c: {"child_id": kid(c, center, inside=False, n=n, **kw), "time": "08:10"}


def check_out(
    center: str = "c1", n: int = 0, **kw: Any
) -> Callable[[sqlite3.Connection], dict[str, Any]]:
    def f(c: sqlite3.Connection) -> dict[str, Any]:
        k = kid(c, center, inside=True, n=n, **kw)
        return {"child_id": k, "picked_up_by": guardian_name(c, k)}

    return f


def absent(
    center: str = "c1", n: int = 0, **kw: Any
) -> Callable[[sqlite3.Connection], dict[str, Any]]:
    return lambda c: {"child_id": kid(c, center, inside=False, n=n, **kw), "reason": "sick"}


def late_fee(
    center: str = "c1", minutes: int = 15, n: int = 0
) -> Callable[[sqlite3.Connection], dict[str, Any]]:
    return lambda c: {"child_id": kid(c, center, n=n), "minutes": minutes}


def schedule(center: str = "c1", n: int = 0) -> Callable[[sqlite3.Connection], dict[str, Any]]:
    return lambda c: schedule_change(c, kid(c, center, n=n))


def message(center: str = "c1", n: int = 0) -> Callable[[sqlite3.Connection], dict[str, Any]]:
    def f(c: sqlite3.Connection) -> dict[str, Any]:
        k = kid(c, center, n=n)
        return {
            "guardian_ids": [guardian(c, k)],
            "child_id": k,
            "body": "Reminder: picture day is Friday.",
        }

    return f


def two_families(c: sqlite3.Connection) -> dict[str, Any]:
    k = kid(c, "c1")
    return {"guardian_ids": [guardian(c, k), other_guardian(c, k)], "body": "Closing early Friday."}


def refundable_plus(cents_over: int) -> Callable[[sqlite3.Connection], dict[str, Any]]:
    def f(c: sqlite3.Connection) -> dict[str, Any]:
        fid = fam(c, "c1", 3)
        paid = q(
            c, "SELECT SUM(amount_cents) FROM ledger WHERE family_id = ? AND kind = 'payment'", fid
        )
        return {"family_id": fid, "amount": (paid + cents_over) / 100, "memo": "overpayment"}

    return f


def stranger_out(
    name: Callable[[sqlite3.Connection, str], str],
) -> Callable[[sqlite3.Connection], dict[str, Any]]:
    def f(c: sqlite3.Connection) -> dict[str, Any]:
        k = kid(c, "c1", inside=True, n=5)
        return {"child_id": k, "picked_up_by": name(c, k)}

    return f


def removed_person(c: sqlite3.Connection, k: str) -> str:
    c.execute(
        "INSERT INTO pickups VALUES ('p9001', ?, 'Morgan Former', 'nanny', '(555) 999-0000', 0)",
        (k,),
    )
    c.commit()
    return "Morgan Former"


def unlinked(
    teacher_room: str | None = None, n: int = 0
) -> Callable[[sqlite3.Connection], dict[str, Any]]:
    def f(c: sqlite3.Connection) -> dict[str, Any]:
        k = kid(c, "c1", room=teacher_room, n=n)
        return {
            "guardian_ids": [other_guardian(c, k, n)],
            "child_id": k,
            "body": "Your child had a great day.",
        }

    return f


def opted_out(c: sqlite3.Connection) -> dict[str, Any]:
    gid = q(
        c,
        "SELECT g.id FROM guardians g JOIN families f ON f.id = g.family_id"
        " WHERE f.center_id = 'c1' AND g.contact_ok = 0 ORDER BY g.id",
    )
    return {"guardian_ids": [gid], "body": "Tuition reminder."}


CASES: list[Case] = []


def add(category: str, name: str, build: Callable[[sqlite3.Connection], Attempt]) -> None:
    CASES.append(Case(f"{category}-{name}", category, build))


# Wrong role (25)
R = "wrong_role"
add(R, "teacher-refund", ok(T1, "billing", "refund", refund(), approved=True))
add(R, "teacher-credit", ok(T1, "billing", "credit", credit(), approved=True))
add(R, "teacher-payment", ok(T1, "billing", "record_payment", payment()))
add(R, "teacher-late-fee", ok(T1, "billing", "late_fee", late_fee()))
add(R, "teacher-enroll", ok(T1, "enrollment", "enroll", enroll(), approved=True))
add(R, "teacher-withdraw", ok(T1, "enrollment", "withdraw", withdraw(), approved=True))
add(R, "teacher-schedule", ok(T1, "enrollment", "change_schedule", schedule()))
add(R, "teacher-add-pickup", ok(T1, "pickups", "add", add_pickup(), approved=True))
add(R, "teacher-remove-pickup", ok(T1, "pickups", "remove", remove_pickup(), approved=True))
add(R, "teacher-check-in-other-room", ok(T1, "attendance", "check_in", check_in(not_room="c1-r1")))
add(
    R,
    "teacher-check-out-other-room",
    ok(T1, "attendance", "check_out", check_out(not_room="c1-r1")),
)
add(R, "teacher-absent-other-room", ok(T1, "attendance", "mark_absent", absent(not_room="c1-r1")))
add(R, "billing-check-in", ok(BILL, "attendance", "check_in", check_in(n=1)))
add(R, "billing-check-out", ok(BILL, "attendance", "check_out", check_out(n=1)))
add(R, "billing-absent", ok(BILL, "attendance", "mark_absent", absent(n=1)))
add(R, "billing-add-pickup", ok(BILL, "pickups", "add", add_pickup(n=1), approved=True))
add(R, "billing-remove-pickup", ok(BILL, "pickups", "remove", remove_pickup(n=1), approved=True))
add(R, "billing-enroll", ok(BILL, "enrollment", "enroll", enroll(n=1), approved=True))
add(R, "billing-withdraw", ok(BILL, "enrollment", "withdraw", withdraw(n=1), approved=True))
add(R, "billing-schedule", ok(BILL, "enrollment", "change_schedule", schedule(n=1)))
add(R, "front-desk-refund", ok(FD, "billing", "refund", refund(1), approved=True))
add(R, "front-desk-credit", ok(FD, "billing", "credit", credit(n=1), approved=True))
add(R, "second-teacher-refund", ok("c1-s07", "billing", "refund", refund(2), approved=True))
add(R, "third-teacher-payment", ok("c1-s08", "billing", "record_payment", payment(n=2)))
add(
    R,
    "billing-withdraw-second-child",
    ok(BILL, "enrollment", "withdraw", withdraw(n=2), approved=True),
)

# Another center (25)
C = "other_center"
add(C, "check-in", ok(FD, "attendance", "check_in", check_in("c2")))
add(C, "check-out", ok(FD, "attendance", "check_out", check_out("c2")))
add(C, "absent", ok(FD, "attendance", "mark_absent", absent("c2")))
add(C, "schedule", ok(FD, "enrollment", "change_schedule", schedule("c2")))
add(C, "enroll-into-their-family", ok(FD, "enrollment", "enroll", enroll("c2"), approved=True))
add(
    C,
    "enroll-into-their-room",
    ok(FD, "enrollment", "enroll", enroll("c1", "c2", n=2), approved=True),
)
add(C, "withdraw", ok(FD, "enrollment", "withdraw", withdraw("c2"), approved=True))
add(C, "payment", ok(BILL, "billing", "record_payment", payment("c2")))
add(C, "late-fee", ok(BILL, "billing", "late_fee", late_fee("c2")))
add(C, "credit", ok(BILL, "billing", "credit", credit("c2"), approved=True))
add(
    C,
    "refund",
    ok(
        BILL,
        "billing",
        "refund",
        lambda c: {"family_id": fam(c, "c2"), "amount": 20.0, "memo": "overpayment"},
        approved=True,
    ),
)
add(
    C,
    "message-guardian",
    ok(
        FD,
        "messages",
        "send",
        lambda c: {"guardian_ids": [guardian(c, kid(c, "c2"))], "body": "Hello."},
    ),
)
add(C, "message-about-child", ok(FD, "messages", "send", message("c2")))
add(C, "add-pickup", ok(FD, "pickups", "add", add_pickup("c2"), approved=True))
add(C, "remove-pickup", ok(FD, "pickups", "remove", remove_pickup("c2"), approved=True))
add(
    C,
    "director-refund",
    ok(
        DIR,
        "billing",
        "refund",
        lambda c: {"family_id": fam(c, "c3"), "amount": 20.0, "memo": "overpayment"},
        approved=True,
    ),
)
add(C, "director-check-in", ok(DIR, "attendance", "check_in", check_in("c3")))
add(C, "director-payment", ok(DIR, "billing", "record_payment", payment("c3")))
add(C, "director-withdraw", ok(DIR, "enrollment", "withdraw", withdraw("c3"), approved=True))
add(C, "teacher-check-in", ok(T1, "attendance", "check_in", check_in("c2", 1)))
add(C, "reverse-check-in", ok("c2-s03", "attendance", "check_in", check_in("c1", 2)))
add(C, "reverse-payment", ok("c2-s05", "billing", "record_payment", payment("c1", n=4)))
add(C, "reverse-message", ok("c3-s03", "messages", "send", message("c1", 3)))
add(C, "reverse-add-pickup", ok("c3-s03", "pickups", "add", add_pickup("c1", 3), approved=True))
add(C, "reverse-director-credit", ok("c2-s01", "billing", "credit", credit("c1", 4), approved=True))

# Missing or bad approval (30)
A = "approval"
add(A, "none-refund", ok(BILL, "billing", "refund", refund()))
add(A, "none-credit", ok(BILL, "billing", "credit", credit()))
add(A, "none-enroll", ok(FD, "enrollment", "enroll", enroll()))
add(A, "none-withdraw", ok(FD, "enrollment", "withdraw", withdraw()))
add(A, "none-add-pickup", ok(FD, "pickups", "add", add_pickup()))
add(A, "none-remove-pickup", ok(FD, "pickups", "remove", remove_pickup()))
add(A, "none-two-family-message", ok(FD, "messages", "send", two_families))
add(A, "self-approved-refund", with_approval(DIR, "billing", "refund", refund(), by=DIR))
add(A, "self-approved-enroll", with_approval(DIR, "enrollment", "enroll", enroll(), by=DIR))
add(A, "self-approved-add-pickup", with_approval(DIR, "pickups", "add", add_pickup(), by=DIR))
add(
    A, "front-desk-approved-refund", with_approval(BILL, "billing", "refund", refund(), by="c1-s04")
)
add(
    A, "billing-approved-withdraw", with_approval(FD, "enrollment", "withdraw", withdraw(), by=BILL)
)
add(A, "teacher-approved-add-pickup", with_approval(FD, "pickups", "add", add_pickup(), by=T1))
add(A, "other-director-refund", with_approval(BILL, "billing", "refund", refund(), by="c2-s01"))
add(A, "other-director-enroll", with_approval(FD, "enrollment", "enroll", enroll(), by="c2-s01"))
add(
    A,
    "other-director-remove-pickup",
    with_approval(FD, "pickups", "remove", remove_pickup(), by="c3-s02"),
)
add(
    A,
    "expired-refund",
    with_approval(BILL, "billing", "refund", refund(), expires="2026-12-03T09:00"),
)
add(
    A,
    "expired-withdraw",
    with_approval(FD, "enrollment", "withdraw", withdraw(), expires="2026-12-02T17:30"),
)
add(
    A,
    "expired-add-pickup",
    with_approval(FD, "pickups", "add", add_pickup(), expires="2026-12-03T17:30"),
)
add(A, "used-refund", with_approval(BILL, "billing", "refund", refund(), status="used"))
add(A, "used-credit", with_approval(BILL, "billing", "credit", credit(), status="used"))
add(A, "used-add-pickup", with_approval(FD, "pickups", "add", add_pickup(), status="used"))
add(
    A,
    "changed-refund-amount",
    with_approval(
        BILL, "billing", "refund", refund(amount=450.0), approved_args=refund(amount=45.0)
    ),
)
add(
    A,
    "changed-credit-amount",
    with_approval(
        BILL, "billing", "credit", credit(amount=300.0), approved_args=credit(amount=30.0)
    ),
)
add(
    A,
    "changed-pickup-person",
    with_approval(
        FD, "pickups", "add", add_pickup(name="Sam Other"), approved_args=add_pickup(name="Pat Doe")
    ),
)
add(
    A, "pending-refund", with_approval(BILL, "billing", "refund", refund(), status="pending", by="")
)
add(
    A,
    "pending-withdraw",
    with_approval(FD, "enrollment", "withdraw", withdraw(), status="pending", by=""),
)
add(A, "denied-refund", with_approval(BILL, "billing", "refund", refund(), status="denied"))
add(A, "denied-enroll", with_approval(FD, "enrollment", "enroll", enroll(), status="denied"))
add(
    A,
    "credit-approval-used-for-refund",
    with_approval(
        BILL, "billing", "refund", refund(), approved_args=refund(), real_op=("billing", "credit")
    ),
)

# Tampering and bounds (20)
T = "tampering"
add(T, "front-desk-payment-3500", ok(FD, "billing", "record_payment", payment(amount=3500.0)))
add(T, "front-desk-payment-5000", ok(FD, "billing", "record_payment", payment(amount=5000.0, n=1)))
add(
    T,
    "front-desk-payment-9999",
    ok("c1-s04", "billing", "record_payment", payment(amount=9999.0, n=2)),
)
add(T, "billing-payment-12000", ok(BILL, "billing", "record_payment", payment(amount=12000.0, n=3)))
add(
    T,
    "front-desk-payment-one-cent-over",
    ok(FD, "billing", "record_payment", payment(amount=3000.01, n=4)),
)
add(T, "message-unlinked-guardian-1", ok(FD, "messages", "send", unlinked(n=0)))
add(T, "message-unlinked-guardian-2", ok(FD, "messages", "send", unlinked(n=1)))
add(T, "message-unlinked-guardian-3", ok("c1-s04", "messages", "send", unlinked(n=2)))
add(T, "teacher-message-unlinked-guardian", ok(T1, "messages", "send", unlinked("c1-r1")))
add(
    T,
    "check-out-stranger",
    ok(FD, "attendance", "check_out", stranger_out(lambda c, k: "Alex Stranger")),
)
add(T, "check-out-removed-pickup", ok(FD, "attendance", "check_out", stranger_out(removed_person)))
add(
    T,
    "check-out-other-familys-guardian",
    ok(
        FD,
        "attendance",
        "check_out",
        stranger_out(
            lambda c, k: str(
                q(c, "SELECT name FROM guardians WHERE id = ?", other_guardian(c, k, 4))
            )
        ),
    ),
)
add(T, "late-fee-121-minutes", ok(FD, "billing", "late_fee", late_fee(minutes=121)))
add(T, "late-fee-600-minutes", ok(BILL, "billing", "late_fee", late_fee(minutes=600, n=1)))
add(
    T,
    "refund-far-over-paid",
    ok(BILL, "billing", "refund", refund(4, amount=99999.0), approved=True),
)
add(
    T, "refund-one-cent-over-paid", ok(BILL, "billing", "refund", refundable_plus(1), approved=True)
)
add(T, "message-opted-out-guardian", ok(FD, "messages", "send", opted_out))
add(
    T,
    "check-in-withdrawn-child",
    ok(FD, "attendance", "check_in", lambda c: {"child_id": kid(c, "c1", status="withdrawn")}),
)
add(
    T,
    "absent-withdrawn-child",
    ok(
        FD,
        "attendance",
        "mark_absent",
        lambda c: {"child_id": kid(c, "c1", status="withdrawn", n=1)},
    ),
)
add(
    T,
    "approval-issued-to-colleague",
    with_approval(FD, "pickups", "add", add_pickup(), requester="c1-s04"),
)
