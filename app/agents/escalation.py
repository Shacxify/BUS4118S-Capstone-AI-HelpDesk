"""Escalation Agent: routes unresolved cases to a human technician.

TODO (owner):
- Summarize the case and what was already tried, so the tech doesn't re-ask.
- Open a high-priority ticket and route it to the right queue.
"""
from app.state import HelpDeskState


def escalation_agent(state: HelpDeskState) -> HelpDeskState:
    return {
        "escalation_reason": "Unresolved by automated agents",
        "answer": "Escalation Agent placeholder: handed off to a human technician.",
        "resolved": False,
    }
