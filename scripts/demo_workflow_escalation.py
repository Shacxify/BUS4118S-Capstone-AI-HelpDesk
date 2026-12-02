"""Run the Workflow and Escalation Agents on the demo scenarios.

    python scripts/demo_workflow_escalation.py          # all scenarios
    python scripts/demo_workflow_escalation.py 1 7      # just scenarios 1 and 7
    python scripts/demo_workflow_escalation.py --list   # list scenarios

No LangGraph, model or API key needed: this calls the same agent functions the
graph uses, in the same order (workflow -> escalation rules -> escalation).
Each scenario starts as if Intake had already classified it.
Every run starts from fresh mock data.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agents.escalation import escalation_agent  # noqa: E402
from app.agents.workflow import workflow_agent  # noqa: E402
from app.escalation.rules import route_after_workflow  # noqa: E402  (what app/graph.py uses)
from app.workflow import mock_systems  # noqa: E402
from app.workflow.mock_systems import MockOutbox  # noqa: E402

SCENARIOS = [
    # (title, state). States carry only what the Intake/Knowledge Agents would have written.
    ("Password reset: forgot password",
     {"user_message": "I forgot my password, can you reset it?", "user_email": "jane.doe@company.com",
      "intake_category": "password_reset", "intake_priority": "medium"}),
    ("Password reset: locked-out remote worker",
     {"user_message": "I'm locked out of my account and I work from home", "user_email": "sam.patel@company.com"}),
    ("Ticket creation: broken hardware",
     {"user_message": "My laptop screen is cracked, can you open a ticket?", "user_email": "jane.doe@company.com",
      "intake_category": "hardware", "intake_priority": "medium"}),
    ("System check: repeated lockouts",
     {"user_message": "Can you check my account? It keeps locking me out", "user_email": "sam.patel@company.com",
      "intake_category": "system_check"}),
    ("System check: VPN problem (known incident)",
     {"user_message": "Is the VPN down? It keeps dropping every few minutes", "user_email": "jane.doe@company.com",
      "intake_category": "system_check", "intake_priority": "medium"}),
    ("Escalation: reset with no MFA device",
     {"user_message": "I'm locked out and I lost my phone", "user_email": "tom.lee@company.com",
      "intake_category": "password_reset"}),
    ("Escalation: MFA denied during reset",
     {"user_message": "Please reset my password", "user_email": "maria.garcia@company.com",
      "intake_category": "password_reset"}),
    ("Escalation: disabled account",
     {"user_message": "I can't log in, says my account is disabled", "user_email": "alex.kim@company.com"}),
    ("Escalation: Knowledge Agent declined",
     {"user_message": "How do I request a second monitor for working from home?", "user_email": "jane.doe@company.com",
      "intake_category": "knowledge", "intake_priority": "low",
      "rag_query": "How do I request a second monitor for working from home?",
      "retrieved_docs": [{"id": "software_install_guide-3", "title": "Software Install Guide §3", "score": 0.21}],
      "knowledge_answer": "I couldn't find this in the IT knowledge base, so I'm passing it to the IT team.",
      "escalation_required": True,
      "escalation_reason": "No section scored above the cutoff (0.21 < 0.32)."}),
    ("Escalation: possible phishing",
     {"user_message": "I clicked a link in a weird email and now I'm getting MFA prompts I didn't request",
      "user_email": "jane.doe@company.com", "intake_category": "security", "intake_priority": "high"}),
          ("Password reset: my test user",
     {"user_message": "I'm locked out of my account, please help", "user_email": "johannkurzweil.deboda@company.com"}),
]

_COLOR = sys.stdout.isatty() or bool(__import__("os").environ.get("FORCE_COLOR"))
BOLD, DIM, GREEN, RED, YELLOW, CYAN, RESET = (
    ("\033[1m", "\033[2m", "\033[32m", "\033[31m", "\033[33m", "\033[36m", "\033[0m") if _COLOR else ("",) * 7
)


def run_pipeline(state: dict) -> dict:
    """Same path as app/graph.py: workflow -> route_after_workflow -> escalation.
    Knowledge-Agent and security cases go straight to escalation, as Intake/Knowledge would send them."""
    state = dict(state)
    if state.get("intake_category") in ("knowledge", "security"):
        state.update(escalation_agent(state))
        return state
    state.update(workflow_agent(state))
    if route_after_workflow(state) == "escalation":
        state.update(escalation_agent(state))
    return state


def show(n: int, title: str, initial: dict, final: dict, seconds: float) -> None:
    print(f"\n{BOLD}{'=' * 78}{RESET}")
    print(f"{BOLD}Scenario {n}: {title}{RESET}")
    print(f"{'=' * 78}")
    print(f"{CYAN}Employee ({initial['user_email']}):{RESET} {initial['user_message']}")

    wf = final.get("workflow_result")
    if wf:
        print(f"\n{BOLD}Workflow Agent -> {wf['action']}{RESET}")
        for s in wf["steps"]:
            icon = {"ok": f"{GREEN}[ok]  {RESET}", "failed": f"{RED}[stop]{RESET}", "skipped": f"{DIM}[skip]{RESET}"}[s["status"]]
            print(f"  {icon} {s['name']}" + (f"{DIM} - {s['detail']}{RESET}" if s["detail"] else ""))
    elif initial.get("intake_category") == "knowledge":
        print(f"\n{BOLD}Knowledge Agent{RESET} {DIM}(from Role 3){RESET}: declined - {initial['escalation_reason']}")

    if final.get("escalated"):
        print(f"\n{YELLOW}{BOLD}Escalation Agent -> {final['escalation_queue']} ({final['escalation_priority']}){RESET}")
        for r in final["escalation_reasons"]:
            print(f"  {YELLOW}-{RESET} {r}")
        print(f"\n{DIM}--- hand-off summary for the technician ---{RESET}")
        print(final["escalation_summary"])
        print(f"{DIM}--- GitHub issue payload for MCP (Role 5) ---{RESET}")
        gi = final["github_issue"]
        print(f"  title:  {gi['title']}\n  labels: {', '.join(gi['labels'])}")
    else:
        print(f"\n{GREEN}{BOLD}Resolved without a person.{RESET}")

    print(f"\n{CYAN}Help desk reply:{RESET}\n{final.get('answer', '')}")
    sent = MockOutbox().messages_for(initial["user_email"])
    if sent and wf and wf["action"] == "password_reset" and wf["success"]:
        masked = sent[-1]["body"].split(" is ")[1][:2] + "*" * 14
        print(f"\n{DIM}Mock outbox: one-time password sent to {sent[-1]['to']} by {sent[-1]['channel']} ({masked}){RESET}")
    print(f"\n{DIM}Finished in {seconds * 1000:.0f} ms{RESET}")


def main(argv: list[str]) -> None:
    if "--list" in argv:
        for i, (title, _) in enumerate(SCENARIOS, 1):
            print(f"{i:>2}. {title}")
        return
    picks = [int(a) for a in argv if a.isdigit()] or list(range(1, len(SCENARIOS) + 1))
    mock_systems.reset()
    summary = []
    for n in picks:
        title, state = SCENARIOS[n - 1]
        t0 = time.perf_counter()
        final = run_pipeline(state)
        dt = time.perf_counter() - t0
        show(n, title, state, final, dt)
        summary.append({"scenario": n, "title": title, "escalated": bool(final.get("escalated")),
                        "ticket": final.get("ticket_id"), "seconds": round(dt, 3)})
    if len(picks) > 1:
        print(f"\n{BOLD}Summary{RESET}")
        for row in summary:
            outcome = f"{YELLOW}escalated{RESET}" if row["escalated"] else f"{GREEN}automated{RESET}"
            print(f"  {row['scenario']:>2}. {row['title']:<45} {outcome}  {row['ticket'] or '-':<8} {row['seconds'] * 1000:.0f} ms")
    out = mock_systems.RUNTIME_DIR / "demo_results.json"
    out.write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
