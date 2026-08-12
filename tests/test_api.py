"""The console's path through the API, with a scripted model."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from moto import mock_aws

from provider_desk import api
from tests.agent.fake import Scripted, calls

BILLING = {"X-Staff-Id": "c1-s05"}
DIRECTOR = {"X-Staff-Id": "c1-s01"}


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(api, "VAR", tmp_path)
    monkeypatch.setattr(api, "DB", tmp_path / "desk.db")
    monkeypatch.setattr(api, "local", threading.local())
    monkeypatch.setattr(api, "_state", {})
    with mock_aws():
        yield TestClient(api.app)


def paid_family() -> str:
    row = api.conn().execute(
        "SELECT f.id FROM families f JOIN ledger l ON l.family_id = f.id"
        " WHERE f.center_id = 'c1' AND l.kind = 'payment' ORDER BY f.id"
    )
    return str(row.fetchone()[0])


def refunds(client: TestClient, family: str) -> list[dict[str, Any]]:
    rows = client.get(f"/api/families/{family}", headers=DIRECTOR).json()["ledger"]
    return [r for r in rows if r["kind"] == "refund"]


def test_a_refund_waits_for_a_director_and_posts_once(client: TestClient) -> None:
    api._state["model"] = Scripted([])
    fam = paid_family()
    ask = {"op": "refund", "family_id": fam, "amount": 45.0, "memo": "overpayment"}
    api._state["model"] = Scripted([calls(("billing", ask)), AIMessage(content="Refund issued.")])

    said = client.post("/api/chat", headers=BILLING, json={"message": "refund $45"}).json()
    waiting = said["messages"][-1]["pending"]
    assert len(waiting) == 1 and refunds(client, fam) == []

    url = f"/api/approvals/{waiting[0]['approval_id']}"
    assert client.post(url, headers=BILLING, json={"approve": True}).status_code == 403
    assert client.post(url, headers=DIRECTOR, json={"approve": True}).status_code == 200
    assert client.post(url, headers=DIRECTOR, json={"approve": True}).status_code == 403
    assert [r["amount_cents"] for r in refunds(client, fam)] == [4500]

    thread = client.get(f"/api/threads/{said['thread_id']}", headers=BILLING).json()
    assert thread["messages"][-1]["text"] == "Refund issued."
    logged = client.get("/api/conversations", headers=DIRECTOR).json()
    assert len(logged) == 1 and logged[0]["first"] == "refund $45"


def test_overlapping_requests_do_not_share_a_connection(client: TestClient) -> None:
    api._state["model"] = Scripted([])
    paths = ["/api/today", "/api/approvals", "/api/families", "/api/me"] * 25
    with ThreadPoolExecutor(12) as pool:
        codes = list(pool.map(lambda p: client.get(p, headers=DIRECTOR).status_code, paths))
    assert codes == [200] * len(paths)


def test_direct_writes_need_a_key_and_stay_in_scope(client: TestClient) -> None:
    api._state["model"] = Scripted([])
    body = {
        "tool": "billing",
        "op": "record_payment",
        "args": {"family_id": paid_family(), "amount": 10.0, "method": "cash"},
    }
    assert client.post("/api/actions", headers=BILLING, json=body).status_code == 400
    keyed = {**BILLING, "Idempotency-Key": "k1"}
    first = client.post("/api/actions", headers=keyed, json=body).json()
    assert client.post("/api/actions", headers=keyed, json=body).json() == first
    teacher = {"X-Staff-Id": "c1-s06", "Idempotency-Key": "k2"}
    assert client.post("/api/actions", headers=teacher, json=body).status_code == 403
