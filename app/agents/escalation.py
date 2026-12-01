"""Escalation Agent: routes unresolved cases to a human technician.

Owner: Jacob Laplante (Role 4, Workflow and Escalation Engineer)

- Applies the escalation rules R1 to R6 (app/escalation/rules.py) to pick
  priority and team: security, critical, automation stopped, asked for a
  person, repeat contact, not answered.
- Writes a hand-off summary built from what the agents actually recorded
  (who asked, what, why it escalated, what was already tried, next step),
  so the technician doesn't re-ask.
- Opens an escalated ticket in the right queue, and builds `github_issue`
  (title, Markdown body, labels) for the MCP GitHub connection to post.
"""
from app.escalation.handoff import escalate
from app.state import HelpDeskState


def escalation_agent(state: HelpDeskState) -> HelpDeskState:
    # Reaching this node means the graph already decided a person is needed,
    # so force=True guarantees a hand-off even if no specific rule fired.
    handoff = escalate(dict(state), force=True)
    return {
        "escalated": True,
        "escalation_summary": handoff.summary,
        "escalation_priority": handoff.priority,
        "escalation_queue": handoff.queue,
        "escalation_reasons": handoff.reasons,
        "escalation_reason": "; ".join(handoff.reasons),
        "ticket_id": handoff.ticket["id"],
        "github_issue": handoff.github_issue,
        "answer": handoff.user_message,
        "resolved": False,
    }
