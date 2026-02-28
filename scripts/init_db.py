#!/usr/bin/env python3
"""Initialize the SQLite knowledge database.

Usage:
    python scripts/init_db.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from knowledge.store import DB_PATH, init_db


def main():
    conn = init_db()
    print(f"Database initialized at {DB_PATH}")

    # Show tables
    tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ).fetchall()
    print(f"Tables: {', '.join(r['name'] for r in tables)}")
    conn.close()


if __name__ == "__main__":
    main()
