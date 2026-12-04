"""MCP client that turns escalation tickets into real GitHub Issues.

Owner: Ebaad Usmani (MCP integration)

The Escalation Agent builds a `github_issue` payload ({title, body, labels}).
This module posts it through the GitHub MCP server, not the REST API: it opens
an MCP session, discovers the server's tools, and calls `issue_write` with
method "create". The same server is what VS Code connects to (.vscode/mcp.json).

Settings (.env):
    GITHUB_MCP_ENABLED=true          off by default so tests and demos don't open issues
    GITHUB_TOKEN=                    PAT with Issues read/write on the repo (falls back to `gh auth token`)
    GITHUB_REPO=Shacxify/BUS4118S-Capstone-AI-HelpDesk
    GITHUB_MCP_URL=https://api.githubcopilot.com/mcp/

    python -m app.integrations.github_mcp --check     connect and list the issue tools (read-only)
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime

from dotenv import load_dotenv

load_dotenv()

DEFAULT_URL = "https://api.githubcopilot.com/mcp/"
DEFAULT_REPO = "Shacxify/BUS4118S-Capstone-AI-HelpDesk"


def enabled() -> bool:
    return os.getenv("GITHUB_MCP_ENABLED", "false").lower() in ("1", "true", "yes")


def repo() -> tuple[str, str]:
    owner, name = os.getenv("GITHUB_REPO", DEFAULT_REPO).split("/", 1)
    return owner, name


def _token() -> str:
    token = os.getenv("GITHUB_TOKEN", "").strip()
    if token:
        return token
    if shutil.which("gh"):  # local dev: reuse the GitHub CLI login
        out = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    raise RuntimeError("No GitHub token. Set GITHUB_TOKEN in .env or run `gh auth login`.")


async def _call_in(session, names: set, tool: str, args: dict) -> str:
    if tool not in names:
        raise RuntimeError(f"GitHub MCP server has no `{tool}` tool (has: {', '.join(sorted(names))[:200]})")
    result = await session.call_tool(tool, args)
    text = "\n".join(getattr(c, "text", "") for c in result.content)
    if result.is_error:
        raise RuntimeError(f"{tool} failed: {text[:300]}")
    return text


async def _session_calls(calls) -> list[str]:
    """Open one MCP session with the GitHub server and run `calls(call)`, an async function
    that calls tools through `call(tool, args)`. Returns whatever it returns."""
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared._httpx_utils import create_mcp_http_client

    client = create_mcp_http_client(headers={"Authorization": f"Bearer {_token()}"})
    async with client, streamable_http_client(os.getenv("GITHUB_MCP_URL", DEFAULT_URL), http_client=client) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            names = {t.name for t in (await session.list_tools()).tools}
            return await calls(lambda tool, args: _call_in(session, names, tool, args))


async def _call(tool: str, args: dict) -> str:
    """Open an MCP session with the GitHub server, call one tool, return its text."""
    async def one(call):
        return await call(tool, args)
    return await _session_calls(one)


async def _ticket_id_taken(call, owner: str, name: str, ticket_id: str) -> bool:
    """True if an issue titled "[HD-1001] ..." already exists. The mock ticket system
    restarts at HD-1001 whenever it's reset, so the same ID can come back in a new demo."""
    # list_issues, not search_issues: search lags a few minutes behind new issues.
    text = await call("list_issues", {"owner": owner, "repo": name, "perPage": 100})
    try:
        items = json.loads(text).get("issues", [])
    except (json.JSONDecodeError, AttributeError):
        return f'"[{ticket_id}]' in text
    return any(i.get("title", "").startswith(f"[{ticket_id}]") for i in items)


def _unique_title(title: str, stamp: str) -> str:
    """"[HD-1001] WiFi down" -> "[HD-1001 · Dec 03 18:40] WiFi down"."""
    return re.sub(r"^\[([^\]]+)\]", lambda m: f"[{m.group(1)} · {stamp}]", title, count=1)


