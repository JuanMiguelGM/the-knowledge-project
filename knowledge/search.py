"""Hybrid search engine — combines ChromaDB vector search with SQLite FTS."""

import sqlite3

from knowledge.config import QA_TOP_K
from knowledge.llm import embed_text_local
from knowledge.store import get_chunks_collection, get_db, get_insights_collection


def search_vector(
    query: str,
    top_k: int = QA_TOP_K,
    guest_filter: str | None = None,
    collection_name: str = "chunks",
) -> list[dict]:
    """Semantic search using ChromaDB vector similarity."""
    query_embedding = embed_text_local(query)

    collection = (
        get_chunks_collection() if collection_name == "chunks" else get_insights_collection()
    )

    where_filter = None
    if guest_filter:
        where_filter = {"guest": {"$eq": guest_filter}}

    results = collection.query(
        query_embeddings=[query_embedding],
        n_results=top_k,
        where=where_filter,
        include=["documents", "metadatas", "distances"],
    )

    items = []
    for i in range(len(results["ids"][0])):
        items.append(
            {
                "id": results["ids"][0][i],
                "text": results["documents"][0][i],
                "metadata": results["metadatas"][0][i],
                "similarity": 1 - results["distances"][0][i],
                "source": collection_name,
            }
        )
    return items


def search_fts(
    query: str,
    table: str = "insights",
    top_k: int = QA_TOP_K,
    guest_filter: str | None = None,
) -> list[dict]:
    """Full-text keyword search using SQLite FTS5."""
    conn = get_db()

    fts_table = f"{table}_fts"

    if table == "insights":
        if guest_filter:
            sql = f"""
                SELECT i.*, e.guest, e.episode_number, e.title as episode_title,
                       rank
                FROM {fts_table} fts
                JOIN insights i ON i.id = fts.rowid
                JOIN episodes e ON e.id = i.episode_id
                WHERE {fts_table} MATCH ?
                AND e.guest = ?
                ORDER BY rank
                LIMIT ?
            """
            rows = conn.execute(sql, (query, guest_filter, top_k)).fetchall()
        else:
            sql = f"""
                SELECT i.*, e.guest, e.episode_number, e.title as episode_title,
                       rank
                FROM {fts_table} fts
                JOIN insights i ON i.id = fts.rowid
                JOIN episodes e ON e.id = i.episode_id
                WHERE {fts_table} MATCH ?
                ORDER BY rank
                LIMIT ?
            """
            rows = conn.execute(sql, (query, top_k)).fetchall()
    elif table == "quotes":
        if guest_filter:
            sql = f"""
                SELECT q.*, e.guest, e.episode_number, e.title as episode_title,
                       rank
                FROM {fts_table} fts
                JOIN quotes q ON q.id = fts.rowid
                JOIN episodes e ON e.id = q.episode_id
                WHERE {fts_table} MATCH ?
                AND e.guest = ?
                ORDER BY rank
                LIMIT ?
            """
            rows = conn.execute(sql, (query, guest_filter, top_k)).fetchall()
        else:
            sql = f"""
                SELECT q.*, e.guest, e.episode_number, e.title as episode_title,
                       rank
                FROM {fts_table} fts
                JOIN quotes q ON q.id = fts.rowid
                JOIN episodes e ON e.id = q.episode_id
                WHERE {fts_table} MATCH ?
                ORDER BY rank
                LIMIT ?
            """
            rows = conn.execute(sql, (query, top_k)).fetchall()
    else:
        return []

    conn.close()
    return [
        {
            "id": f"{table}-{row['id']}",
            "text": row["text"],
            "metadata": {
                "guest": row.get("guest", ""),
                "episode_number": row.get("episode_number", 0),
                "title": row.get("episode_title", ""),
                "topic": row.get("topic", ""),
                "type": row.get("type", ""),
            },
            "similarity": 0.5,  # FTS doesn't give cosine scores; placeholder
            "source": f"fts_{table}",
        }
        for row in rows
    ]


