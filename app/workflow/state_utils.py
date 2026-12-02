"""Helpers for reading the shared LangGraph state.

Reads HelpDeskState (app/state.py) and also accepts the field names
Johann's Knowledge Agent uses, so the agents keep working if the shared
state grows. If field names change, change them here only.
"""

from __future__ import annotations

import re

DEMO_REQUESTER = "jane.doe@company.com"

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def user_message(state: dict) -> str:
    """The employee's request: first non-empty of the common keys, else the last user message."""
    for key in ("user_message", "question", "input", "request"):
        value = state.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    for msg in reversed(state.get("messages") or []):
        if isinstance(msg, dict):
            if msg.get("role") in ("user", "human") and msg.get("content"):
                return str(msg["content"]).strip()
        elif type(msg).__name__ == "HumanMessage":
            return str(getattr(msg, "content", "")).strip()
    return ""


def requester(state: dict) -> str:
    """Who is asking. In a real deployment this comes from single sign-on, not the message."""
    for key in ("user_email", "requester", "user_id", "email"):
        value = state.get(key)
        if isinstance(value, str) and "@" in value:
            return value.strip().lower()
    found = _EMAIL.search(user_message(state))
    if found:
        return found.group(0).lower()
    return DEMO_REQUESTER


def category(state: dict) -> str:
    for key in ("intake_category", "category", "intent"):
        value = state.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip().lower()
    return ""


def priority(state: dict) -> str:
    for key in ("intake_priority", "priority"):
        value = state.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip().lower()
    return ""
