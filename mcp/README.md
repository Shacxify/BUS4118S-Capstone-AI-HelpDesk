# MCP integration: help desk tickets as real GitHub Issues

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

## Why MCP instead of calling the GitHub API directly

- **Discovery, not hard-coding.** The client asks the server which tools exist (`list_tools`) and gets each tool's input schema. Our code checks that `issue_write` is there before calling it.
- **One protocol for every tool.** The same `initialize / list_tools / call_tool` handshake works for any MCP server (Jira, Slack, ServiceNow). Swapping GitHub for a real ITSM tool means pointing at a different server, not rewriting the Workflow Agent.
- **Same tools for people and agents.** VS Code and our agents use the exact same server and tools, so a technician in VS Code and the Escalation Agent create identical issues.
- **Auth lives at the connection.** The token is sent once when the session opens. The agents never handle GitHub credentials or build HTTP requests.

## 1. VS Code → GitHub (Copilot agent mode)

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

## 2. Help desk app → GitHub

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

### What becomes an issue

| Case | Issue? | Payload from |
|---|---|---|
| Escalation (after the employee says "yes", or right away for security) | Yes | Escalation Agent's `github_issue`: title `[HD-1004] ...`, Markdown hand-off summary, labels `escalation`, `priority:P1`, `category:network`, `team:network-operations`, rule labels |
| Workflow Agent opens a ticket itself (e.g. hardware) | Yes | Ticket record: labels `workflow`, `priority:P3`, `category:hardware`, `team:desktop-support` |
| Automation resolved it (password reset done) | No | Logged as resolved in the mock ticket system only |
| Redirect to HR/Facilities | No | No ticket |

If the MCP call fails (bad token, no network), the ticket still exists in the mock system and the chat shows why the issue wasn't created. The conversation never breaks.

The mock ticket system restarts at HD-1001 whenever it's reset, so before creating an issue the client calls `list_issues` over MCP. If that ticket ID is already on GitHub, the new title gets a timestamp: `[HD-1001 · Dec 03 18:40] ...` (see #11).

`GITHUB_MCP_ENABLED` is off by default so tests and practice runs don't fill the repo with issues. The tests in `tests/test_mcp_and_chat.py` mock the MCP call.

## Checklist

- [x] VS Code MCP config (`.vscode/mcp.json`) and setup steps
- [x] App MCP client that creates issues (`app/integrations/github_mcp.py`)
- [x] Chat screen connected to the agents (`app/web/`)
- [x] Write-up: MCP vs. a direct API call (above)
- [ ] Screenshot: VS Code agent mode creating an issue
- [x] Screenshots: chat ticket with the GitHub Issue link and the issue on GitHub (`screenshots/mcp_01` to `mcp_03`)
