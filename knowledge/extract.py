"""Knowledge extraction from episode transcripts.

This module provides utilities for extracting structured knowledge from
raw podcast transcripts. The actual LLM extraction is done by Claude Code
(reading transcripts and outputting JSON), but this module handles:
- Loading transcripts and metadata from the episodes/ directory
- Parsing extraction JSON into model objects
- Saving extracted knowledge to SQLite + ChromaDB
"""

import json
from pathlib import Path

import yaml

from knowledge.config import EPISODES_DIR
from knowledge.models import Book, Episode, EpisodeKnowledge, Insight, MentalModel, Quote


def list_episodes() -> list[dict]:
    """List all episodes with their metadata and transcript paths."""
    episodes = []
    for episode_dir in sorted(EPISODES_DIR.iterdir()):
        if not episode_dir.is_dir():
            continue
        transcript_path = episode_dir / "transcript.md"
        metadata_path = episode_dir / "episode.yml"
        if not transcript_path.exists():
            continue

        metadata = {}
        if metadata_path.exists():
            with open(metadata_path) as f:
                metadata = yaml.safe_load(f) or {}

        episodes.append(
            {
                "dir_name": episode_dir.name,
                "dir_path": str(episode_dir),
                "transcript_path": str(transcript_path),
                "title": metadata.get("title", episode_dir.name),
                "episode_number": metadata.get("episode_number"),
                "guest_slug": metadata.get("guest_slug", ""),
                "url": metadata.get("url", ""),
            }
        )
    return episodes


def load_transcript(episode_dir_name: str) -> str:
    """Load the full transcript for an episode."""
    path = EPISODES_DIR / episode_dir_name / "transcript.md"
    if not path.exists():
        return ""
    return path.read_text().strip()


def load_episode_metadata(episode_dir_name: str) -> dict:
    """Load episode metadata from episode.yml."""
    path = EPISODES_DIR / episode_dir_name / "episode.yml"
    if not path.exists():
        return {}
    with open(path) as f:
        return yaml.safe_load(f) or {}


def parse_extraction_json(episode_dir_name: str, raw_json: dict) -> EpisodeKnowledge:
    """Parse the JSON output from Claude Code extraction into model objects.

    Expected JSON format:
    {
        "summary": "...",
        "guest_expertise": "...",
        "key_insights": [
            {"text": "...", "topic": "...", "type": "principle|story|framework|observation", "source_quote": "..."}
        ],
        "mental_models": [
            {"name": "...", "description": "...", "context": "..."}
        ],
        "notable_quotes": [
            {"text": "...", "speaker": "guest|host", "topic": "..."}
        ],
        "books_mentioned": [
            {"title": "...", "author": "..."}
        ],
        "topics": ["topic1", "topic2", ...]
    }
    """
    metadata = load_episode_metadata(episode_dir_name)
    guest_name = _extract_guest_name(metadata.get("title", ""))

    episode = Episode(
        id=episode_dir_name,
        title=metadata.get("title", episode_dir_name),
        guest=guest_name,
        episode_number=metadata.get("episode_number"),
        url=metadata.get("url"),
        summary=raw_json.get("summary", ""),
        guest_expertise=raw_json.get("guest_expertise", ""),
    )

    insights = [
        Insight(
            episode_id=episode_dir_name,
            text=i.get("text", ""),
            topic=i.get("topic", ""),
            type=i.get("type", ""),
            source_quote=i.get("source_quote", ""),
        )
        for i in raw_json.get("key_insights", [])
    ]

    quotes = [
        Quote(
            episode_id=episode_dir_name,
            speaker=q.get("speaker", "guest"),
            text=q.get("text", "") or q.get("quote", ""),
            topic=q.get("topic", ""),
        )
        for q in raw_json.get("notable_quotes", [])
    ]

    mental_models = [
        MentalModel(
            episode_id=episode_dir_name,
            name=m.get("name", ""),
            description=m.get("description", ""),
            context=m.get("context", ""),
        )
        for m in raw_json.get("mental_models", [])
    ]

    books = [
        Book(
            episode_id=episode_dir_name,
            title=b.get("title", ""),
            author=b.get("author", ""),
        )
        for b in raw_json.get("books_mentioned", [])
    ]

    topics = raw_json.get("topics", [])

    return EpisodeKnowledge(
        episode=episode,
        insights=insights,
        quotes=quotes,
        mental_models=mental_models,
        books=books,
        topics=topics,
    )


def save_extraction_json(episode_dir_name: str, raw_json: dict) -> Path:
    """Save raw extraction JSON to the episode directory for resumability."""
    out_path = EPISODES_DIR / episode_dir_name / "extraction.json"
    with open(out_path, "w") as f:
        json.dump(raw_json, f, indent=2)
    return out_path


def load_extraction_json(episode_dir_name: str) -> dict | None:
    """Load previously saved extraction JSON, if it exists."""
    path = EPISODES_DIR / episode_dir_name / "extraction.json"
    if not path.exists():
        return None
    with open(path) as f:
        return json.load(f)


def get_extraction_prompt(guest_name: str, episode_number: int | None, transcript: str) -> str:
    """Generate the extraction prompt for Claude Code.

    This prompt is designed to be used when Claude Code reads a transcript
    and extracts structured knowledge from it.
    """
    ep_str = f"Episode: #{episode_number}" if episode_number else "Episode: (unknown number)"

    return f"""You are analyzing a podcast transcript from "The Knowledge Project" hosted by Shane Parrish.
Guest: {guest_name}
{ep_str}

Extract the following from this transcript and return as JSON:

1. "summary": A 2-3 paragraph summary of the episode's key themes and takeaways.
2. "guest_expertise": One sentence describing what this guest is known for / their area of expertise.
3. "key_insights": Array of objects, each with:
   - "text": The insight in clear language (1-3 sentences)
   - "topic": The topic it relates to (e.g., "decision-making", "leadership")
   - "type": One of "principle", "story", "framework", or "observation"
   - "source_quote": An exact quote from the transcript that supports this insight (if available)
4. "mental_models": Array of objects for any named thinking frameworks discussed:
   - "name": The model name (e.g., "Inversion", "Second-order thinking")
   - "description": How the guest described it
   - "context": What problem or situation it was applied to
5. "notable_quotes": Array of memorable exact quotes:
   - "text": The exact quote
   - "speaker": "guest" or "host"
   - "topic": Related topic
6. "books_mentioned": Array of books referenced:
   - "title": Book title
   - "author": Author name (if mentioned)
7. "topics": Array of 3-8 high-level topic strings (e.g., ["decision-making", "leadership", "cognitive-biases"])

Return ONLY valid JSON, no markdown code fences.

TRANSCRIPT:
{transcript}"""


def _extract_guest_name(title: str) -> str:
    """Extract guest name from episode title."""
    # Titles like: "[The Knowledge Project Ep. #8] Julia Galef: The Art of Changing Minds"
    if "]" in title:
        after_bracket = title.split("]", 1)[1].strip()
        if ":" in after_bracket:
            return after_bracket.split(":", 1)[0].strip()
        return after_bracket.strip()
    if ":" in title:
        return title.split(":", 1)[0].strip()
    return title
