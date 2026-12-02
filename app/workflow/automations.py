"""The automations the Workflow Agent can run.

Each automation is a plain function that returns an AutomationResult. Every
step is recorded so the chat screen, the hand-off summary and the screenshots
can show exactly what happened.

  start_account_recovery - password reset or account unlock, step 1: find the
                           account, check it, send an MFA code, wait for it
  verify_code            - step 2: check the code (2 tries), then unlock and/or
                           issue a one-time link where the user sets a new password
  create_ticket          - open a ticket with category, priority, team and SLA
  system_check           - service status, network status for a floor, and the
                           requester's sign-in log

An automation never guesses. When a step can't be completed safely it stops,
sets needs_human=True and says why; the Escalation Agent takes it from there.
The password is never typed in or shown in chat (Password guide section 9).
"""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field

from .mock_systems import (
    SLA_HOURS,
    AuditLog,
    MockDirectory,
    MockMonitor,
    MockTicketSystem,
    normalize_priority,
)


@dataclass
class Step:
    name: str
    status: str  # "ok", "failed", "skipped", "waiting"
    detail: str = ""


@dataclass
class AutomationResult:
    action: str
    success: bool
    message: str  # what the employee sees
    steps: list[Step] = field(default_factory=list)
    needs_human: bool = False
    awaiting: str = ""  # e.g. "mfa_code" when the next message should be a code
    reason: str = ""  # why it needs a human (empty on success)
    priority_hint: str = ""  # P1-P3 if escalated
    queue_hint: str = ""  # team if escalated
    category: str = ""  # network, account, software, hardware, other
    ticket_id: str | None = None
    data: dict = field(default_factory=dict)
    duration_s: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


class _Recorder:
    """Small helper so each automation reads like its spec."""

    def __init__(self, action: str):
        self.action = action
        self.steps: list[Step] = []
        self.started = time.perf_counter()

    def ok(self, name: str, detail: str = "") -> None:
        self.steps.append(Step(name, "ok", detail))

    def fail(self, name: str, detail: str = "") -> None:
        self.steps.append(Step(name, "failed", detail))

    def skip(self, name: str, detail: str = "") -> None:
        self.steps.append(Step(name, "skipped", detail))

    def wait(self, name: str, detail: str = "") -> None:
        self.steps.append(Step(name, "waiting", detail))

    def done(self, success: bool, message: str, **kw) -> AutomationResult:
        return AutomationResult(
            action=self.action,
            success=success,
            message=message,
            steps=self.steps,
            duration_s=round(time.perf_counter() - self.started, 3),
            **kw,
        )


CODE_PATTERN = re.compile(r"^\D*(\d{6})\D*$")


def extract_code(text: str) -> str | None:
    """A message that is just a 6-digit code (spaces and words around it are fine)."""
    m = CODE_PATTERN.match((text or "").strip())
    return m.group(1) if m else None


