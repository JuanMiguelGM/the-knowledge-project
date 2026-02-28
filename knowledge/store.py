"""SQLite + ChromaDB storage for the knowledge pipeline."""

import json
import sqlite3

import chromadb

from knowledge.config import CHROMA_DIR, DB_PATH
from knowledge.models import Book, Episode, EpisodeKnowledge, Insight, MentalModel, Quote

# ---------------------------------------------------------------------------
# SQLite setup
# ---------------------------------------------------------------------------

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS episodes (
    id TEXT PRIMARY KEY,
    title TEXT,
    guest TEXT,
    episode_number INTEGER,
    url TEXT,
    summary TEXT DEFAULT '',
    guest_expertise TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS insights (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    episode_id TEXT NOT NULL REFERENCES episodes(id),
    text TEXT NOT NULL,
    topic TEXT DEFAULT '',
    type TEXT DEFAULT '',
    source_quote TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS quotes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    episode_id TEXT NOT NULL REFERENCES episodes(id),
    speaker TEXT DEFAULT 'guest',
    text TEXT NOT NULL,
    topic TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS mental_models (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    episode_id TEXT NOT NULL REFERENCES episodes(id),
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    context TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    episode_id TEXT NOT NULL REFERENCES episodes(id),
    title TEXT NOT NULL,
    author TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL
);

CREATE TABLE IF NOT EXISTS episode_topics (
    episode_id TEXT NOT NULL REFERENCES episodes(id),
    topic_id INTEGER NOT NULL REFERENCES topics(id),
    PRIMARY KEY (episode_id, topic_id)
);

-- Full-text search indexes
CREATE VIRTUAL TABLE IF NOT EXISTS insights_fts USING fts5(
    text, topic, content=insights, content_rowid=id
);

CREATE VIRTUAL TABLE IF NOT EXISTS quotes_fts USING fts5(
    text, topic, content=quotes, content_rowid=id
);

-- Triggers to keep FTS in sync
CREATE TRIGGER IF NOT EXISTS insights_ai AFTER INSERT ON insights BEGIN
    INSERT INTO insights_fts(rowid, text, topic) VALUES (new.id, new.text, new.topic);
END;

CREATE TRIGGER IF NOT EXISTS insights_ad AFTER DELETE ON insights BEGIN
    INSERT INTO insights_fts(insights_fts, rowid, text, topic) VALUES ('delete', old.id, old.text, old.topic);
END;

CREATE TRIGGER IF NOT EXISTS quotes_ai AFTER INSERT ON quotes BEGIN
    INSERT INTO quotes_fts(rowid, text, topic) VALUES (new.id, new.text, new.topic);
END;

CREATE TRIGGER IF NOT EXISTS quotes_ad AFTER DELETE ON quotes BEGIN
    INSERT INTO quotes_fts(quotes_fts, rowid, text, topic) VALUES ('delete', old.id, old.text, old.topic);
END;
"""


def get_db() -> sqlite3.Connection:
    """Get a connection to the knowledge database."""
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db() -> sqlite3.Connection:
    """Initialize the database with schema."""
    conn = get_db()
    conn.executescript(SCHEMA_SQL)
    conn.commit()
    return conn


def save_episode_knowledge(conn: sqlite3.Connection, ek: EpisodeKnowledge) -> None:
    """Save extracted knowledge for one episode."""
    ep = ek.episode

    # Upsert episode
    conn.execute(
        """INSERT OR REPLACE INTO episodes (id, title, guest, episode_number, url, summary, guest_expertise)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (ep.id, ep.title, ep.guest, ep.episode_number, ep.url, ep.summary, ep.guest_expertise),
    )

    # Clear old data for this episode (allows re-extraction)
    for table in ("insights", "quotes", "mental_models", "books", "episode_topics"):
        conn.execute(f"DELETE FROM {table} WHERE episode_id = ?", (ep.id,))

    # Insert insights
    for insight in ek.insights:
        conn.execute(
            "INSERT INTO insights (episode_id, text, topic, type, source_quote) VALUES (?, ?, ?, ?, ?)",
            (ep.id, insight.text, insight.topic, insight.type, insight.source_quote),
        )

    # Insert quotes
    for quote in ek.quotes:
        conn.execute(
            "INSERT INTO quotes (episode_id, speaker, text, topic) VALUES (?, ?, ?, ?)",
            (ep.id, quote.speaker, quote.text, quote.topic),
        )

    # Insert mental models
    for mm in ek.mental_models:
        conn.execute(
            "INSERT INTO mental_models (episode_id, name, description, context) VALUES (?, ?, ?, ?)",
            (ep.id, mm.name, mm.description, mm.context),
        )

    # Insert books
    for book in ek.books:
        conn.execute(
            "INSERT INTO books (episode_id, title, author) VALUES (?, ?, ?)",
            (ep.id, book.title, book.author),
        )

    # Insert topics
    for topic_name in ek.topics:
        conn.execute("INSERT OR IGNORE INTO topics (name) VALUES (?)", (topic_name,))
        topic_id = conn.execute(
            "SELECT id FROM topics WHERE name = ?", (topic_name,)
        ).fetchone()["id"]
        conn.execute(
            "INSERT OR IGNORE INTO episode_topics (episode_id, topic_id) VALUES (?, ?)",
            (ep.id, topic_id),
        )

    conn.commit()


def get_all_episodes(conn: sqlite3.Connection) -> list[dict]:
    """Get all episodes."""
    rows = conn.execute("SELECT * FROM episodes ORDER BY episode_number").fetchall()
    return [dict(r) for r in rows]


def get_episode_knowledge(conn: sqlite3.Connection, episode_id: str) -> dict:
    """Get full knowledge for an episode."""
    ep = conn.execute("SELECT * FROM episodes WHERE id = ?", (episode_id,)).fetchone()
    if not ep:
        return {}

    insights = conn.execute(
        "SELECT * FROM insights WHERE episode_id = ?", (episode_id,)
    ).fetchall()
    quotes = conn.execute(
        "SELECT * FROM quotes WHERE episode_id = ?", (episode_id,)
    ).fetchall()
    models = conn.execute(
        "SELECT * FROM mental_models WHERE episode_id = ?", (episode_id,)
    ).fetchall()
    books = conn.execute(
        "SELECT * FROM books WHERE episode_id = ?", (episode_id,)
    ).fetchall()
    topics = conn.execute(
        """SELECT t.name FROM topics t
           JOIN episode_topics et ON t.id = et.topic_id
           WHERE et.episode_id = ?""",
        (episode_id,),
    ).fetchall()

    return {
        "episode": dict(ep),
        "insights": [dict(r) for r in insights],
        "quotes": [dict(r) for r in quotes],
        "mental_models": [dict(r) for r in models],
        "books": [dict(r) for r in books],
        "topics": [r["name"] for r in topics],
    }


def get_extracted_episode_ids(conn: sqlite3.Connection) -> set[str]:
    """Get IDs of episodes that already have extracted knowledge."""
    rows = conn.execute(
        "SELECT DISTINCT e.id FROM episodes e WHERE e.summary != '' AND e.summary IS NOT NULL"
    ).fetchall()
    return {r["id"] for r in rows}


# ---------------------------------------------------------------------------
# ChromaDB setup
# ---------------------------------------------------------------------------

_chroma_client = None


def get_chroma_client() -> chromadb.ClientAPI:
    """Get or create a persistent ChromaDB client."""
    global _chroma_client
    if _chroma_client is None:
        _chroma_client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    return _chroma_client


def get_chunks_collection() -> chromadb.Collection:
    """Get or create the transcript chunks collection."""
    client = get_chroma_client()
    return client.get_or_create_collection(
        name="transcript_chunks",
        metadata={"hnsw:space": "cosine"},
    )


def get_insights_collection() -> chromadb.Collection:
    """Get or create the insights collection."""
    client = get_chroma_client()
    return client.get_or_create_collection(
        name="insights",
        metadata={"hnsw:space": "cosine"},
    )
