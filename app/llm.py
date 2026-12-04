"""Shared LLM factory. Ollama for dev, OpenAI for final testing and demo."""
import os

from dotenv import load_dotenv

load_dotenv()


def provider_name() -> str:
    """Which model the agents use, e.g. "ollama:llama3.1" (shown in the chat header)."""
    if os.getenv("LLM_PROVIDER", "ollama").lower() == "openai":
        return f"openai:{os.getenv('OPENAI_MODEL', 'gpt-4o')}"
    return f"ollama:{os.getenv('OLLAMA_MODEL', 'llama3.1')}"


def get_llm():
    provider = os.getenv("LLM_PROVIDER", "ollama").lower()
    if provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(model=os.getenv("OPENAI_MODEL", "gpt-4o"), temperature=0)

    from langchain_ollama import ChatOllama

    return ChatOllama(model=os.getenv("OLLAMA_MODEL", "llama3.1"), temperature=0)
