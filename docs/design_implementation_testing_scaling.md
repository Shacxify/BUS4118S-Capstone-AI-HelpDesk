---
title: "Multi-Agent AI Help Desk for IT Support"
subtitle: "System Design, Implementation, Testing, and Scaling"
---

**BUS4-118S Capstone Project, Fall 2026**

**Team:** Cash Johnson (Product Owner), Samera Hayer (Systems Architect and Intake), Johann De Boda (Knowledge and RAG), Jacob Laplante (Workflow and Escalation), Ebaad Usmani (MCP and Front End), Musa Rana (UX and QA)

**Code:** <https://github.com/Shacxify/BUS4118S-Capstone-AI-HelpDesk>

# 1. Multi-Agent System Design


Owner: Samera Hayer (Role 2, Systems Architect and Intake Agent)

## Product decision

The system is scoped to three repeatable IT-support journeys: WiFi and software how-to questions, password recovery, and issue triage. Intake assigns intent and impact first; the graph then sends the request to the safest specialized agent. A deterministic rule owns security-sensitive actions, while the language model is used for interpretation and grounded answers.

## Architecture

![Multi-agent system design: Intake routes to Knowledge, Workflow, or Escalation; Escalation files the ticket through MCP.](architecture.png){width=6.5in}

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



# 2. Implementation Details

## 2.1 Knowledge Agent: RAG integration

![RAG pipeline](rag-pipeline.png){width=6.5in}


### Goal

The Knowledge Agent answers questions that are related to IT based on the guides as for which it then also states the section from which the answer had come from. However, when it doesn't have an answer, it states so and passes the question to the Escalation Agent.

### Knowledge base

The knowledge base has 3 main guides, the WiFi guide, Password Reset guide, and the Software Install guide which are all written for a 1,000 person company. Each of these guides has numbered sections for reference and are referenced when answering as citations.

### Pipeline


flowchart LR
  A [3 guides, Markdown] --> B[Split by numbered section<br>48 chunks]
  B --> C[Pinecone index it-helpdesk-kb<br>embeds with llama-text-embed-v2]
  Q[Employee question] --> D[Pinecone search<br>top 3 + scores]
  C --> D
  D --> E{Score >= 0.32?}
  E -- no --> X[Decline + escalate]
  E -- yes --> F[LLM answers only from<br>the sections, tags steps 1 2]
  F --> G{NOT_IN_DOCS?}
  G -- yes --> X
  G -- no --> H[Answer + Sources list<br>built from the records]


### Chunking

Each of the numbered sections become one chunk creating a total of 48 chunks with 15 being WiFi, 16 being password, and 17 being software. This works because each section is already short and answers a single question so cutting them up would split the steps apart. In terms of how they are structured, it starts with the guide title and heading which is very helpful for reference.

### Embeddings

An embedding is text that is turned into numbers so that text with meanings that are similar get similar numbers. In this case, Pinecone is used which turns each chunk into 1,024 numbers as for which is then also used for the questions for comparability

### Vector store

The data lives in an index witin Pinecone named it-helpdesk-kb which is on the free Starter plan with 48 records in the it-kb namespace. Each record within stores the section text alongside the guide name and section number for citations. The text is also setup for keyword search which can be helpful later down the line with exact error codes.

### Retrieval and the cutoff

When a question comes in, Pinecone returns the 3 closest section alongside with a respective score for ranking purposes however, any score under 0.32 gets dropped.

We chose 0.32 because real questions scored between 0.375 t 0.599 and off topic ones scored below 0.32 so that 0.32 sits in that middle gap.

### Grounding and hallucination controls

1) Score cutoff - if no section score higher than 0.32, the agent says no before the model even runs to avoid off topic questions.

2) Cite or decline prompt - the model can only use what it is given and reference it. If otherwise, it needs to state it saying "NOT_IN_DOCS" and not answer the question

3) Citations built by code - The code builds the sources list form actual records so that the citation can't hallucinate and reference what doesn't exist. If the model forgets, the code still adds to top section to ensure guarantee.

