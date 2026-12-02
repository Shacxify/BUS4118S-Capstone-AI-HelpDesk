"""Escalation rules: when a request goes to a person.

Each rule looks at the shared state and either fires (with a reason, a
priority and a team) or doesn't. If any rule fires, the case escalates.
When several fire, the highest priority wins and the team comes from the
most serious rule.

Rules, in order of seriousness:
  R1 Security       Signs of a compromised account or phishing
  R2 Critical       Intake marked it critical (business-stopping)
  R3 Automation     An automation stopped and asked for a human
  R4 Asked a human  The employee asked for a person
  R5 Repeat contact Same person, same kind of problem, already 2+ open tickets
  R6 Not answered   The Knowledge Agent declined, or nothing could handle it
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.workflow.mock_systems import MockTicketSystem
from app.workflow.state_utils import category, priority, requester, user_message

PRIORITY_ORDER = ["low", "medium", "high", "critical"]

SECURITY_PHRASES = [
    "hacked", "phishing", "phish", "suspicious email", "suspicious login", "didn't request", "did not request",
    "someone else signed in", "someone logged into", "someone is using my account", "compromised", "malware",
    "ransomware", "virus", "clicked a link", "gave my password", "shared my password",
]

HUMAN_PHRASES = [
    "talk to a person", "talk to a human", "speak to a person", "speak to someone", "real person",
    "human agent", "talk to someone", "live agent", "technician", "call me", "escalate",
]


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
    priority: str = "medium"
    queue: str = "Service Desk (Tier 1)"

    @property
    def reasons(self) -> list[str]:
        return [f"{r.code} {r.name}: {r.reason}" for r in self.rules]


def _has(text: str, phrases: list[str]) -> str | None:
    lowered = text.lower()
    return next((p for p in phrases if p in lowered), None)


def evaluate(state: dict, force: bool = False) -> Decision:
    text = user_message(state)
    fired: list[Rule] = []

    # R1 Security
    hit = _has(text, SECURITY_PHRASES)
    if hit:
        fired.append(Rule("R1", "Security", f'Message mentions "{hit}".', "high", "Security"))

    # R2 Critical priority from the Intake Agent
    if priority(state) == "critical":
        fired.append(Rule("R2", "Critical", "Intake Agent marked this critical.", "critical", "Service Desk (Tier 2)"))

    # R3 An automation stopped and asked for a human
    wf = state.get("workflow_result") or {}
    if wf.get("needs_human"):
        fired.append(Rule(
            "R3", "Automation stopped", wf.get("reason") or "Automation could not finish.",
            state.get("escalation_priority_hint") or wf.get("priority_hint") or "medium",
            state.get("escalation_queue_hint") or wf.get("queue_hint") or "Service Desk (Tier 2)",
        ))

    # R4 The employee asked for a person
    hit = _has(text, HUMAN_PHRASES)
    if hit:
        fired.append(Rule("R4", "Asked for a person", f'Employee said "{hit}".', "medium", "Service Desk (Tier 1)"))

    # R5 Repeat contact
    email = requester(state)
    cat = category(state) or (wf.get("data") or {}).get("category", "")
    open_tickets = MockTicketSystem().open_for(email)
    same_kind = [t for t in open_tickets if not cat or t["category"] == cat]
    if len(same_kind) >= 2:
        ids = ", ".join(t["id"] for t in same_kind[:3])
        fired.append(Rule("R5", "Repeat contact", f"{len(same_kind)} open tickets already ({ids}).", "high", "Service Desk (Tier 2)"))

    # R6 Not answered by the Knowledge Agent, or nothing handled it.
    # Only counts when no more specific rule explains the escalation.
    # `force` is set when the graph routed straight here (e.g. Intake said "unknown").
    not_answered = state.get("escalation_required") or state.get("resolved") is False
    if (not_answered or force) and not fired:
        why = state.get("escalation_reason") or "No agent could answer or act on this request."
        fired.append(Rule("R6", "Not answered", why, "medium", "Service Desk (Tier 1)"))

    if not fired:
        return Decision(escalate=False)

    top_priority = max((r.priority for r in fired), key=PRIORITY_ORDER.index)
    # Team comes from the most serious rule (list is already in seriousness order).
    return Decision(escalate=True, rules=fired, priority=top_priority, queue=fired[0].queue)


def needs_escalation(state: dict) -> str:
    """Conditional-edge helper for LangGraph: returns "escalation" or "__end__".

        graph.add_conditional_edges("workflow", needs_escalation)
    """
    return "escalation" if evaluate(state).escalate else "__end__"


def route_after_workflow(state: dict) -> str:
    """Where the graph goes after the Workflow Agent: "escalation" or "__end__" (LangGraph's END).

    Escalates when the automation stopped (resolved=False) or when a rule fires
    anyway (security words, asked for a person, repeat contact).
    """
    return "escalation" if not state.get("resolved") or evaluate(state).escalate else "__end__"
