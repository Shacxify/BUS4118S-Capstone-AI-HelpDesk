"""Offline tests for the Workflow and Escalation Agents (Role 4).

Run from the repo root:  python -m pytest tests -q
No LangGraph, model or API key needed.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agents.escalation import escalation_agent  # noqa: E402
from app.agents.workflow import workflow_agent  # noqa: E402
from app.escalation.rules import evaluate, route_after_workflow  # noqa: E402
from app.workflow import mock_systems  # noqa: E402
from app.workflow.automations import create_ticket, password_reset, system_check  # noqa: E402
from app.workflow.mock_systems import MockDirectory, MockOutbox, MockTicketSystem, generate_password, meets_policy  # noqa: E402
from app.workflow.router import choose_action  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_data():
    mock_systems.reset()
    yield
    mock_systems.reset()


# ---------- routing ----------
@pytest.mark.parametrize("text,expected", [
    ("I forgot my password", "password_reset"),
    ("I'm locked out of my account", "password_reset"),
    ("Is the VPN down?", "system_check"),
    ("Can you check my account? It keeps locking me out", "system_check"),
    ("My monitor is broken", "create_ticket"),
    ("Please open a ticket for my headset", "create_ticket"),
    ("How do I connect to WiFi?", None),
])
def test_choose_action(text, expected):
    assert choose_action(text) == expected


def test_intake_category_wins_over_keywords():
    assert choose_action("My monitor is broken", category="password_reset") == "password_reset"


def test_broad_ticket_category_uses_keywords():
    # Intake's "ticket" category covers both tickets and checks
    assert choose_action("Is the VPN down?", category="ticket") == "system_check"
    assert choose_action("My screen flickers", category="ticket") == "create_ticket"
    assert choose_action("My screen flickers", category="unknown") is None


# ---------- password reset ----------
def test_password_policy():
    for _ in range(200):
        assert meets_policy(generate_password())


def test_reset_happy_path():
    r = password_reset("jane.doe@company.com")
    assert r.success and not r.needs_human
    assert [s.status for s in r.steps].count("failed") == 0
    user = MockDirectory().get_user("jane.doe@company.com")
    assert user["must_change_password"] is True
    assert MockTicketSystem().get(r.ticket_id)["status"] == "resolved"


def test_reset_never_puts_password_in_chat():
    r = password_reset("jane.doe@company.com")
    sent = MockOutbox().messages_for("jane.doe@company.com")[-1]
    temp = sent["body"].split(" is ")[1].split(".")[0]
    assert temp not in r.message
    assert temp not in str(r.to_dict())


def test_reset_unlocks_locked_account():
    r = password_reset("sam.patel@company.com")
    assert r.success
    assert MockDirectory().get_user("sam.patel@company.com")["locked"] is False
    assert "VPN" in r.message  # remote worker gets the VPN step


@pytest.mark.parametrize("email,queue", [
    ("tom.lee@company.com", "Identity & Access"),   # no MFA device
    ("maria.garcia@company.com", "Security"),        # MFA denied
    ("alex.kim@company.com", "Identity & Access"),   # disabled
    ("nobody@company.com", "Service Desk (Tier 2)"), # not in directory
])
def test_reset_stops_and_asks_for_human(email, queue):
    r = password_reset(email)
    assert not r.success and r.needs_human and r.queue_hint == queue
    # Nothing was changed on a stopped reset
    user = MockDirectory().get_user(email)
    if user:
        assert user["must_change_password"] is False


def test_reset_under_ten_minutes():
    assert password_reset("jane.doe@company.com").duration_s < 600


# ---------- tickets ----------
def test_ticket_created_with_sla():
    r = create_ticket("jane.doe@company.com", "My laptop screen is cracked")
    t = MockTicketSystem().get(r.ticket_id)
    assert t["category"] == "hardware" and t["assigned_to"] == "Desktop Support" and t["priority"] == "medium"


def test_ticket_duplicate_is_merged():
    first = create_ticket("jane.doe@company.com", "My laptop screen is cracked")
    second = create_ticket("jane.doe@company.com", "My laptop screen is still cracked")
    assert second.ticket_id == first.ticket_id
    assert len(MockTicketSystem().all()) == 1


def test_urgent_ticket_is_high():
    r = create_ticket("jane.doe@company.com", "Monitor broken and I have a client meeting in 10 minutes, urgent")
    assert MockTicketSystem().get(r.ticket_id)["priority"] == "high"


# ---------- system check ----------
def test_system_check_degraded_service_escalates():
    r = system_check("jane.doe@company.com", "Is the VPN down?")
    assert r.needs_human and r.queue_hint == "Network Operations"


def test_system_check_down_service_is_critical():
    r = system_check("jane.doe@company.com", "The printer isn't working")
    assert r.needs_human and r.priority_hint == "critical"


def test_system_check_healthy_service():
    r = system_check("jane.doe@company.com", "Is email working?")
    assert r.success and not r.needs_human


def test_system_check_saved_password_lockouts():
    r = system_check("sam.patel@company.com", "It keeps locking me out")
    assert r.success and "iPhone Mail" in r.message


def test_system_check_suspicious_signins_go_to_security():
    r = system_check("tom.lee@company.com", "check my account")
    assert r.needs_human and r.queue_hint == "Security"


# ---------- escalation rules ----------
def test_no_escalation_when_resolved():
    state = {"user_message": "I forgot my password", "user_email": "jane.doe@company.com", "category": "password_reset"}
    state.update(workflow_agent(state))
    assert state["resolved"] is True
    assert route_after_workflow(state) == "__end__"


def test_stopped_automation_routes_to_escalation():
    state = {"user_message": "Please reset my password", "user_email": "maria.garcia@company.com", "category": "password_reset"}
    state.update(workflow_agent(state))
    assert state["resolved"] is False
    assert route_after_workflow(state) == "escalation"


def test_escalation_always_hands_off_when_reached():
    # Intake routes "unknown" straight to escalation; it must still produce a hand-off
    out = escalation_agent({"user_message": "Something weird is happening", "category": "unknown"})
    assert out["escalated"] and out["ticket_id"] and "R6" in out["escalation_reason"]


def test_security_rule():
    d = evaluate({"user_message": "I think I got hacked", "user_email": "jane.doe@company.com"})
    assert d.escalate and d.queue == "Security" and d.priority == "high"


def test_asked_for_human_rule():
    d = evaluate({"user_message": "Can I talk to a person please", "user_email": "jane.doe@company.com"})
    assert d.escalate and d.rules[0].code == "R4"


def test_critical_rule():
    d = evaluate({"user_message": "Whole floor is offline", "intake_priority": "critical"})
    assert d.escalate and d.priority == "critical"


def test_repeat_contact_rule():
    for text in ["Keyboard broken", "Mouse broken too"]:
        MockTicketSystem().create(text, text, "jane.doe@company.com", category="hardware")
    d = evaluate({"user_message": "Still waiting on my keyboard", "user_email": "jane.doe@company.com",
                  "intake_category": "hardware"})
    assert d.escalate and any(r.code == "R5" for r in d.rules)


def test_knowledge_decline_rule():
    d = evaluate({"user_message": "How do I get a parking pass?", "escalation_required": True,
                  "escalation_reason": "No section scored above the cutoff."})
    assert d.escalate and d.rules[0].code == "R6"


def test_highest_priority_wins():
    d = evaluate({"user_message": "I was hacked, let me talk to a person", "intake_priority": "critical"})
    assert d.priority == "critical" and d.queue == "Security"


# ---------- hand-off ----------
def test_handoff_summary_and_github_issue():
    state = {"user_message": "Please reset my password", "user_email": "maria.garcia@company.com",
             "category": "password_reset"}
    state.update(workflow_agent(state))
    out = escalation_agent(state)
    assert out["escalated"]
    s = out["escalation_summary"]
    for part in ["What they asked", "Why it's with a person", "Already tried", "Suggested next step", "STOPPED"]:
        assert part in s
    gi = out["github_issue"]
    assert gi["title"].startswith(f"[{out['ticket_id']}]")
    assert "team:security" in gi["labels"] and "escalation" in gi["labels"]
    assert out["ticket_id"] in out["answer"]


def test_agent_reads_messages_list():
    state = {"messages": [{"role": "user", "content": "I forgot my password"}], "user_email": "jane.doe@company.com"}
    assert workflow_agent(state)["workflow_action"] == "password_reset"


def test_missing_email_uses_demo_user():
    out = workflow_agent({"user_message": "I forgot my password", "category": "password_reset"})
    assert out["resolved"] and "Jane" in out["answer"]
