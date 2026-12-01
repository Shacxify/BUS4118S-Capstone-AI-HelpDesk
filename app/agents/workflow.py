"""Workflow Agent: executes IT automations.

TODO (owner):
- Password reset: verify identity, generate a reset link, log the action.
- Ticket creation: create the ticket (via MCP to GitHub Issues or Jira).
- Log check: pull recent errors for the user's device or account.
"""
import uuid

from app.state import HelpDeskState


def workflow_agent(state: HelpDeskState) -> HelpDeskState:
    if state.get("category") == "password_reset":
        return {
            "answer": "Workflow Agent placeholder: password reset link sent.",
            "resolved": True,
        }

    ticket_id = f"TKT-{uuid.uuid4().hex[:6].upper()}"
    return {
        "ticket_id": ticket_id,
        "answer": f"Ticket {ticket_id} created.",
        "resolved": True,
    }
