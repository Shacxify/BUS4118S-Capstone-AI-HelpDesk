"""Test the Knowledge Agent on tests/knowledge_questions.csv and print the numbers for the write-up.

kind: in = the guides answer it, out = off-topic, near = IT-sounding but not in the guides.

    python scripts/run_eval.py --retrieval-only   fast, no language model: checks Pinecone and suggests MIN_SCORE
    python scripts/run_eval.py                    full run: answers, citations, declines, response time

Writes tests/knowledge_results.csv and tests/knowledge_summary.md (paste-ready for the design doc).
"""

import argparse
import csv
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # repo root

from app.knowledge import config, store
from app.knowledge.agent import answer

ROOT = Path(__file__).resolve().parent.parent
QUESTIONS = ROOT / "tests" / "knowledge_questions.csv"
RESULTS = ROOT / "tests" / "knowledge_results.csv"
SUMMARY = ROOT / "tests" / "knowledge_summary.md"


def load_questions() -> list[dict]:
    with QUESTIONS.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["expected_ids"] = [] if r["expected"] == "DECLINE" else r["expected"].split("|")
    return rows


def pct(n: int, d: int) -> str:
    return f"{n}/{d} ({(100 * n / d):.0f}%)" if d else "n/a"


def retrieval_only(rows: list[dict]) -> int:
    print(f"Retrieval check (top {config.TOP_K}, no language model)\n")
    in_top, out_top, hit_k, hit_1 = [], [], 0, 0
    for r in rows:
        hits = store.search(r["question"])
        top = hits[0].score if hits else 0.0
        ids = [h.id for h in hits]
        if r["kind"] == "in":
            in_top.append(top)
            k = any(i in r["expected_ids"] for i in ids)
            one = bool(ids) and ids[0] in r["expected_ids"]
            hit_k += k
            hit_1 += one
            mark = "top1" if one else ("topK" if k else "MISS")
        elif r["kind"] == "near":
            mark = "near-miss"  # IT-sounding but not in the guides; may pass the cutoff on purpose
        else:
            out_top.append(top)
            mark = "off-topic"
        best = hits[0].citation if hits else "-"
        print(f"{r['id']}  {top:.3f}  {mark:9}  {r['question'][:52]:52}  -> {best}")

    n_in = len(in_top)
    print(f"\nRight section in top {config.TOP_K}: {pct(hit_k, n_in)}")
    print(f"Right section ranked first: {pct(hit_1, n_in)}")
    lo_in, hi_out = min(in_top), max(out_top)
    print(f"Lowest top score, real questions: {lo_in:.3f}")
    print(f"Highest top score, off-topic questions: {hi_out:.3f}")
    if hi_out < lo_in:
        suggested = round((hi_out + lo_in) / 2, 2)
        print(f"\nSuggested cutoff: MIN_SCORE={suggested} (put it in .env). Current: {config.MIN_SCORE}")
    else:
        print("\nThe score ranges overlap, so a cutoff alone can't separate them.")
        print(f"Keep MIN_SCORE a bit below {lo_in:.2f}. The NOT_IN_DOCS rule catches the rest.")
    return 0


def full(rows: list[dict]) -> int:
    print(f"Full run: {len(rows)} questions, model={config.LLM_PROVIDER}, cutoff={config.MIN_SCORE}\n")
    out_rows = []
    for r in rows:
        res = answer(r["question"])
        retrieved = [h.id for h in res.hits]
        if r["kind"] == "in":
            hit_k = any(i in r["expected_ids"] for i in retrieved)
            cite_ok = (not res.escalate) and any(u in r["expected_ids"] for u in res.used_sections)
            unsupported = (not res.escalate) and not cite_ok
            verdict = "PASS" if cite_ok else ("DECLINED" if res.escalate else "WRONG-CITE")
        else:
            hit_k = cite_ok = None
            unsupported = not res.escalate
            verdict = "PASS" if res.escalate else "ANSWERED-OFF-TOPIC"
        print(f"{r['id']}  {verdict:18} {res.latency_s:5.1f}s  {r['question'][:60]}")
        out_rows.append(
            {
                "id": r["id"],
                "question": r["question"],
                "kind": r["kind"],
                "expected": r["expected"],
                "verdict": verdict,
                "escalated": res.escalate,
                "cited": " | ".join(res.used_sections),
                "auto_cited": res.auto_cited,
                "top_score": f"{res.top_score:.3f}",
                "retrieved": " | ".join(retrieved),
                "hit_in_top_k": hit_k,
                "latency_s": res.latency_s,
                "reason": res.reason,
                "answer": res.answer.replace("\n", " / "),
            }
        )
        time.sleep(0.2)

    with RESULTS.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()))
        w.writeheader()
        w.writerows(out_rows)

    ins = [o for o in out_rows if o["kind"] == "in"]
    outs = [o for o in out_rows if o["kind"] == "out"]
    nears = [o for o in out_rows if o["kind"] == "near"]
    good_near = sum(o["verdict"] == "PASS" for o in nears)
    by_model = sum(o["escalated"] and "cutoff" not in o["reason"] for o in out_rows)
    hit_k = sum(bool(o["hit_in_top_k"]) for o in ins)
    cite_ok = sum(o["verdict"] == "PASS" for o in ins)
    false_declines = sum(o["verdict"] == "DECLINED" for o in ins)
    good_declines = sum(o["verdict"] == "PASS" for o in outs)
    unsupported = sum(o["verdict"] in ("WRONG-CITE", "ANSWERED-OFF-TOPIC") for o in out_rows)
    auto = sum(bool(o["auto_cited"]) for o in out_rows if not o["escalated"])
    med = statistics.median(o["latency_s"] for o in out_rows)

    lines = [
        f"| Metric | Result |",
        f"|---|---|",
        f"| Right section retrieved (top {config.TOP_K}) | {pct(hit_k, len(ins))} |",
        f"| Answered with the correct citation | {pct(cite_ok, len(ins))} |",
        f"| Off-topic questions correctly declined | {pct(good_declines, len(outs))} |",
        f"| Near-miss questions (IT-sounding, not in the guides) declined | {pct(good_near, len(nears))} |",
        f"| Declines caught by NOT_IN_DOCS, not the cutoff | {by_model} |",
        f"| Unsupported answers (target 0) | {unsupported} |",
        f"| Real questions wrongly declined | {false_declines} |",
        f"| Citations added by code (model forgot) | {auto} |",
        f"| Median response time | {med:.1f} s |",
        "",
        f"Model: {config.LLM_PROVIDER} ({config.OLLAMA_MODEL if config.LLM_PROVIDER == 'ollama' else config.OPENAI_MODEL}), "
        f"top_k={config.TOP_K}, cutoff={config.MIN_SCORE}, questions={len(out_rows)}",
    ]
    SUMMARY.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n" + "\n".join(lines))
    print(f"\nSaved {RESULTS.relative_to(ROOT)} and {SUMMARY.relative_to(ROOT)}")
    return 0 if unsupported == 0 else 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--retrieval-only", action="store_true", help="skip the language model")
    args = parser.parse_args()
    rows = load_questions()
    return retrieval_only(rows) if args.retrieval_only else full(rows)


if __name__ == "__main__":
    sys.exit(main())
