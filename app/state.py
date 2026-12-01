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
