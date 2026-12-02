"""Check that everything is ready, and say exactly what to fix if not.

    python scripts/check_setup.py
"""

import importlib
import sys

from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # repo root

from app.knowledge import config

problems: list[str] = []


def ok(msg: str) -> None:
    print(f"  [OK]  {msg}")


def fix(msg: str, how: str) -> None:
    print(f"  [FIX] {msg}\n        -> {how}")
    problems.append(msg)


def main() -> int:
    print("1. Python")
    if sys.version_info >= (3, 10):
        ok(f"Python {sys.version.split()[0]}")
    else:
        fix(f"Python {sys.version.split()[0]} is too old", "Use Python 3.10 or newer (see README, step 2).")

    print("2. Packages")
    for module, pip_name in (("pinecone", "pinecone"), ("langchain_ollama", "langchain-ollama"), ("dotenv", "python-dotenv")):
        try:
            mod = importlib.import_module(module)
            ok(f"{pip_name} {getattr(mod, '__version__', '')}".strip())
        except ImportError:
            fix(f"{pip_name} is not installed", "pip install -r requirements.txt")
    try:
        import pinecone

        major = int(pinecone.__version__.split(".")[0])
        if major < 10:
            fix(f"pinecone {pinecone.__version__} is too old", 'pip install --upgrade "pinecone>=10.1.0"')
    except Exception:
        pass

    print("3. Knowledge base files")
    from app.knowledge.chunking import load_kb

    chunks = load_kb(config.KB_DIR)
    if chunks:
        docs = sorted({c.doc_id for c in chunks})
        ok(f"{len(chunks)} sections from {len(docs)} docs: {', '.join(docs)}")
    else:
        fix("No knowledge base files found", f"Put the .md guides in {config.KB_DIR}")

    print("4. Pinecone")
    if not config.PINECONE_API_KEY or "paste" in config.PINECONE_API_KEY:
        fix("No Pinecone API key in .env", "Copy .env.example to .env and paste your key after PINECONE_API_KEY=")
    else:
        from app.knowledge import store

        try:
            exists = store.client().indexes.exists(name=config.INDEX_NAME)
            ok("API key works")
            if not exists:
                fix(f"Index '{config.INDEX_NAME}' doesn't exist yet", "python scripts/ingest.py (it creates the index)")
            else:
                ok(f"Index '{config.INDEX_NAME}' exists")
                hits = store.search("WiFi connected but no internet", top_k=1)
                if hits:
                    ok(f"Knowledge base is loaded (test search found {hits[0].citation})")
                else:
                    fix("The index is empty", "python scripts/ingest.py")
        except Exception as exc:
            fix(f"Pinecone error: {exc.__class__.__name__}: {str(exc)[:160]}",
                "Check the key in .env (no quotes, no spaces) and your internet connection.")

    print("5. Language model")
    if config.LLM_PROVIDER == "openai":
        import os

        if os.getenv("OPENAI_API_KEY"):
            ok(f"Using OpenAI model {config.OPENAI_MODEL}")
        else:
            fix("LLM_PROVIDER=openai but OPENAI_API_KEY is empty", "Add OPENAI_API_KEY to .env, or set LLM_PROVIDER=ollama")
    else:
        try:
            import ollama

            listing = ollama.list()
            models = getattr(listing, "models", None) or (listing.get("models", []) if isinstance(listing, dict) else [])
            names = []
            for m in models:
                name = getattr(m, "model", None) or (m.get("model") or m.get("name") if isinstance(m, dict) else None)
                if name:
                    names.append(name)
            if any(n.split(":")[0] == config.OLLAMA_MODEL.split(":")[0] for n in names):
                ok(f"Ollama is running and has {config.OLLAMA_MODEL}")
            else:
                fix(f"Ollama doesn't have {config.OLLAMA_MODEL} yet", f"ollama pull {config.OLLAMA_MODEL}")
        except Exception as exc:
            fix(f"Can't reach Ollama ({exc.__class__.__name__})", "Install it from https://ollama.com/download and open the Ollama app.")

    print()
    if problems:
        print(f"{len(problems)} thing(s) to fix. Fix them top to bottom, then run this again.")
        return 1
    print("All set. Next: python scripts/ask.py \"My WiFi says connected but nothing loads\"")
    return 0


if __name__ == "__main__":
    sys.exit(main())
