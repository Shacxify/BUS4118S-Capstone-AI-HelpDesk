"""State passed between agents in the graph."""
from typing import Literal, Optional, TypedDict

Category = Literal["wifi", "password_reset", "ticket", "unknown"]


class HelpDeskState(TypedDict, total=False):
    user_message: str
    category: Category
    priority: Literal["low", "medium", "high"]
    answer: Optional[str]
    resolved: bool
    ticket_id: Optional[str]
    escalation_reason: Optional[str]

    # Who is asking. Comes from single sign-on in production; the demo user if missing.
    user_email: Optional[str]

    # Workflow Agent (Role 4)
    workflow_action: Optional[str]          # password_reset | create_ticket | system_check
    workflow_result: Optional[dict]         # every step with status, success, needs_human, reason
    awaiting: Optional[str]                 # "mfa_code" while a reset waits for the user's code

    # Escalation Agent (Role 4)
    escalated: bool
    escalation_summary: Optional[str]       # Markdown hand-off for the technician
    escalation_priority: Optional[str]      # low | medium | high | critical
    escalation_queue: Optional[str]         # e.g. "Security", "Identity & Access"
    escalation_reasons: Optional[list]      # which rules fired (R1 to R6)
    github_issue: Optional[dict]            # {title, body, labels} for the MCP GitHub connection
    status_check: Optional[str]             # network/service status result attached to outage tickets
    redirected_to: Optional[str]            # "HR" or "Facilities" for a non-IT question (no ticket)
