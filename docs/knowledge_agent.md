# Knowledge Agent (Role 3)

Answers IT how-to and policy questions from the 3 guides in `kb/`, cites the section it used, and hands off to the Escalation Agent when the guides don't cover the question.

## Setup

1. `pip install -r requirements.txt`
2. In `.env`, set `PINECONE_API_KEY` (team key from Johann, by DM only) and `MIN_SCORE=0.32`.
3. Check it: `python scripts/check_setup.py`

The Pinecone index `it-helpdesk-kb` is already loaded (48 sections). Only run `python scripts/ingest.py --reset` after changing a guide in `kb/`.

## Try it

```bash
python scripts/ask.py "My WiFi says connected but nothing loads"
python scripts/ask.py --show-search "What are the password rules?"   # also shows the Pinecone scores
python -m app.graph "My WiFi says connected but nothing loads"       # through the full graph
```

## How it plugs into the graph

`app/agents/knowledge.py` calls the RAG code in `app/knowledge/`.

| Reads | Writes |
|---|---|
| `user_message` | `answer` (only when it answered), `resolved` |
| | `rag_query`, `retrieved_docs`, `knowledge_answer`, `escalation_required`, `escalation_reason` |

When it declines, `resolved` is False, so `route_from_knowledge` sends the case to the Escalation Agent. The hand-off summary then shows the search and the best match's score.

If Pinecone or the model can't be reached, the agent escalates instead of crashing.

## Safeguards

1. **Score cutoff:** sections under 0.32 are dropped. If none are left, it declines before the model runs.
2. **Cite-or-decline prompt:** the model may only use the sections it's given, and must reply NOT_IN_DOCS when they don't answer the question.
3. **Citations built by code:** the Sources list comes from the Pinecone records, so a citation can't point to a section that doesn't exist.
4. **Temperature 0.**

## Testing

```bash
python tests/knowledge_offline_checks.py         # 26 checks, no key or model needed
python scripts/run_eval.py --retrieval-only      # Pinecone only, suggests MIN_SCORE
python scripts/run_eval.py                       # full run on tests/knowledge_questions.csv
```

Latest full run (Nov 20, llama3.1): `tests/knowledge_summary.md`. Re-run on the demo model before the final freeze.

Write-ups for the design doc: `docs/rag_section.md`, `docs/scaling_section.md`, `docs/rag-pipeline.png`.
