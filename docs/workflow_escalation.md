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

**Password reset / account unlock (UC2), three messages** (as in the test sheet):
1. The request. The agent asks for the work email (`awaiting="work_email"`). If the first message already has the email, this step is skipped.
2. The work email. Find the account → check it's active → send a 6-digit MFA code by text or authenticator (`awaiting="mfa_code"`).
3. The user types the code. Wrong code → 1 try left; wrong twice → escalate P2.
4. Unlock if locked. For a password reset, issue a one-time link (15 minutes) where the user sets the new password. **The password is never typed in chat.** Unlock-only requests just unlock.
5. Write an audit line (user, action, time, result) and a resolved ticket, then list the after-reset steps (WiFi, phone email, VPN).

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

**Confirm before creating the ticket** (wireframe screen 8): Escalation first shows the employee what it will send (issue, details they added, what was already tried, status check, priority, team) and asks "Is that right?". Anything they type is added as a detail and the summary is shown again; "yes" creates the ticket; "no" cancels. Exceptions: security incidents (R1) create the ticket right away (screen 11), and a bare "can I talk to a person?" first asks what's going on. After the ticket, "thanks" gets a short "you're all set" with the ticket number, never a second ticket.

**How replies find their way back:** `app/workflow/conversation.py` remembers what each person's conversation is waiting for (`work_email`, `mfa_code`, `details`, `confirm_ticket`, `ticket_open`) in `.runtime/conversations.json`. `route_from_intake` in `app/graph.py` checks it first, so "test.user@company.com", "482913", "I'm on floor 3" or "yes" goes to the agent that asked, whatever Intake labels it.

**Hand-off summary** (also the GitHub issue body): employee, category, priority, team, respond-by time, the issue, reason, every step already tried, KB sections checked, status check result, suggested next step.
**Labels:** `escalation`, `priority:P1`, `category:network`, `team:network-operations`, plus a rule label (`security`, `automation-stopped`, `kb-gap`, ...).
**User message:** ticket ID, team, and timing. Outside Mon to Fri, 8am to 6pm (Pacific): "next business day"; P1 says the on-call technician was alerted.

Outage reports that reach Escalation without a status check get one there, so the result is always attached.

## Test set results (Role 4 cases)

Turns are Musa's, word for word (`test_set_20_tickets`). YES = "Yes, that's right. Please create the ticket."

| Test | Turns | Expected | Result |
|---|---|---|---|
| T10 | Forgot my password, reset it → email → 482913 | Link issued, reset confirmed | Pass |
| T11 | Locked out after too many tries → email → 482913 | Unlock confirmed | Pass |
| T12 | Password expired, can't log in → email → 482913 | Link issued, reset confirmed | Pass |
| T13 | Reset my password → email → 000000 → 000000 → YES | Ticket P2 | Pass |
| T14 | Lost my phone… → email → I don't have a backup code either. → YES | Ticket P2 | Pass |
| T15 | My screen says my account is disabled → email → YES | Directory shows disabled; ticket P2 | Pass |
| T16 | WiFi is down for the whole 3rd floor → I'm on floor 3. → YES | Status attached; ticket P1 | Pass |
| T17 | Someone signed in as me → YES | Ticket P1 (created at once); told to reset password | Pass |
| T18 | Monitor flickers and won't turn on (Knowledge declines) → YES | Ticket P3 | Pass |
| T19 | Can I talk to a person? → My laptop keeps freezing… → YES | Ticket P3 | Pass |
| T20 | Who approves my PTO? | Redirect to HR, no ticket | Pass |

Each case ends with exactly one ticket (or none for T10-T12 and T20). Checked two ways: the demo script (agents called directly), and the full `app/graph.py` with Samera's PR #5 Intake. On `main`'s older keyword Intake, T11, T14 and T15 are misrouted on the first message; PR #5 fixes that. Every case finishes in under 5 ms of agent time; M3 and M4 timing on the full graph depends on Intake and the demo model.

## State keys (in `HelpDeskState`)

The agents read `user_message`, `user_email` (falls back to `test.user@company.com`), `intent` / `category`, `priority`, `resolved`, `escalation_reason`, `rag_query`, `retrieved_docs`.

| Key | Written by | Meaning |
|---|---|---|
| `answer`, `resolved`, `ticket_id` | both | Same meaning as the rest of the graph |
| `workflow_action`, `workflow_result` | Workflow | Automation name; every step with status, `needs_human`, `reason`, `duration_s` |
| `awaiting` | Workflow, Escalation | What the conversation waits for: `work_email`, `mfa_code`, `details`, `confirm_ticket` |
| `escalated`, `escalation_priority`, `escalation_queue`, `escalation_reasons` | Escalation | Outcome of the rules |
| `escalation_summary`, `github_issue` | Escalation | Hand-off text; `{title, body, labels}` for MCP |
| `status_check` | Escalation | Network/service status attached to outage tickets |
| `redirected_to` | Escalation | `"HR"` or `"Facilities"` for non-IT (no ticket) |

## For teammates

**Samera (Intake):** the agents accept the test-set intents (`password_reset`, `account_unlock`, `report_issue`, `kb_question`, `non_it`) and P1-P3 (low/medium/high also work). With the current keyword Intake, "WiFi is down for the whole 3rd floor" goes to Knowledge because of "wifi". Per the path rule, outages should go to Escalation (or Workflow); Escalation runs the status check itself if Workflow didn't. Replies to a question an agent asked (email, code, "yes", details) are routed by `route_from_intake` before your labels are used, so Intake doesn't need to classify them.

**Ebaad (MCP):** Escalation builds the summary and `state["github_issue"]`; `app/integrations/github_mcp.py` posts it as a GitHub Issue through GitHub's MCP server (PR #10). `github_issue` is set only on the turn the ticket is created (the employee's "yes", or at once for security), so the summary preview and the "thanks" reply afterward never post a second issue. Screen 14 can read `priority:` and `category:` labels for status.

**Johann (Knowledge):** set `resolved=False` (and `escalation_reason`) on a decline. Non-IT topics get the HR/Facilities redirect from Escalation, so Knowledge can decline them the normal way.

**Musa (QA):** set the test user's state before each case with `scripts/set_test_user.py`. Send the turns exactly as in your sheet; `python scripts/demo_workflow_escalation.py` runs all of them.

## Limits

- The systems are mocks. Production would call Microsoft Graph (directory, MFA) and ServiceNow or GitHub (tickets) with a least-privilege service account; only the mock classes change.
- Identity comes from `user_email`; in production it comes from single sign-on, so nobody can request a reset for someone else.
- "Still locked after 30 minutes" (Password guide §10) isn't tracked; the user can ask for a person instead (R4).
