# Slide-ready content: Architecture and Validation

## Slide 1: Four specialized agents keep the help desk safe and explainable

**Subtitle:** Intake classifies intent and impact, then LangGraph routes each request to the safest next step

```mermaid
flowchart LR
    U[Employee request] --> I[Intake\nintent + P1-P3]
    I --> K[Knowledge\nRAG + citations]
    I --> W[Workflow\nreset, ticket, check]
    I --> E[Escalation\nhuman handoff]
    K -->|unresolved| E
    W -->|stopped or risky| E
    E --> M[MCP GitHub issue]
```

**Speaker points**

- All agents share one `HelpDeskState`, so the handoff contains the original request, category, priority, steps already tried, retrieved sections, status checks, and next action.
- Intake routes WiFi how-to questions to Knowledge, password and account requests to Workflow, area-wide outages to a P1 system check, and HR or facilities questions to a redirect without creating an IT ticket.
- Security-sensitive actions stay rule-based. The model can help interpret language, but it cannot guess its way into resetting an account or opening a ticket.

## Slide 2: Testing shows grounded answers and complete human handoffs

**Subtitle:** Offline workflow checks pass the team scenarios, while RAG validation prevents unsupported answers

| Measure | Result | Why it matters |
|---|---:|---|
| Intake routing smoke tests | 5/5 pass | Knowledge, outage, hardware, security, and non-IT paths route correctly |
| Knowledge retrieval, top 3 | 14/14 | Covered questions retrieve the correct guide section |
| Correct citations | 14/14 | Answers identify the source section used |
| Off-topic questions declined | 7/7 | Unsupported requests do not receive made-up answers |
| Unsupported answers | 0 | Decline and escalation controls protect against hallucination |
| Knowledge tester satisfaction | 4.4/5 | 4 of 5 testers preferred the tool to emailing IT |
| Workflow and escalation scenarios | 11/11 pass | Reset, unlock, ticket, outage, security, person request, and HR redirect cases work as specified |

**Speaker points**

- The strongest control is the decline path: when retrieval cannot support an answer, Knowledge sets `resolved=False` and Escalation receives the case.
- The workflow tests also verify that the MFA code is never echoed in chat, passwords are never typed in chat, outage evidence is attached, and non-IT requests create no ticket.
- The current local-model median is about 10.9 seconds, so the next optimization is a hosted demo model or response caching while preserving the same retrieval and safety checks.

**Source note:** Repository validation results in `docs/rag_section.md`, `docs/workflow_escalation.md`, `tests/test_intake_routing.py`, and `tests/knowledge_summary.md`.

