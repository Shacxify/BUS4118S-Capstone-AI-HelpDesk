"""Escalation hand-off: turns an unresolved request into a hand-off a technician can act on.

It applies the escalation rules, writes a short hand-off summary (who, what,
what was already tried, why it's escalating, what to do next), opens a ticket
in the right queue, and builds a GitHub issue payload that the MCP connection
(Role 5) can post as the real ticket.

The summary is built from the state by code, not written by a language model,
so it can't invent steps that never happened. An optional `llm` can add a
one-line plain-English recap on top.
"""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field

from app.workflow.mock_systems import SLA_HOURS, MockTicketSystem
from app.workflow.state_utils import category, requester, user_message

from app.escalation.rules import Decision, evaluate

SUGGESTED_NEXT_STEP = {
    "R1": "Treat as a possible compromise: force sign-out of all sessions, reset the password with the employee on the phone, and review sign-in logs.",
    "R2": "Contact the employee within the hour and check whether others are affected.",
    "R3": "Pick up where the automation stopped and finish it by hand. Its completed steps are listed under \"Already tried\".",
    "R4": "Call or message the employee; they asked to speak with a person.",
    "R5": "Review the earlier tickets before contacting the employee so they don't have to repeat themselves.",
    "R6": "Answer the question directly, then consider adding it to the knowledge base.",
}

LABELS = {"R1": "security", "R2": "critical", "R3": "automation-stopped", "R4": "human-requested",
          "R5": "repeat-contact", "R6": "kb-gap"}


@dataclass
class Handoff:
    escalated: bool
    summary: str = ""
    user_message: str = ""
    priority: str = ""
    queue: str = ""
    reasons: list[str] = field(default_factory=list)
    ticket: dict | None = None
    github_issue: dict | None = None
    duration_s: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


def _tried(state: dict) -> list[str]:
    """Plain list of what the system already did, from the state."""
    tried = []
    if state.get("intake_category") or state.get("category"):
        tried.append(f"Intake classified it as **{category(state)}**"
                     + (f", priority **{state.get('intake_priority') or state.get('priority')}**"
                        if state.get("intake_priority") or state.get("priority") else "") + ".")
    if state.get("knowledge_answer") is not None or state.get("retrieved_docs") is not None:
        docs = state.get("retrieved_docs") or []
        top = docs[0] if docs else None
        if top:
            score = top.get("score")
            tried.append(
                f"Knowledge Agent searched the knowledge base for \"{state.get('rag_query') or user_message(state)}\"; "
                f"best match was {top.get('title') or top.get('id')}"
                + (f" (score {score:.2f})" if isinstance(score, (int, float)) else "")
                + " and it declined to answer."
            )
        else:
            tried.append("Knowledge Agent searched the knowledge base and found nothing relevant.")
    wf = state.get("workflow_result") or {}
    if wf:
        tried.append(f"Workflow Agent ran **{wf.get('action')}**:")
        for s in wf.get("steps", []):
            mark = {"ok": "done", "failed": "STOPPED", "skipped": "skipped"}.get(s["status"], s["status"])
            tried.append(f"    - {s['name']}: {mark}" + (f" ({s['detail']})" if s.get("detail") else ""))
    if not tried:
        tried.append("Nothing automated was attempted.")
    return tried


def _summary(state: dict, decision: Decision, ticket: dict) -> str:
    email = requester(state)
    request = user_message(state) or "(no message)"
    next_steps = [SUGGESTED_NEXT_STEP[r.code] for r in decision.rules if r.code in SUGGESTED_NEXT_STEP]
    lines = [
        f"## Hand-off: {ticket['id']}",
        "",
        f"**Employee:** {email}",
        f"**Priority:** {decision.priority}  |  **Team:** {decision.queue}  |  **Respond by:** {ticket['due_at'].replace('T', ' ')[:16]}",
        "",
        "**What they asked**",
        f"> {request}",
        "",
        "**Why it's with a person**",
        *[f"- {r}" for r in decision.reasons],
        "",
        "**Already tried (don't repeat these)**",
        *[t if t.startswith("    ") else f"- {t}" for t in _tried(state)],
        "",
        "**Suggested next step**",
        *[f"- {s}" for s in dict.fromkeys(next_steps)],
    ]
    return "\n".join(lines)


