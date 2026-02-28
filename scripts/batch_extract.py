#!/usr/bin/env python3
"""Batch extract structured knowledge from all episode transcripts using OpenAI API.

Processes all pending episodes concurrently, saves extraction.json for each.
Resumable — skips episodes that already have extraction.json.

Usage:
    python scripts/batch_extract.py                    # Process all pending
    python scripts/batch_extract.py --limit 10         # Process first 10 pending
    python scripts/batch_extract.py --model gpt-4o     # Use a specific model
    python scripts/batch_extract.py --workers 5        # Concurrent workers
    python scripts/batch_extract.py --dry-run          # Show what would be processed
"""

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import openai

from knowledge.config import EPISODES_DIR, OPENAI_API_KEY
from knowledge.extract import (
    get_extraction_prompt,
    list_episodes,
    load_episode_metadata,
    load_extraction_json,
    load_transcript,
    save_extraction_json,
)

# Required keys in extraction JSON
REQUIRED_KEYS = {"summary", "guest_expertise", "key_insights", "notable_quotes", "topics"}


def get_pending_episodes() -> list[dict]:
    """Get episodes that don't have extraction.json yet."""
    episodes = list_episodes()
    pending = []
    for ep in episodes:
        json_path = Path(ep["dir_path"]) / "extraction.json"
        if not json_path.exists():
            pending.append(ep)
    return pending


def extract_guest_name(metadata: dict) -> str:
    """Extract guest name from episode metadata."""
    title = metadata.get("title", "")
    if "]" in title:
        after = title.split("]", 1)[1].strip()
        if ":" in after:
            return after.split(":", 1)[0].strip()
        return after.strip()
    if ":" in title:
        return title.split(":", 1)[0].strip()
    return title


def extract_episode(ep: dict, model: str, client: openai.OpenAI) -> tuple[str, bool, str]:
    """Extract knowledge from a single episode. Returns (dir_name, success, message)."""
    dir_name = ep["dir_name"]

    try:
        transcript = load_transcript(dir_name)
        if not transcript:
            return dir_name, False, "No transcript found"

        metadata = load_episode_metadata(dir_name)
        guest_name = extract_guest_name(metadata)
        episode_number = metadata.get("episode_number")

        prompt = get_extraction_prompt(guest_name, episode_number, transcript)

        response = client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "system",
                    "content": "You extract structured knowledge from podcast transcripts. Always respond with valid JSON only, no markdown fences or extra text.",
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            response_format={"type": "json_object"},
        )

        raw_text = response.choices[0].message.content.strip()
        raw_json = json.loads(raw_text)

        # Validate required keys
        missing = REQUIRED_KEYS - set(raw_json.keys())
        if missing:
            return dir_name, False, f"Missing keys: {missing}"

        save_extraction_json(dir_name, raw_json)

        n_insights = len(raw_json.get("key_insights", []))
        n_quotes = len(raw_json.get("notable_quotes", []))
        n_models = len(raw_json.get("mental_models", []))
        n_books = len(raw_json.get("books_mentioned", []))

        usage = response.usage
        tokens_info = f"{usage.prompt_tokens}in/{usage.completion_tokens}out" if usage else ""

        return (
            dir_name,
            True,
            f"{n_insights} insights, {n_quotes} quotes, {n_models} models, {n_books} books [{tokens_info}]",
        )

    except json.JSONDecodeError as e:
        return dir_name, False, f"Invalid JSON: {e}"
    except openai.APIError as e:
        return dir_name, False, f"API error: {e}"
    except Exception as e:
        return dir_name, False, f"Error: {e}"


def main():
    parser = argparse.ArgumentParser(description="Batch extract knowledge using OpenAI API")
    parser.add_argument("--model", default="gpt-4o-mini", help="OpenAI model (default: gpt-4o-mini)")
    parser.add_argument("--workers", type=int, default=3, help="Concurrent workers (default: 3)")
    parser.add_argument("--limit", type=int, default=0, help="Max episodes to process (0 = all)")
    parser.add_argument("--dry-run", action="store_true", help="Show pending without processing")
    args = parser.parse_args()

    if not OPENAI_API_KEY:
        print("Error: OPENAI_API_KEY not set in .env")
        sys.exit(1)

    pending = get_pending_episodes()
    if not pending:
        print("All episodes already extracted!")
        return

    if args.limit > 0:
        pending = pending[: args.limit]

    print(f"Pending: {len(pending)} episodes")
    print(f"Model: {args.model}, Workers: {args.workers}")
    print()

    if args.dry_run:
        for ep in pending:
            print(f"  {ep['dir_name']}: {ep['title']}")
        return

    client = openai.OpenAI(api_key=OPENAI_API_KEY)
    success_count = 0
    error_count = 0
    start_time = time.time()

    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {
            executor.submit(extract_episode, ep, args.model, client): ep for ep in pending
        }

        for i, future in enumerate(as_completed(futures), 1):
            dir_name, success, msg = future.result()
            status = "OK" if success else "FAIL"
            elapsed = time.time() - start_time
            rate = i / elapsed if elapsed > 0 else 0

            print(f"[{i}/{len(pending)}] {status} {dir_name}: {msg}")

            if success:
                success_count += 1
            else:
                error_count += 1

            # Progress estimate
            if i < len(pending):
                remaining = (len(pending) - i) / rate if rate > 0 else 0
                mins = int(remaining // 60)
                secs = int(remaining % 60)
                print(f"         ~{mins}m{secs}s remaining ({rate:.1f} ep/s)")

    elapsed = time.time() - start_time
    print(f"\nDone in {elapsed:.0f}s. Success: {success_count}, Errors: {error_count}")

    if error_count > 0:
        print("Re-run to retry failed episodes.")


if __name__ == "__main__":
    main()
