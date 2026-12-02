"""Escalation rules: when a request goes to a person, and when it's redirected instead.

Each rule looks at the shared state and either fires (with a reason, a
priority and a team) or doesn't. If any rule fires, the case escalates.
When several fire, the highest priority wins and the team comes from the
most serious rule. Priorities follow the Product Design Doc:
P1 security incident or multi-user outage, P2 one user blocked, P3 how-to or partial.

Rules, in order of seriousness:
  R1 Security        Signs of a compromised account or phishing           P1  Security
  R2 Critical        Intake marked it P1                                  P1  Service Desk Tier 2
  R3 Automation      An automation stopped and asked for a human          from the automation
  R4 Asked a human   The employee asked for a person                      P3  Service Desk Tier 1
  R5 Repeat contact  Same person, same kind of problem, 2+ open tickets   P2  Service Desk Tier 2
  R6 Not answered    Knowledge declined, or nothing could handle it       P3  Service Desk Tier 1

Non-IT questions (HR, facilities, payroll) don't escalate: they get a
redirect and no ticket, unless a rule above also fires.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.workflow.mock_systems import PRIORITIES, MockTicketSystem, normalize_priority
from app.workflow.state_utils import category, priority, requester, user_message

SECURITY_PHRASES = [
    "hacked", "phishing", "phish", "suspicious email", "suspicious login", "didn't request", "did not request",
    "didn't start", "signed in as me", "logged in as me", "someone signed in", "someone else signed in",
    "someone logged into", "someone is using my account", "compromised", "malware", "ransomware", "virus",
    "clicked a link", "gave my password", "shared my password",
]

HUMAN_PHRASES = [
    "talk to a person", "talk to a human", "speak to a person", "speak to someone", "real person",
    "human agent", "talk to someone", "live agent", "technician", "call me", "escalate",
]

# Non-IT topics: redirect, no ticket (Product Design Doc, out of scope).
NON_IT = {
    "HR": ["pto", "vacation", "time off", "parental leave", "maternity", "paternity", "payroll", "paycheck", "pay stub",
           "benefits", "401k", "health insurance", "hr ", "human resources", "sick leave", "my manager approve"],
    "Facilities": ["parking", "cafeteria", "lunch menu", "badge photo", "desk move", "office temperature",
                   "thermostat", "cleaning", "lost and found", "conference room booking"],
}


@dataclass
class Rule:
    code: str
    name: str
    reason: str
    priority: str
    queue: str


@dataclass
class Decision:
    escalate: bool
    rules: list[Rule] = field(default_factory=list)
    priority: str = "P3"
    queue: str = "Service Desk (Tier 1)"
    redirect_to: str = ""  # "HR" or "Facilities" for a non-IT question

    @property
    def reasons(self) -> list[str]:
        return [f"{r.code} {r.name}: {r.reason}" for r in self.rules]


def _has(text: str, phrases: list[str]) -> str | None:
    lowered = f" {text.lower()} "
    return next((p for p in phrases if p in lowered), None)


def non_it_team(state: dict) -> str:
    """'HR' or 'Facilities' when this is a non-IT question, else ''."""
    if category(state) == "non_it":
        text = user_message(state)
        return "Facilities" if _has(text, NON_IT["Facilities"]) else "HR"
    text = user_message(state)
    for team, phrases in NON_IT.items():
        if _has(text, phrases):
            return team
    return ""


def evaluate(state: dict, force: bool = False) -> Decision:
    text = user_message(state)
    fired: list[Rule] = []
    wf = state.get("workflow_result") or {}

    # R1 Security
    hit = _has(text, SECURITY_PHRASES)
    if hit:
        fired.append(Rule("R1", "Security", f'Message mentions "{hit.strip()}".', "P1", "Security"))

    # R2 P1 from the Intake Agent
    if priority(state) == "P1":
        fired.append(Rule("R2", "Critical", "Intake marked this P1.", "P1", "Service Desk (Tier 2)"))

    # R3 An automation stopped and asked for a human
    if wf.get("needs_human"):
        fired.append(Rule(
            "R3", "Automation stopped", wf.get("reason") or "Automation could not finish.",
            normalize_priority(wf.get("priority_hint"), "P2"),
            wf.get("queue_hint") or "Service Desk (Tier 2)",
        ))

    # R4 The employee asked for a person
    hit = _has(text, HUMAN_PHRASES)
    if hit:
        fired.append(Rule("R4", "Asked for a person", f'Employee said "{hit.strip()}".', "P3", "Service Desk (Tier 1)"))

    # R5 Repeat contact
    email = requester(state)
    cat = wf.get("category") or category(state)
    same_kind = [t for t in MockTicketSystem().open_for(email) if not cat or t["category"] == cat]
    if len(same_kind) >= 2:
        ids = ", ".join(t["id"] for t in same_kind[:3])
        fired.append(Rule("R5", "Repeat contact", f"{len(same_kind)} open tickets already ({ids}).", "P2", "Service Desk (Tier 2)"))

    # Non-IT questions are redirected, not escalated, unless a rule above fired.
    if not fired:
        team = non_it_team(state)
        if team:
            return Decision(escalate=False, redirect_to=team)

    # R6 Not answered by the Knowledge Agent, or nothing handled it.
    # Only counts when no more specific rule explains the escalation.
    # `force` is set when the graph routed straight here (e.g. Intake said "unknown").
    not_answered = state.get("escalation_required") or state.get("resolved") is False
    if (not_answered or force) and not fired:
        why = state.get("escalation_reason") or "No agent could answer or act on this request."
        fired.append(Rule("R6", "Not answered", why, "P3", "Service Desk (Tier 1)"))

    if not fired:
        return Decision(escalate=False)

    top = max((r.priority for r in fired), key=PRIORITIES.index)
    # Team: Security for R1; otherwise the team the automation named (it knows the system);
    # otherwise the most serious rule's team.
    by_code = {r.code: r for r in fired}
    team = (by_code.get("R1") or by_code.get("R3") or fired[0]).queue
    return Decision(escalate=True, rules=fired, priority=top, queue=team)


def route_after_workflow(state: dict) -> str:
    """Where the graph goes after the Workflow Agent: "escalation" or "__end__" (LangGraph's END).

    Ends while a reset is waiting for the MFA code. Escalates when the automation
    stopped (resolved=False) or when a rule fires anyway (security words, asked
    for a person, repeat contact).
    """
    if (state.get("workflow_result") or {}).get("awaiting"):
        return "__end__"
    return "escalation" if not state.get("resolved") or evaluate(state).escalate else "__end__"


def needs_escalation(state: dict) -> str:
    """Conditional-edge helper: "escalation" or "__end__"."""
    return "escalation" if evaluate(state).escalate else "__end__"