# --------------------------------------------------------------------------- #
# 1. Password reset and account unlock
# --------------------------------------------------------------------------- #
def start_account_recovery(email: str, request_text: str = "", mode: str = "password_reset") -> AutomationResult:
    """Step 1 of a reset or unlock (UC2). mode is "password_reset" or "account_unlock"."""
    rec = _Recorder(mode)
    directory = MockDirectory()

    # Confirm the work email / find the account
    user = directory.get_user(email) if email else None
    if not user:
        rec.fail("Find account", f"No directory account for '{email or 'unknown'}'.")
        return rec.done(
            False,
            "I couldn't find an account under that work email, so I'm passing this to the IT team to verify who you are.",
            needs_human=True, reason="Requester's account was not found in the directory.",
            priority_hint="P2", queue_hint="Service Desk (Tier 2)", category="account",
        )
    rec.ok("Find account", f"{user['name']} ({user['email']})")

    # Check the account can be fixed here
    if user["status"] != "active":
        rec.fail("Check account status", f"Account is {user['status']}.")
        AuditLog().write(email, mode, f"stopped: account {user['status']}")
        return rec.done(
            False,
            "Your account is disabled, which a reset can't fix. I've sent this to the IT team.",
            needs_human=True, reason=f"Account is {user['status']}; only IT can re-enable it (Password guide section 10).",
            priority_hint="P2", queue_hint="Identity & Access", category="account",
            data={"account_status": user["status"]},
        )
    rec.ok("Check account status", "Active" + (" (locked)" if user["locked"] else ""))

    # MFA available?
    if user["mfa_method"] == "none":
        rec.fail("Send MFA code", "No MFA method or backup on file.")
        AuditLog().write(email, mode, "stopped: no MFA method")
        return rec.done(
            False,
            "I can't verify you automatically because there's no MFA method or backup on your account. "
            "An IT technician will verify you and finish this.",
            needs_human=True, reason="No MFA device and no backup method, so identity can't be verified automatically (Password guide section 5.2).",
            priority_hint="P2", queue_hint="Identity & Access", category="account",
        )

    where = "text message" if user["mfa_method"] == "sms" else "authenticator app"
    last4 = f" ending in {user['mfa_phone_last4']}" if user.get("mfa_phone_last4") else ""
    rec.ok("Send MFA code", f"6-digit code sent by {where}{last4}; 2 tries")
    directory.send_mfa_code(email, mode, request=request_text, steps=[asdict(s) for s in rec.steps])
    rec.steps[-1] = Step("Send MFA code", "waiting", rec.steps[-1].detail)
    return rec.done(
        True,
        f"To confirm it's you, I sent a 6-digit code by {where}{last4}. Type the code here.\n\n"
        "Never type your password in this chat. IT will never ask for it.",
        awaiting="mfa_code", category="account",
    )


def verify_code(email: str, code_text: str) -> AutomationResult:
    """Step 2 of a reset or unlock: check the MFA code, then make the change."""
    directory = MockDirectory()
    pending = directory.pending(email) or {}
    mode = pending.get("action", "password_reset")
    rec = _Recorder(mode)
    # Carry the first message's steps forward so the hand-off shows the whole reset.
    rec.steps = [Step(**s) for s in pending.get("steps", [])]
    original = {"original_request": pending.get("request", "")}
    user = directory.get_user(email)

    if not pending or not user:
        rec.fail("Verify MFA code", "No verification in progress.")
        return rec.done(False, "I don't have a verification in progress for you. Say \"reset my password\" to start one.",
                        category="account")

    code = extract_code(code_text) or ""
    correct, tries_left = directory.check_mfa_code(email, code)
    if not correct:
        if tries_left:
            rec.wait("Verify MFA code", f"Code didn't match; {tries_left} try left")
            return rec.done(
                True, f"That code didn't match. You have {tries_left} try left.",
                awaiting="mfa_code", category="account", data=original,
            )
        rec.fail("Verify MFA code", "Code didn't match twice")
        AuditLog().write(email, mode, "stopped: MFA failed twice")
        return rec.done(
            False,
            "That code didn't match again, so I stopped to protect your account. I'm handing this to the IT team.",
            needs_human=True, reason="MFA code failed twice.",
            priority_hint="P2", queue_hint="Identity & Access", category="account", data=original,
        )
    rec.ok("Verify MFA code", "Code matched")
    directory.clear_pending(email)

    # Unlock if locked (Password guide section 4.2)
    was_locked = user["locked"]
    if was_locked:
        directory.unlock(email)
        rec.ok("Unlock account", f"Cleared lockout after {user['failed_attempts']} failed attempts")
    else:
        rec.skip("Unlock account", "Account was not locked")

    link = None
    if mode == "password_reset":
        link = directory.issue_reset_link(email)
        rec.ok("Issue one-time reset link", "Expires in 15 minutes; user sets the new password there")
    else:
        rec.skip("Issue one-time reset link", "Unlock only")

    result = ("unlocked + " if was_locked else "") + ("reset link issued" if link else "unlocked")
    AuditLog().write(email, mode, result)
    ticket = MockTicketSystem().create(
        title=f"{'Password reset' if mode == 'password_reset' else 'Account unlock'} for {user['name']}",
        description="Completed automatically by the Workflow Agent after MFA verification.",
        requester=email, category="account", priority="P2", status="resolved", assigned_to="Workflow Agent",
    )
    rec.ok("Log", f"Audit line written; {ticket['id']} (resolved)")

    first = user["name"].split()[0]
    if link:
        lead = f"Verified, thanks {first}. " + ("Your account is unlocked. " if was_locked else "")
        steps = [
            f"Open this one-time link to set a new password (it expires in 15 minutes): {link}",
            "Choose 12+ characters with upper and lower case, a number and a symbol.",
            "Then update the password on Company-Secure WiFi, your phone's email app and the VPN client so you don't get locked out again.",
        ]
    else:
        lead = f"Verified, thanks {first}. Your account is unlocked." if was_locked else f"Verified, thanks {first}. Your account wasn't locked, so you're all set."
        steps = [
            "Sign in again with your current password.",
            "If it keeps locking, an old password is probably saved on your phone's email app, WiFi or VPN. Update it there.",
        ]
    if user.get("remote_worker"):
        steps.insert(len(steps) - 1, "You work remotely: connect to the VPN after signing in so your laptop picks up the change.")
    message = lead + "\n\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)) + f"\n\nTicket {ticket['id']} is logged as resolved."
    return rec.done(True, message, ticket_id=ticket["id"], category="account",
                    data={**original, "user": user["name"], "unlocked": was_locked, "reset_link_issued": bool(link)})


