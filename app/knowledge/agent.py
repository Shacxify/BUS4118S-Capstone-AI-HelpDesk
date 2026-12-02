"""The Knowledge Agent: answer IT questions only from the knowledge base, with citations.

Three guards keep it from making things up:
  1. Score cutoff: if no section scores at least MIN_SCORE, it declines before
     the language model is even called.
  2. Cite-or-decline prompt: the model may only use the numbered sections and
     must reply NOT_IN_DOCS when they don't answer the question.
  3. Citations come from code: the Sources line is built from the sections that
     were actually retrieved, so a citation can never point to a made-up page.
A decline sets escalate=True so the Escalation Agent can take over.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Callable

from . import config
from .store import Hit

NOT_FOUND = "NOT_IN_DOCS"
DECLINE_MESSAGE = (
    "I couldn't find this in the IT knowledge base, so I'm passing it to the IT team."
)

PROMPT = """You are the Knowledge Agent for a company IT help desk.
Answer the employee's question using ONLY the numbered sections below.

Rules:
- Use only facts from the sections. Do not add steps, links, phone numbers, or advice that are not in them.
- Put the section number in brackets after each sentence or step you take from it. Only use numbers that appear in front of a section below.
- If the sections do not answer the question, reply with exactly: {not_found}
- Start with one short sentence, then list every step from the matching section as numbered steps, in order.

Sections:
{context}

Question: {question}
Answer:"""


@dataclass
class KnowledgeResult:
    question: str
    answer: str
    citations: list[str] = field(default_factory=list)
    top_score: float = 0.0
    escalate: bool = False
    reason: str = ""
    latency_s: float = 0.0
    hits: list[Hit] = field(default_factory=list)
    used_sections: list[str] = field(default_factory=list)  # e.g. ["wifi_network_guide-4.2"]
    auto_cited: bool = False  # True when the model forgot [n] and code cited the top section


def _decline(question: str, reason: str, hits: list[Hit], started: float) -> KnowledgeResult:
    return KnowledgeResult(
        question=question,
        answer=DECLINE_MESSAGE,
        top_score=hits[0].score if hits else 0.0,
        escalate=True,
        reason=reason,
        latency_s=round(time.perf_counter() - started, 2),
        hits=hits,
    )


def _content(message) -> str:
    return message.content if hasattr(message, "content") else str(message)


def answer(
    question: str,
    search_fn: Callable[[str], list[Hit]] | None = None,
    llm=None,
    min_score: float | None = None,
) -> KnowledgeResult:
    """Answer one question. search_fn and llm can be swapped out for testing."""
    started = time.perf_counter()
    question = (question or "").strip()
    cutoff = config.MIN_SCORE if min_score is None else min_score

    if not question:
        return _decline(question, "Empty question.", [], started)

    if search_fn is None:
        from .store import search as search_fn  # noqa: PLW0127
    hits = search_fn(question)
    good = [h for h in hits if h.score >= cutoff]
    if not good:
        top = hits[0].score if hits else 0.0
        return _decline(
            question, f"No section scored above the cutoff ({top:.2f} < {cutoff:.2f}).", hits, started
        )

    context = "\n\n".join(f"[{i}] {h.text}" for i, h in enumerate(good, start=1))
    if llm is None:
        from .llm import get_llm

        llm = get_llm()
    reply = _content(
        llm.invoke(PROMPT.format(context=context, question=question, not_found=NOT_FOUND))
    ).strip()

    if not reply or NOT_FOUND in reply.upper().replace(" ", "_"):
        return _decline(question, "The retrieved sections don't answer this question.", hits, started)

    # Drop markers that point to a section the model wasn't given, like [2] when there's only [1].
    reply = re.sub(r"\s*\[(\d+)\]", lambda m: m.group(0) if 1 <= int(m.group(1)) <= len(good) else "", reply).strip()
    cited = []
    for n in re.findall(r"\[(\d+)\]", reply):
        i = int(n)
        if i not in cited:
            cited.append(i)
    auto_cited = False
    if not cited:
        # The model answered from the context but forgot to cite: credit the best match.
        # scripts/run_eval.py counts how often this happens so you can see it.
        cited = [1]
        reply = f"{reply} [1]"
        auto_cited = True

    used = [good[i - 1] for i in cited]
    sources = "\n".join(f"[{i}] {good[i - 1].citation}" for i in cited)
    return KnowledgeResult(
        question=question,
        answer=f"{reply}\n\nSources:\n{sources}",
        citations=[h.citation for h in used],
        top_score=good[0].score,
        escalate=False,
        reason="",
        latency_s=round(time.perf_counter() - started, 2),
        hits=hits,
        used_sections=[h.id for h in used],
        auto_cited=auto_cited,
    )
