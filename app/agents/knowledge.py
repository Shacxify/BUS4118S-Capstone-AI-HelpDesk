"""Knowledge Agent (Role 3): answers IT how-to and policy questions from kb/ with RAG.

Each numbered section of the 3 guides in kb/ is one record in the Pinecone index
it-helpdesk-kb (48 records). The agent retrieves the top 3 sections, drops any
that score under MIN_SCORE (0.32), and answers only from what's left, citing the
section numbers. If nothing matches, it declines and sets resolved=False so the
graph sends the case to the Escalation Agent.

The RAG code lives in app/knowledge/. Setup and testing: docs/knowledge_agent.md.
"""
from app.knowledge.node import knowledge_node
from app.state import HelpDeskState


def knowledge_agent(state: HelpDeskState) -> HelpDeskState:
    try:
        update = knowledge_node(state)
    except Exception as exc:  # Pinecone or the model is unreachable: hand off instead of crashing
        return {
            "knowledge_answer": None,
            "escalation_required": True,
            "escalation_reason": f"Knowledge base unavailable ({type(exc).__name__}).",
            "resolved": False,
        }

    update.pop("final_answer", None)  # this graph uses "answer" instead
    answered = not update["escalation_required"]
    update["resolved"] = answered
    if answered:
        update["answer"] = update["knowledge_answer"]
    return update
