#!/usr/bin/env python3
"""Fast Q&A script using ChromaDB for vector search.

Usage:
    python scripts/ask_fast.py "What did Naval say about wealth?"
    python scripts/ask_fast.py --guest "Naval Ravikant" "What about wealth creation?"
    python scripts/ask_fast.py --top-k 10 "decision making"
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from knowledge.config import QA_MODEL_LOCAL, QA_TEMPERATURE, QA_TOP_K
from knowledge.llm import chat_local, check_ollama_available, embed_text_local
from knowledge.store import get_chunks_collection


def format_citation(meta: dict) -> str:
    """Format a citation from chunk metadata."""
    parts = []
    if meta.get("episode_number"):
        parts.append(f"Episode {meta['episode_number']}")
    if meta.get("guest") and meta["guest"] != "Unknown Guest":
        parts.append(meta["guest"])
    if meta.get("title"):
        parts.append(f"({meta['title']})")
    return " — ".join(parts) if parts else "Unknown source"


def search_chunks(
    query: str,
    top_k: int = QA_TOP_K,
    guest_filter: str | None = None,
) -> list[dict]:
    """Search transcript chunks using ChromaDB."""
    collection = get_chunks_collection()
    query_embedding = embed_text_local(query)

    where_filter = None
    if guest_filter:
        where_filter = {"guest": {"$eq": guest_filter}}

    results = collection.query(
        query_embeddings=[query_embedding],
        n_results=top_k,
        where=where_filter,
        include=["documents", "metadatas", "distances"],
    )

    chunks = []
    for i in range(len(results["ids"][0])):
        chunks.append(
            {
                "id": results["ids"][0][i],
                "text": results["documents"][0][i],
                "metadata": results["metadatas"][0][i],
                "distance": results["distances"][0][i],
            }
        )
    return chunks


def generate_answer(question: str, chunks: list[dict]) -> str:
    """Generate an answer using the local LLM with retrieved context."""
    context_blocks = []
    for i, chunk in enumerate(chunks):
        citation = format_citation(chunk["metadata"])
        context_blocks.append(f"[Source {i + 1}: {citation}]\n{chunk['text']}")

    context = "\n\n---\n\n".join(context_blocks)

    system_prompt = """You are a helpful assistant that answers questions based on transcripts from "The Knowledge Project" podcast.

IMPORTANT CITATION RULES:
- Always cite the specific person (guest) and episode number when referencing information
- Use the format: "According to [Person Name] in Episode [Number], ..."
- If multiple sources are relevant, mention all of them
- Be specific about what each person said
- Include the episode title when it adds context

Answer the question using ONLY the provided context. If the context doesn't contain enough information to answer, say so."""

    user_prompt = f"""Question: {question}

Context from podcast transcripts:
{context}

Please provide a detailed answer with proper citations."""

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    return chat_local(messages, model=QA_MODEL_LOCAL, temperature=QA_TEMPERATURE)


def main():
    parser = argparse.ArgumentParser(description="Ask questions about The Knowledge Project")
    parser.add_argument("question", nargs="*", help="The question to ask")
    parser.add_argument("--guest", type=str, help="Filter by guest name")
    parser.add_argument("--top-k", type=int, default=QA_TOP_K, help="Number of results")
    args = parser.parse_args()

    question = " ".join(args.question).strip()
    if not question:
        print("Enter a question:")
        question = input().strip()
    if not question:
        print("No question provided.")
        sys.exit(1)

    # Check Ollama
    if not check_ollama_available():
        print("Error: Ollama is not running. Start it with: ollama serve")
        sys.exit(1)
    print("Ollama is available.\n")

    # Check ChromaDB collection
    collection = get_chunks_collection()
    count = collection.count()
    if count == 0:
        print("Error: ChromaDB collection is empty.")
        print("Run 'python scripts/migrate_to_chroma.py' first.")
        sys.exit(1)
    print(f"Searching {count} chunks...\n")

    # Search
    chunks = search_chunks(question, top_k=args.top_k, guest_filter=args.guest)
    if not chunks:
        print("No relevant chunks found.")
        sys.exit(0)

    # Generate answer
    print(f"Generating answer with {QA_MODEL_LOCAL}...")
    print("=" * 80)
    print()

    answer = generate_answer(question, chunks)
    print(answer)

    print()
    print("=" * 80)
    print()
    print("Sources used:")
    for i, chunk in enumerate(chunks):
        citation = format_citation(chunk["metadata"])
        # ChromaDB returns distances (lower = more similar for cosine)
        similarity = 1 - chunk["distance"]
        print(f"  {i + 1}. {citation}")
        print(f"     Similarity: {similarity:.4f}")


if __name__ == "__main__":
    main()
