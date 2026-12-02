"""LangGraph wiring for the four agents.

Intake -> (Knowledge | Workflow | Escalation)
  (a 6-digit MFA code while a reset is waiting goes straight to Workflow)
Knowledge -> Escalation if not resolved, else END
Workflow  -> Escalation if an automation stopped or a rule fires, else END
"""
import sys

from langgraph.graph import END, StateGraph

from app.agents.escalation import escalation_agent
from app.escalation.rules import route_after_workflow
from app.workflow.router import has_pending_code
from app.workflow.state_utils import requester
from app.agents.intake import intake_agent
from app.agents.knowledge import knowledge_agent
from app.agents.workflow import workflow_agent
from app.state import HelpDeskState


def route_from_intake(state: HelpDeskState) -> str:
    # Second message of a password reset: the user is typing their MFA code.
    if has_pending_code(state.get("user_message", ""), requester(state)):
        return "workflow"
    return {
        "wifi": "knowledge",
        "kb_question": "knowledge",
        "password_reset": "workflow",
        "account_unlock": "workflow",
        "system_check": "workflow",
        "hardware": "workflow",
        "software": "workflow",
        "report_issue": "workflow",
        "ticket": "workflow",
        "non_it": "escalation",
    }.get(state.get("category", "unknown"), "escalation")


def route_from_knowledge(state: HelpDeskState) -> str:
    return END if state.get("resolved") else "escalation"


def route_from_workflow(state: HelpDeskState) -> str:
    # Escalates when an automation stopped, or when a rule R1-R6 fires anyway
    # (security words, asked for a person, repeat contact). See app/escalation/rules.py.
    return route_after_workflow(state)


def build_graph():
    g = StateGraph(HelpDeskState)
    g.add_node("intake", intake_agent)
    g.add_node("knowledge", knowledge_agent)
    g.add_node("workflow", workflow_agent)
    g.add_node("escalation", escalation_agent)

    g.set_entry_point("intake")
    g.add_conditional_edges("intake", route_from_intake)
    g.add_conditional_edges("knowledge", route_from_knowledge)
    g.add_conditional_edges("workflow", route_from_workflow)
    g.add_edge("escalation", END)
    return g.compile()


if __name__ == "__main__":
    message = " ".join(sys.argv[1:]) or "I can't connect to Company-Secure WiFi"
    result = build_graph().invoke({"user_message": message})
    for key, value in result.items():
        print(f"{key}: {value}")