4) Temperature 0 - the same question always gets the same answer.

5) Escalation - Every decline sets "escalation required", so it can be outsources to a human.


### Privacy

- Pinecone only stores the three guides and nothing on the user end is saved.
- The API key is kept in a local .env that is never leaked via commit to GitHub, other teammates get their own separate team key
- During development, the AI model only runs locally on laptop so test questions never leave it with the final demo using a demo model through its API.

### Results

18 test questions: 14 the guides cover, 4 they don't (parental leave, printer jam, cafeteria menu, monitor reimbursement). Run on Nov 20 with llama3.1 on a laptop, cutoff 0.32, top 3.

| Metric | Result | Target |
|---|---|---|
| Right section retrieved (top 3) | 14/14 (100%) | |
| Right section ranked first | 14/14 (100%) | |
| Answered with the correct citation | 14/14 (100%) | |
| Off-topic questions declined | 4/4 (100%) | 4 of 4 |
| Unsupported answers | 0 | 0 |
| Real questions wrongly declined | 0 | 0 |
| Median response time, all 18 | 10.9 s | under 10 s |
| Median response time, 14 answered | 11.5 s (range 6.2 to 36.1 s) | under 10 s |

**What the numbers don't show yet:**
- Speed misses the 10-second target on the local model. The first question includes loading the model. We will re-run the test on [demo model] before the Dec 2 freeze.
- All off-topic declines came from the cutoff, so the NOT_IN_DOCS check hasn't been tested on a real run yet. We are adding 3 near-miss questions (IT-sounding but not in the guides) to test it.


## 2.2 Workflow and Escalation Agents


Owner: Jacob Laplante (Role 4). Rubric row 5, Workflow Automation.

The Workflow and Escalation Agents are Python modules that plug into the LangGraph flow as two nodes. In 11 test cases from the team's test set (T10 to T20), all 11 give the expected outcome: 3 resets or unlocks resolved with no person involved, 7 escalated with the right priority, and 1 non-IT question redirected with no ticket. 46 automated tests pass (55 with the Intake tests). The agents' own work takes under 5 ms per case, well inside the 5-minute reset target (M4); full timing depends on Intake and the demo model.

### How it fits the graph

The Intake Agent sends action requests (reset, unlock, ticket, check) to the Workflow node and how-to questions to the Knowledge Agent. After either node, a router function applies the escalation rules. If a rule fires, the request goes to the Escalation node; otherwise the answer goes back to the employee. All agents share one state object (`HelpDeskState`): the Workflow node writes `workflow_result`, `ticket_id`, `resolved` and `awaiting`, and the Escalation node writes `escalation_summary` and `github_issue`. The conversation takes several messages, as in the test sheet: a reset is the request, the work email, then the MFA code; a hand-off shows the employee a summary to confirm, and "yes" creates the ticket. A small conversation store (`app/workflow/conversation.py`) remembers what each conversation is waiting for, so the reply goes straight back to the agent that asked.

### Code layout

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

### Design decisions

- **Rules, not the model, decide actions.** Resetting a password is a security-sensitive action, so it should follow clear rules that are fast, predictable, easy to test, and easy to explain. An AI model could misread a message or be tricked into resetting the wrong account. The language model should mainly be used to understand questions through the Intake and Knowledge Agents.
- **Stop instead of guess.** Before making any changes, the automation verifies the account, account status, and the user's identity. If any of those checks fail, it won't make the change and will escalate the case with an explanation of what went wrong. For example, after two wrong MFA codes it stops and opens a P2 ticket instead of trying again.
- **Secrets stay out of the chat.** The MFA code goes to the employee's phone, and the new password is set on a one-time link, never typed in chat (our own guide says IT never asks for a password by chat). A test confirms neither appears in the chat reply.
- **The employee confirms before a ticket is created.** They see what will be sent and can add details, so the technician gets the full picture and no ticket is created by mistake. Security incidents skip this and are created at once.
- **Hand-offs are built from facts.** The summary is assembled from what the agents actually recorded, so it can't describe a step that didn't happen. The technician sees who asked, why it escalated, what was tried, the KB sections checked, the status check result and what to do next, so the employee doesn't have to repeat themselves.
- **Mock systems with real behavior.** The mock directory locks, unlocks and issues reset links; the ticket system assigns IDs, teams and due times; the monitor reports outages by floor. Swapping a mock for a real API (Microsoft Graph, ServiceNow) changes one class, not the agents.
- **One ticket trail.** Every outcome is logged as a ticket and an audit line. Escalations also produce a GitHub issue payload (title, Markdown body, labels such as `priority:P1`, `category:network` and `team:security`) that the MCP connection (`app/integrations/github_mcp.py`, Ebaad) posts as a real GitHub Issue once the ticket is created, so a summary the employee hasn't confirmed never becomes an issue.

