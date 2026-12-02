"""Offline tests for the Workflow and Escalation Agents (Role 4).

Run from the repo root:  python -m pytest tests -q
No LangGraph, model or API key needed. Cases T10-T20 follow Musa's test set
("Wireframe and Test Set Spec"): mock MFA code 482913 valid, 000000 invalid.
"""

import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agents.escalation import escalation_agent  # noqa: E402
from app.agents.workflow import workflow_agent  # noqa: E402
from app.escalation.handoff import escalate, is_after_hours  # noqa: E402
from app.escalation.rules import evaluate, route_after_workflow  # noqa: E402
from app.workflow import mock_systems  # noqa: E402
from app.workflow.automations import create_ticket, system_check  # noqa: E402
from app.workflow.mock_systems import (  # noqa: E402
    TEST_USER, AuditLog, MockDirectory, MockOutbox, MockTicketSystem, normalize_priority,
)
from app.workflow.router import choose_action, has_pending_code  # noqa: E402

GOOD, BAD = "482913", "000000"


@pytest.fixture(autouse=True)
def fresh_data():
    mock_systems.reset()
    yield
    mock_systems.reset()


def turn(message, email=TEST_USER, **extra):
    """One message through the same path as the graph: workflow -> route -> escalation."""
    state = {"user_message": message, "user_email": email, **extra}
    state.update(workflow_agent(state))
    if route_after_workflow(state) == "escalation":
        state.update(escalation_agent(state))
    return state


def set_user(state):
    MockDirectory().set_test_user_state(state)


# ---------- routing ----------
@pytest.mark.parametrize("text,expected", [
    ("Forgot my password, reset it", "password_reset"),
    ("Password expired, can't log in", "password_reset"),
    ("Locked out after too many tries", "account_unlock"),
    ("WiFi is down for the whole 3rd floor", "system_check"),
    ("Can you check my account? It keeps locking me out", "account_unlock"),
    ("My monitor is broken", "create_ticket"),
    ("Someone signed in as me", None),        # security: straight to escalation
    ("Can I talk to a person?", None),        # person request: straight to escalation
    ("Who approves my PTO?", None),           # non-IT: redirect
    ("How do I connect to WiFi?", None),      # how-to: Knowledge
])
def test_choose_action(text, expected):
    assert choose_action(text) == expected


def test_intent_wins_over_keywords():
    assert choose_action("My monitor is broken", category="account_unlock") == "account_unlock"
    assert choose_action("Is the VPN down?", category="report_issue") == "system_check"


def test_priority_words_are_normalized():
    assert [normalize_priority(p) for p in ["P1", "critical", "high", "medium", "low", ""]] == ["P1", "P1", "P2", "P3", "P3", "P3"]


# ---------- UC2: reset and unlock (T10-T15) ----------
def test_T10_reset_two_messages_and_link():
    first = turn("Forgot my password, reset it", intent="password_reset")
    assert first["awaiting"] == "mfa_code" and not first.get("escalated")
    assert route_after_workflow(first) == "__end__"
    assert has_pending_code(GOOD, TEST_USER)
    second = turn(GOOD)
    assert second["resolved"] and "password.company.com/set?token=" in second["answer"]
    user = MockDirectory().get_user(TEST_USER)
    assert user["must_change_password"] and user["reset_link"]          # directory status changed
    assert AuditLog().lines()[-1]["action"] == "password_reset"          # log line


def test_T11_unlock():
    set_user("locked")
    turn("Locked out after too many tries", intent="account_unlock")
    out = turn(GOOD)
    assert out["resolved"] and "unlocked" in out["answer"]
    assert MockDirectory().get_user(TEST_USER)["locked"] is False
    assert "token=" not in out["answer"]  # unlock only, no reset link


