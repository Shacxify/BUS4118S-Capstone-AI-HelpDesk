"""Intake Agent: classify intent, impact, and the next graph destination.

The classifier is deliberately deterministic for security-sensitive actions and
offline tests.  A model can be enabled later for language variation, but it is
never allowed to choose a password or ticket action by itself.
"""
import re

from app.state import HelpDeskState


def intake_agent(state: HelpDeskState) -> HelpDeskState:
    msg = state.get("user_message", "").strip().lower()
    # The current product spec routes these topics away from IT ticketing.
    if re.search(r"\bpto\b|\bhr\b|payroll|benefits|vacation approval", msg):
        return {"category": "non_it", "priority": "P3"}
    if any(x in msg for x in ("parking", "badge", "office temperature", "air conditioning", "facilities")):
        return {"category": "non_it", "priority": "P3"}
    if any(x in msg for x in ("signed in as me", "phishing", "didn't start", "did not start", "unknown login")):
        return {"category": "report_issue", "priority": "P1"}
    if any(x in msg for x in ("how do i", "how can i", "where do i", "what is the process", "guide me")):
        return {"category": "kb_question", "priority": "P3"}
    # Account signals must be checked before hardware words such as "screen".
    # For example, "my screen says my account is disabled" is an account case,
    # not a hardware ticket. These cases are P2 because one employee is blocked.
    if any(x in msg for x in (
        "forgot my password", "reset my password", "reset password", "password expired",
        "expired password", "can't log in", "cannot log in", "can't sign in", "cannot sign in",
        "account is disabled", "account disabled", "lost my phone", "lost phone",
        "mfa", "multi-factor", "multifactor",
    )):
        return {"category": "password_reset", "priority": "P2"}
    if any(x in msg for x in ("locked out", "account locked", "too many tries", "keeps locking me out")):
        return {"category": "account_unlock", "priority": "P2"}
    area_outage = bool(re.search(r"whole|everyone|all|floor|outage|down for", msg))
    if area_outage and any(x in msg for x in ("wifi", "wi-fi", "internet", "vpn", "network", "service")):
        return {"category": "system_check", "priority": "P1"}
    if any(x in msg for x in ("wifi", "wi-fi", "internet", "vpn", "network", "ethernet")):
        return {"category": "wifi", "priority": "P3"}
    # The product spec sends ambiguous hardware symptoms to Knowledge first.
    # Knowledge can answer if a guide covers the symptom or decline and let
    # Escalation create the human handoff (T18).
    if any(x in msg for x in ("monitor flicker", "monitor flickers", "monitor won't turn on", "monitor won't start")):
        return {"category": "kb_question", "priority": "P3"}
    if any(x in msg for x in ("screen", "monitor", "keyboard", "mouse", "laptop", "hardware", "cracked", "flicker")):
        return {"category": "hardware", "priority": "P3"}
    if any(x in msg for x in ("software", "install", "application", "app error")):
        return {"category": "software", "priority": "P3"}
    if any(x in msg for x in ("ticket", "broken", "not working", "error", "request")):
        return {"category": "report_issue", "priority": "P3"}
    return {"category": "unknown", "priority": "P3"}
