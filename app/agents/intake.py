"""Intake Agent: understands and classifies the user request.

TODO (owner):
- Replace the keyword fallback with an LLM classifier (see get_llm()).
- Set priority based on impact (e.g. area-wide outage = high).
"""
from app.state import HelpDeskState


def intake_agent(state: HelpDeskState) -> HelpDeskState:
    msg = state["user_message"].lower()

    if any(w in msg for w in ["wifi", "wi-fi", "internet", "vpn", "network", "ethernet"]):
        category = "wifi"
    elif any(w in msg for w in ["password", "locked out", "lockout", "reset"]):
        category = "password_reset"
    elif any(w in msg for w in ["ticket", "broken", "not working", "error"]):
        category = "ticket"
    else:
        category = "unknown"

    return {"category": category, "priority": "medium"}
