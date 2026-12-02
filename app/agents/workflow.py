"""Workflow Agent: executes IT automations against mock company systems.

Owner: Jacob Laplante (Role 4, Workflow and Escalation Engineer)

Three automations (app/workflow/automations.py):
- Password reset / account unlock (two messages): find account, check status,
  send a 6-digit MFA code; then check the code (2 tries), unlock, and issue a
  one-time link where the user sets a new password. The password is never
  typed in chat. Writes an audit line and a resolved ticket.
- Ticket creation: classify category and priority, check for duplicates,
  open the ticket with a team and a due time.
- Log / system check: service status and recent errors, plus the requester's
  sign-in log (lockouts, sign-ins from unknown locations).

Which automation runs is decided by rules, not the LLM: an action like a
password reset should never depend on a guess. If any step can't be done
safely, the automation stops, changes nothing, and sets resolved=False so the
graph routes to the Escalation Agent.
"""
from app.state import HelpDeskState
from app.workflow import router
from app.workflow.state_utils import category, priority, requester, user_message


def workflow_agent(state: HelpDeskState) -> HelpDeskState:
    text = user_message(state)
    result = router.run(text, requester(state), category=category(state), priority=priority(state))

    if result is None:
        return {
            "workflow_action": None,
            "resolved": False,
            "escalation_reason": "No automation matches this request.",
        }

    update: HelpDeskState = {
        "workflow_action": result.action,
        "workflow_result": result.to_dict(),
        "answer": result.message,
        # Waiting for the MFA code isn't resolved yet, but it isn't an escalation either:
        # the graph ends the turn and the next message carries the code.
        "resolved": not result.needs_human and not result.awaiting,
        "awaiting": result.awaiting or None,
        "ticket_id": result.ticket_id,
    }
    if result.needs_human:
        update["escalation_reason"] = result.reason
    return update
