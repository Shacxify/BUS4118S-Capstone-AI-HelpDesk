"""Workflow router: decides which automation a request needs and runs it.

Routing is rule-based on purpose. An action like "reset my password" should
never depend on a language model guessing; the rules are fast, testable and
easy to explain. The Intake Agent's category is used when it's set, and the
keyword rules below are the fallback.
"""

from __future__ import annotations

from .automations import AUTOMATIONS, AutomationResult

# Intake categories (or explicit actions) that map straight to an automation.
CATEGORY_TO_ACTION = {
    "password_reset": "password_reset",
    "password": "password_reset",
    "account_lockout": "password_reset",
    "account_access": "password_reset",
    "create_ticket": "create_ticket",
    "ticket_triage": "create_ticket",
    "hardware": "create_ticket",
    "system_check": "system_check",
    "log_check": "system_check",
    "outage": "system_check",
    "service_status": "system_check",
}

# Keyword fallback, checked in this order.
_RULES = [
    ("password_reset", ["reset my password", "forgot my password", "forgot password", "reset password",
                        "password expired", "locked out", "account is locked", "account locked", "unlock my account",
                        "can't log in", "cannot log in", "can't sign in", "cannot sign in"]),
    ("system_check", ["is the", " down", "outage", "not working for", "check the logs", "check my account",
                      "status of", "is anyone else", "keeps locking", "slow today", "check if"]),
    ("create_ticket", ["open a ticket", "create a ticket", "submit a ticket", "file a ticket", "broken",
                       "cracked", "replace", "new laptop", "new monitor", "request access", "need a"]),
]


# Broad Intake categories: the keyword rules pick the automation, with this default.
BROAD_CATEGORY_DEFAULT = {"ticket": "create_ticket", "unknown": None, "": None}


def choose_action(text: str, category: str = "") -> str | None:
    """Return the automation name for this request, or None if it isn't an action."""
    if category in CATEGORY_TO_ACTION:
        return CATEGORY_TO_ACTION[category]
    lowered = f" {(text or '').lower()} "
    for action, phrases in _RULES:
        if any(p in lowered for p in phrases):
            return action
    return BROAD_CATEGORY_DEFAULT.get(category)


def run(text: str, email: str, category: str = "", priority: str = "") -> AutomationResult | None:
    """Pick and run an automation. Returns None when no automation fits."""
    action = choose_action(text, category)
    if action is None:
        return None
    if action == "password_reset":
        return AUTOMATIONS[action](email, text)
    if action == "create_ticket":
        ticket_category = category if category in ("hardware", "software", "network", "account_access", "security") else None
        return AUTOMATIONS[action](email, text, category=ticket_category, priority=priority or None)
    return AUTOMATIONS[action](email, text)
