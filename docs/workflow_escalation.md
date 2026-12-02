# Workflow and Escalation Agents

Owner: Jacob Laplante (Role 4). Rubric row 5, Workflow Automation.

The **Workflow Agent** runs three automations against mock company systems. The
**Escalation Agent** decides who should take a case it can't finish and writes the
hand-off. Which automation runs is decided by rules, not the LLM: a password reset
should never depend on a guess. If a step can't be done safely, the automation
stops, changes nothing, and the case escalates with the reason.

## Code

| Path | What it does |
|---|---|
| `app/agents/workflow.py` | Workflow Agent node |
| `app/agents/escalation.py` | Escalation Agent node |
| `app/workflow/router.py` | Picks the automation from Intake's category, with keyword rules as fallback |
| `app/workflow/automations.py` | `password_reset`, `create_ticket`, `system_check`; every step is recorded |
| `app/workflow/mock_systems.py` | Mock directory, ticket system, monitor, outbox (JSON in `app/workflow/mock_data/`) |
| `app/escalation/rules.py` | Rules R1 to R6, and `route_after_workflow` used by `app/graph.py` |
| `app/escalation/handoff.py` | Hand-off summary, escalated ticket, GitHub issue payload |
| `scripts/demo_workflow_escalation.py` | 10 demo scenarios |
| `tests/test_workflow_escalation.py` | Offline tests |

Runs write to `.runtime/` (git-ignored), a copy of the seed data.

## The automations

**Password reset** (password guide §3): find account → check it's active → verify with an MFA push →
unlock if locked → set a 16-character one-time password (policy §2), must change at next sign-in →
send it to the verified text/authenticator app, never the chat → log a resolved ticket.
Stops and escalates on: account not found, account disabled, no MFA device, MFA denied (→ Security).

**Ticket creation:** classify category and priority → check for a duplicate open ticket (same person,
same category, 72 h) → create it with a team and due time (critical 1 h, high 4 h, medium 8 h, low 24 h).

**Log / system check:** service status and recent errors → requester's sign-in log → decide:
unknown-location sign-ins → Security; service down/degraded → incident; failures from a known device →
old saved password (§4.3); all healthy → suggest a restart or a ticket.

## Escalation rules

| Rule | Fires when | Priority | Team |
|---|---|---|---|
| R1 Security | Phishing, hacked, an MFA prompt they didn't request, etc. | High | Security |
| R2 Critical | Priority is critical | Critical | Service Desk Tier 2 |
| R3 Automation stopped | A workflow step couldn't be completed safely | From the automation | From the automation |
| R4 Asked for a person | "Talk to a person", "technician", "escalate" | Medium | Service Desk Tier 1 |
| R5 Repeat contact | 2+ open tickets of this kind in 72 h | High | Service Desk Tier 2 |
| R6 Not answered | Knowledge Agent declined, or nothing handled it, and no other rule fired | Medium | Service Desk Tier 1 |

Highest priority wins; the team comes from the most serious rule.

## State keys (added to `HelpDeskState`)

The agents read `user_message`, `category`, `priority`, `resolved`, `escalation_reason`, and
`user_email` (falls back to the demo user `jane.doe@company.com`).

| Key | Written by | Meaning |
|---|---|---|
| `answer`, `resolved`, `ticket_id` | both | Same meaning as the rest of the graph |
| `workflow_action` | Workflow | `password_reset`, `create_ticket` or `system_check` |
| `workflow_result` | Workflow | Every step with status, `needs_human`, `reason`, `duration_s` |
| `escalated`, `escalation_priority`, `escalation_queue`, `escalation_reasons` | Escalation | Outcome of the rules |
| `escalation_summary` | Escalation | Markdown hand-off: who, what, why, already tried, next step |
| `github_issue` | Escalation | `{title, body, labels}` for MCP |

## For teammates

**Intake (routing):** `password_reset` and `ticket` go to the Workflow Agent. Inside `ticket`, keywords
choose system check vs. new ticket ("is the VPN down", "keeps locking me out" → system check). Two
suggestions: send outage words ("down", "outage") to `ticket` rather than `wifi` when it's a status
question, and add "locking", "cracked", "can't log in" to the keyword lists so those reach the Workflow Agent.

**Knowledge:** set `resolved=False` (and optionally `escalation_reason`) on a decline. The Escalation
Agent puts the reason and the query into the hand-off and labels it `kb-gap`.

**MCP:** `state["github_issue"]` is shaped for the GitHub MCP server's `create_issue`:
`create_issue(owner, repo, title=issue["title"], body=issue["body"], labels=issue["labels"])`.
Labels look like `escalation`, `priority:high`, `team:security`, `automation-stopped`.

## Limits

- The systems are mocks. Production would call Microsoft Graph (directory) and ServiceNow
  (tickets) with a least-privilege service account; only the mock classes change.
- Identity comes from `user_email`; in production it comes from single sign-on, so nobody can
  request a reset for someone else.