def _employee_message(decision: Decision, ticket: dict, state: dict) -> str:
    hours = SLA_HOURS[decision.priority]
    lead = ""
    wf = state.get("workflow_result") or {}
    if wf.get("message") and wf.get("needs_human"):
        lead = wf["message"] + "\n\n"
    elif state.get("knowledge_answer") and state.get("escalation_required"):
        lead = "I couldn't find this in the IT knowledge base. "
    security = any(r.code == "R1" for r in decision.rules)
    tail = (
        "\n\nWhile you wait: don't approve MFA prompts you didn't start, and don't click links in the suspicious message."
        if security else ""
    )
    return (
        f"{lead}I've handed this to {decision.queue} as ticket {ticket['id']} "
        f"({decision.priority} priority). Someone will contact you within "
        f"{hours} business hour{'s' if hours != 1 else ''}. You won't need to explain it again; "
        f"they have a summary of everything we tried.{tail}"
    )


def _github_issue(state: dict, decision: Decision, ticket: dict, summary: str) -> dict:
    """Payload for Role 5's MCP GitHub connection: issues act as the real tickets."""
    request = user_message(state) or "IT request"
    short = request if len(request) <= 70 else request[:67].rsplit(" ", 1)[0] + "..."
    team = re.sub(r"[^a-z0-9]+", "-", decision.queue.lower()).strip("-")
    labels = ["escalation", f"priority:{decision.priority}", f"team:{team}"]
    labels += [LABELS[r.code] for r in decision.rules if r.code in LABELS]
    return {"title": f"[{ticket['id']}] {short}", "body": summary, "labels": list(dict.fromkeys(labels))}


def escalate(state: dict, llm=None, force: bool = False) -> Handoff:
    started = time.perf_counter()
    decision = evaluate(state, force=force)
    if not decision.escalate:
        return Handoff(escalated=False, duration_s=round(time.perf_counter() - started, 3))

    email = requester(state)
    request = user_message(state) or "IT request"
    title = request if len(request) <= 60 else request[:57].rsplit(" ", 1)[0] + "..."

    # Reuse the ticket the workflow already opened, if any; otherwise open one.
    tickets = MockTicketSystem()
    existing = tickets.get(state["ticket_id"]) if state.get("ticket_id") else None
    if existing and existing["status"] != "resolved":
        ticket = existing
    else:
        wf_cat = ((state.get("workflow_result") or {}).get("data") or {}).get("category")
        ticket = tickets.create(
            title=f"[Escalated] {title}",
            description=request,
            requester=email,
            category=category(state) or wf_cat or ("security" if any(r.code == "R1" for r in decision.rules) else "general"),
            priority=decision.priority,
            status="escalated",
            assigned_to=decision.queue,
        )

    summary = _summary(state, decision, ticket)
    if llm is not None:
        try:
            recap = llm.invoke(
                "In one sentence, tell an IT technician what this employee needs and why it was escalated. "
                "Use only the facts below.\n\n" + summary
            )
            recap = getattr(recap, "content", str(recap)).strip()
            if recap:
                summary = summary.replace("\n\n**What they asked**", f"\n\n**In short:** {recap}\n\n**What they asked**", 1)
        except Exception:  # the summary is complete without the recap
            pass

    return Handoff(
        escalated=True,
        summary=summary,
        user_message=_employee_message(decision, ticket, state),
        priority=decision.priority,
        queue=decision.queue,
        reasons=decision.reasons,
        ticket=ticket,
        github_issue=_github_issue(state, decision, ticket, summary),
        duration_s=round(time.perf_counter() - started, 3),
    )
