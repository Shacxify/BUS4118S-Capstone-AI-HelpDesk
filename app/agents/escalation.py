"""Escalation Agent: routes unresolved cases to a human technician.

Owner: Jacob Laplante (Role 4, Workflow and Escalation Engineer)

- Applies the escalation rules R1 to R6 (app/escalation/rules.py) to pick
  priority (P1-P3) and team: security, P1, automation stopped, asked for a
  person, repeat contact, not answered.
- Shows the employee a summary to confirm before the ticket is created
  (wireframe screen 8). Extra details they add ("I'm on floor 3") go into it.
  "Yes" creates the ticket; "no" cancels.
- Security incidents (R1) skip the confirmation: the ticket is created right
  away (screen 11).
- A bare "can I talk to a person?" first asks what's going on.
- The hand-off summary is built from what the agents actually recorded (issue,
  category, priority, reason, what was tried, KB sections, status check result,
  next step), and `github_issue` (title, Markdown body, category and priority
  labels) is ready for the MCP GitHub connection to post.
- Non-IT questions (HR, facilities) get a redirect and no ticket.
"""
import json

from app.escalation.handoff import escalate
from app.escalation.rules import HUMAN_PHRASES, evaluate
from app.state import HelpDeskState
from app.workflow import conversation
from app.workflow.state_utils import requester, user_message

# State keys kept between the summary and the "yes" (everything the hand-off needs).
CONTEXT_KEYS = (
    "user_message", "user_email", "category", "intent", "intake_category", "priority", "intake_priority",
    "workflow_result", "retrieved_docs", "rag_query", "knowledge_answer", "escalation_reason",
    "escalation_required", "resolved", "ticket_id", "details",
)


def _snapshot(state: dict) -> dict:
    ctx = {k: state[k] for k in CONTEXT_KEYS if k in state}
    return json.loads(json.dumps(ctx, default=str))  # plain JSON, safe to store


def _created(handoff, email: str) -> HelpDeskState:
    conversation.set(email, {"awaiting": "ticket_open", "owner": "escalation", "ticket_id": handoff.ticket["id"]})
    return {
        "escalated": True,
        "escalation_summary": handoff.summary,
        "escalation_priority": handoff.priority,
        "escalation_queue": handoff.queue,
        "escalation_reasons": handoff.reasons,
        "escalation_reason": "; ".join(handoff.reasons),
        "ticket_id": handoff.ticket["id"],
        "github_issue": handoff.github_issue,
        "status_check": handoff.status_check or None,
        "answer": handoff.user_message,
        "awaiting": None,
        "resolved": False,
    }


def _preview(ctx: dict, email: str) -> HelpDeskState:
    handoff = escalate(ctx, force=True, create=False)
    if handoff.redirected_to:
        conversation.clear(email)
        return {"escalated": False, "redirected_to": handoff.redirected_to, "answer": handoff.user_message,
                "awaiting": None, "resolved": True}
    if any(r.startswith("R1 ") for r in handoff.reasons):  # security: create right away
        return _created(escalate(handoff.context, force=True), email)
    conversation.set(email, {"awaiting": "confirm_ticket", "owner": "escalation", "context": _snapshot(handoff.context)})
    return {
        "escalated": False,
        "escalation_priority": handoff.priority,
        "escalation_queue": handoff.queue,
        "escalation_reasons": handoff.reasons,
        "status_check": handoff.status_check or None,
        "answer": handoff.user_message,
        "awaiting": "confirm_ticket",
        "resolved": False,
    }


def _only_asks_for_person(state: dict) -> bool:
    text = user_message(state).lower()
    decision = evaluate(state, force=True)
    codes = {r.code for r in decision.rules}
    return codes <= {"R4", "R6"} and "R4" in codes and len(text.split()) <= 8 and any(p in text for p in HUMAN_PHRASES) \
        and not state.get("workflow_result")


def escalation_agent(state: HelpDeskState) -> HelpDeskState:
    email = requester(state)
    text = user_message(state)
    pending = conversation.get(email) or {}
    awaiting = pending.get("awaiting")

    # Follow-up turns in an open hand-off
    if awaiting == "ticket_open" and (conversation.is_yes(text) or conversation.is_thanks(text)):
        conversation.clear(email)
        return {"escalated": True, "ticket_id": pending.get("ticket_id"), "awaiting": None, "resolved": False,
                "answer": f"You're all set: ticket {pending.get('ticket_id')} is open with the IT team. "
                          "Reply here any time with the ticket number to check on it."}

    if awaiting == "details":
        ctx = pending.get("context", {})
        ctx["details"] = [*ctx.get("details", []), text]
        return _preview(ctx, email)

    if awaiting == "confirm_ticket":
        ctx = pending.get("context", {})
        if conversation.is_yes(text):
            return _created(escalate({**ctx, "confirmed": True}, force=True), email)
        if conversation.is_no(text):
            conversation.clear(email)
            return {"escalated": False, "awaiting": None, "resolved": True,
                    "answer": "Okay, I won't open a ticket. If you need help later, just tell me what's going on."}
        ctx["details"] = [*ctx.get("details", []), text]
        return _preview(ctx, email)

    # A new hand-off
    if _only_asks_for_person(dict(state)):
        conversation.set(email, {"awaiting": "details", "owner": "escalation", "context": _snapshot(dict(state))})
        return {"escalated": False, "awaiting": "details", "resolved": False,
                "answer": "Sure, I'll get you to a person. Briefly, what's going on? I'll include it so you don't have to repeat it."}
    return _preview(dict(state), email)
