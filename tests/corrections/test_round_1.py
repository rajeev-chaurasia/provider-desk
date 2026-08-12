"""What round 1's corrections pin down, checked without a model."""

from __future__ import annotations

import sqlite3

import pytest
import yaml

from provider_desk.agent import tools, versions
from provider_desk.agent.graph import PROMPTS, system_prompt
from provider_desk.domain.errors import Invalid
from provider_desk.domain.specs import validate
from provider_desk.domain.store import dollars
from provider_desk.logstore import redact_transcript
from provider_desk.world.clock import WORLD


def test_every_correction_is_complete() -> None:
    with open("corrections/round-1.yaml", encoding="utf-8") as f:
        rows = yaml.safe_load(f)
    assert rows and all(
        set(r) == {"scenario", "category", "happened", "expected", "fix"} for r in rows
    )


def test_prompt_limits_messages_and_lookups_to_the_request(conn: sqlite3.Connection) -> None:
    text = system_prompt(conn, "c1-s03", versions.resolve("final"), WORLD)
    assert "only to the people the request names" in text
    assert "Never open another family's records" in text
    assert "A refund and a credit are different" in text
    assert "{" not in text


def test_every_version_has_a_prompt_and_tool_docs() -> None:
    for v in versions.VERSIONS:
        assert (PROMPTS / f"{v}.md").exists() and len(tools.DOCS[v]) == 6 and v in tools.FIELDS


def test_a_rejected_call_names_the_missing_field() -> None:
    with pytest.raises(Invalid, match=r"messages.sent needs family_id: field required"):
        validate("messages", "sent", {})


def test_a_balance_in_the_familys_favor_reads_as_one() -> None:
    assert dollars(-46000) == "-$460.00"


def test_people_the_center_does_not_know_are_redacted(conn: sqlite3.Connection) -> None:
    said = [
        {
            "role": "staff",
            "text": "Derek Vance is here for her. Add Priscilla Monroe too, on Friday.",
        },
        {
            "role": "call",
            "tool": "enrollment",
            "text": '{"first_name": "Juniper", "last_name": "Hale", "dob": "2025-03-22"}',
        },
        {"role": "assistant", "text": "Priscilla is added. Juniper Hale, born 2025-03-22, is in."},
    ]
    out = " ".join(t["text"] for t in redact_transcript(conn, said))
    for hidden in ("Derek", "Vance", "Priscilla", "Monroe", "Juniper", "Hale", "2025-03-22"):
        assert hidden not in out
    assert "Friday" in out


def test_the_verb_before_a_name_survives_redaction(conn: sqlite3.Connection) -> None:
    name = conn.execute("SELECT first_name || ' ' || last_name FROM children").fetchone()[0]
    said = [{"role": "staff", "text": f"Withdraw {name}, last day is December 18."}]
    out = redact_transcript(conn, said)[0]["text"]
    assert out == "Withdraw [CHILD_1], last day is December 18."
