"""Mock back-end systems the Workflow Agent acts on.

Stand-ins for real IT systems, all backed by JSON files so the demo needs no
accounts, network, or admin rights:

  MockDirectory    - the user directory and MFA (think Active Directory / Entra ID)
  MockTicketSystem - the help desk ticket queue (think ServiceNow or GitHub Issues)
  MockMonitor      - service status, network status by floor, and the sign-in log
  MockOutbox       - where MFA codes and notices are "sent" (SMS / authenticator)
  AuditLog         - one line per reset, unlock and escalation (user, action, time, result)

The seed data lives in app/workflow/mock_data/. Every run works on a copy in
.runtime/ so the seed files never change. Call reset() to start clean.

Mock MFA: the code sent is always 482913 (the test-set value); anything else is
wrong. Two wrong codes and the reset stops and escalates.
"""

from __future__ import annotations

import json
import secrets
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

SEED_DIR = Path(__file__).parent / "mock_data"
RUNTIME_DIR = Path(__file__).resolve().parents[2] / ".runtime"

VALID_MFA_CODE = "482913"
MFA_TRIES = 2

# Priority levels from the Product Design Doc:
#   P1 security incident or multi-user outage, P2 one user blocked, P3 how-to or partial issue.
PRIORITIES = ["P3", "P2", "P1"]  # lowest to highest
SLA_HOURS = {"P1": 1, "P2": 4, "P3": 8}  # business hours to first response

TEST_USER = "test.user@company.com"
TEST_USER_STATES = {
    "active": {"status": "active", "locked": False, "failed_attempts": 0, "mfa_method": "sms", "mfa_phone_last4": "0042"},
    "locked": {"status": "active", "locked": True, "failed_attempts": 5, "mfa_method": "sms", "mfa_phone_last4": "0042"},
    "disabled": {"status": "disabled", "locked": False, "failed_attempts": 0, "mfa_method": "sms", "mfa_phone_last4": "0042"},
    "no_mfa_backup": {"status": "active", "locked": True, "failed_attempts": 5, "mfa_method": "none", "mfa_phone_last4": None},
}


COMPANY_TZ = ZoneInfo("America/Los_Angeles")  # help desk hours are Pacific time


def now() -> datetime:
    """Company local time (naive), whatever time zone the machine running the demo is in."""
    return datetime.now(COMPANY_TZ).replace(microsecond=0, tzinfo=None)


def normalize_priority(value: str | None, default: str = "P3") -> str:
    """Accept P1-P3 or the older low/medium/high/critical words."""
    v = (value or "").strip().lower()
    return {
        "p1": "P1", "critical": "P1", "urgent": "P1",
        "p2": "P2", "high": "P2",
        "p3": "P3", "medium": "P3", "low": "P3",
    }.get(v, default)


def higher(a: str, b: str) -> str:
    return a if PRIORITIES.index(a) >= PRIORITIES.index(b) else b


def _runtime_file(name: str) -> Path:
    RUNTIME_DIR.mkdir(exist_ok=True)
    path = RUNTIME_DIR / name
    if not path.exists():
        seed = SEED_DIR / name
        if seed.exists():
            shutil.copy(seed, path)
        else:
            path.write_text("{}")
    return path


def _load(name: str) -> dict:
    return json.loads(_runtime_file(name).read_text())


def _save(name: str, data: dict) -> None:
    _runtime_file(name).write_text(json.dumps(data, indent=2))


def reset() -> None:
    """Throw away all changes and go back to the seed data."""
    if RUNTIME_DIR.exists():
        shutil.rmtree(RUNTIME_DIR)


# --------------------------------------------------------------------------- #
# Directory and MFA
# --------------------------------------------------------------------------- #
class MockDirectory:
    FILE = "directory.json"

    def get_user(self, email: str) -> dict | None:
        email = (email or "").strip().lower()
        for user in _load(self.FILE)["users"]:
            if user["email"] == email:
                return user
        return None

    def _update(self, email: str, **changes) -> dict:
        data = _load(self.FILE)
        for user in data["users"]:
            if user["email"] == email:
                for key, value in changes.items():
                    if value is None and key.startswith("_drop_"):
                        user.pop(key[6:], None)
                    else:
                        user[key] = value
                _save(self.FILE, data)
                return user
        raise KeyError(email)

    def set_test_user_state(self, state: str) -> dict:
        """Put test.user@company.com into one of: active, locked, disabled, no_mfa_backup."""
        if state not in TEST_USER_STATES:
            raise ValueError(f"state must be one of {', '.join(TEST_USER_STATES)}")
        self._update(TEST_USER, _drop_pending=None, _drop_reset_link=None, **TEST_USER_STATES[state])
        return self.get_user(TEST_USER)

    # --- MFA code flow (two tries) ---
    def send_mfa_code(self, email: str, action: str, request: str = "", steps: list | None = None) -> dict:
        """Start verification: 'send' a code and remember what it's for (and what was already done)."""
        user = self.get_user(email)
        pending = {"action": action, "tries_left": MFA_TRIES, "sent_at": now().isoformat(),
                   "request": request, "steps": steps or []}
        self._update(email, pending=pending)
        MockOutbox().send(
            to=email,
            channel="text message" if user["mfa_method"] == "sms" else "authenticator app",
            subject="Your verification code",
            body=f"Your IT help desk verification code is {VALID_MFA_CODE}. IT will never ask for your password.",
        )
        return pending

    def pending(self, email: str) -> dict | None:
        user = self.get_user(email)
        return user.get("pending") if user else None

    def check_mfa_code(self, email: str, code: str) -> tuple[bool, int]:
        """Returns (correct, tries_left). Clears the pending request when it's used up."""
        pending = self.pending(email) or {}
        if code.strip() == VALID_MFA_CODE:
            return True, pending.get("tries_left", 0)
        tries_left = max(pending.get("tries_left", 1) - 1, 0)
        if tries_left:
            pending["tries_left"] = tries_left
            self._update(email, pending=pending)
        else:
            self._update(email, _drop_pending=None)
        return False, tries_left

    def clear_pending(self, email: str) -> None:
        self._update(email, _drop_pending=None)

    # --- account changes ---
    def unlock(self, email: str) -> dict:
        return self._update(email, locked=False, failed_attempts=0)

    def issue_reset_link(self, email: str, minutes: int = 15) -> str:
        """One-time link where the user sets their own new password. The password never passes through chat."""
        token = secrets.token_urlsafe(12)
        expires = (now() + timedelta(minutes=minutes)).isoformat()
        self._update(email, reset_link={"token": token, "expires_at": expires}, must_change_password=True)
        return f"https://password.company.com/set?token={token}"