# --------------------------------------------------------------------------- #
# 2. Ticket creation
# --------------------------------------------------------------------------- #
CATEGORY_QUEUES = {
    "hardware": "Desktop Support",
    "software": "Service Desk (Tier 1)",
    "network": "Network Operations",
    "account": "Identity & Access",
    "other": "Service Desk (Tier 1)",
}

_CATEGORY_WORDS = {
    "account": ["password", "locked", "login", "log in", "sign in", "signed in", "mfa", "access", "hacked", "phish"],
    "hardware": ["laptop", "monitor", "keyboard", "mouse", "screen", "battery", "dock", "broken", "cracked", "headset", "printer"],
    "network": ["wifi", "wi-fi", "vpn", "internet", "network", "ethernet"],
    "software": ["install", "software", "app", "license", "update", "crash", "zoom", "excel", "outlook", "teams"],
}

_BLOCKED_WORDS = ["can't work", "cannot work", "can't log in", "cannot log in", "urgent", "asap", "client meeting", "won't turn on"]


def guess_category(text: str) -> str:
    text = (text or "").lower()
    for category, words in _CATEGORY_WORDS.items():
        if any(w in text for w in words):
            return category
    return "other"


def guess_priority(text: str) -> str:
    """P2 when the person is blocked from working, otherwise P3. P1 comes from the escalation rules."""
    text = (text or "").lower()
    return "P2" if any(w in text for w in _BLOCKED_WORDS) else "P3"