### Results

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

### Screenshots of successful runs

Screenshots of real runs in Google Colab (Dec 2), in the repo's `screenshots/` folder. They show the earlier two-message flow, before the work-email and confirm steps were added on Dec 3:

| File | Shows |
| --- | --- |
| `workflow_01_summary_T10-T20.png` | All 14 demo scenarios; T10 to T20 give the expected outcome |
| `workflow_02_T10_password_reset.png` | T10: two-message reset, MFA code, one-time link, no password in chat |
| `workflow_03_T16_floor_outage_part1.png`, `workflow_04_T16_floor_outage_part2.png` | T16: floor 3 outage found in the status log, escalated P1 to Network Operations with the hand-off and GitHub issue |
| `workflow_05_tests_41_passed.png` | 41 offline tests passing |
| `workflow_06_full_langgraph_reset.txt` | The same reset through the real LangGraph graph (`app/graph.py`): Intake → Workflow, then the code routed back to Workflow |

### Limits and next steps

- The systems are mocks; production would call Microsoft Graph (directory, MFA) and ServiceNow or GitHub (tickets) with a least-privilege service account.
- Identity comes from the request; in production it would come from single sign-on, so nobody can request a reset for someone else.
- Keyword routing is the fallback; once the Intake Agent's categories are final, it does most of the routing.

Full spec, mock data and teammate notes: `docs/workflow_escalation.md`.

*Developed by Jacob Laplante with AI assistance (Claude).*


## 2.3 MCP integration: tickets as GitHub Issues


Owner: Ebaad Usmani