# --------------------------------------------------------------------------- #
# Outbox and audit log
# --------------------------------------------------------------------------- #
class MockOutbox:
    """Stands in for sending an SMS or authenticator notification to the user's verified device."""

    FILE = "outbox.json"

    def send(self, to: str, channel: str, subject: str, body: str) -> dict:
        data = _load(self.FILE)
        msg = {"time": now().isoformat(), "to": to, "channel": channel, "subject": subject, "body": body}
        data.setdefault("messages", []).append(msg)
        _save(self.FILE, data)
        return msg

    def messages_for(self, email: str) -> list[dict]:
        return [m for m in _load(self.FILE).get("messages", []) if m["to"] == email]


class AuditLog:
    FILE = "audit.json"

    def write(self, user: str, action: str, result: str) -> dict:
        data = _load(self.FILE)
        line = {"time": now().isoformat(), "user": user, "action": action, "result": result}
        data.setdefault("lines", []).append(line)
        _save(self.FILE, data)
        return line

    def lines(self) -> list[dict]:
        return _load(self.FILE).get("lines", [])


# --------------------------------------------------------------------------- #
# Ticket system
# --------------------------------------------------------------------------- #
class MockTicketSystem:
    FILE = "tickets.json"
    FIRST_ID = 1001

    def create(
        self,
        title: str,
        description: str,
        requester: str,
        category: str = "other",
        priority: str = "P3",
        status: str = "open",
        assigned_to: str = "Service Desk (Tier 1)",
        source: str = "AI help desk",
    ) -> dict:
        priority = normalize_priority(priority)
        data = _load(self.FILE)
        tickets = data.setdefault("tickets", [])
        created = now()
        ticket = {
            "id": f"HD-{self.FIRST_ID + len(tickets)}",
            "title": title,
            "description": description,
            "requester": requester,
            "category": category,
            "priority": priority,
            "status": status,
            "assigned_to": assigned_to,
            "source": source,
            "created_at": created.isoformat(),
            "due_at": (created + timedelta(hours=SLA_HOURS[priority])).isoformat(),
        }
        tickets.append(ticket)
        _save(self.FILE, data)
        return ticket

    def get(self, ticket_id: str) -> dict | None:
        for t in _load(self.FILE).get("tickets", []):
            if t["id"] == ticket_id:
                return t
        return None

    def open_for(self, requester: str, within_hours: int = 72) -> list[dict]:
        """Open tickets from this person in the last few days (used to spot repeat contacts)."""
        cutoff = now() - timedelta(hours=within_hours)
        return [
            t
            for t in _load(self.FILE).get("tickets", [])
            if t["requester"] == requester
            and t["status"] != "resolved"
            and datetime.fromisoformat(t["created_at"]) >= cutoff
        ]

    def all(self) -> list[dict]:
        return _load(self.FILE).get("tickets", [])


# --------------------------------------------------------------------------- #
# Monitoring
# --------------------------------------------------------------------------- #
class MockMonitor:
    FILE = "systems.json"

    def find_service(self, text: str) -> tuple[str, dict] | None:
        """Find which service a message is about, by alias. Longest alias wins."""
        text = (text or "").lower()
        best = None
        for key, svc in _load(self.FILE)["services"].items():
            for alias in svc["aliases"]:
                if alias in text and (best is None or len(alias) > best[0]):
                    best = (len(alias), key, svc)
        return (best[1], best[2]) if best else None

    def all_services(self) -> dict:
        return _load(self.FILE)["services"]

    def floor_status(self, floor: str) -> dict | None:
        return _load(self.FILE).get("floors", {}).get(str(floor))

    def signin_events(self, email: str) -> list[dict]:
        return [e for e in _load(self.FILE)["signin_log"] if e["user"] == email]
