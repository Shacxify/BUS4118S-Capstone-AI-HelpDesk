"""LangGraph wiring for the four agents.

Intake -> (Knowledge | Workflow | Escalation)
Knowledge -> Escalation if not resolved, else END
"""
import sys

from langgraph.graph import END, StateGraph

from app.agents.escalation import escalation_agent
from app.agents.intake import intake_agent
from app.agents.knowledge import knowledge_agent
from app.agents.workflow import workflow_agent
from app.state import HelpDeskState


def route_from_intake(state: HelpDeskState) -> str:
    return {
        "wifi": "knowledge",
        "password_reset": "workflow",
        "ticket": "workflow",
    }.get(state.get("category", "unknown"), "escalation")


def route_from_knowledge(state: HelpDeskState) -> str:
    return END if state.get("resolved") else "escalation"


def build_graph():
    g = StateGraph(HelpDeskState)
    g.add_node("intake", intake_agent)
    g.add_node("knowledge", knowledge_agent)
    g.add_node("workflow", workflow_agent)
    g.add_node("escalation", escalation_agent)

    g.set_entry_point("intake")
    g.add_conditional_edges("intake", route_from_intake)
    g.add_conditional_edges("knowledge", route_from_knowledge)
    g.add_edge("workflow", END)
    g.add_edge("escalation", END)
    return g.compile()


if __name__ == "__main__":
    message = " ".join(sys.argv[1:]) or "I can't connect to Company-Secure WiFi"
    result = build_graph().invoke({"user_message": message})
    for key, value in result.items():
        print(f"{key}: {value}")
