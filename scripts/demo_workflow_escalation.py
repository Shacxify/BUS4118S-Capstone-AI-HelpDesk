"""Run the Workflow and Escalation Agents on the demo scenarios.

    python scripts/demo_workflow_escalation.py          # all scenarios
    python scripts/demo_workflow_escalation.py 1 7      # just scenarios 1 and 7
    python scripts/demo_workflow_escalation.py --list   # list scenarios

Scenarios 1-11 are the Role 4 cases from Musa's 20-ticket test set (T10-T20 in
"Wireframe and Test Set Spec"). Resets take two messages: the request, then the
MFA code (482913 is valid, 000000 is not).

No LangGraph, model or API key needed: this calls the same agent functions the
graph uses, in the same order. Every run starts from fresh mock data.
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
from app.workflow.mock_systems import AuditLog, MockDirectory, MockOutbox  # noqa: E402
from app.workflow.router import has_pending_code  # noqa: E402

TEST = "test.user@company.com"

# (title, test-set ID, test-user state or None, list of turns). Each turn is the state Intake would pass on.
SCENARIOS = [
    ("Password reset: forgot password", "T10", "active", [
        {"user_message": "Forgot my password, reset it", "user_email": TEST, "intent": "password_reset", "priority": "P2"},
        {"user_message": "482913", "user_email": TEST}]),
    ("Account unlock: too many tries", "T11", "locked", [
        {"user_message": "Locked out after too many tries", "user_email": TEST, "intent": "account_unlock", "priority": "P2"},
        {"user_message": "482913", "user_email": TEST}]),
    ("Password reset: expired password", "T12", "active", [
        {"user_message": "Password expired, can't log in", "user_email": TEST, "intent": "password_reset", "priority": "P2"},
        {"user_message": "482913", "user_email": TEST}]),
    ("Escalation: wrong MFA code twice", "T13", "active", [
        {"user_message": "Reset my password", "user_email": TEST, "intent": "password_reset", "priority": "P2"},
        {"user_message": "000000", "user_email": TEST},
        {"user_message": "000000", "user_email": TEST}]),
    ("Escalation: lost phone, no MFA backup", "T14", "no_mfa_backup", [
        {"user_message": "Lost my phone, can't get an MFA code", "user_email": TEST, "intent": "password_reset", "priority": "P2"}]),
    ("Escalation: disabled account", "T15", "disabled", [
        {"user_message": "My screen says my account is disabled", "user_email": TEST, "intent": "account_unlock", "priority": "P2"}]),
    ("Escalation: WiFi outage on the 3rd floor", "T16", "active", [
        {"user_message": "WiFi is down for the whole 3rd floor", "user_email": TEST, "intent": "report_issue", "priority": "P1"}]),
    ("Escalation: someone signed in as me", "T17", "active", [
        {"user_message": "Someone signed in as me", "user_email": TEST, "intent": "report_issue", "priority": "P1"}]),
    ("Escalation: Knowledge Agent declined", "T18", "active", [
        {"user_message": "Monitor flickers and won't turn on", "user_email": TEST, "intent": "kb_question", "priority": "P3",
         "category": "hardware", "rag_query": "Monitor flickers and won't turn on",
         "retrieved_docs": [{"id": "software_install_guide-3", "title": "Software Install Guide §3", "score": 0.24}],
         "knowledge_answer": "I couldn't find this in the IT knowledge base, so I'm passing it to the IT team.",
         "resolved": False, "escalation_reason": "No section scored above the cutoff (0.24 < 0.32)."}]),
    ("Escalation: asked for a person", "T19", "active", [
        {"user_message": "Can I talk to a person?", "user_email": TEST, "intent": "report_issue", "priority": "P3"}]),
    ("Redirect: non-IT question", "T20", "active", [
        {"user_message": "Who approves my PTO?", "user_email": TEST, "intent": "non_it", "priority": "P3"}]),
    ("Ticket creation: broken hardware", "", None, [
        {"user_message": "My laptop screen is cracked, can you open a ticket?", "user_email": "jane.doe@company.com",
         "category": "hardware", "priority": "P3"}]),
    ("System check: repeated lockouts", "", None, [
        {"user_message": "Can you check my account? It keeps locking me out", "user_email": "sam.patel@company.com",
         "intent": "system_check"}]),
    ("Password reset: my test user", "", None, [
        {"user_message": "I'm locked out of my account, please help", "user_email": "johannkurzweil.deboda@company.com"},
        {"user_message": "482913", "user_email": "johannkurzweil.deboda@company.com"}]),
]

_COLOR = sys.stdout.isatty() or bool(os.environ.get("FORCE_COLOR"))
BOLD, DIM, GREEN, RED, YELLOW, CYAN, RESET = (
    ("\033[1m", "\033[2m", "\033[32m", "\033[31m", "\033[33m", "\033[36m", "\033[0m") if _COLOR else ("",) * 7
)


def run_turn(state: dict) -> dict:
    """Same path as app/graph.py after Intake has classified the message."""
    state = dict(state)
    if state.get("intent") == "kb_question" and not has_pending_code(state["user_message"], state["user_email"]):
        # Knowledge Agent (Role 3) already ran and declined: straight to escalation.
        state.update(escalation_agent(state))
        return state
    state.update(workflow_agent(state))
    if route_after_workflow(state) == "escalation":
        state.update(escalation_agent(state))
    return state


def show_turn(final: dict, turn: dict) -> None:
    print(f"\n{CYAN}Employee ({turn['user_email']}):{RESET} {turn['user_message']}")
    wf = final.get("workflow_result")
    if wf:
        print(f"{BOLD}Workflow Agent -> {wf['action']}{RESET}")
        for s in wf["steps"]:
            icon = {"ok": f"{GREEN}[ok]  {RESET}", "failed": f"{RED}[stop]{RESET}",
                    "skipped": f"{DIM}[skip]{RESET}", "waiting": f"{YELLOW}[wait]{RESET}"}[s["status"]]
            print(f"  {icon} {s['name']}" + (f"{DIM} - {s['detail']}{RESET}" if s["detail"] else ""))
    elif turn.get("intent") == "kb_question":
        print(f"{BOLD}Knowledge Agent{RESET} {DIM}(Role 3){RESET}: declined - {turn['escalation_reason']}")

    if final.get("escalated"):
        print(f"\n{YELLOW}{BOLD}Escalation Agent -> {final['escalation_queue']} ({final['escalation_priority']}){RESET}")
        for r in final["escalation_reasons"]:
            print(f"  {YELLOW}-{RESET} {r}")
        if final.get("status_check"):
            print(f"  {YELLOW}-{RESET} Status check attached: {final['status_check']}")
        print(f"\n{DIM}--- hand-off summary for the technician ---{RESET}")
        print(final["escalation_summary"])
        gi = final["github_issue"]
        print(f"{DIM}--- GitHub issue for MCP ---{RESET}\n  title:  {gi['title']}\n  labels: {', '.join(gi['labels'])}")
    elif final.get("redirected_to"):
        print(f"\n{BOLD}Escalation Agent -> redirect to {final['redirected_to']} (no ticket){RESET}")

    print(f"\n{CYAN}Help desk:{RESET} {final.get('answer', '')}")
    sent = MockOutbox().messages_for(turn["user_email"])
    first_send = wf and wf["steps"] and wf["steps"][-1]["name"] == "Send MFA code"
    if first_send and sent:
        print(f"{DIM}Mock outbox: code {sent[-1]['body'].split(' is ')[1][:6]} sent to {sent[-1]['to']} by {sent[-1]['channel']}{RESET}")


def outcome(final: dict) -> str:
    if final.get("escalated"):
        return f"escalated {final['escalation_priority']}"
    if final.get("redirected_to"):
        return f"redirect {final['redirected_to']}"
    return "automated"


def main(argv: list[str]) -> None:
    if "--list" in argv:
        for i, (title, tid, _, _) in enumerate(SCENARIOS, 1):
            print(f"{i:>2}. {title}" + (f"  ({tid})" if tid else ""))
        return
    picks = [int(a) for a in argv if a.isdigit()] or list(range(1, len(SCENARIOS) + 1))
    mock_systems.reset()
    summary = []
    for n in picks:
        title, tid, user_state, turns = SCENARIOS[n - 1]
        if user_state:
            MockDirectory().set_test_user_state(user_state)
        print(f"\n{BOLD}{'=' * 78}\nScenario {n}: {title}" + (f"  [{tid}, test user: {user_state}]" if tid else "") + f"\n{'=' * 78}{RESET}")
        t0 = time.perf_counter()
        final: dict = {}
        for turn in turns:
            final = run_turn(turn)
            show_turn(final, turn)
        dt = time.perf_counter() - t0
        print(f"\n{DIM}Finished in {dt * 1000:.0f} ms ({len(turns)} message{'s' if len(turns) > 1 else ''}){RESET}")
        summary.append({"scenario": n, "test_id": tid, "title": title, "outcome": outcome(final),
                        "ticket": final.get("ticket_id"), "ms": round(dt * 1000)})
    if len(picks) > 1:
        print(f"\n{BOLD}Summary{RESET}")
        for row in summary:
            color = YELLOW if row["outcome"].startswith("escalated") else (CYAN if row["outcome"].startswith("redirect") else GREEN)
            print(f"  {row['scenario']:>2}. {row['test_id'] or '   '} {row['title']:<42} {color}{row['outcome']:<15}{RESET} "
                  f"{row['ticket'] or '-':<8} {row['ms']} ms")
        print(f"\n{DIM}Audit log: {len(AuditLog().lines())} lines{RESET}")
    (mock_systems.RUNTIME_DIR / "demo_results.json").write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
