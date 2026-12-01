"""Workflow Agent: executes IT automations against mock company systems.

Owner: Jacob Laplante (Role 4, Workflow and Escalation Engineer)

Three automations (app/workflow/automations.py):
- Password reset: find account, check status, verify with MFA, unlock,
  set a one-time password, send it to the verified phone/app (never the chat),
  log a resolved ticket.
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
        "resolved": not result.needs_human,
        "ticket_id": result.ticket_id,
    }
    if result.needs_human:
        update["escalation_reason"] = result.reason
    return update
