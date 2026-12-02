"""Pick the language model from .env: local Ollama (default) or OpenAI for the demo."""

from . import config


def get_llm():
    if config.LLM_PROVIDER == "openai":
        try:
            from langchain_openai import ChatOpenAI
        except ImportError as exc:
            raise RuntimeError("For LLM_PROVIDER=openai, run: pip install langchain-openai") from exc
        return ChatOpenAI(model=config.OPENAI_MODEL, temperature=0)

    from langchain_ollama import ChatOllama

    return ChatOllama(model=config.OLLAMA_MODEL, temperature=0)
