"""Ask the Knowledge Agent a question from the terminal.

    python scripts/ask.py "How do I flush DNS on a Mac?"
    python scripts/ask.py --show-search "How do I flush DNS on a Mac?"   also print what Pinecone found
    python scripts/ask.py                                                type questions until you press Enter on a blank line
"""

import argparse
import sys

from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # repo root

from app.knowledge import config
from app.knowledge.agent import answer


def show(question: str, show_search: bool) -> None:
    result = answer(question)
    print()
    print(result.answer)
    print()
    status = "ESCALATE: " + result.reason if result.escalate else "answered"
    print(f"[{status} | top score {result.top_score:.3f} | cutoff {config.MIN_SCORE:.2f} | {result.latency_s}s]")
    if show_search:
        print("\nWhat Pinecone returned:")
        for rank, h in enumerate(result.hits, start=1):
            print(f"  {rank}. {h.score:.3f}  {h.citation}")
    print()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("question", nargs="*", help="the question to ask")
    parser.add_argument("--show-search", action="store_true", help="print the retrieved sections and scores")
    args = parser.parse_args()

    if args.question:
        show(" ".join(args.question), args.show_search)
        return 0

    print("Ask an IT question (blank line to quit).")
    while True:
        try:
            question = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not question:
            break
        show(question, args.show_search)
    return 0


if __name__ == "__main__":
    sys.exit(main())
