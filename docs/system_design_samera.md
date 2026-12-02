# AI Help Desk System Design

Owner: Samera Hayer (Role 2, Systems Architect and Intake Agent)

## Product decision

The system is scoped to three repeatable IT-support journeys: WiFi and software how-to questions, password recovery, and issue triage. Intake assigns intent and impact first; the graph then sends the request to the safest specialized agent. A deterministic rule owns security-sensitive actions, while the language model is used for interpretation and grounded answers.

## Architecture

```mermaid
flowchart TD
    U[Employee chat] --> I[Intake Agent]
    I -->|how-to question| K[Knowledge Agent]
    I -->|reset, unlock, check, ticket| W[Workflow Agent]
    I -->|security, HR, facilities| E[Escalation Agent]
    K -->|resolved| End1[Response]
    K -->|unresolved| E
    W -->|safe and complete| End2[Response]
    W -->|stopped or risky| E
    E --> M[MCP GitHub issue]
```

## Shared state contract

| Field | Written by | Used by | Purpose |
|---|---|---|---|
| `user_message`, `user_email` | UI / entry point | all agents | Request and authenticated requester |
| `category`, `priority` | Intake | graph and downstream agents | Intent and P1–P3 impact |
| `rag_query`, `retrieved_docs`, `knowledge_answer` | Knowledge | Escalation / UI | Evidence and grounded answer |
| `workflow_action`, `workflow_result`, `awaiting` | Workflow | graph / Escalation | Automation trace and MFA handoff |
| `resolved`, `escalation_reason` | Knowledge / Workflow | graph | Whether the request can end safely |
| `escalation_summary`, `github_issue` | Escalation | MCP / UI | Human-readable and machine-ready handoff |
| `ticket_id`, `status_check` | Workflow / Escalation | UI / audit | Ticket trail and outage evidence |

## Intake classification and priority

| Signal | Category | Priority | Route |
|---|---|---|---|
| “How do I connect to WiFi?” | `kb_question` / `wifi` | P3 | Knowledge |
| Password reset or expired password | `password_reset` | P3 | Workflow |
| Locked account or repeated lockout | `account_unlock` | P2 | Workflow |
| Whole floor, everyone, outage, or service down | `system_check` | P1 | Workflow |
| Security incident or suspicious sign-in | `report_issue` | P1 | Escalation / Workflow rules |
| Hardware or software failure | `hardware` / `software` | P3 | Workflow ticket creation |
| HR or facilities question | `non_it` | P3 | Escalation redirect; no IT ticket |

The classifier is deterministic for actions that can change an account or create a ticket. This makes the system auditable and keeps a model from guessing a dangerous action. The implementation is intentionally extensible: a future LLM classifier may propose a category, but the rule layer must validate it before execution.

## Workflow examples

1. **Password reset:** Intake → Workflow → find account → verify account state → send MFA → wait for the second message → verify code → issue one-time reset link → audit and resolve. Two failed codes stop the workflow and escalate P2.
2. **Floor outage:** Intake detects area-wide impact → Workflow checks the floor/service log → Escalation receives the status evidence → P1 Network Operations handoff and MCP issue.
3. **Knowledge gap:** Intake → Knowledge → retrieve top three sections → answer with citations or set `resolved=False` → Escalation builds a complete handoff.

## Trade-offs and controls

- Rules are less flexible than a fully model-driven router, but they are faster, testable, and safer for password and ticket actions.
- Pinecone retrieval grounds answers but does not guarantee the answer is present; the score cutoff, citation requirement, and decline path reduce hallucination risk.
- Mock systems make the demo repeatable. Production adapters would replace the mock directory, ticket system, and monitor with least-privilege Microsoft Graph, ServiceNow, or equivalent APIs.
- Escalation preserves prior steps, knowledge sections, and status results so employees do not need to repeat the issue.

## Scaling path

Use one shared state schema, add department-specific knowledge namespaces and access filters, rerank larger retrieval sets, cache common answers, and replay the 20-scenario regression set whenever routing rules or documents change.

