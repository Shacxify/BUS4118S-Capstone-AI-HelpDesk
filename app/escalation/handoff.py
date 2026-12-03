"""Escalation hand-off: turns an unresolved request into a ticket a technician can act on.

Builds the hand-off summary (issue, category, priority, reason, what was tried,
KB sections checked, status check result, next step), opens an escalated
ticket in the right queue, and builds the GitHub issue payload that the MCP
connection posts as the real ticket (labels carry category and priority).

The summary is built from the state by code, not written by a language model,
so it can't describe steps that never happened. An optional `llm` can add a
one-line plain-English recap on top.

Outage reports that reach escalation without a status check get one here, so
the result is always attached (UC3 step 3). Non-IT questions get a redirect and
no ticket.

Two-step hand-off (wireframe screen 8): escalate(..., create=False) returns a
preview the employee confirms; escalate(..., create=True) creates the ticket.
Extra details the employee adds in between are passed in state["details"].
"""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime

from app.escalation.rules import Decision, evaluate
from app.workflow.automations import system_check
from app.workflow.mock_systems import SLA_HOURS, AuditLog, MockTicketSystem, now
from app.workflow.state_utils import category, requester, user_message

SUGGESTED_NEXT_STEP = {
    "R1": "Treat as a possible compromise: force sign-out of all sessions, reset the password with the employee on the phone, and review sign-in logs.",
    "R2": "Contact the employee within the hour and check whether others are affected.",
    "R3": "Pick up where the automation stopped and finish it by hand. Its completed steps are listed under \"Already tried\".",
    "R4": "Call or message the employee; they asked to speak with a person.",
    "R5": "Review the earlier tickets before contacting the employee so they don't have to repeat themselves.",
    "R6": "Answer the question directly, then consider adding it to the knowledge base.",
}

LABELS = {"R1": "security", "R2": "p1-intake", "R3": "automation-stopped", "R4": "human-requested",
          "R5": "repeat-contact", "R6": "kb-gap"}

CATEGORIES = ("network", "account", "software", "hardware", "other")
OUTAGE_WORDS = (" down", "outage", "not working for", "for everyone", "whole floor")

BUSINESS_HOURS = "Mon to Fri, 8am to 6pm"


@dataclass
class Handoff:
    escalated: bool
    redirected_to: str = ""
    summary: str = ""
    user_message: str = ""
    priority: str = ""
    queue: str = ""
    category: str = ""
    reasons: list[str] = field(default_factory=list)
    ticket: dict | None = None
    github_issue: dict | None = None
    status_check: str = ""
    preview: bool = False
    context: dict = field(default_factory=dict)  # the state used, for the confirm step
    duration_s: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


def is_after_hours(when: datetime) -> bool:
    return when.weekday() >= 5 or not (8 <= when.hour < 18)


def _category(state: dict, decision: Decision) -> str:
    wf_cat = (state.get("workflow_result") or {}).get("category")
    for cat in (category(state), wf_cat):
        if cat in CATEGORIES:
            return cat
    if any(r.code == "R1" for r in decision.rules):
        return "account"
    from app.workflow.automations import guess_category

    return guess_category(" ".join([_request(state), *_details(state)]))


def _kb_sections(state: dict) -> list[str]:
    docs = state.get("retrieved_docs") or []
    out = []
    for d in docs[:3]:
        label = d.get("title") or d.get("id") or "section"
        score = d.get("score")
        out.append(f"{label}" + (f" (score {score:.2f})" if isinstance(score, (int, float)) else ""))
    return out


def _tried(state: dict) -> list[str]:
    """Plain list of what the system already did, from the state."""
    tried = []
    if category(state) or state.get("priority"):
        tried.append(f"Intake classified it as **{category(state) or 'unknown'}**"
                     + (f", priority **{state.get('intake_priority') or state.get('priority')}**"
                        if state.get("intake_priority") or state.get("priority") else "") + ".")
    if state.get("knowledge_answer") is not None or state.get("retrieved_docs") is not None:
        tried.append(f"Knowledge Agent searched the knowledge base for \"{state.get('rag_query') or _request(state)}\" and declined to answer.")
    wf = state.get("workflow_result") or {}
    if wf:
        tried.append(f"Workflow Agent ran **{wf.get('action')}**:")
        for s in wf.get("steps", []):
            mark = {"ok": "done", "failed": "STOPPED", "skipped": "skipped", "waiting": "waiting"}.get(s["status"], s["status"])
            tried.append(f"    - {s['name']}: {mark}" + (f" ({s['detail']})" if s.get("detail") else ""))
    if not tried:
        tried.append("Nothing automated was attempted.")
    return tried


