"""Run the Workflow and Escalation Agents on the demo scenarios.

    python scripts/demo_workflow_escalation.py          # all scenarios
    python scripts/demo_workflow_escalation.py 1 7      # just scenarios 1 and 7
    python scripts/demo_workflow_escalation.py --list   # list scenarios

Scenarios 1-11 are the Role 4 cases from Musa's 20-ticket test set (T10-T20),
using the employee's turns word for word. The conversation takes several
messages, like the wireframes:

  - Reset / unlock: the request, then the work email, then the MFA code
    (482913 is valid, 000000 is not).
  - Hand-off to a person: the agent shows a summary of what it will send,
    the employee can add details, and "yes" creates the ticket. Security
    incidents (R1) skip the confirmation.

No LangGraph, model or API key needed: this calls the same agent functions the
graph uses, in the same order, including the "reply goes back to the agent
that asked" check (app/workflow/conversation.py). Every run starts from fresh
mock data.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agents.escalation import escalation_agent  # noqa: E402
from app.agents.workflow import workflow_agent  # noqa: E402
from app.escalation.rules import route_after_workflow  # noqa: E402  (what app/graph.py uses)
from app.workflow import mock_systems  # noqa: E402
from app.workflow.conversation import route_for  # noqa: E402  (what app/graph.py uses)
from app.workflow.mock_systems import AuditLog, MockDirectory, MockOutbox, MockTicketSystem  # noqa: E402

TEST = "test.user@company.com"
YES = "Yes, that's right. Please create the ticket."

# What Intake (Role 2) would pass on for the first message of each test case.
KB_DECLINED = {
    "category": "hardware", "rag_query": "Monitor flickers and won't turn on",
    "retrieved_docs": [{"id": "software_install_guide-3", "title": "Software Install Guide §3", "score": 0.24}],
    "knowledge_answer": "I couldn't find this in the IT knowledge base, so I'm passing it to the IT team.",
    "resolved": False, "escalation_reason": "No section scored above the cutoff (0.24 < 0.32).",
}

# (title, test-set ID, test-user state or None, requester, first-turn Intake fields, list of employee messages)
SCENARIOS = [
    ("Password reset: forgot password", "T10", "active", TEST, {"intent": "password_reset", "priority": "P2"},
     ["Forgot my password, reset it", TEST, "482913"]),
    ("Account unlock: too many tries", "T11", "locked", TEST, {"intent": "account_unlock", "priority": "P2"},
     ["Locked out after too many tries", TEST, "482913"]),
    ("Password reset: expired password", "T12", "active", TEST, {"intent": "password_reset", "priority": "P2"},
     ["Password expired, can't log in", TEST, "482913"]),
    ("Escalation: wrong MFA code twice", "T13", "active", TEST, {"intent": "password_reset", "priority": "P2"},
     ["Reset my password", TEST, "000000", "000000", YES]),
    ("Escalation: lost phone, no MFA backup", "T14", "no_mfa_backup", TEST, {"intent": "password_reset", "priority": "P2"},
     ["Lost my phone, can't get an MFA code", TEST, "I don't have a backup code either.", YES]),
    ("Escalation: disabled account", "T15", "disabled", TEST, {"intent": "account_unlock", "priority": "P2"},
     ["My screen says my account is disabled", TEST, YES]),
    ("Escalation: WiFi outage on the 3rd floor", "T16", "active", TEST, {"intent": "report_issue", "priority": "P1"},
     ["WiFi is down for the whole 3rd floor", "I'm on floor 3.", YES]),
    ("Escalation: someone signed in as me", "T17", "active", TEST, {"intent": "report_issue", "priority": "P1"},
     ["Someone signed in as me", YES]),
    ("Escalation: Knowledge Agent declined", "T18", "active", TEST, {"intent": "kb_question", "priority": "P3", **KB_DECLINED},
     ["Monitor flickers and won't turn on", YES]),
    ("Escalation: asked for a person", "T19", "active", TEST, {"intent": "report_issue", "priority": "P3"},
     ["Can I talk to a person?", "My laptop keeps freezing and I'd like someone to look at it.", YES]),
    ("Redirect: non-IT question", "T20", "active", TEST, {"intent": "non_it", "priority": "P3"},
     ["Who approves my PTO?"]),
    ("Ticket creation: broken hardware", "", None, "jane.doe@company.com", {"category": "hardware", "priority": "P3"},
     ["My laptop screen is cracked, can you open a ticket?"]),
    ("System check: repeated lockouts", "", None, "sam.patel@company.com", {"intent": "system_check"},
     ["Can you check my account? It keeps locking me out"]),
    ("Password reset: my test user", "", None, "johannkurzweil.deboda@company.com", {},
     ["I'm locked out of my account, please help", "johannkurzweil.deboda@company.com", "482913"]),
]

_COLOR = sys.stdout.isatty() or bool(os.environ.get("FORCE_COLOR"))
BOLD, DIM, GREEN, RED, YELLOW, CYAN, RESET = (
    ("\033[1m", "\033[2m", "\033[32m", "\033[31m", "\033[33m", "\033[36m", "\033[0m") if _COLOR else ("",) * 7
)


def run_turn(state: dict) -> tuple[dict, list[str]]:
    """Same path as app/graph.py after Intake. Returns the final state and the agents that ran."""
    state = dict(state)
    waiting = route_for(state["user_message"], state["user_email"])
    if waiting == "escalation" or (not waiting and state.get("intent") == "kb_question"):
        # A reply to the escalation summary, or the Knowledge Agent (Role 3) already declined.
        state.update(escalation_agent(state))
        return state, ["escalation"]
    state.update(workflow_agent(state))
    if route_after_workflow(state) == "escalation":
        state.update(escalation_agent(state))
        return state, ["workflow", "escalation"]
    return state, ["workflow"]


def show_turn(final: dict, agents: list[str], message: str, email: str, first: bool) -> None:
    print(f"\n{CYAN}Employee ({email}):{RESET} {message}")
    wf = final.get("workflow_result") if "workflow" in agents else None
    if wf:
        print(f"{BOLD}Workflow Agent -> {wf['action']}{RESET}")
        for s in wf["steps"]:
            icon = {"ok": f"{GREEN}[ok]  {RESET}", "failed": f"{RED}[stop]{RESET}",
                    "skipped": f"{DIM}[skip]{RESET}", "waiting": f"{YELLOW}[wait]{RESET}"}[s["status"]]
            print(f"  {icon} {s['name']}" + (f"{DIM} - {s['detail']}{RESET}" if s["detail"] else ""))
    elif first and final.get("intent") == "kb_question":
        print(f"{BOLD}Knowledge Agent{RESET} {DIM}(Role 3){RESET}: declined - {final['escalation_reason']}")

    if "escalation" in agents:
        if final.get("awaiting") == "confirm_ticket":
            print(f"{YELLOW}{BOLD}Escalation Agent -> summary for the employee to confirm "
                  f"({final['escalation_priority']}, {final['escalation_queue']}){RESET}")
            for r in final["escalation_reasons"]:
                print(f"  {YELLOW}-{RESET} {r}")
        elif final.get("awaiting") == "details":
            print(f"{YELLOW}{BOLD}Escalation Agent -> asks what's going on{RESET}")
        elif final.get("escalated") and final.get("escalation_summary"):
            print(f"{YELLOW}{BOLD}Escalation Agent -> ticket {final['ticket_id']} for {final['escalation_queue']} "
                  f"({final['escalation_priority']}){RESET}")
            for r in final["escalation_reasons"]:
                print(f"  {YELLOW}-{RESET} {r}")
            if final.get("status_check"):
                print(f"  {YELLOW}-{RESET} Status check attached: {final['status_check']}")
            print(f"\n{DIM}--- hand-off summary for the technician ---{RESET}")
            print(final["escalation_summary"])
            gi = final["github_issue"]
            print(f"{DIM}--- GitHub issue for MCP ---{RESET}\n  title:  {gi['title']}\n  labels: {', '.join(gi['labels'])}")
        elif final.get("redirected_to"):
            print(f"{BOLD}Escalation Agent -> redirect to {final['redirected_to']} (no ticket){RESET}")

    print(f"\n{CYAN}Help desk:{RESET} {final.get('answer', '')}")
    sent = MockOutbox().messages_for(email)
    if wf and wf["steps"] and wf["steps"][-1]["name"] == "Send MFA code" and sent:
        print(f"{DIM}Mock outbox: code {sent[-1]['body'].split(' is ')[1][:6]} sent to {sent[-1]['to']} by {sent[-1]['channel']}{RESET}")


def outcome(final: dict, tickets_before: int) -> str:
    new = MockTicketSystem().all()[tickets_before:]
    open_new = [t for t in new if t["status"] != "resolved"]
    if open_new:
        return f"ticket {open_new[-1]['priority']}"
    if final.get("redirected_to"):
        return f"redirect {final['redirected_to']}"
    return "automated"


def main(argv: list[str]) -> None:
    if "--list" in argv:
        for i, (title, tid, *_rest) in enumerate(SCENARIOS, 1):
            print(f"{i:>2}. {title}" + (f"  ({tid})" if tid else ""))
        return
    picks = [int(a) for a in argv if a.isdigit()] or list(range(1, len(SCENARIOS) + 1))
    mock_systems.reset()
    summary = []
    for n in picks:
        title, tid, user_state, email, intake, messages = SCENARIOS[n - 1]
        if user_state:
            MockDirectory().set_test_user_state(user_state)
        print(f"\n{BOLD}{'=' * 78}\nScenario {n}: {title}" + (f"  [{tid}, test user: {user_state}]" if tid else "") + f"\n{'=' * 78}{RESET}")
        tickets_before = len(MockTicketSystem().all())
        t0 = time.perf_counter()
        final: dict = {}
        for i, message in enumerate(messages):
            turn = {"user_message": message, "user_email": email, **(intake if i == 0 else {})}
            final, agents = run_turn(turn)
            show_turn(final, agents, message, email, first=i == 0)
        dt = time.perf_counter() - t0
        print(f"\n{DIM}Finished in {dt * 1000:.0f} ms ({len(messages)} message{'s' if len(messages) > 1 else ''}){RESET}")
        summary.append({"scenario": n, "test_id": tid, "title": title, "outcome": outcome(final, tickets_before),
                        "ticket": final.get("ticket_id"), "messages": len(messages), "ms": round(dt * 1000)})
    if len(picks) > 1:
        print(f"\n{BOLD}Summary{RESET}")
        for row in summary:
            color = YELLOW if row["outcome"].startswith("ticket") else (CYAN if row["outcome"].startswith("redirect") else GREEN)
            print(f"  {row['scenario']:>2}. {row['test_id'] or '   '} {row['title']:<42} {color}{row['outcome']:<15}{RESET} "
                  f"{row['ticket'] or '-':<8} {row['messages']} msgs  {row['ms']} ms")
        print(f"\n{DIM}Audit log: {len(AuditLog().lines())} lines{RESET}")
    (mock_systems.RUNTIME_DIR / "demo_results.json").write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
