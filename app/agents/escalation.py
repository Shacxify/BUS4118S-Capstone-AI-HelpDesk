"""Escalation Agent: routes unresolved cases to a human technician.

Owner: Jacob Laplante (Role 4, Workflow and Escalation Engineer)

- Applies the escalation rules R1 to R6 (app/escalation/rules.py) to pick
  priority (P1-P3) and team: security, P1, automation stopped, asked for a
  person, repeat contact, not answered.
- Writes a hand-off summary built from what the agents actually recorded
  (issue, category, priority, reason, what was tried, KB sections, status
  check result, next step), so the technician doesn't re-ask.
- Opens an escalated ticket in the right queue, and builds `github_issue`
  (title, Markdown body, category and priority labels) for the MCP GitHub
  connection to post.
- Non-IT questions (HR, facilities) get a redirect and no ticket.
"""
from app.escalation.handoff import escalate
from app.state import HelpDeskState


def escalation_agent(state: HelpDeskState) -> HelpDeskState:
    # Reaching this node means the graph already decided a person may be needed,
    # so force=True guarantees a hand-off even if no specific rule fired.
    handoff = escalate(dict(state), force=True)
    if handoff.redirected_to:
        return {
            "escalated": False,
            "redirected_to": handoff.redirected_to,
            "answer": handoff.user_message,
            "resolved": True,
        }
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
        "resolved": False,
    }