def search_by_topic(topic: str, top_k: int = 20) -> list[dict]:
    """Find episodes and insights related to a topic."""
    conn = get_db()
    rows = conn.execute(
        """
        SELECT e.*, t.name as topic_name
        FROM episodes e
        JOIN episode_topics et ON e.id = et.episode_id
        JOIN topics t ON t.id = et.topic_id
        WHERE t.name LIKE ?
        ORDER BY e.episode_number
        LIMIT ?
        """,
        (f"%{topic}%", top_k),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def search_by_guest(guest: str) -> dict:
    """Get all knowledge for a specific guest."""
    conn = get_db()

    # Find episode
    episode = conn.execute(
        "SELECT * FROM episodes WHERE guest LIKE ?", (f"%{guest}%",)
    ).fetchone()
    if not episode:
        conn.close()
        return {}

    episode_id = episode["id"]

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

    conn.close()
    return {
        "episode": dict(episode),
        "insights": [dict(r) for r in insights],
        "quotes": [dict(r) for r in quotes],
        "mental_models": [dict(r) for r in models],
        "books": [dict(r) for r in books],
        "topics": [r["name"] for r in topics],
    }


def search_books(query: str = "", top_k: int = 50) -> list[dict]:
    """Search for books mentioned across episodes."""
    conn = get_db()
    if query:
        rows = conn.execute(
            """SELECT b.*, e.guest, e.episode_number
               FROM books b
               JOIN episodes e ON e.id = b.episode_id
               WHERE b.title LIKE ? OR b.author LIKE ?
               ORDER BY b.title
               LIMIT ?""",
            (f"%{query}%", f"%{query}%", top_k),
        ).fetchall()
    else:
        rows = conn.execute(
            """SELECT b.*, e.guest, e.episode_number
               FROM books b
               JOIN episodes e ON e.id = b.episode_id
               ORDER BY b.title
               LIMIT ?""",
            (top_k,),
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def search_mental_models(query: str = "", top_k: int = 50) -> list[dict]:
    """Search for mental models mentioned across episodes."""
    conn = get_db()
    if query:
        rows = conn.execute(
            """SELECT mm.*, e.guest, e.episode_number
               FROM mental_models mm
               JOIN episodes e ON e.id = mm.episode_id
               WHERE mm.name LIKE ? OR mm.description LIKE ?
               ORDER BY mm.name
               LIMIT ?""",
            (f"%{query}%", f"%{query}%", top_k),
        ).fetchall()
    else:
        rows = conn.execute(
            """SELECT mm.*, e.guest, e.episode_number
               FROM mental_models mm
               JOIN episodes e ON e.id = mm.episode_id
               ORDER BY mm.name
               LIMIT ?""",
            (top_k,),
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def hybrid_search(
    query: str,
    top_k: int = QA_TOP_K,
    guest_filter: str | None = None,
) -> list[dict]:
    """Combine vector search + FTS search, deduplicate, and rank.

    Strategy:
    1. Vector search on transcript chunks (top 2*k)
    2. Vector search on insights (top k)
    3. FTS search on insights (top k)
    4. FTS search on quotes (top k)
    5. Merge, deduplicate, sort by similarity
    """
    results = []

    # Vector search on chunks
    chunk_results = search_vector(query, top_k=top_k * 2, guest_filter=guest_filter)
    results.extend(chunk_results)

    # Vector search on insights (only if insights collection has data)
    try:
        insight_results = search_vector(
            query, top_k=top_k, guest_filter=guest_filter, collection_name="insights"
        )
        results.extend(insight_results)
    except Exception:
        pass  # Insights collection may not exist yet

    # FTS on insights and quotes
    try:
        fts_insights = search_fts(query, table="insights", top_k=top_k, guest_filter=guest_filter)
        results.extend(fts_insights)
    except Exception:
        pass  # FTS tables may not have data yet

    try:
        fts_quotes = search_fts(query, table="quotes", top_k=top_k, guest_filter=guest_filter)
        results.extend(fts_quotes)
    except Exception:
        pass

    # Deduplicate by text content
    seen_texts = set()
    unique_results = []
    for r in results:
        text_key = r["text"][:200]  # Use first 200 chars as dedup key
        if text_key not in seen_texts:
            seen_texts.add(text_key)
            unique_results.append(r)

    # Sort by similarity score (descending)
    unique_results.sort(key=lambda x: x.get("similarity", 0), reverse=True)

    return unique_results[:top_k]


def get_all_topics() -> list[dict]:
    """Get all topics with episode counts."""
    conn = get_db()
    rows = conn.execute(
        """SELECT t.name, COUNT(et.episode_id) as episode_count
           FROM topics t
           JOIN episode_topics et ON t.id = et.topic_id
           GROUP BY t.id
           ORDER BY episode_count DESC"""
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_all_guests() -> list[dict]:
    """Get all guests with episode info."""
    conn = get_db()
    rows = conn.execute(
        """SELECT id, guest, episode_number, title, summary
           FROM episodes
           WHERE guest != '' AND guest IS NOT NULL
           ORDER BY episode_number"""
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_random_insight() -> dict | None:
    """Get a random insight for discovery mode."""
    conn = get_db()
    row = conn.execute(
        """SELECT i.*, e.guest, e.episode_number, e.title as episode_title
           FROM insights i
           JOIN episodes e ON e.id = i.episode_id
           ORDER BY RANDOM()
           LIMIT 1"""
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def get_random_quote() -> dict | None:
    """Get a random notable quote."""
    conn = get_db()
    row = conn.execute(
        """SELECT q.*, e.guest, e.episode_number, e.title as episode_title
           FROM quotes q
           JOIN episodes e ON e.id = q.episode_id
           WHERE q.speaker = 'guest'
           ORDER BY RANDOM()
           LIMIT 1"""
    ).fetchone()
    conn.close()
    return dict(row) if row else None
