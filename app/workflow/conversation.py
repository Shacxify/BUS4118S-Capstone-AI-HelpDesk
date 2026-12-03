"""What each person's conversation is waiting for, between messages.

The graph handles one message per run, so a multi-step exchange (confirm the
work email, type the MFA code, say "yes" to create the ticket) needs a small
memory. It's keyed by the requester and kept in .runtime/conversations.json,
like the other mock systems. In production this would be the chat session store.

    awaiting = "work_email"      Workflow asked for the work email
             = "mfa_code"        Workflow sent a code and waits for it
             = "details"         Escalation asked what's going on (person request)
             = "confirm_ticket"  Escalation showed the summary and waits for "yes"
             = "ticket_open"     A ticket was just created; a "thanks"/"yes" gets an acknowledgment
"""

from __future__ import annotations

import re

from .mock_systems import _load, _save

FILE = "conversations.json"

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
AFFIRMATIVE = re.compile(
    r"^\s*(yes|yeah|yep|yup|correct|right|sure|ok|okay|confirm|that'?s right|that is right|looks good|"
    r"please (create|open|submit)|create (it|the ticket)|go ahead|do it|sounds good)\b", re.I)
NEGATIVE = re.compile(r"^\s*(no|nope|cancel|never ?mind|don'?t|do not|stop)\b", re.I)
THANKS = re.compile(r"^\s*(thanks|thank you|thx|ty|cool|great|perfect|awesome)\b", re.I)


def get(email: str) -> dict | None:
    return _load(FILE).get((email or "").lower())


def set(email: str, value: dict) -> None:  # noqa: A001 - mirrors dict API
    data = _load(FILE)
    data[(email or "").lower()] = value
    _save(FILE, data)


def clear(email: str) -> None:
    data = _load(FILE)
    if data.pop((email or "").lower(), None) is not None:
        _save(FILE, data)


def extract_email(text: str) -> str | None:
    m = EMAIL.search(text or "")
    return m.group(0).lower() if m else None


def is_yes(text: str) -> bool:
    return bool(AFFIRMATIVE.search(text or ""))


def is_no(text: str) -> bool:
    return bool(NEGATIVE.search(text or ""))


def is_thanks(text: str) -> bool:
    return bool(THANKS.search(text or ""))


def route_for(text: str, email: str) -> str | None:
    """Which node should take this message because a conversation is waiting on it, or None.

    Used by app/graph.py right after Intake, so a reply ("482913", "yes",
    "I'm on floor 3") goes back to the agent that asked for it.
    """
    from .automations import extract_code

    pending = get(email)
    if not pending:
        return None
    awaiting = pending.get("awaiting")
    if awaiting == "work_email" and extract_email(text):
        return "workflow"
    if awaiting == "mfa_code" and extract_code(text):
        return "workflow"
    if awaiting in ("details", "confirm_ticket"):
        return "escalation"
    if awaiting == "ticket_open" and (is_yes(text) or is_thanks(text)):
        return "escalation"
    return None