Rubric criterion 7 asks for a real Model Context Protocol integration. This one is real: tickets go to GitHub through GitHub's official MCP server, and you can see them in the repo's [Issues tab](https://github.com/Shacxify/BUS4118S-Capstone-AI-HelpDesk/issues).

There are two MCP clients, both talking to the same server:

| Client | What it does | Config |
|---|---|---|
| **VS Code** (Copilot agent mode) | A person asks in chat ("open an issue for HD-1004…") and Copilot calls the GitHub MCP tools | `.vscode/mcp.json` |
| **The help desk app** (Python MCP SDK) | When an agent opens a ticket, the app creates the matching GitHub Issue automatically | `app/integrations/github_mcp.py` |

```
Employee ──> chat screen ──> LangGraph agents ──> ticket HD-1004
                                                     │
                       app/integrations/github_mcp.py  (MCP client)
                                                     │  MCP: initialize → list_tools → call_tool("issue_write", method="create")
                                                     v
VS Code (MCP client) ──────────────────────> GitHub MCP server (api.githubcopilot.com/mcp)
                                                     │
                                                     v
                                    GitHub Issue #N with priority, category, and team labels
```

### Why MCP instead of calling the GitHub API directly

- **Discovery, not hard-coding.** The client asks the server which tools exist (`list_tools`) and gets each tool's input schema. Our code checks that `issue_write` is there before calling it.
- **One protocol for every tool.** The same `initialize / list_tools / call_tool` handshake works for any MCP server (Jira, Slack, ServiceNow). Swapping GitHub for a real ITSM tool means pointing at a different server, not rewriting the Workflow Agent.
- **Same tools for people and agents.** VS Code and our agents use the exact same server and tools, so a technician in VS Code and the Escalation Agent create identical issues.
- **Auth lives at the connection.** The token is sent once when the session opens. The agents never handle GitHub credentials or build HTTP requests.

### 1. VS Code → GitHub (Copilot agent mode)

Needs VS Code 1.101+ with GitHub Copilot (free with the GitHub Student Developer Pack).

1. Open this repo folder in VS Code. `.vscode/mcp.json` is already there:
   ```json
   { "servers": { "github": { "type": "http", "url": "https://api.githubcopilot.com/mcp/" } } }
   ```
2. Open `.vscode/mcp.json` and click **Start** above `"github"`. VS Code opens a GitHub sign-in in your browser. Allow it.
3. Open Copilot Chat (⌃⌘I on Mac, Ctrl+Alt+I on Windows), switch the mode dropdown to **Agent**, and click the tools icon. You should see the GitHub tools listed (`issue_write`, `list_issues`, ...).
4. Ask:
   > Create an issue in Shacxify/BUS4118S-Capstone-AI-HelpDesk titled "[HD-TEST] VS Code MCP check" with label "mcp-test" and body "Created from VS Code through the GitHub MCP server."
5. Copilot shows the `issue_write` call. Click **Continue**. The issue appears in the repo.

Screenshot the tool call and the new issue as `screenshots/mcp_04_vscode_agent_issue.png`.

### 2. Help desk app → GitHub

1. Add to `.env`:
   ```bash
   GITHUB_MCP_ENABLED=true
   GITHUB_TOKEN=github_pat_...        # fine-grained PAT: this repo only, Issues read/write
   GITHUB_REPO=Shacxify/BUS4118S-Capstone-AI-HelpDesk
   ```
   No `GITHUB_TOKEN`? It falls back to your `gh auth login` token for local dev.
2. Check the connection (read-only, creates nothing):
   ```bash
   python -m app.integrations.github_mcp --check
   ```
   ```
   Connected to github-mcp-server as <your-login>
   Repo: Shacxify/BUS4118S-Capstone-AI-HelpDesk   Issue creation: ON
   Issue tools: add_issue_comment, issue_read, issue_write, list_issues, ...
   ```
3. Start the chat screen and open a ticket:
   ```bash
   uvicorn app.web.server:app --reload      # http://127.0.0.1:8000
   ```
   Try "WiFi is down for the whole 3rd floor" then "yes", or "My laptop screen is cracked". The reply links the new GitHub Issue, and the Tickets panel lists it.

#### What becomes an issue

| Case | Issue? | Payload from |
|---|---|---|
| Escalation (after the employee says "yes", or right away for security) | Yes | Escalation Agent's `github_issue`: title `[HD-1004] ...`, Markdown hand-off summary, labels `escalation`, `priority:P1`, `category:network`, `team:network-operations`, rule labels |
| Workflow Agent opens a ticket itself (e.g. hardware) | Yes | Ticket record: labels `workflow`, `priority:P3`, `category:hardware`, `team:desktop-support` |
| Automation resolved it (password reset done) | No | Logged as resolved in the mock ticket system only |
| Redirect to HR/Facilities | No | No ticket |

If the MCP call fails (bad token, no network), the ticket still exists in the mock system and the chat shows why the issue wasn't created. The conversation never breaks.

The mock ticket system restarts at HD-1001 whenever it's reset, so before creating an issue the client calls `list_issues` over MCP. If that ticket ID is already on GitHub, the new title gets a timestamp: `[HD-1001 · Dec 03 18:40] ...` (see #11).

`GITHUB_MCP_ENABLED` is off by default so tests and practice runs don't fill the repo with issues. The tests in `tests/test_mcp_and_chat.py` mock the MCP call.

# 3. Testing and Validation

| Measure | Result | Why it matters |
|---|---:|---|
| Intake routing smoke tests | 5/5 pass | Knowledge, outage, hardware, security, and non-IT paths route correctly |
| Knowledge retrieval, top 3 | 14/14 | Covered questions retrieve the correct guide section |
| Correct citations | 14/14 | Answers identify the source section used |
| Off-topic questions declined | 7/7 | Unsupported requests do not receive made-up answers |
| Unsupported answers | 0 | Decline and escalation controls protect against hallucination |
| Knowledge tester satisfaction | 4.4/5 | 4 of 5 testers preferred the tool to emailing IT |
| Workflow and escalation scenarios | 11/11 pass | Reset, unlock, ticket, outage, security, person request, and HR redirect cases work as specified |

**What the results show**

- The strongest control is the decline path: when retrieval cannot support an answer, Knowledge sets `resolved=False` and Escalation receives the case.
- The workflow tests also verify that the MFA code is never echoed in chat, passwords are never typed in chat, outage evidence is attached, and non-IT requests create no ticket.
- The current local-model median is about 10.9 seconds, so the next optimization is a hosted demo model or response caching while preserving the same retrieval and safety checks.

## Knowledge Agent evaluation detail

| Metric | Result |
|---|---|
| Right section retrieved (top 3) | 14/14 (100%) |
| Answered with the correct citation | 14/14 (100%) |
| Off-topic questions correctly declined | 4/4 (100%) |
| Unsupported answers (target 0) | 0 |
| Real questions wrongly declined | 0 |
| Citations added by code (model forgot) | 6 |
| Median response time | 10.9 s |

Model: ollama (llama3.1), top_k=3, cutoff=0.32, questions=18


Workflow and Escalation test detail is in section 2.2. Run screenshots are in the repository's `screenshots/` folder.

# 4. Scaling Plan


Our current prototype has 3 guides and 48 sections as a real company of about 1,000 people would have hundreds of documents across multiple divisions and this section covers what changes as it grows.

## 1. More content, same pipeline

When there is new content, the new documents get loaded on a schedule form where they already exist. Each section already has a fixed ID so that re-loading just updates it instead of adding a copy. Only the changed files get re-embedded.

## 2. Namespaces and filters

Each department gets their own namespace and the intake agent's category picks which namespace to search which keeps searches small and controls who can see what. Alongside this, filters such as guide, operating system, or office narrow the results down even more.

## 3. Better retrieval for a bigger knowledge base

- Keyword plus meaning search : exact strings like error 1603 match better through keyword search, this means that you'd run both searches and combine the results.
- Reranking : pull the top 10 sections and enable a reranking model to sort them so that the best 3 are sent to the AI
- Re-tune the cutoff : 0.32 came from the 18 test questions, so re-test and adjust it as the documents continue to grow.

## 4. Load and speed

As the traffic grows, pinecone handles more searches on its own. The Knowledge Agent doesn't store anything in between requests so that you can run more copies of it. However, most of the wait comes from the AI model, not the search so a hosted model and caching common answers can help out with the speed issue the most.

## 5. Cost

| Plan | Price | Fits |
|---|---|---|
| Starter | Free (2 GB storage, about 2M writes and 1M reads a month) | Our prototype: 48 records uses a tiny fraction |
| Builder | $20/month flat | A pilot with one department |
| Standard | $50/month minimum, then pay for usage | A company-wide rollout |
| Enterprise | $500/month minimum | Large companies needing extra security and support |

Starter and Builder stop at their limits instead of billing extra, so a pilot can't run up a surprise bill.

## 6. Keeping quality from slipping

- Re-run test questions every time the documents change before the new version goes live
- Log every decline as they show IT which topics are missing from the guides
- Add thumbs up or down to the answers and review the thumbs down ones every week.

## 7. Access control

Keep sensitive documents (security runbooks, HR policies) in separate namespaces or indexes with role-based access, and keep an audit log of who searched what.


## System-wide scaling path

Use one shared state schema, add department-specific knowledge namespaces and access filters, rerank larger retrieval sets, cache common answers, and replay the 20-scenario regression set whenever routing rules or documents change.
