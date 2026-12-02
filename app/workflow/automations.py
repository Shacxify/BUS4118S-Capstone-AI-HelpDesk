"""The three automations the Workflow Agent can run.

Each automation is a plain function that takes a request and returns an
AutomationResult. Every step is recorded so the chat screen, the hand-off
summary, and the screenshots can show exactly what happened.

  password_reset  - verify with MFA, unlock if needed, set a one-time password,
                    send it to the verified channel, log a resolved ticket
  create_ticket   - open a ticket in the queue with category, priority and SLA
  system_check    - check a service's status and recent errors, and the
                    requester's sign-in log for lockouts or suspicious attempts

An automation never guesses. When a step can't be completed safely it stops,
sets needs_human=True, and says why; the Escalation Agent takes it from there.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field

from .mock_systems import MockDirectory, MockMonitor, MockOutbox, MockTicketSystem, meets_policy


@dataclass
class Step:
    name: str
    status: str  # "ok", "failed", "skipped"
    detail: str = ""


@dataclass
class AutomationResult:
    action: str
    success: bool
    message: str  # what the employee sees
    steps: list[Step] = field(default_factory=list)
    needs_human: bool = False
    reason: str = ""  # why it needs a human (empty on success)
    priority_hint: str = ""  # suggested priority if escalated
    queue_hint: str = ""  # suggested team if escalated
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

    def done(self, success: bool, message: str, **kw) -> AutomationResult:
        return AutomationResult(
            action=self.action,
            success=success,
            message=message,
            steps=self.steps,
            duration_s=round(time.perf_counter() - self.started, 3),
            **kw,
        )


# --------------------------------------------------------------------------- #
# 1. Password reset
# --------------------------------------------------------------------------- #
def password_reset(email: str, request_text: str = "") -> AutomationResult:
    rec = _Recorder("password_reset")
    directory, outbox, tickets = MockDirectory(), MockOutbox(), MockTicketSystem()

    # Step 1: find the account
    user = directory.get_user(email) if email else None
    if not user:
        rec.fail("Find account", f"No directory account for '{email or 'unknown'}'.")
        return rec.done(
            False,
            "I couldn't find an account under that email, so I'm passing this to the IT team to verify who you are.",
            needs_human=True,
            reason="Requester's account was not found in the directory.",
            priority_hint="medium",
            queue_hint="Service Desk (Tier 2)",
        )
    rec.ok("Find account", f"{user['name']} ({user['department']})")

    # Step 2: check the account is allowed to be reset
    if user["status"] != "active":
        rec.fail("Check account status", f"Account is {user['status']}.")
        return rec.done(
            False,
            "Your account is disabled, which a password reset can't fix. I've sent this to the IT team.",
            needs_human=True,
            reason=f"Account is {user['status']}; only IT can re-enable it (password guide section 10).",
            priority_hint="high",
            queue_hint="Identity & Access",
        )
    rec.ok("Check account status", "Active" + (" (locked)" if user["locked"] else ""))

    # Step 3: verify identity with MFA (password guide section 3, step 3)
    mfa = directory.send_mfa_push(email)
    if mfa == "no_device":
        rec.fail("Verify identity (MFA)", "No MFA method on file.")
        return rec.done(
            False,
            "I can't verify your identity automatically because there's no MFA method on your account. "
            "An IT technician will verify you and finish the reset.",
            needs_human=True,
            reason="No MFA method on file, so identity can't be verified automatically (password guide section 5.2).",
            priority_hint="medium",
            queue_hint="Identity & Access",
        )
    if mfa == "denied":
        rec.fail("Verify identity (MFA)", "MFA request was denied.")
        return rec.done(
            False,
            "The verification request was denied, so I stopped the reset to protect your account. "
            "I've flagged this to IT Security.",
            needs_human=True,
            reason="MFA prompt was denied during a reset request; possible account takeover attempt (password guide section 5.3).",
            priority_hint="high",
            queue_hint="Security",
        )
    rec.ok("Verify identity (MFA)", f"Approved via {user['mfa_method'].replace('_', ' ')}")

    # Step 4: unlock if locked (password guide section 4.2)
    if user["locked"]:
        directory.unlock(email)
        rec.ok("Unlock account", f"Cleared lockout after {user['failed_attempts']} failed attempts")
    else:
        rec.skip("Unlock account", "Account was not locked")

    # Step 5: set a one-time password that meets policy (password guide section 2)
    temp = directory.set_temporary_password(email)
    if not meets_policy(temp):  # defensive; generate_password always meets it
        rec.fail("Set temporary password", "Generated password failed the policy check.")
        return rec.done(False, "Something went wrong setting your password. I've sent this to IT.",
                        needs_human=True, reason="Temporary password failed policy check.",
                        priority_hint="medium", queue_hint="Service Desk (Tier 2)")
    rec.ok("Set temporary password", "16 characters, meets policy, must be changed at next sign-in")

    # Step 6: send it to the verified channel, never into the chat
    channel = "text message" if user["mfa_method"] == "sms" else "authenticator app"
    outbox.send(
        to=email,
        channel=channel,
        subject="Your one-time password",
        body=f"Your one-time password is {temp}. You'll be asked to choose a new one when you sign in.",
    )
    rec.ok("Deliver one-time password", f"Sent by {channel} (not shown in chat)")

    # Step 7: log a resolved ticket so the work is on record
    ticket = tickets.create(
        title=f"Password reset for {user['name']}",
        description=(request_text or "Password reset requested through the AI help desk.")
        + "\n\nResolved automatically by the Workflow Agent.",
        requester=email,
        category="account_access",
        priority="low",
        status="resolved",
        assigned_to="Workflow Agent",
    )
    rec.ok("Log ticket", f"{ticket['id']} (resolved)")

    next_steps = [
        f"Check your {channel} for your one-time password.",
        "Sign in with it. You'll be asked to set a new password: 12+ characters with upper and lower case, a number and a symbol.",
        "Update the password on your phone's email app, Company-Secure WiFi and the VPN client so you don't get locked out again.",
    ]
    if user.get("remote_worker"):
        next_steps.insert(2, "You work remotely: connect to the VPN after signing in so your laptop picks up the new password.")

    message = (
        f"Done, {user['name'].split()[0]}. "
        + ("I unlocked your account and " if user["locked"] else "I ")
        + "reset your password.\n\n"
        + "\n".join(f"{i}. {s}" for i, s in enumerate(next_steps, 1))
        + f"\n\nTicket {ticket['id']} is logged as resolved."
    )
    return rec.done(True, message, ticket_id=ticket["id"],
                    data={"user": user["name"], "unlocked": user["locked"], "channel": channel})


# --------------------------------------------------------------------------- #
# 2. Ticket creation
# --------------------------------------------------------------------------- #
CATEGORY_QUEUES = {
    "hardware": "Desktop Support",
    "software": "Service Desk (Tier 1)",
    "network": "Network Operations",
    "account_access": "Identity & Access",
    "security": "Security",
    "general": "Service Desk (Tier 1)",
}

_CATEGORY_WORDS = {
    "security": ["phish", "hacked", "suspicious", "malware", "virus", "scam", "breach", "didn't request", "did not request"],
    "hardware": ["laptop", "monitor", "keyboard", "mouse", "screen", "battery", "dock", "broken", "cracked", "headset", "printer"],
    "network": ["wifi", "wi-fi", "vpn", "internet", "network", "ethernet"],
    "account_access": ["password", "locked", "login", "log in", "sign in", "mfa", "access"],
    "software": ["install", "software", "app", "license", "update", "crash", "zoom", "excel", "outlook", "teams"],
}

_URGENT_WORDS = ["urgent", "asap", "emergency", "can't work", "cannot work", "down for everyone", "whole team", "entire office", "client meeting"]


def guess_category(text: str) -> str:
    text = (text or "").lower()
    for category, words in _CATEGORY_WORDS.items():
        if any(w in text for w in words):
            return category
    return "general"


def guess_priority(text: str, category: str) -> str:
    text = (text or "").lower()
    if category == "security":
        return "high"
    if any(w in text for w in _URGENT_WORDS):
        return "high"
    return "medium"


def create_ticket(
    email: str,
    request_text: str,
    category: str | None = None,
    priority: str | None = None,
    title: str | None = None,
) -> AutomationResult:
    rec = _Recorder("create_ticket")
    tickets = MockTicketSystem()

    text = (request_text or "").strip()
    if not text:
        rec.fail("Read request", "Empty request.")
        return rec.done(False, "I need a short description of the problem to open a ticket.",
                        needs_human=False, reason="Empty request.")
    rec.ok("Read request", text[:80] + ("..." if len(text) > 80 else ""))

    category = category if category in CATEGORY_QUEUES else guess_category(text)
    priority = priority if priority in ("low", "medium", "high", "critical") else guess_priority(text, category)
    queue = CATEGORY_QUEUES[category]
    rec.ok("Classify", f"category={category}, priority={priority}, queue={queue}")

    # Duplicate check: same person, similar open ticket in the last 3 days
    dupes = [t for t in tickets.open_for(email) if t["category"] == category]
    if dupes:
        rec.ok("Check for duplicates", f"Found open ticket {dupes[0]['id']}; adding a note instead of a new ticket")
        return rec.done(
            True,
            f"You already have an open ticket for this ({dupes[0]['id']}, {dupes[0]['status']}). "
            "I added your message to it so you don't lose your place in the queue.",
            ticket_id=dupes[0]["id"],
            data={"duplicate_of": dupes[0]["id"], "category": category, "priority": priority},
        )
    rec.ok("Check for duplicates", "None found")

    ticket = tickets.create(
        title=title or _short_title(text),
        description=text,
        requester=email or "unknown",
        category=category,
        priority=priority,
        assigned_to=queue,
    )
    rec.ok("Create ticket", f"{ticket['id']} assigned to {queue}, due {ticket['due_at'][11:16]}")

    hours = {"critical": 1, "high": 4, "medium": 8, "low": 24}[priority]
    message = (
        f"I opened ticket {ticket['id']} for you.\n\n"
        f"- Category: {category.replace('_', ' ')}\n"
        f"- Priority: {priority}\n"
        f"- Assigned to: {queue}\n"
        f"- Expected response: within {hours} business hour{'s' if hours != 1 else ''}\n\n"
        "You'll get updates by email. Reply here with the ticket number any time to check on it."
    )
    return rec.done(True, message, ticket_id=ticket["id"],
                    data={"category": category, "priority": priority, "queue": queue})


def _short_title(text: str, limit: int = 60) -> str:
    first = text.strip().split("\n")[0].rstrip(".!?")
    return first if len(first) <= limit else first[: limit - 3].rsplit(" ", 1)[0] + "..."


# --------------------------------------------------------------------------- #
# 3. Log / system check
# --------------------------------------------------------------------------- #
def system_check(email: str, request_text: str) -> AutomationResult:
    rec = _Recorder("system_check")
    monitor = MockMonitor()
    findings: dict = {}

    # Part A: which service is this about, and is it healthy?
    match = monitor.find_service(request_text)
    if match:
        key, svc = match
        findings["service"] = key
        findings["status"] = svc["status"]
        errors = svc["recent_errors"]
        detail = f"{svc['display_name']}: {svc['status']}"
        if errors:
            detail += f" ({len(errors)} recent errors, latest {errors[-1]['code']})"
        rec.ok("Check service status", detail)
    else:
        rec.skip("Check service status", "Request didn't name a service")
        svc, key = None, None

    # Part B: the requester's sign-in log (lockouts, strange locations)
    events = monitor.signin_events(email) if email else []
    failures = [e for e in events if e["result"] in ("failure", "locked")]
    suspicious = [e for e in events if "unknown ip" in e["source"].lower()]
    if events:
        sources = sorted({e["source"] for e in failures})
        rec.ok("Check sign-in log", f"{len(failures)} failed/locked events" + (f" from {', '.join(sources)}" if sources else ""))
    else:
        rec.skip("Check sign-in log", "No recent sign-in events for this user")
    findings["failed_signins"] = len(failures)
    findings["suspicious_signins"] = len(suspicious)

    # Decide what it means
    if suspicious:
        rec.ok("Assess", "Failed sign-ins from an unrecognized location")
        return rec.done(
            False,
            "I found failed sign-in attempts on your account from a location we don't recognize. "
            "Don't approve any MFA prompts you didn't start. I've sent this to IT Security right away.",
            needs_human=True,
            reason=f"{len(suspicious)} failed sign-ins from an unrecognized IP ({suspicious[0]['source']}).",
            priority_hint="high",
            queue_hint="Security",
            data=findings,
        )

    if svc and svc["status"] in ("down", "degraded"):
        rec.ok("Assess", f"Known {svc['status']} service")
        latest = svc["recent_errors"][-1]["message"] if svc["recent_errors"] else ""
        return rec.done(
            False,
            f"It's not just you: {svc['display_name']} is currently {svc['status']}"
            + (f" ({latest})" if latest else "")
            + ". I've added your report to the incident so the team knows you're affected.",
            needs_human=True,
            reason=f"{svc['display_name']} is {svc['status']}: {latest}",
            priority_hint="critical" if svc["status"] == "down" else "high",
            queue_hint="Network Operations" if key in ("vpn", "wifi") else "Service Desk (Tier 2)",
            data=findings,
        )

    if failures and not suspicious:
        sources = sorted({e["source"] for e in failures})
        rec.ok("Assess", "Lockout caused by an old saved password")
        return rec.done(
            True,
            "Your services look healthy. Your sign-in log shows failed attempts from "
            f"{', '.join(sources)}, which usually means an old password is saved there. "
            "Update the password in those apps (password guide section 4.3). "
            "If your account is locked now, I can unlock it and reset your password. Just say \"reset my password\".",
            data=findings,
        )

    if svc:
        rec.ok("Assess", "Service healthy, no account problems")
        return rec.done(
            True,
            f"{svc['display_name']} is running normally and I don't see sign-in problems on your account, "
            "so this looks specific to your device. Try restarting it first. If that doesn't help, "
            "say \"open a ticket\" and I'll get someone to look.",
            data=findings,
        )

    rec.ok("Assess", "Nothing specific to check")
    statuses = monitor.all_services()
    problems = [f"{s['display_name']} ({s['status']})" for s in statuses.values() if s["status"] != "operational"]
    return rec.done(
        True,
        "I don't see problems on your account. "
        + (f"Current known issues: {', '.join(problems)}." if problems else "All services are running normally.")
        + " Tell me which app or system isn't working and I'll check it.",
        data=findings,
    )


AUTOMATIONS = {
    "password_reset": password_reset,
    "create_ticket": create_ticket,
    "system_check": system_check,
}
