"""State passed between agents in the graph."""
from typing import Literal, Optional, TypedDict

Category = Literal[
    "wifi", "password_reset", "account_unlock", "system_check",
    "report_issue", "hardware", "software", "kb_question", "non_it", "unknown",
]


class HelpDeskState(TypedDict, total=False):
    user_message: str
    category: Category
    priority: Literal["P1", "P2", "P3", "low", "medium", "high"]
    answer: Optional[str]
    resolved: bool
    ticket_id: Optional[str]
    escalation_reason: Optional[str]

    # Who is asking. Comes from single sign-on in production; the demo user if missing.
    user_email: Optional[str]

    # Knowledge Agent (Role 3)
    rag_query: Optional[str]                # the question it searched for
    retrieved_docs: Optional[list]          # top sections from Pinecone, with scores
    knowledge_answer: Optional[str]         # cited answer, or the decline message
    escalation_required: bool               # True when the guides don't cover it

    # Workflow Agent (Role 4)
    workflow_action: Optional[str]          # password_reset | create_ticket | system_check
    workflow_result: Optional[dict]         # every step with status, success, needs_human, reason
    awaiting: Optional[str]                 # what the conversation waits for: work_email, mfa_code, details, confirm_ticket

    # Escalation Agent (Role 4)
    escalated: bool
    escalation_summary: Optional[str]       # Markdown hand-off for the technician
    escalation_priority: Optional[str]      # low | medium | high | critical
    escalation_queue: Optional[str]         # e.g. "Security", "Identity & Access"
    escalation_reasons: Optional[list]      # which rules fired (R1 to R6)
    github_issue: Optional[dict]            # {title, body, labels} for the MCP GitHub connection
    status_check: Optional[str]             # network/service status result attached to outage tickets
    redirected_to: Optional[str]            # "HR" or "Facilities" for a non-IT question (no ticket)
