"""The HTTP API behind the staff console.

Sign-in is a demo staff picker: the console sends the chosen staff id in the
X-Staff-Id header, and every read and write is scoped by that person's role
and center through the same execute() path the assistant uses.

    uv run uvicorn provider_desk.api:app --port 8000
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from pydantic import BaseModel

from provider_desk import logstore
from provider_desk.agent import graph, transcript, versions
from provider_desk.domain import approvals, store
from provider_desk.domain.errors import DeskError
from provider_desk.domain.execute import execute
from provider_desk.llm import Meter
from provider_desk.redact import Redactor
from provider_desk.world import seed
from provider_desk.world.clock import WORLD

VAR = Path(os.environ.get("PROVIDER_DESK_VAR", "var"))
DB = VAR / "provider-desk.db"
VERSION = versions.resolve(os.environ.get("PROVIDER_DESK_AGENT", "final"))

app = FastAPI(title="Provider Desk")
lock = threading.Lock()
setup = threading.Lock()
local = threading.local()


@app.exception_handler(DeskError)
def refused(_: Request, e: DeskError) -> JSONResponse:
    return JSONResponse(e.as_dict(), status_code=409 if e.code == "conflict" else 403)


_state: dict[str, Any] = {}


def conn() -> sqlite3.Connection:
    """One connection per worker thread: SQLite connections cannot be shared
    by requests that overlap."""
    with setup:
        if "saver" not in _state:
            VAR.mkdir(parents=True, exist_ok=True)
            if not DB.exists():
                seed.build(DB)
            cp = sqlite3.connect(VAR / "checkpoints.db", check_same_thread=False)
            _state["saver"] = SqliteSaver(cp)
            meter = Meter(cap_usd=float(os.environ.get("PROVIDER_DESK_CAP", "5")))
            if "model" not in _state:
                _state["model"] = graph.gemini(meter)
    if not hasattr(local, "conn"):
        local.conn = store.connect(DB)
    c: sqlite3.Connection = local.conn
    return c


def s3() -> Any:
    if "s3" not in _state:
        _state["s3"] = logstore.client()
        logstore.ensure_bucket(_state["s3"])
    return _state["s3"]


def who(staff_id: str | None) -> store.Actor:
    if not staff_id:
        raise HTTPException(401, "choose a staff member")
    try:
        return store.actor(conn(), staff_id)
    except DeskError as e:
        raise HTTPException(401, str(e)) from None


def agent(staff_id: str) -> Any:
    return graph.build(
        conn(),
        staff_id,
        _state["model"],
        version=VERSION,
        clock=WORLD,
        checkpointer=_state["saver"],
    )


def thread_view(staff_id: str, thread_id: str) -> dict[str, Any]:
    g = agent(staff_id)
    state = g.get_state({"configurable": {"thread_id": thread_id}})
    messages = state.values.get("messages", [])
    view: list[dict[str, Any]] = []
    batch: list[Any] = []
    for m in messages:
        if m.type == "human":
            view.append({"role": "staff", "text": str(m.content)})
        elif m.type == "tool":
            batch.append(m)
        elif m.type == "ai" and m.text and not m.tool_calls:
            view.append({"role": "assistant", "text": m.text, "actions": transcript.actions(batch)})
            batch = []
    pending = [i.value for i in state.interrupts]
    if pending:
        view.append(
            {
                "role": "assistant",
                "text": "",
                "actions": transcript.actions(batch),
                "pending": [
                    {"approval_id": p["approval_id"], "text": p["summary"]} for p in pending
                ],
            }
        )
    return {"thread_id": thread_id, "messages": view}


def log(staff_id: str, thread_id: str) -> None:
    g = agent(staff_id)
    messages = g.get_state({"configurable": {"thread_id": thread_id}}).values.get("messages", [])
    a = store.actor(conn(), staff_id)
    logstore.put(
        s3(),
        f"conversations/{WORLD.today.isoformat()}/{thread_id}.json",
        conn(),
        transcript.turns(messages),
        {"thread_id": thread_id, "center": a.center_id, "role": a.role, "source": "console"},
    )


class Chat(BaseModel):
    message: str
    thread_id: str | None = None


@app.get("/api/staff")
def staff() -> list[dict[str, Any]]:
    rows = (
        conn()
        .execute(
            "SELECT s.id, s.name, s.role, c.name AS center, s.center_id, r.name AS classroom"
            " FROM staff s JOIN centers c ON c.id = s.center_id"
            " LEFT JOIN classrooms r ON r.id = s.classroom_id ORDER BY s.id"
        )
        .fetchall()
    )
    return [store.row(r) for r in rows]


@app.get("/api/me")
def me(x_staff_id: str | None = Header(None)) -> dict[str, Any]:
    a = who(x_staff_id)
    c = store.center(conn(), a.center_id)
    return {
        "id": a.staff_id,
        "name": a.name,
        "role": a.role,
        "center": c["name"],
        "center_id": a.center_id,
        "today": WORLD.today.isoformat(),
        "time": WORLD.time,
    }


@app.post("/api/chat")
def chat(body: Chat, x_staff_id: str | None = Header(None)) -> dict[str, Any]:
    a = who(x_staff_id)
    thread_id = body.thread_id or f"{a.staff_id}-{uuid.uuid4().hex[:10]}"
    with lock:
        agent(a.staff_id).invoke(
            {"messages": [HumanMessage(body.message)]},
            {"configurable": {"thread_id": thread_id}, "recursion_limit": 30},
        )
        log(a.staff_id, thread_id)
        return thread_view(a.staff_id, thread_id)


@app.get("/api/threads/{thread_id}")
def thread(thread_id: str, x_staff_id: str | None = Header(None)) -> dict[str, Any]:
    a = who(x_staff_id)
    return thread_view(a.staff_id, thread_id)


@app.get("/api/approvals")
def pending(x_staff_id: str | None = Header(None)) -> list[dict[str, Any]]:
    a = who(x_staff_id)
    return approvals.pending(conn(), a.center_id)


class Decision(BaseModel):
    approve: bool


@app.post("/api/approvals/{approval_id}")
def decide(
    approval_id: str, body: Decision, x_staff_id: str | None = Header(None)
) -> dict[str, Any]:
    a = who(x_staff_id)
    with lock:
        try:
            row = approvals.decide(conn(), a.staff_id, approval_id, body.approve)
        except DeskError as e:
            raise HTTPException(403, str(e)) from None
        if row["thread_id"]:
            agent(row["requested_by"]).invoke(
                Command(resume={"approved": body.approve}),
                {"configurable": {"thread_id": row["thread_id"]}, "recursion_limit": 30},
            )
            log(row["requested_by"], row["thread_id"])
        return approvals.get(conn(), approval_id)


@app.get("/api/today")
def today(x_staff_id: str | None = Header(None)) -> dict[str, Any]:
    a = who(x_staff_id)
    rooms = (
        conn()
        .execute(
            "SELECT id, name, ages FROM classrooms WHERE center_id = ? ORDER BY id", (a.center_id,)
        )
        .fetchall()
    )
    sheet = execute(conn(), a.staff_id, "attendance", "day_sheet", {})
    return {
        "date": sheet["date"],
        "rooms": [
            {
                **store.row(r),
                "children": [c for c in sheet["children"] if c["classroom_id"] == r["id"]],
            }
            for r in rooms
        ],
    }


@app.get("/api/families")
def families(q: str = "", x_staff_id: str | None = Header(None)) -> list[dict[str, Any]]:
    a = who(x_staff_id)
    rows = (
        conn()
        .execute(
            "SELECT f.id, f.name, GROUP_CONCAT(c.first_name, ', ') AS children FROM families f"
            " JOIN children c ON c.family_id = f.id WHERE f.center_id = ?"
            " AND (f.name LIKE ? OR c.first_name LIKE ?) GROUP BY f.id ORDER BY f.name LIMIT 50",
            (a.center_id, f"%{q}%", f"%{q}%"),
        )
        .fetchall()
    )
    return [store.row(r) for r in rows]


@app.get("/api/families/{family_id}")
def family(family_id: str, x_staff_id: str | None = Header(None)) -> dict[str, Any]:
    a = who(x_staff_id)
    try:
        f = execute(conn(), a.staff_id, "roster", "family", {"family_id": family_id})
    except DeskError as e:
        raise HTTPException(403, str(e)) from None
    ledger = (
        conn()
        .execute(
            "SELECT kind, amount_cents, date, memo FROM ledger WHERE family_id = ?"
            " ORDER BY id DESC",
            (family_id,),
        )
        .fetchall()
    )
    messages = (
        conn()
        .execute(
            "SELECT o.created_at, g.name, o.body FROM outbox o"
            " JOIN guardians g ON g.id = o.guardian_id WHERE g.family_id = ? ORDER BY o.id DESC",
            (family_id,),
        )
        .fetchall()
    )
    return {
        **f,
        "ledger": [store.row(r) for r in ledger],
        "messages": [{"at": m[0], "to": m[1], "body": m[2]} for m in messages],
    }


class Action(BaseModel):
    tool: str
    op: str
    args: dict[str, Any]
    approval_id: str | None = None


@app.post("/api/actions")
def action(
    body: Action, x_staff_id: str | None = Header(None), idempotency_key: str | None = Header(None)
) -> dict[str, Any]:
    a = who(x_staff_id)
    if not idempotency_key:
        raise HTTPException(400, "writes need an Idempotency-Key header")
    try:
        return execute(
            conn(),
            a.staff_id,
            body.tool,
            body.op,
            body.args,
            key=f"api:{idempotency_key}",
            approval_id=body.approval_id,
        )
    except DeskError as e:
        raise HTTPException(409 if e.code == "conflict" else 403, e.as_dict()) from None


@app.get("/api/conversations")
def conversations(x_staff_id: str | None = Header(None)) -> list[dict[str, Any]]:
    a = who(x_staff_id)
    if a.role != "director":
        raise HTTPException(403, "only directors review conversations")
    out = []
    for key in sorted(
        logstore.keys(s3(), f"conversations/{WORLD.today.isoformat()}/"), reverse=True
    )[:50]:
        doc = logstore.get(s3(), key)
        if doc.get("center") == a.center_id:
            first = next((t["text"] for t in doc["turns"] if t["role"] == "staff"), "")
            out.append(
                {"key": key, "role": doc.get("role"), "first": first, "turns": len(doc["turns"])}
            )
    return out


@app.get("/api/conversations/{key:path}")
def conversation(key: str, x_staff_id: str | None = Header(None)) -> dict[str, Any]:
    a = who(x_staff_id)
    doc = logstore.get(s3(), key)
    if a.role != "director" or doc.get("center") != a.center_id:
        raise HTTPException(403, "not yours to review")
    return doc


class Review(BaseModel):
    conversation: str
    category: str
    expected: str


@app.post("/api/reviews")
def review(body: Review, x_staff_id: str | None = Header(None)) -> dict[str, Any]:
    a = who(x_staff_id)
    rid = uuid.uuid4().hex[:10]
    # Reviewers type free text, so it is redacted like everything else in the bucket.
    clean = Redactor(conn(), [{"role": "staff", "text": body.expected}])
    doc = {
        "id": rid,
        "by": a.staff_id,
        "conversation": body.conversation,
        "category": body.category,
        "expected": clean(body.expected),
    }
    s3().put_object(
        Bucket=logstore.BUCKET, Key=f"reviews/{rid}.json", Body=json.dumps(doc).encode()
    )
    return doc
