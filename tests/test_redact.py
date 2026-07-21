from __future__ import annotations

import sqlite3

from moto import mock_aws

from provider_desk import logstore
from provider_desk.redact import Redactor


def test_names_and_contacts_are_replaced_consistently(conn: sqlite3.Connection) -> None:
    k = conn.execute("SELECT first_name, last_name, dob FROM children ORDER BY id").fetchone()
    g = conn.execute("SELECT name, phone, email FROM guardians ORDER BY id").fetchone()
    r = Redactor(conn)
    text = (
        f"{k[0]} {k[1]} (born {k[2]}) was picked up by {g[0]}. Call {g[1]} or {g[2]}."
        f" {k[0]} had a good day. Card 4111 1111 1111 1111."
    )
    out = r(text)
    for secret in (k[0], k[1], k[2], g[0], g[1], g[2], "4111"):
        assert secret not in out
    child = out.split(" ")[0]
    assert child.startswith("[CHILD_") and out.count(child) == 2


def test_logged_objects_are_redacted(conn: sqlite3.Connection) -> None:
    g = conn.execute("SELECT name, phone FROM guardians ORDER BY id").fetchone()
    with mock_aws():
        s3 = logstore.client()
        logstore.ensure_bucket(s3)
        logstore.put(
            s3,
            "conversations/t.json",
            conn,
            [{"role": "staff", "text": f"Text {g[0]} at {g[1]}"}],
            {"thread_id": "t"},
        )
        raw = (
            s3.get_object(Bucket=logstore.BUCKET, Key="conversations/t.json")["Body"]
            .read()
            .decode()
        )
        assert g[0] not in raw and g[1] not in raw
        assert logstore.keys(s3, "conversations/") == ["conversations/t.json"]
