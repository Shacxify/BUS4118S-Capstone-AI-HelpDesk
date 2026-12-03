"""Workflow router: decides which automation a request needs and runs it.

Routing is rule-based on purpose. An action like "reset my password" should
never depend on a language model guessing; the rules are fast, testable and
easy to explain. The Intake Agent's intent/category is used when it's set,
and the keyword rules below are the fallback.

A reset or unlock is a short conversation (Product Design Doc, UC2):
  1. the request            -> "What's your work email?"
  2. the work email         -> account checks, then a 6-digit code is sent
  3. the code               -> verify (2 tries), unlock and/or one-time link
If the first message already contains a work email, step 2 is skipped.
What the conversation is waiting for is kept in app/workflow/conversation.py.
"""

from __future__ import annotations

from . import conversation
from .automations import (
    AutomationResult,
    Step,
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
    pending = conversation.get(email) or {}
    account = pending.get("account") or email
    return bool(extract_code(text)) and pending.get("awaiting") == "mfa_code" and bool(MockDirectory().pending(account))


def _ask_work_email(requester: str, text: str, mode: str) -> AutomationResult:
    conversation.set(requester, {"awaiting": "work_email", "owner": "workflow", "action": mode, "request": text})
    what = "reset your password" if mode == "password_reset" else "unlock your account"
    return AutomationResult(
        action=mode, success=True, awaiting="work_email", category="account",
        message=f"I can {what}. First, what's your work email? (for example, firstname.lastname@company.com)",
        steps=[Step("Confirm work email", "waiting", "Asked for the work email")],
        data={"original_request": text},
    )


def _start(requester: str, account: str, request: str, mode: str) -> AutomationResult:
    result = start_account_recovery(account, request, mode=mode)
    result.steps.insert(0, Step("Confirm work email", "ok", account))
    result.data.setdefault("original_request", request)
    if result.awaiting == "mfa_code":
        conversation.set(requester, {"awaiting": "mfa_code", "owner": "workflow", "account": account,
                                     "action": mode, "request": request})
    else:
        conversation.clear(requester)
    return result


def run(text: str, email: str, category: str = "", priority: str = "") -> AutomationResult | None:
    """Pick and run an automation. Returns None when no automation fits.

    `email` is the requester (from sign-in, or the demo test user).
    """
    pending = conversation.get(email) or {}

    # Step 2 of a reset: the work email.
    if pending.get("awaiting") == "work_email" and conversation.extract_email(text):
        return _start(email, conversation.extract_email(text), pending.get("request", ""), pending.get("action", "password_reset"))

    # Step 3 of a reset: the MFA code.
    if pending.get("awaiting") == "mfa_code" and extract_code(text):
        result = verify_code(pending.get("account") or email, text)
        result.steps.insert(0, Step("Confirm work email", "ok", pending.get("account") or email))
        result.data.setdefault("original_request", pending.get("request", ""))
        if not result.awaiting:
            conversation.clear(email)
        return result

    action = choose_action(text, category)
    if action in ("password_reset", "account_unlock"):
        typed = conversation.extract_email(text)
        if typed:  # "reset the password for jane.doe@company.com": no need to ask
            return _start(email, typed, text, action)
        return _ask_work_email(email, text, action)
    if action == "create_ticket":
        ticket_category = category if category in ("hardware", "software", "network", "account") else None
        return create_ticket(email, text, category=ticket_category, priority=priority or None)
    if action == "system_check":
        return system_check(email, text)
    return None
