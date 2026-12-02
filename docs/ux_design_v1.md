# UX Design v1: AI Help Desk

Owner: Samera Hayer / UX and architecture handoff

## Design principles

1. Show what the system understood before it takes action.
2. Keep security-sensitive steps explicit and never ask for a new password in chat.
3. Preserve one continuous conversation while exposing ticket and escalation status.
4. Make the next user action obvious, especially for MFA and human handoff.

## User flow

```mermaid
flowchart LR
    A[Open chat] --> B[Describe issue]
    B --> C{Intent and impact}
    C --> D[Grounded answer]
    C --> E[Workflow action]
    C --> F[Human handoff]
    E --> G[Resolved or ticket status]
    F --> G
```

## Low-fidelity screen inventory

| # | Screen | Primary content | Main action |
|---:|---|---|---|
| 1 | Welcome | Help Desk title, three example prompts | Start chat |
| 2 | Chat empty | Input field and suggested prompts | Type request |
| 3 | Chat classified | “I understood this as…” category and priority | Confirm / edit |
| 4 | Knowledge answer | Answer with source section chips | Helpful / Need more help |
| 5 | KB decline | Clear limitation and handoff option | Create handoff |
| 6 | Password reset started | Account email and MFA explanation | Send code |
| 7 | MFA entry | Six-digit code field, attempts remaining | Verify code |
| 8 | Reset link issued | One-time link and expiry warning | Open secure reset |
| 9 | Unlock complete | Confirmation and next sign-in steps | Done |
| 10 | Ticket preview | Category, priority, queue, summary | Submit ticket |
| 11 | Ticket created | Ticket ID and expected response time | View status |
| 12 | System check | Floor/service status and evidence | Continue / escalate |
| 13 | Escalation summary | What was tried, reason, priority, team | Confirm handoff |
| 14 | Ticket status | Timeline, queue, SLA, labels | Return to chat |
| 15 | HR/facilities redirect | Correct non-IT destination and explanation | Open destination |

## Text wireframes

```text
┌──────────────────────────────────────────────────────────────┐
│ AI Help Desk                                  [Ticket status] │
├──────────────────────────────────────────────────────────────┤
│ You: WiFi is down for the whole 3rd floor                    │
│                                                              │
│ Intake: I classified this as a P1 network outage.             │
│ [Network outage] [P1]                                        │
│                                                              │
│ Checking the floor status log…                               │
│ Floor 3: outage since 9:12am                                 │
│                                                              │
│ Handoff created: HD-1042                                     │
│ Network Operations was alerted. [View ticket]                │
├──────────────────────────────────────────────────────────────┤
│ Type a message…                                      [Send]  │
└──────────────────────────────────────────────────────────────┘
```

## High-fidelity direction

Use a calm dark navy header, white conversation surface, pale blue agent messages, amber priority badges, and red only for P1/security warnings. Keep the input fixed at the bottom. Every automated step should show a short status label; the full trace belongs in the expandable ticket panel.

