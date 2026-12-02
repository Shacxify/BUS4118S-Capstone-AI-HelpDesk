"""LangGraph node wrapper for the Knowledge Agent.

Add it to the team graph with:
    from knowledge.node import knowledge_node
    graph.add_node("knowledge", knowledge_node)

It reads the user's question from the shared state and returns only the keys it
changes. Key names follow the professor's sample GraphState (rag_query,
retrieved_docs, knowledge_answer, escalation_required, escalation_reason,
final_answer). Works with a dict state or a Pydantic state.
"""

from __future__ import annotations

from .agent import answer


def _get(state, key, default=None):
    if isinstance(state, dict):
        return state.get(key, default)
    return getattr(state, key, default)


def _question(state) -> str:
    for key in ("rag_query", "question", "user_message", "input"):
        value = _get(state, key)
        if isinstance(value, str) and value.strip():
            return value
    for msg in reversed(_get(state, "messages") or []):
        if isinstance(msg, dict):
            role, content = msg.get("role"), msg.get("content")
        else:  # LangChain message objects: HumanMessage.type == "human"
            role, content = getattr(msg, "type", None), getattr(msg, "content", None)
        if role in ("user", "human") and isinstance(content, str) and content.strip():
            return content
    return ""


def knowledge_node(state) -> dict:
    question = _question(state)
    result = answer(question)
    update = {
        "rag_query": question,
        "retrieved_docs": [
            {
                "id": h.id,
                "source": "kb",
                "title": h.citation,
                "snippet": h.text[:400],
                "score": h.score,
                "url": None,
                "metadata": {"doc_id": h.doc_id, "section": h.section},
            }
            for h in result.hits
        ],
        "knowledge_answer": result.answer,
        "escalation_required": result.escalate,
        "escalation_reason": result.reason or None,
    }
    if not result.escalate:
        update["final_answer"] = result.answer
    return update
