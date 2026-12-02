# Workflow and Escalation Agents

Owner: Jacob Laplante (Role 4). Rubric row 5, Workflow Automation.
Matches the Product Design Doc (UC2, UC3, P1-P3) and the Wireframe and Test Set Spec (T10-T20).

The **Workflow Agent** runs the automations against mock systems. The **Escalation Agent**
decides when a person takes over and writes the hand-off. Which automation runs is decided
by rules, not the LLM: a password reset should never depend on a guess. If a step can't be
done safely, the automation stops, changes nothing, and the case escalates with the reason.

## Run it

```bash
python scripts/demo_workflow_escalation.py        # 14 scenarios; 1-11 are test cases T10-T20
python scripts/demo_workflow_escalation.py --list
python scripts/set_test_user.py locked            # active | locked | disabled | no_mfa_backup
python scripts/set_test_user.py --reset           # back to the seed data
python -m pytest tests -q
```

## Mock data (as proposed in the Test Set Spec)

| Item | Value |
|---|---|
| Test user | `test.user@company.com`, state set with `scripts/set_test_user.py` |
| Account states | active, locked, disabled, no_mfa_backup |
| Valid MFA code | `482913` (anything else, e.g. `000000`, is invalid; 2 tries) |
| Network status log | Floor 3: outage since 9:12am. All other floors OK |
| Other users | Jane Doe, Sam Patel, Tom Lee, Maria Garcia, Alex Kim, Johann De Boda (extra demo cases) |

Seed data: `app/workflow/mock_data/`. Runs write to `.runtime/` (git-ignored).

## The automations

**Password reset / account unlock (UC2), two messages:**
1. Find the account (work email) → check it's active → send a 6-digit MFA code by text or authenticator. The turn ends here (`awaiting="mfa_code"`).
2. The user types the code. `app/graph.py` sends a 6-digit message straight to Workflow when a code is pending. Wrong code → 1 try left; wrong twice → escalate P2.
3. Unlock if locked. For a password reset, issue a one-time link (15 minutes) where the user sets the new password. **The password is never typed in chat.** Unlock-only requests just unlock.
4. Write an audit line (user, action, time, result) and a resolved ticket, then list the after-reset steps (WiFi, phone email, VPN).

Stops and escalates (P2, Identity & Access) on: account not found, disabled, no MFA method or backup, MFA failed twice.

**Ticket creation:** category (network, account, software, hardware, other) and priority → duplicate check (same person, same category, similar wording, 72 h) → ticket with team and due time.

**Log / system check:** network status for the user's floor, service status, and the requester's sign-in log. Floor or service outage → P1 to Network Operations with the status attached. Sign-ins from an unknown location → P1 Security. Failures from a known device → old saved password (Password guide §4.3).

## Escalation rules

| Rule | Fires when | Priority | Team |
|---|---|---|---|
| R1 Security | "signed in as me", phishing, an MFA prompt they didn't start, etc. | P1 | Security |
| R2 Critical | Intake set P1 | P1 | Service Desk Tier 2 |
| R3 Automation stopped | A workflow step couldn't be completed safely | From the automation | From the automation |
| R4 Asked for a person | "Talk to a person", "technician", "escalate" | P3 | Service Desk Tier 1 |
| R5 Repeat contact | 2+ open tickets of this kind in 72 h | P2 | Service Desk Tier 2 |
| R6 Not answered | Knowledge declined, or nothing handled it, and no other rule fired | P3 | Service Desk Tier 1 |
| Non-IT | HR or facilities topic, and no rule above fired | No ticket | Redirect to HR / Facilities |

Highest priority wins. Team: Security if R1 fired, else the automation's team (R3), else the first rule's.

**Hand-off summary** (also the GitHub issue body): employee, category, priority, team, respond-by time, the issue, reason, every step already tried, KB sections checked, status check result, suggested next step.
**Labels:** `escalation`, `priority:P1`, `category:network`, `team:network-operations`, plus a rule label (`security`, `automation-stopped`, `kb-gap`, ...).
**User message:** ticket ID, team, and timing. Outside Mon to Fri, 8am to 6pm (Pacific): "next business day"; P1 says the on-call technician was alerted.

