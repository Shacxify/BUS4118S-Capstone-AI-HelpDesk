"""Offline tests for the GitHub MCP client and the chat API. No network: issue creation is mocked."""
import asyncio
import re

import pytest
from fastapi.testclient import TestClient

from app.integrations import github_mcp
from app.workflow import mock_systems


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    mock_systems.reset()
    monkeypatch.setenv("GITHUB_MCP_ENABLED", "false")
    yield
    mock_systems.reset()


@pytest.fixture
def posted(monkeypatch):
    """Turn MCP on and capture what would be sent to the GitHub MCP server."""
    sent = []

    async def fake_create(payload):
        sent.append(payload)
        return {"number": 99, "url": "https://github.com/Shacxify/BUS4118S-Capstone-AI-HelpDesk/issues/99"}

    monkeypatch.setenv("GITHUB_MCP_ENABLED", "true")
    monkeypatch.setattr(github_mcp, "acreate_issue", fake_create)
    return sent


@pytest.fixture
def client():
    from app.web.server import app
    return TestClient(app)


def chat(client, text):
    return client.post("/api/chat", json={"message": text}).json()


def test_parse_issue_reads_url_and_number():
    out = github_mcp._parse_issue('{"id": "1", "url": "https://github.com/a/b/issues/12"}')
    assert out == {"number": 12, "url": "https://github.com/a/b/issues/12"}
    out = github_mcp._parse_issue('{"url": "https://api.github.com/repos/a/b/issues/7"}')
    assert out["url"] == "https://github.com/a/b/issues/7" and out["number"] == 7


def test_payload_for_workflow_ticket():
    ticket = {"id": "HD-1001", "title": "Cracked screen", "description": "My laptop screen is cracked",
              "requester": "test.user@company.com", "category": "hardware", "priority": "P3",
              "assigned_to": "Desktop Support", "due_at": "2026-12-04T02:30:05"}
    p = github_mcp.payload_for_ticket(ticket)
    assert p["title"] == "[HD-1001] Cracked screen"
    assert {"workflow", "priority:P3", "category:hardware", "team:desktop-support"} <= set(p["labels"])
    assert "My laptop screen is cracked" in p["body"]


def test_publish_off_by_default():
    state = {"escalated": True, "github_issue": {"title": "t", "body": "b", "labels": []}}
    assert asyncio.run(github_mcp.apublish(state)) is None


def test_chat_escalation_creates_issue(client, posted):
    first = chat(client, "WiFi is down for the whole 3rd floor")
    assert first["agents"][0] == "intake" and first["priority"] == "P1"
    assert first["github_issue"] is None and posted == []      # waits for "yes"
    done = chat(client, "yes")
    assert done["ticket"]["id"].startswith("HD-")
    assert done["github_issue"]["number"] == 99
    assert posted[0]["title"].startswith(f"[{done['ticket']['id']}]")
    assert "escalation" in posted[0]["labels"]


def test_chat_workflow_ticket_creates_issue(client, posted):
    out = chat(client, "My laptop screen is cracked")
    assert out["agents"] == ["intake", "workflow"]
    assert out["ticket"]["queue"] == "Desktop Support"
    assert out["github_issue"]["url"].endswith("/issues/99")
    assert "workflow" in posted[0]["labels"]


def test_chat_password_reset_shows_demo_code_and_no_issue(client, posted):
    chat(client, "I forgot my password")
    out = chat(client, "test.user@company.com")
    code = re.search(r"\b\d{6}\b", out["demo_device_message"]).group(0)
    done = chat(client, code)
    assert "one-time link" in done["answer"]
    assert done["ticket"] is None and posted == []              # resolved by automation, nothing to post


def test_issue_failure_does_not_break_chat(client, monkeypatch):
    async def boom(payload):
        raise RuntimeError("token expired")

    monkeypatch.setenv("GITHUB_MCP_ENABLED", "true")
    monkeypatch.setattr(github_mcp, "acreate_issue", boom)
    out = chat(client, "My laptop screen is cracked")
    assert out["ticket"]["id"].startswith("HD-")
    assert "token expired" in out["github_issue"]["error"]


def test_unique_title_when_ticket_id_repeats():
    assert github_mcp._unique_title("[HD-1001] WiFi is down", "Dec 03 18:40") == "[HD-1001 · Dec 03 18:40] WiFi is down"
