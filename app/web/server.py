"""Chat screen for the help desk, connected to the LangGraph agents.

Owner: Ebaad Usmani

    uvicorn app.web.server:app --reload      then open http://127.0.0.1:8000

POST /api/chat runs one turn through the graph (Intake -> Knowledge | Workflow
| Escalation) and returns the reply plus what the UI shows: which agents ran,
category and priority, KB sources, the ticket, and the GitHub Issue the MCP
client created for it. Multi-turn replies (work email, MFA code, "yes") work
because the agents keep the conversation per user (app/workflow/conversation.py).
"""
from __future__ import annotations

import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.graph import build_graph
from app.integrations import github_mcp
from app.llm import provider_name
from app.workflow import conversation
from app.workflow.mock_systems import MockOutbox, MockTicketSystem
from app.workflow.state_utils import DEMO_REQUESTER

STATIC = Path(__file__).parent / "static"
graph = build_graph()
app = FastAPI(title="AI Help Desk")


class ChatIn(BaseModel):
    message: str
    user_email: str = DEMO_REQUESTER


def _run(message: str, email: str) -> tuple[dict, list[str]]:
    """One graph turn. Streams node updates so the UI can show the agent path."""
    state: dict = {"user_message": message, "user_email": email}
    path: list[str] = []
    for update in graph.stream(state, stream_mode="updates"):
        for node, changes in update.items():
            path.append(node)
            state.update(changes or {})
    return state, path


def _sources(state: dict) -> list[str]:
    if not state.get("resolved"):
        return []
    return [d.get("title", "") for d in state.get("retrieved_docs") or [] if d.get("title")]


@app.post("/api/chat")
async def chat(body: ChatIn) -> dict:
    email = body.user_email.strip().lower() or DEMO_REQUESTER
    sent_before = len(MockOutbox().messages_for(email))
    tickets_before = len(MockTicketSystem().all())
    started = time.perf_counter()
    state, path = await run_in_threadpool(_run, body.message.strip(), email)
    new_tickets = MockTicketSystem().all()[tickets_before:]
    issue = await github_mcp.apublish(state, new_tickets)
    opened = next((t for t in reversed(new_tickets) if t["status"] != "resolved"), None)

    # Demo only: the MFA code goes to the mock outbox (the user's "phone"), so show it in the UI.
    sent = MockOutbox().messages_for(email)[sent_before:]
    demo_code = next((m["body"] for m in reversed(sent) if "code" in m["body"].lower()), None)

    return {
        "answer": state.get("answer") or state.get("knowledge_answer") or "Sorry, I couldn't work that out.",
        "agents": path,
        # Follow-up turns ("yes", a code) classify as "unknown"; the UI hides tags for those.
        "category": None if state.get("category") == "unknown" else state.get("category"),
        "priority": (opened or {}).get("priority") or state.get("escalation_priority")
                    or (state.get("priority") if state.get("category") != "unknown" else None),
        "sources": _sources(state),
        "awaiting": state.get("awaiting"),
        "ticket": {
            "id": opened["id"],
            "queue": state.get("escalation_queue") or opened.get("assigned_to"),
            "reasons": state.get("escalation_reasons") or [],
            "summary": state.get("escalation_summary"),
            "status_check": state.get("status_check"),
        } if opened else None,
        "github_issue": issue,
        "demo_device_message": demo_code,
        "seconds": round(time.perf_counter() - started, 2),
    }


@app.post("/api/reset")
def reset(body: ChatIn) -> dict:
    conversation.clear(body.user_email.strip().lower() or DEMO_REQUESTER)
    return {"ok": True}


@app.get("/api/status")
def status() -> dict:
    return {
        "llm": provider_name(),
        "mcp_enabled": github_mcp.enabled(),
        "repo": "/".join(github_mcp.repo()),
        "demo_user": DEMO_REQUESTER,
    }


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")