def test_T13_wrong_code_twice_escalates_p2():
    turn("Reset my password", intent="password_reset")
    once = turn(BAD)
    assert once["awaiting"] == "mfa_code" and "1 try left" in once["answer"]
    twice = turn(BAD)
    assert twice["escalated"] and twice["escalation_priority"] == "P2"
    assert twice["github_issue"]["title"].endswith("Reset my password")  # original request, not the code
    assert "Find account" in twice["escalation_summary"]                  # earlier steps carried over
    assert MockDirectory().pending(TEST_USER) is None


def test_T14_no_mfa_backup_escalates_p2():
    set_user("no_mfa_backup")
    out = turn("Lost my phone, can't get an MFA code", intent="password_reset")
    assert out["escalated"] and out["escalation_priority"] == "P2" and out["escalation_queue"] == "Identity & Access"


def test_T15_disabled_escalates_p2():
    set_user("disabled")
    out = turn("My screen says my account is disabled", intent="account_unlock")
    assert out["escalated"] and out["escalation_priority"] == "P2"
    assert MockDirectory().get_user(TEST_USER)["status"] == "disabled"


def test_password_never_in_chat():
    turn("Reset my password", intent="password_reset")
    out = turn(GOOD)
    text = str(out)
    assert "password is" not in text.lower()
    assert GOOD not in out["answer"]  # the code goes to the phone, not the chat


def test_code_without_pending_reset_is_not_captured():
    assert not has_pending_code("482913", TEST_USER)


def test_reset_under_five_minutes():
    turn("Reset my password", intent="password_reset")
    assert turn(GOOD)["workflow_result"]["duration_s"] < 300


# ---------- UC3: triage and escalation (T16-T20) ----------
def test_T16_floor_outage_p1_with_status_attached():
    out = turn("WiFi is down for the whole 3rd floor", intent="report_issue", priority="P1")
    assert out["escalated"] and out["escalation_priority"] == "P1"
    assert out["escalation_queue"] == "Network Operations"
    assert "Floor 3: outage since 9:12am" in out["status_check"]
    assert "Floor 3: outage" in out["github_issue"]["body"]


def test_outage_reported_straight_to_escalation_still_gets_status_check():
    out = escalation_agent({"user_message": "WiFi is down for the whole 3rd floor", "user_email": TEST_USER})
    assert out["escalated"] and "Floor 3" in out["status_check"]


def test_other_floor_is_fine():
    r = system_check(TEST_USER, "WiFi is down on the 2nd floor")
    assert r.success and not r.needs_human


def test_floor_mention_without_network_problem_is_ignored():
    r = system_check(TEST_USER, "My monitor on the 3rd floor flickers")
    assert "floor" not in r.data


def test_T17_security_p1():
    out = turn("Someone signed in as me", intent="report_issue", priority="P1")
    assert out["escalated"] and out["escalation_priority"] == "P1" and out["escalation_queue"] == "Security"
    assert "reset your password" in out["answer"]
    assert "security" in out["github_issue"]["labels"]


def test_T18_knowledge_decline_p3():
    out = escalation_agent({"user_message": "Monitor flickers and won't turn on", "user_email": TEST_USER,
                            "category": "hardware", "resolved": False, "knowledge_answer": "declined",
                            "retrieved_docs": [{"id": "software_install_guide-3", "title": "Software §3", "score": 0.24}],
                            "escalation_reason": "No section scored above the cutoff."})
    assert out["escalated"] and out["escalation_priority"] == "P3"
    assert "Software §3" in out["escalation_summary"]  # KB sections listed
    assert "category:hardware" in out["github_issue"]["labels"]


def test_T19_person_request_p3():
    out = turn("Can I talk to a person?", intent="report_issue", priority="P3")
    assert out["escalated"] and out["escalation_priority"] == "P3"


def test_T20_non_it_redirect_no_ticket():
    before = len(MockTicketSystem().all())
    out = turn("Who approves my PTO?", intent="non_it")
    assert not out.get("escalated") and out["redirected_to"] == "HR" and "HR" in out["answer"]
    assert len(MockTicketSystem().all()) == before