def _parse_issue(text: str) -> dict:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = {}
    url = data.get("html_url") or data.get("url") or ""
    if "api.github.com" in url:  # API url -> the page people open
        url = url.replace("api.github.com/repos", "github.com")
    if not url:
        found = re.search(r"https://github\.com/[\w.-]+/[\w.-]+/issues/\d+", text)
        url = found.group(0) if found else ""
    number = data.get("number") or (int(url.rsplit("/", 1)[1]) if re.search(r"/issues/\d+$", url) else None)
    return {"number": number, "url": url}


async def acreate_issue(payload: dict) -> dict:
    """Create a GitHub Issue from the Escalation Agent's payload. Returns {number, url}."""
    owner, name = repo()
    title = payload["title"]
    found = re.match(r"^\[([A-Z]+-\d+)\]", title)

    async def create(call):
        nonlocal title
        if found and await _ticket_id_taken(call, owner, name, found.group(1)):
            title = _unique_title(title, datetime.now().strftime("%b %d %H:%M"))
        return await call("issue_write", {
            "method": "create",
            "owner": owner,
            "repo": name,
            "title": title,
            "body": payload.get("body", "") + "\n\n---\n_Created by the AI Help Desk through the GitHub MCP server._",
            "labels": payload.get("labels", []),
        })

    return _parse_issue(await _session_calls(create))


def create_issue(payload: dict) -> dict:
    return asyncio.run(acreate_issue(payload))


def payload_for_ticket(ticket: dict) -> dict:
    """Issue payload for a ticket the Workflow Agent opened itself (no escalation hand-off)."""
    team = re.sub(r"[^a-z0-9]+", "-", ticket.get("assigned_to", "").lower()).strip("-")
    body = "\n".join([
        f"**Ticket:** {ticket['id']}",
        f"**Requester:** {ticket.get('requester', '')}",
        f"**Category:** {ticket.get('category', '')} · **Priority:** {ticket.get('priority', '')}",
        f"**Assigned to:** {ticket.get('assigned_to', '')} · **Due:** {ticket.get('due_at', '')}",
        "",
        ticket.get("description", ""),
    ])
    labels = ["workflow", f"priority:{ticket.get('priority', 'P3')}", f"category:{ticket.get('category', 'other')}"]
    if team:
        labels.append(f"team:{team}")
    return {"title": f"[{ticket['id']}] {ticket['title']}", "body": body, "labels": labels}


async def apublish(result: dict, new_tickets: list[dict] | None = None) -> dict | None:
    """Post the ticket this turn opened as a GitHub Issue, if MCP is on. Never raises.

    Escalations use the Escalation Agent's hand-off payload. Tickets the Workflow
    Agent opened directly (e.g. hardware) are built from the ticket record.
    Tickets it resolved itself (a finished password reset) are not posted.
    """
    if not enabled():
        return None
    if result.get("escalated") and result.get("github_issue"):
        payload = result["github_issue"]
    else:
        open_tickets = [t for t in new_tickets or [] if t.get("status") != "resolved"]
        if not open_tickets:
            return None
        payload = payload_for_ticket(open_tickets[-1])
    try:
        return await acreate_issue(payload)
    except Exception as exc:  # the ticket still exists in the mock system; report the failure
        return {"error": f"{type(exc).__name__}: {exc}"}


async def _check() -> None:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared._httpx_utils import create_mcp_http_client

    client = create_mcp_http_client(headers={"Authorization": f"Bearer {_token()}"})
    async with client, streamable_http_client(os.getenv("GITHUB_MCP_URL", DEFAULT_URL), http_client=client) as (read, write):
        async with ClientSession(read, write) as session:
            info = await session.initialize()
            tools = sorted(t.name for t in (await session.list_tools()).tools)
            me = json.loads((await session.call_tool("get_me", {})).content[0].text)
    print(f"Connected to {info.server_info.name} as {me.get('login')}")
    print(f"Repo: {'/'.join(repo())}   Issue creation: {'ON' if enabled() else 'OFF (set GITHUB_MCP_ENABLED=true)'}")
    print("Issue tools:", ", ".join(t for t in tools if "issue" in t))


if __name__ == "__main__":
    if "--check" in sys.argv:
        asyncio.run(_check())
    else:
        print(__doc__)
