"""Settings for the Knowledge Agent. Everything can be changed in the .env file."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent.parent  # repo root
load_dotenv(ROOT / ".env")


def _float(name: str, default: str) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return float(default)


def _int(name: str, default: str) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return int(default)


# Pinecone
PINECONE_API_KEY = os.getenv("PINECONE_API_KEY", "").strip()
INDEX_NAME = os.getenv("PINECONE_INDEX", "it-helpdesk-kb").strip()
NAMESPACE = os.getenv("PINECONE_NAMESPACE", "it-kb").strip()
# Optional: the index host from the Pinecone console. Saves one lookup per run.
INDEX_HOST = os.getenv("PINECONE_INDEX_HOST", "").strip()
TEXT_FIELD = "chunk_text"  # the console's default field; Pinecone embeds this text

# Retrieval
TOP_K = _int("TOP_K", "3")
# Sections scoring below this are treated as "not found". Tune it with:
#   python scripts/run_eval.py --retrieval-only
MIN_SCORE = _float("MIN_SCORE", "0.32")

# Language model: "ollama" (free, local) while building; "openai" for the final demo
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "ollama").strip().lower()
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o").strip()

# Knowledge base files
KB_DIR = ROOT / "kb"