def test_summary_has_every_field():
    turn("Reset my password", intent="password_reset")
    turn(BAD)
    out = turn(BAD)
    for part in ["Category:", "Priority:", "Issue", "Reason for escalation", "Already tried",
                 "KB sections checked", "Status check result", "Suggested next step"]:
        assert part in out["escalation_summary"], part
    labels = out["github_issue"]["labels"]
    assert "priority:P2" in labels and "category:account" in labels


def test_after_hours_wording():
    assert is_after_hours(datetime(2026, 12, 1, 19, 0)) and is_after_hours(datetime(2026, 12, 5, 10, 0))
    assert not is_after_hours(datetime(2026, 12, 1, 10, 0))
    state = {"user_message": "Can I talk to a person?", "user_email": TEST_USER}
    night = escalate(state, force=True, when=datetime(2026, 12, 1, 20, 0))
    assert "next business day" in night.user_message
    mock_systems.reset()
    day = escalate(state, force=True, when=datetime(2026, 12, 1, 10, 0))
    assert "within 8 business hours" in day.user_message


def test_p1_after_hours_mentions_on_call():
    h = escalate({"user_message": "Someone signed in as me", "user_email": TEST_USER}, force=True,
                 when=datetime(2026, 12, 1, 22, 0))
    assert "on-call" in h.user_message


# ---------- tickets and system checks ----------
def test_ticket_created_with_sla():
    r = create_ticket("jane.doe@company.com", "My laptop screen is cracked")
    t = MockTicketSystem().get(r.ticket_id)
    assert t["category"] == "hardware" and t["assigned_to"] == "Desktop Support" and t["priority"] == "P3"


def test_ticket_duplicate_is_merged_only_when_similar():
    first = create_ticket("jane.doe@company.com", "My laptop screen is cracked")
    same = create_ticket("jane.doe@company.com", "Laptop screen still cracked")
    other = create_ticket("jane.doe@company.com", "Keyboard dock is broken")
    assert same.ticket_id == first.ticket_id and other.ticket_id != first.ticket_id


def test_blocked_user_ticket_is_p2():
    r = create_ticket("jane.doe@company.com", "Monitor won't turn on and I can't work")
    assert MockTicketSystem().get(r.ticket_id)["priority"] == "P2"


def test_system_check_saved_password_lockouts():
    r = system_check("sam.patel@company.com", "It keeps locking me out")
    assert r.success and "iPhone Mail" in r.message


def test_system_check_suspicious_signins_go_to_security():
    r = system_check("tom.lee@company.com", "check my account")
    assert r.needs_human and r.queue_hint == "Security" and r.priority_hint == "P1"


def test_repeat_contact_rule():
    for text in ["Keyboard broken", "Mouse broken too"]:
        MockTicketSystem().create(text, text, "jane.doe@company.com", category="hardware")
    d = evaluate({"user_message": "Still waiting on my keyboard", "user_email": "jane.doe@company.com", "category": "hardware"})
    assert d.escalate and any(r.code == "R5" for r in d.rules) and d.priority == "P2"


def test_escalation_always_hands_off_when_reached():
    out = escalation_agent({"user_message": "Something weird is happening", "category": "unknown"})
    assert out["escalated"] and out["ticket_id"] and "R6" in out["escalation_reason"]


def test_agent_reads_messages_list():
    state = {"messages": [{"role": "user", "content": "I forgot my password"}], "user_email": TEST_USER}
    assert workflow_agent(state)["workflow_action"] == "password_reset"


def test_test_user_states():
    for state in ["active", "locked", "disabled", "no_mfa_backup"]:
        MockDirectory().set_test_user_state(state)
    assert MockDirectory().get_user(TEST_USER)["mfa_method"] == "none"
    with pytest.raises(ValueError):
        MockDirectory().set_test_user_state("frozen")


def test_mfa_code_goes_to_outbox():
    turn("Reset my password", intent="password_reset")
    assert GOOD in MockOutbox().messages_for(TEST_USER)[-1]["body"]
