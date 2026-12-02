"""Workflow router: decides which automation a request needs and runs it.

Routing is rule-based on purpose. An action like "reset my password" should
never depend on a language model guessing; the rules are fast, testable and
easy to explain. The Intake Agent's intent/category is used when it's set,
and the keyword rules below are the fallback.

A reset or unlock takes two messages: the request, then the MFA code. When a
code is pending for this person and the message is a 6-digit code, it goes
straight to verify_code.
"""

from __future__ import annotations

from .automations import (
    AutomationResult,
    create_ticket,
    extract_code,
    start_account_recovery,
    system_check,
    verify_code,
)
from .mock_systems import MockDirectory

# Intake intents/categories that map straight to an automation (test-set labels first).
CATEGORY_TO_ACTION = {
    "password_reset": "password_reset",
    "account_unlock": "account_unlock",
    "password": "password_reset",
    "account_lockout": "account_unlock",
    "create_ticket": "create_ticket",
    "hardware": "create_ticket",
    "system_check": "system_check",
    "log_check": "system_check",
    "outage": "system_check",
    "service_status": "system_check",
}

# Broad intents: the keyword rules pick the automation, with this default.
BROAD_CATEGORY_DEFAULT = {"ticket": "create_ticket", "report_issue": "create_ticket", "unknown": None, "": None}

# Keyword fallback, checked in this order.
_RULES = [
    ("account_unlock", ["unlock my account", "locked out", "account is locked", "account locked", "too many tries",
                        "too many attempts", "keeps locking", "locking me out"]),
    ("password_reset", ["reset my password", "forgot my password", "forgot password", "reset password", "password expired",
                        "expired password", "reset it", "can't log in", "cannot log in", "can't sign in", "cannot sign in",
                        "account is disabled", "account disabled", "mfa code"]),
    ("system_check", ["is the", " down", "outage", "not working for", "whole floor", "check the logs",
                      "check my account", "status of", "is anyone else", "slow today", "check if"]),
    ("create_ticket", ["open a ticket", "create a ticket", "submit a ticket", "file a ticket", "broken", "cracked",
                       "replace", "new laptop", "new monitor", "request access", "need a", "flickers", "won't turn on"]),
]


def _goes_straight_to_escalation(text: str) -> bool:
    """Product Design Doc path rule: security incidents, person requests and non-IT topics skip the Workflow Agent."""
    from app.escalation.rules import HUMAN_PHRASES, NON_IT, SECURITY_PHRASES

    lowered = f" {(text or '').lower()} "
    phrases = SECURITY_PHRASES + HUMAN_PHRASES + [p for group in NON_IT.values() for p in group]
    return any(p in lowered for p in phrases)


def choose_action(text: str, category: str = "") -> str | None:
    """Return the automation name for this request, or None if it isn't an action."""
    if category in CATEGORY_TO_ACTION:
        return CATEGORY_TO_ACTION[category]
    if _goes_straight_to_escalation(text):
        return None
    lowered = f" {(text or '').lower()} "
    for action, phrases in _RULES:
        if any(p in lowered for p in phrases):
            return action
    return BROAD_CATEGORY_DEFAULT.get(category)


def has_pending_code(text: str, email: str) -> bool:
    """True when this message is a 6-digit code and a reset/unlock is waiting for one."""
    return bool(extract_code(text)) and bool(MockDirectory().pending(email))


def run(text: str, email: str, category: str = "", priority: str = "") -> AutomationResult | None:
    """Pick and run an automation. Returns None when no automation fits."""
    if has_pending_code(text, email):
        return verify_code(email, text)
    action = choose_action(text, category)
    if action in ("password_reset", "account_unlock"):
        return start_account_recovery(email, text, mode=action)
    if action == "create_ticket":
        ticket_category = category if category in ("hardware", "software", "network", "account") else None
        return create_ticket(email, text, category=ticket_category, priority=priority or None)
    if action == "system_check":
        return system_check(email, text)
    return None
