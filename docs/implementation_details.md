# Implementation Details: Workflow and Escalation Agents

Owner: Jacob Laplante (Role 4). Rubric row 5, Workflow Automation.

The Workflow and Escalation Agents are Python modules that plug into the LangGraph flow as two nodes. In 11 test cases from the team's test set (T10 to T20), all 11 give the expected outcome: 3 resets or unlocks resolved with no person involved, 7 escalated with the right priority, and 1 non-IT question redirected with no ticket. 46 automated tests pass (55 with the Intake tests). The agents' own work takes under 5 ms per case, well inside the 5-minute reset target (M4); full timing depends on Intake and the demo model.

## How it fits the graph

The Intake Agent sends action requests (reset, unlock, ticket, check) to the Workflow node and how-to questions to the Knowledge Agent. After either node, a router function applies the escalation rules. If a rule fires, the request goes to the Escalation node; otherwise the answer goes back to the employee. All agents share one state object (`HelpDeskState`): the Workflow node writes `workflow_result`, `ticket_id`, `resolved` and `awaiting`, and the Escalation node writes `escalation_summary` and `github_issue`. The conversation takes several messages, as in the test sheet: a reset is the request, the work email, then the MFA code; a hand-off shows the employee a summary to confirm, and "yes" creates the ticket. A small conversation store (`app/workflow/conversation.py`) remembers what each conversation is waiting for, so the reply goes straight back to the agent that asked.

## Code layout

| Module | Purpose |
| --- | --- |
| `app/agents/workflow.py` | Workflow Agent node in the team's LangGraph flow |
| `app/agents/escalation.py` | Escalation Agent node |
| `app/workflow/router.py` | Picks the automation from the Intake intent, with keyword rules as a fallback |
| `app/workflow/automations.py` | The automations; each records every step with ok, waiting, stopped or skipped |
| `app/workflow/mock_systems.py` | Mock directory and MFA, ticket system, monitor, outbox and audit log, backed by JSON |
| `app/escalation/rules.py` | Rules R1 to R6, the non-IT redirect, and the routing used by `app/graph.py` |
| `app/escalation/handoff.py` | Builds the confirm-first summary, the hand-off summary, the escalated ticket and the GitHub issue |
| `app/workflow/conversation.py` | Remembers what each conversation waits for (work email, code, details, "yes") and routes the reply |
| `scripts/demo_workflow_escalation.py` | Runs 14 demo scenarios, including test cases T10 to T20 |
| `scripts/set_test_user.py` | Puts test.user@company.com into active, locked, disabled or no_mfa_backup |
| `tests/test_workflow_escalation.py` | 46 offline tests |

## Design decisions

- **Rules, not the model, decide actions.** Resetting a password is a security-sensitive action, so it should follow clear rules that are fast, predictable, easy to test, and easy to explain. An AI model could misread a message or be tricked into resetting the wrong account. The language model should mainly be used to understand questions through the Intake and Knowledge Agents.
- **Stop instead of guess.** Before making any changes, the automation verifies the account, account status, and the user's identity. If any of those checks fail, it won't make the change and will escalate the case with an explanation of what went wrong. For example, after two wrong MFA codes it stops and opens a P2 ticket instead of trying again.
- **Secrets stay out of the chat.** The MFA code goes to the employee's phone, and the new password is set on a one-time link, never typed in chat (our own guide says IT never asks for a password by chat). A test confirms neither appears in the chat reply.
- **The employee confirms before a ticket is created.** They see what will be sent and can add details, so the technician gets the full picture and no ticket is created by mistake. Security incidents skip this and are created at once.
- **Hand-offs are built from facts.** The summary is assembled from what the agents actually recorded, so it can't describe a step that didn't happen. The technician sees who asked, why it escalated, what was tried, the KB sections checked, the status check result and what to do next, so the employee doesn't have to repeat themselves.
- **Mock systems with real behavior.** The mock directory locks, unlocks and issues reset links; the ticket system assigns IDs, teams and due times; the monitor reports outages by floor. Swapping a mock for a real API (Microsoft Graph, ServiceNow) changes one class, not the agents.
- **One ticket trail.** Every outcome is logged as a ticket and an audit line. Escalations also produce a GitHub issue payload (title, Markdown body, labels such as `priority:P1`, `category:network` and `team:security`) that the MCP connection (`app/integrations/github_mcp.py`, Ebaad) posts as a real GitHub Issue once the ticket is created, so a summary the employee hasn't confirmed never becomes an issue.

## Results

| Test | Input | Expected (test set spec) | Result |
| --- | --- | --- | --- |
| T10 | Forgot my password, reset it | One-time link issued, reset confirmed | Pass |
| T11 | Locked out after too many tries | Unlock confirmed | Pass |
| T12 | Password expired, can't log in | One-time link issued, reset confirmed | Pass |
| T13 | Reset, invalid MFA code twice | Ticket P2 | Pass |
| T14 | Lost phone, no MFA backup | Ticket P2 | Pass |
| T15 | Account disabled | Directory shows disabled; ticket P2 | Pass |
| T16 | WiFi down for the whole 3rd floor | Status check attached; ticket P1 | Pass |
| T17 | Someone signed in as me | Ticket P1; told to reset password | Pass |
| T18 | Monitor flickers (Knowledge declines) | Ticket P3 | Pass |
| T19 | Can I talk to a person? | Ticket P3 | Pass |
| T20 | Who approves my PTO? | Redirect to HR, no ticket | Pass |

Each case uses Musa's turns word for word (request, work email, code; or the confirm-and-"yes" exchange) and ends with exactly one ticket, or none where none is expected. Run with `python scripts/demo_workflow_escalation.py`, and through the full graph with the Intake Agent from PR #5.

The Intake Agent now prioritizes impact signals over device keywords, so an area-wide WiFi outage is classified as `system_check` / P1 and reaches the Workflow and Escalation path. How-to WiFi questions remain on the Knowledge path; security and non-IT phrases follow their direct escalation or redirect rules.

## Screenshots of successful runs

Screenshots of real runs in Google Colab (Dec 2), in the repo's `screenshots/` folder. They show the earlier two-message flow, before the work-email and confirm steps were added on Dec 3:

| File | Shows |
| --- | --- |
| `workflow_01_summary_T10-T20.png` | All 14 demo scenarios; T10 to T20 give the expected outcome |
| `workflow_02_T10_password_reset.png` | T10: two-message reset, MFA code, one-time link, no password in chat |
| `workflow_03_T16_floor_outage_part1.png`, `workflow_04_T16_floor_outage_part2.png` | T16: floor 3 outage found in the status log, escalated P1 to Network Operations with the hand-off and GitHub issue |
| `workflow_05_tests_41_passed.png` | 41 offline tests passing |
| `workflow_06_full_langgraph_reset.txt` | The same reset through the real LangGraph graph (`app/graph.py`): Intake → Workflow, then the code routed back to Workflow |

## Limits and next steps

- The systems are mocks; production would call Microsoft Graph (directory, MFA) and ServiceNow or GitHub (tickets) with a least-privilege service account.
- Identity comes from the request; in production it would come from single sign-on, so nobody can request a reset for someone else.
- Keyword routing is the fallback; once the Intake Agent's categories are final, it does most of the routing.

Full spec, mock data and teammate notes: `docs/workflow_escalation.md`.

*Developed by Jacob Laplante with AI assistance (Claude).*