def _request(state: dict) -> str:
    """The employee's actual request: for a reset that failed on the code, the first message, not "000000"."""
    original = ((state.get("workflow_result") or {}).get("data") or {}).get("original_request")
    return original or user_message(state) or ""


def _details(state: dict) -> list[str]:
    return [d for d in (state.get("details") or []) if d and d.strip()]


def _summary(state: dict, decision: Decision, ticket: dict, cat: str, status_check: str) -> str:
    email = requester(state)
    request = _request(state) or "(no message)"
    details = _details(state)
    next_steps = [SUGGESTED_NEXT_STEP[r.code] for r in decision.rules if r.code in SUGGESTED_NEXT_STEP]
    kb = _kb_sections(state)
    lines = [
        f"## Hand-off: {ticket['id']}",
        "",
        f"**Employee:** {email}",
        f"**Category:** {cat}  |  **Priority:** {decision.priority}  |  **Team:** {decision.queue}",
        f"**Respond by:** {ticket['due_at'].replace('T', ' ')[:16]}",
        "",
        "**Issue (what they asked)**",
        f"> {request}",
        *([""] + ["**Details they added**"] + [f"- {d}" for d in details] if details else []),
        "",
        "**Reason for escalation**",
        *[f"- {r}" for r in decision.reasons],
        "",
        "**Already tried (don't repeat these)**",
        *[t if t.startswith("    ") else f"- {t}" for t in _tried(state)],
        "",
        "**KB sections checked**",
        *([f"- {k}" for k in kb] or ["- None"]),
        "",
        "**Status check result**",
        f"- {status_check or 'Not applicable'}",
        "",
        "**Suggested next step**",
        *[f"- {s}" for s in dict.fromkeys(next_steps)],
    ]
    return "\n".join(lines)


def _employee_message(decision: Decision, ticket: dict, state: dict, when: datetime) -> str:
    lead = ""
    wf = state.get("workflow_result") or {}
    if state.get("confirmed"):
        lead = "Thanks for confirming. "
    elif wf.get("message") and wf.get("needs_human"):
        lead = wf["message"] + "\n\n"
    elif state.get("knowledge_answer") and (state.get("escalation_required") or state.get("resolved") is False):
        lead = "I couldn't find this in the IT knowledge base, so I'm passing it to the IT team. "

    hours = SLA_HOURS[decision.priority]
    if is_after_hours(when):
        timing = ("It's outside help desk hours, so I've also alerted the on-call technician."
                  if decision.priority == "P1"
                  else f"It's outside help desk hours ({BUSINESS_HOURS}), so we'll pick this up next business day.")
    else:
        timing = f"Someone will contact you within {hours} business hour{'s' if hours != 1 else ''}."

    security = any(r.code == "R1" for r in decision.rules)
    banner = "Deny any MFA prompts you didn't start, and reset your password (say \"reset my password\").\n\n" if security else ""
    return (
        f"{banner}{lead}I've handed this to {decision.queue} as ticket {ticket['id']} ({decision.priority}). {timing} "
        "You won't need to explain it again; they have a summary of everything we tried."
    )


def _preview_message(state: dict, decision: Decision, cat: str, status_check: str) -> str:
    """The summary card the employee confirms before the ticket is created (screen 8)."""
    lead = ""
    wf = state.get("workflow_result") or {}
    if state.get("details"):
        lead = "Got it, I added that.\n\n"
    elif wf.get("message") and wf.get("needs_human"):
        lead = wf["message"] + "\n\n"
    elif state.get("knowledge_answer") and (state.get("escalation_required") or state.get("resolved") is False):
        lead = "I couldn't find this in the IT knowledge base, so I'll pass it to the IT team.\n\n"
    tried = [s["name"] for s in wf.get("steps", []) if s.get("status") in ("ok", "failed") and s["name"] != "Assess"]
    if state.get("knowledge_answer") is not None or state.get("retrieved_docs") is not None:
        tried.insert(0, "Searched the IT guides")
    lines = [f"{lead}Here's what I'll send to the IT team:",
             f"- Issue: {_request(state) or 'IT request'}"]
    for d in _details(state):
        lines.append(f"- Detail: {d}")
    if tried:
        lines.append(f"- Already tried: {', '.join(tried)}")
    if status_check:
        lines.append(f"- Status check: {status_check}")
    lines.append(f"- Priority: {decision.priority} · Team: {decision.queue} · Category: {cat}")
    lines.append("\nIs that right? Reply \"yes\" to create the ticket, or tell me anything to add.")
    return "\n".join(lines)