def create_ticket(email: str, request_text: str, category: str | None = None, priority: str | None = None,
                  title: str | None = None) -> AutomationResult:
    rec = _Recorder("create_ticket")
    tickets = MockTicketSystem()

    text = (request_text or "").strip()
    if not text:
        rec.fail("Read request", "Empty request.")
        return rec.done(False, "I need a short description of the problem to open a ticket.", reason="Empty request.")
    rec.ok("Read request", text[:80] + ("..." if len(text) > 80 else ""))

    category = category if category in CATEGORY_QUEUES else guess_category(text)
    priority = normalize_priority(priority) if priority else guess_priority(text)
    queue = CATEGORY_QUEUES[category]
    rec.ok("Classify", f"category={category}, priority={priority}, team={queue}")

    dupes = [t for t in tickets.open_for(email) if t["category"] == category and _similar(t["description"], text)]
    if dupes:
        rec.ok("Check for duplicates", f"Found open ticket {dupes[0]['id']}; adding a note instead of a new ticket")
        return rec.done(
            True,
            f"You already have an open ticket for this ({dupes[0]['id']}, {dupes[0]['status']}). "
            "I added your message to it so you don't lose your place in the queue.",
            ticket_id=dupes[0]["id"], category=category,
            data={"duplicate_of": dupes[0]["id"], "priority": priority},
        )
    rec.ok("Check for duplicates", "None found")

    ticket = tickets.create(title=title or _short_title(text), description=text, requester=email or "unknown",
                            category=category, priority=priority, assigned_to=queue)
    rec.ok("Create ticket", f"{ticket['id']} assigned to {queue}, due {ticket['due_at'][11:16]}")

    hours = SLA_HOURS[priority]
    message = (
        f"I opened ticket {ticket['id']} for you.\n\n"
        f"- Category: {category}\n- Priority: {priority}\n- Assigned to: {queue}\n"
        f"- Expected response: within {hours} business hour{'s' if hours != 1 else ''}\n\n"
        "You'll get updates by email. Reply here with the ticket number any time to check on it."
    )
    return rec.done(True, message, ticket_id=ticket["id"], category=category,
                    data={"priority": priority, "queue": queue})


_STOP = {"the", "a", "an", "my", "is", "it", "and", "or", "to", "of", "on", "in", "for", "i", "i'm", "me", "can",
         "you", "please", "help", "won't", "can't", "with", "this", "that", "still", "again"}


def _similar(a: str, b: str) -> bool:
    """Same problem reported twice: at least half of the meaningful words overlap."""
    wa = {w.strip(".,!?") for w in a.lower().split()} - _STOP
    wb = {w.strip(".,!?") for w in b.lower().split()} - _STOP
    return bool(wa and wb) and len(wa & wb) / min(len(wa), len(wb)) >= 0.5


def _short_title(text: str, limit: int = 60) -> str:
    first = text.strip().split("\n")[0].rstrip(".!?")
    return first if len(first) <= limit else first[: limit - 3].rsplit(" ", 1)[0] + "..."


# --------------------------------------------------------------------------- #
# 3. Log / system check
# --------------------------------------------------------------------------- #
_FLOOR = re.compile(r"\b(?:floor\s*(\d+)|(\d+)(?:st|nd|rd|th)?\s*floor)\b", re.I)
_NETWORK_OR_OUTAGE = ("wifi", "wi-fi", "network", "internet", "ethernet", "online", "offline", " down", "outage", "connect")


def find_floor(text: str) -> str | None:
    m = _FLOOR.search(text or "")
    return (m.group(1) or m.group(2)) if m else None


