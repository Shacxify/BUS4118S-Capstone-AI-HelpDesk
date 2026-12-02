# AI Help Desk: Multi-Agent IT Support

BUS4-118S Capstone Project, San José State University, Fall 2026

A LangGraph multi-agent system that handles three IT support use cases:

1. **WiFi troubleshooting** grounded in the company network guide (RAG)
2. **Password reset** automated end to end
3. **Ticket triage** with classification, priority, and escalation to a human

## Team

| Name | Role |
|---|---|
| Cash Johnson | Product owner |
| Samera Hayer | Systems Architect and Intake Agent |
| Musa Rana | TBD |
| Johann De Boda | TBD |
| Jacob Laplante | Workflow and Escalation Engineer |
| Ebaad Usmani | TBD |

Roles match the project plan in the shared Drive folder.

## Architecture

```
User ──> Intake Agent ──> classify request
              │
   ┌──────────┼──────────────┐
   v          v              v
Knowledge   Workflow     Escalation
 Agent       Agent         Agent
(RAG over  (password    (ticket to
  kb/)      reset,       human tech)
            ticketing)
```

| Agent | Job | Code |
|---|---|---|
| Intake | Reads the request, classifies it, routes it | `app/agents/intake.py` |
| Knowledge | Retrieves answers from the knowledge base via embeddings + vector DB | `app/agents/knowledge.py` |
| Workflow | Runs automations: password reset, ticket creation, log checks | `app/agents/workflow.py` |
| Escalation | Hands unresolved cases to a human with full context | `app/agents/escalation.py` |

The graph that wires them together lives in `app/graph.py`.

## Repo layout

```
app/            LangGraph app and the four agents
kb/             Knowledge base docs the Knowledge Agent retrieves from
tests/          Test scenarios and validation results (accuracy, speed, satisfaction)
mcp/            MCP setup: VS Code client connected to GitHub
docs/           Design diagram, implementation, testing, and scaling doc
screenshots/    Screenshots of successful runs (required for submission)
```

## Setup

Requires Python 3.11+.

```bash
git clone https://github.com/Shacxify/BUS4118S-Capstone-AI-HelpDesk.git
cd BUS4118S-Capstone-AI-HelpDesk
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # then fill in your keys
```

### Free local dev with Ollama

Build and test on Ollama so nobody burns API credit.

```bash
ollama pull llama3.1
```

Set `LLM_PROVIDER=ollama` in `.env`. Switch to `LLM_PROVIDER=openai` for final testing and the demo.

## Run

```bash
python -m app.graph "I can't connect to Company-Secure WiFi"
```

### Workflow and Escalation demo (no install, no API key)

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/Shacxify/BUS4118S-Capstone-AI-HelpDesk/blob/main/notebooks/workflow_escalation_demo.ipynb)

Runs the password reset, ticket creation, and system check automations plus the escalation hand-off on mock systems. Locally:

```bash
python scripts/demo_workflow_escalation.py        # 14 scenarios, incl. test set T10-T20
python scripts/set_test_user.py locked            # test.user state: active | locked | disabled | no_mfa_backup
python -m pytest tests -q                         # offline tests
```

Details: `docs/workflow_escalation.md`.

## Submission checklist (due Dec 15, 11:59pm)

- [ ] Code documented and pushed to `main`
- [ ] Screenshots of successful runs in `screenshots/`
- [ ] Design diagram, implementation, testing, and scaling doc in `docs/`
- [ ] Slides exported as PDF (Canvas won't take .pptx)
- [ ] Repo link submitted on Canvas