def _github_issue(state: dict, decision: Decision, ticket: dict, summary: str, cat: str) -> dict:
    """Payload for the MCP GitHub connection: issues act as the real tickets."""
    request = _request(state) or "IT request"
    short = request if len(request) <= 70 else request[:67].rsplit(" ", 1)[0] + "..."
    team = re.sub(r"[^a-z0-9]+", "-", decision.queue.lower()).strip("-")
    labels = ["escalation", f"priority:{decision.priority}", f"category:{cat}", f"team:{team}"]
    labels += [LABELS[r.code] for r in decision.rules if r.code in LABELS]
    return {"title": f"[{ticket['id']}] {short}", "body": summary, "labels": list(dict.fromkeys(labels))}


def escalate(state: dict, llm=None, force: bool = False, when: datetime | None = None,
             create: bool = True) -> Handoff:
    started = time.perf_counter()
    when = when or now()
    state = dict(state)
    email = requester(state)
    request = _request(state) or "IT request"
    everything = " ".join([request, *_details(state)])

    # Outage reports get a status check attached, even if they came straight from Intake.
    status_check = ((state.get("workflow_result") or {}).get("data") or {}).get("status_check", "")
    if not status_check and (not state.get("workflow_result") or (state.get("workflow_result") or {}).get("action") == "system_check") \
            and any(w in f" {everything.lower()} " for w in OUTAGE_WORDS + (" floor",)):
        check = system_check(email, everything)
        if check.needs_human or check.data.get("status_check"):
            state["workflow_result"] = check.to_dict()
            status_check = check.data.get("status_check", "")

    decision = evaluate(state, force=force)

    if decision.redirect_to:
        other = "HR" if decision.redirect_to == "HR" else "Facilities"
        return Handoff(
            escalated=False, redirected_to=other,
            user_message=f"That's not an IT question, so I can't open an IT ticket for it. Try {other}: they handle this. "
                         "If there's an IT problem too, tell me and I'll help with that.",
            duration_s=round(time.perf_counter() - started, 3),
        )
    if not decision.escalate:
        return Handoff(escalated=False, duration_s=round(time.perf_counter() - started, 3))

    cat = _category(state, decision)
    if not create:
        return Handoff(
            escalated=False, preview=True,
            user_message=_preview_message(state, decision, cat, status_check),
            priority=decision.priority, queue=decision.queue, category=cat, reasons=decision.reasons,
            status_check=status_check, context=state,
            duration_s=round(time.perf_counter() - started, 3),
        )
    title = request if len(request) <= 60 else request[:57].rsplit(" ", 1)[0] + "..."
    tickets = MockTicketSystem()
    existing = tickets.get(state["ticket_id"]) if state.get("ticket_id") else None
    if existing and existing["status"] != "resolved":
        ticket = existing
    else:
        ticket = tickets.create(title=f"[Escalated] {title}", description=request, requester=email, category=cat,
                                priority=decision.priority, status="escalated", assigned_to=decision.queue)

    summary = _summary(state, decision, ticket, cat, status_check)
    if llm is not None:
        try:
            recap = llm.invoke("In one sentence, tell an IT technician what this employee needs and why it was escalated. "
                               "Use only the facts below.\n\n" + summary)
            recap = getattr(recap, "content", str(recap)).strip()
            if recap:
                summary = summary.replace("\n\n**Issue (what they asked)**", f"\n\n**In short:** {recap}\n\n**Issue (what they asked)**", 1)
        except Exception:  # the summary is complete without the recap
            pass

    AuditLog().write(email, "escalation", f"{ticket['id']} {decision.priority} to {decision.queue}")
    return Handoff(
        escalated=True,
        summary=summary,
        user_message=_employee_message(decision, ticket, state, when),
        priority=decision.priority,
        queue=decision.queue,
        category=cat,
        reasons=decision.reasons,
        ticket=ticket,
        github_issue=_github_issue(state, decision, ticket, summary, cat),
        status_check=status_check,
        duration_s=round(time.perf_counter() - started, 3),
    )
