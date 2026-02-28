"""LLM client abstraction — Ollama for queries, OpenAI for embeddings."""

import ollama
import openai

from knowledge.config import (
    EMBEDDING_MODEL_LOCAL,
    EMBEDDING_MODEL_OPENAI,
    OPENAI_API_KEY,
    QA_MODEL_LOCAL,
    QA_TEMPERATURE,
)


def embed_text_openai(text: str, model: str = EMBEDDING_MODEL_OPENAI) -> list[float]:
    """Generate embedding using OpenAI API."""
    client = openai.OpenAI(api_key=OPENAI_API_KEY)
    response = client.embeddings.create(input=text, model=model)
    return response.data[0].embedding


def embed_texts_openai(texts: list[str], model: str = EMBEDDING_MODEL_OPENAI) -> list[list[float]]:
    """Generate embeddings for multiple texts using OpenAI API (batched)."""
    client = openai.OpenAI(api_key=OPENAI_API_KEY)
    # OpenAI supports up to 2048 inputs per batch
    all_embeddings = []
    batch_size = 512
    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        response = client.embeddings.create(input=batch, model=model)
        all_embeddings.extend([item.embedding for item in response.data])
    return all_embeddings


def embed_text_local(text: str, model: str = EMBEDDING_MODEL_LOCAL) -> list[float]:
    """Generate embedding using local Ollama."""
    response = ollama.embed(model=model, input=text)
    return response["embeddings"][0]


def embed_texts_local(texts: list[str], model: str = EMBEDDING_MODEL_LOCAL) -> list[list[float]]:
    """Generate embeddings for multiple texts using local Ollama."""
    response = ollama.embed(model=model, input=texts)
    return response["embeddings"]


def chat_local(
    messages: list[dict],
    model: str = QA_MODEL_LOCAL,
    temperature: float = QA_TEMPERATURE,
) -> str:
    """Generate a chat completion using local Ollama."""
    response = ollama.chat(model=model, messages=messages, options={"temperature": temperature})
    return response["message"]["content"]


def check_ollama_available() -> bool:
    """Check if Ollama is running."""
    try:
        ollama.list()
        return True
    except Exception:
        return False
