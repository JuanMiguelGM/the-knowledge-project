#!/usr/bin/env python3
"""Extract structured knowledge from episode transcripts.

This script manages the extraction process. The actual extraction is done
by Claude Code reading each transcript. This script:
1. Lists episodes that need extraction
2. Loads any previously saved extraction JSON files
3. Imports extraction JSON into SQLite + ChromaDB
4. Tracks progress for resumability

Usage:
    # Show extraction status
    python scripts/extract_knowledge.py --status

    # Import all existing extraction.json files into the database
    python scripts/extract_knowledge.py --import

    # Import a specific episode's extraction.json
    python scripts/extract_knowledge.py --import --episode 0008-julia-galef

    # List episodes that still need extraction
    python scripts/extract_knowledge.py --pending

    # Generate the extraction prompt for a specific episode (for Claude Code)
    python scripts/extract_knowledge.py --prompt 0008-julia-galef
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from knowledge.config import EPISODES_DIR
from knowledge.extract import (
    get_extraction_prompt,
    list_episodes,
    load_episode_metadata,
    load_extraction_json,
    load_transcript,
    parse_extraction_json,
)
from knowledge.store import get_extracted_episode_ids, init_db, save_episode_knowledge


def show_status():
    """Show extraction progress."""
    episodes = list_episodes()
    total = len(episodes)

    # Check which have extraction.json files
    extracted_files = 0
    for ep in episodes:
        json_path = Path(ep["dir_path"]) / "extraction.json"
        if json_path.exists():
            extracted_files += 1

    # Check which are in the database
    conn = init_db()
    db_ids = get_extracted_episode_ids(conn)
    conn.close()

    print(f"Total episodes:          {total}")
    print(f"With extraction.json:    {extracted_files}")
    print(f"Imported to database:    {len(db_ids)}")
    print(f"Pending extraction:      {total - extracted_files}")
    print(f"Pending import:          {extracted_files - len(db_ids)}")


def show_pending():
    """List episodes that still need extraction."""
    episodes = list_episodes()
    pending = []
    for ep in episodes:
        json_path = Path(ep["dir_path"]) / "extraction.json"
        if not json_path.exists():
            pending.append(ep)

    if not pending:
        print("All episodes have been extracted!")
        return

    print(f"{len(pending)} episodes pending extraction:\n")
    for ep in pending:
        print(f"  {ep['dir_name']}: {ep['title']}")


def import_extractions(episode_filter: str | None = None):
    """Import extraction.json files into the database."""
    conn = init_db()
    episodes = list_episodes()
    imported = 0
    errors = 0

    for ep in episodes:
        if episode_filter and ep["dir_name"] != episode_filter:
            continue

        raw_json = load_extraction_json(ep["dir_name"])
        if raw_json is None:
            if episode_filter:
                print(f"No extraction.json found for {ep['dir_name']}")
            continue

        try:
            ek = parse_extraction_json(ep["dir_name"], raw_json)
            save_episode_knowledge(conn, ek)
            imported += 1
            print(f"  Imported: {ep['dir_name']} ({ek.episode.guest})")
        except Exception as e:
            errors += 1
            print(f"  Error importing {ep['dir_name']}: {e}")

    conn.close()
    print(f"\nImported {imported} episodes. Errors: {errors}.")


def show_prompt(episode_dir_name: str):
    """Print the extraction prompt for a specific episode."""
    metadata = load_episode_metadata(episode_dir_name)
    transcript = load_transcript(episode_dir_name)

    if not transcript:
        print(f"No transcript found for {episode_dir_name}")
        sys.exit(1)

    guest_name = metadata.get("title", episode_dir_name)
    if "]" in guest_name:
        guest_name = guest_name.split("]", 1)[1].strip()
        if ":" in guest_name:
            guest_name = guest_name.split(":", 1)[0].strip()

    episode_number = metadata.get("episode_number")
    prompt = get_extraction_prompt(guest_name, episode_number, transcript)
    print(prompt)


def main():
    parser = argparse.ArgumentParser(description="Manage knowledge extraction")
    parser.add_argument("--status", action="store_true", help="Show extraction progress")
    parser.add_argument("--pending", action="store_true", help="List episodes needing extraction")
    parser.add_argument("--import", dest="do_import", action="store_true", help="Import extraction.json files to DB")
    parser.add_argument("--episode", type=str, help="Filter to a specific episode dir name")
    parser.add_argument("--prompt", type=str, metavar="EPISODE", help="Print extraction prompt for an episode")
    args = parser.parse_args()

    if args.status:
        show_status()
    elif args.pending:
        show_pending()
    elif args.do_import:
        import_extractions(args.episode)
    elif args.prompt:
        show_prompt(args.prompt)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