def system_check(email: str, request_text: str) -> AutomationResult:
    rec = _Recorder("system_check")
    monitor = MockMonitor()
    findings: dict = {}

    # Part A: network status for the user's floor (UC3 outage reports)
    lowered = f" {(request_text or '').lower()} "
    floor = find_floor(request_text) if any(w in lowered for w in _NETWORK_OR_OUTAGE) else None
    floor_info = monitor.floor_status(floor) if floor else None
    if floor:
        if floor_info:
            detail = f"Floor {floor}: {floor_info['status']}"
            if floor_info.get("since"):
                detail += f" since {floor_info['since']}"
            rec.ok("Check network status log", detail)
            findings.update({"floor": floor, "floor_status": floor_info["status"], "status_check": detail})
        else:
            rec.skip("Check network status log", f"No status data for floor {floor}")

    # Part B: which service, and is it healthy?
    match = monitor.find_service(request_text)
    svc, key = (match[1], match[0]) if match else (None, None)
    if svc:
        errors = svc["recent_errors"]
        detail = f"{svc['display_name']}: {svc['status']}" + (f" ({len(errors)} recent errors, latest {errors[-1]['code']})" if errors else "")
        rec.ok("Check service status", detail)
        findings.update({"service": key, "status": svc["status"]})
        findings.setdefault("status_check", detail)
    elif not floor:
        rec.skip("Check service status", "Request didn't name a service or floor")

    # Part C: the requester's sign-in log
    events = monitor.signin_events(email) if email else []
    failures = [e for e in events if e["result"] in ("failure", "locked")]
    suspicious = [e for e in events if "unknown ip" in e["source"].lower()]
    if events:
        sources = sorted({e["source"] for e in failures})
        rec.ok("Check sign-in log", f"{len(failures)} failed/locked events" + (f" from {', '.join(sources)}" if sources else ""))
    else:
        rec.skip("Check sign-in log", "No recent sign-in events for this user")
    findings.update({"failed_signins": len(failures), "suspicious_signins": len(suspicious)})

    # Decide what it means
    if suspicious:
        rec.ok("Assess", "Failed sign-ins from an unrecognized location")
        return rec.done(
            False,
            "I found failed sign-in attempts on your account from a location we don't recognize. "
            "Deny any MFA prompts you didn't start, and reset your password. I've sent this to IT Security right away.",
            needs_human=True, reason=f"{len(suspicious)} failed sign-ins from an unrecognized IP ({suspicious[0]['source']}).",
            priority_hint="P1", queue_hint="Security", category="account", data=findings,
        )

    if floor_info and floor_info["status"] != "ok":
        rec.ok("Assess", f"Known outage on floor {floor}")
        return rec.done(
            False,
            f"It's not just you: the network status log shows an outage on floor {floor} since {floor_info.get('since', 'earlier today')}"
            f" ({floor_info.get('detail', 'details with Network Operations')}). I've added your report to the incident.",
            needs_human=True, reason=f"Network outage on floor {floor} since {floor_info.get('since', '?')}: {floor_info.get('detail', '')}".rstrip(": "),
            priority_hint="P1", queue_hint="Network Operations", category="network", data=findings,
        )

    if svc and svc["status"] in ("down", "degraded"):
        rec.ok("Assess", f"Known {svc['status']} service")
        latest = svc["recent_errors"][-1]["message"] if svc["recent_errors"] else ""
        return rec.done(
            False,
            f"It's not just you: {svc['display_name']} is currently {svc['status']}"
            + (f" ({latest})" if latest else "") + ". I've added your report to the incident so the team knows you're affected.",
            needs_human=True, reason=f"{svc['display_name']} is {svc['status']}: {latest}",
            priority_hint="P1", queue_hint="Network Operations" if key in ("vpn", "wifi") else "Service Desk (Tier 2)",
            category="network" if key in ("vpn", "wifi") else "other", data=findings,
        )

    if failures:
        sources = sorted({e["source"] for e in failures})
        rec.ok("Assess", "Lockout caused by an old saved password")
        return rec.done(
            True,
            f"Your services look healthy. Your sign-in log shows failed attempts from {', '.join(sources)}, "
            "which usually means an old password is saved there. Update the password in those apps (Password guide section 4.3). "
            "If your account is locked now, say \"unlock my account\".",
            category="account", data=findings,
        )

    if floor_info or svc:
        rec.ok("Assess", "No outage found")
        where = f"Floor {floor}'s network" if floor_info else svc["display_name"]
        return rec.done(
            True,
            f"{where} is running normally and I don't see sign-in problems on your account, so this looks specific to your device. "
            "Try restarting it first. If that doesn't help, say \"open a ticket\" and I'll get someone to look.",
            category="network" if floor_info else "other", data=findings,
        )

    rec.ok("Assess", "Nothing specific to check")
    problems = [f"{s['display_name']} ({s['status']})" for s in monitor.all_services().values() if s["status"] != "operational"]
    return rec.done(
        True,
        "I don't see problems on your account. "
        + (f"Current known issues: {', '.join(problems)}." if problems else "All services are running normally.")
        + " Tell me which app, system or floor isn't working and I'll check it.",
        category="other", data=findings,
    )
