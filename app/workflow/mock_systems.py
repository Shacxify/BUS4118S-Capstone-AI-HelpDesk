"""Mock back-end systems the Workflow Agent acts on.

Three stand-ins for real IT systems, all backed by JSON files so the demo needs
no accounts, network, or admin rights:

  MockDirectory    - the user directory (think Active Directory / Entra ID)
  MockTicketSystem - the help desk ticket queue (think ServiceNow)
  MockMonitor      - service status and the sign-in log (think a status page + log store)

The seed data lives in app/workflow/mock_data/. Every run works on a copy in
.runtime/ so the seed files never change. Call reset() to start clean.
"""

from __future__ import annotations

import json
import secrets
import shutil
import string
from datetime import datetime, timedelta
from pathlib import Path

SEED_DIR = Path(__file__).parent / "mock_data"
RUNTIME_DIR = Path(__file__).resolve().parents[2] / ".runtime"

# Hours until a ticket is due, by priority (simple SLA table for the demo).
SLA_HOURS = {"critical": 1, "high": 4, "medium": 8, "low": 24}


def now() -> datetime:
    return datetime.now().replace(microsecond=0)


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
# Directory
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
                user.update(changes)
                _save(self.FILE, data)
                return user
        raise KeyError(email)

    def send_mfa_push(self, email: str) -> str:
        """Ask the user to approve on their MFA device.

        Returns "approved", "denied", or "no_device". The mock answers from the
        user's scripted mfa_behavior so the demo is repeatable.
        """
        user = self.get_user(email)
        if not user or user["mfa_method"] == "none":
            return "no_device"
        return {"approve": "approved", "deny": "denied"}.get(user["mfa_behavior"], "no_device")

    def unlock(self, email: str) -> dict:
        return self._update(email, locked=False, failed_attempts=0)

    def set_temporary_password(self, email: str) -> str:
        """Set a one-time password the user must change at next sign-in.

        The password is returned to the caller so it can be sent to the user's
        verified channel. The directory only keeps a masked marker, never the
        password itself.
        """
        password = generate_password()
        self._update(
            email,
            password_last_set=now().isoformat(),
            must_change_password=True,
            temp_password_hint=f"{password[:2]}{'*' * (len(password) - 2)}",
        )
        return password


def generate_password(length: int = 16) -> str:
    """Random password that meets the policy in the password guide, section 2:
    12+ characters with an uppercase letter, a lowercase letter, a number and a symbol."""
    symbols = "!@#$%"
    pools = [string.ascii_uppercase, string.ascii_lowercase, string.digits, symbols]
    chars = [secrets.choice(pool) for pool in pools]
    everything = "".join(pools)
    chars += [secrets.choice(everything) for _ in range(length - len(chars))]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def meets_policy(password: str) -> bool:
    return (
        len(password) >= 12
        and any(c.isupper() for c in password)
        and any(c.islower() for c in password)
        and any(c.isdigit() for c in password)
        and any(c in "!@#$%" for c in password)
    )


# --------------------------------------------------------------------------- #
# Outbox: where one-time passwords and notices are "sent"
# --------------------------------------------------------------------------- #
class MockOutbox:
    """Stands in for sending an SMS or email to the user's verified contact.

    The temporary password goes here, never into the chat transcript.
    """

    FILE = "outbox.json"

    def send(self, to: str, channel: str, subject: str, body: str) -> dict:
        data = _load(self.FILE)
        messages = data.setdefault("messages", [])
        msg = {"time": now().isoformat(), "to": to, "channel": channel, "subject": subject, "body": body}
        messages.append(msg)
        _save(self.FILE, data)
        return msg

    def messages_for(self, email: str) -> list[dict]:
        return [m for m in _load(self.FILE).get("messages", []) if m["to"] == email]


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
        category: str = "general",
        priority: str = "medium",
        status: str = "open",
        assigned_to: str = "Service Desk (Tier 1)",
        source: str = "AI help desk",
    ) -> dict:
        priority = priority if priority in SLA_HOURS else "medium"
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

    def signin_events(self, email: str) -> list[dict]:
        return [e for e in _load(self.FILE)["signin_log"] if e["user"] == email]