Outage reports that reach Escalation without a status check get one there, so the result is always attached.

## Test set results (Role 4 cases)

| Test | Input | Expected | Result |
|---|---|---|---|
| T10 | Forgot my password, reset it | Link issued, reset confirmed | Pass |
| T11 | Locked out after too many tries | Unlock confirmed | Pass |
| T12 | Password expired, can't log in | Link issued, reset confirmed | Pass |
| T13 | Reset, invalid code twice | Ticket P2 | Pass |
| T14 | Lost phone, no MFA backup | Ticket P2 | Pass |
| T15 | Account disabled | Directory shows disabled; ticket P2 | Pass |
| T16 | WiFi down for the whole 3rd floor | Status attached; ticket P1 | Pass |
| T17 | Someone signed in as me | Ticket P1; told to reset password | Pass |
| T18 | Monitor flickers (Knowledge declines) | Ticket P3 | Pass |
| T19 | Can I talk to a person? | Ticket P3 | Pass |
| T20 | Who approves my PTO? | Redirect to HR, no ticket | Pass |

Run with the agents directly (intent and priority given, as Intake would set them). Every case finishes in under 5 ms of agent time; M3 and M4 timing on the full graph depends on Intake and the demo model.

## State keys (in `HelpDeskState`)

The agents read `user_message`, `user_email` (falls back to `test.user@company.com`), `intent` / `category`, `priority`, `resolved`, `escalation_reason`, `rag_query`, `retrieved_docs`.

| Key | Written by | Meaning |
|---|---|---|
| `answer`, `resolved`, `ticket_id` | both | Same meaning as the rest of the graph |
| `workflow_action`, `workflow_result` | Workflow | Automation name; every step with status, `needs_human`, `reason`, `duration_s` |
| `awaiting` | Workflow | `"mfa_code"` while a reset waits for the code |
| `escalated`, `escalation_priority`, `escalation_queue`, `escalation_reasons` | Escalation | Outcome of the rules |
| `escalation_summary`, `github_issue` | Escalation | Hand-off text; `{title, body, labels}` for MCP |
| `status_check` | Escalation | Network/service status attached to outage tickets |
| `redirected_to` | Escalation | `"HR"` or `"Facilities"` for non-IT (no ticket) |

## For teammates

**Samera (Intake):** the agents accept the test-set intents (`password_reset`, `account_unlock`, `report_issue`, `kb_question`, `non_it`) and P1-P3 (low/medium/high also work). With the current keyword Intake, "WiFi is down for the whole 3rd floor" goes to Knowledge because of "wifi". Per the path rule, outages should go to Escalation (or Workflow); Escalation runs the status check itself if Workflow didn't. A 6-digit code while a reset is pending already routes to Workflow (`route_from_intake`).

**Ebaad (MCP):** ticket ownership per the Plan sheet: Escalation builds the summary and `state["github_issue"]`; the Workflow step that posts it is your MCP call: `create_issue(owner, repo, title=issue["title"], body=issue["body"], labels=issue["labels"])`. Screen 14 can read `priority:` and `category:` labels for status.

**Johann (Knowledge):** set `resolved=False` (and `escalation_reason`) on a decline. Non-IT topics get the HR/Facilities redirect from Escalation, so Knowledge can decline them the normal way.

**Musa (QA):** set the test user's state before each case with `scripts/set_test_user.py`. For T10-T13, send the code as a second message.

## Limits

- The systems are mocks. Production would call Microsoft Graph (directory, MFA) and ServiceNow or GitHub (tickets) with a least-privilege service account; only the mock classes change.
- Identity comes from `user_email`; in production it comes from single sign-on, so nobody can request a reset for someone else.
- "Still locked after 30 minutes" (Password guide §10) isn't tracked; the user can ask for a person instead (R4).
