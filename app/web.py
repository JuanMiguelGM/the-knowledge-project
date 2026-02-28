"""The Knowledge Project -- Knowledge Explorer (Streamlit web app)."""

import re
import sys
from pathlib import Path

# Ensure the project root is on sys.path so `knowledge` package is importable.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st

from knowledge.config import QA_MODEL_LOCAL, QA_TEMPERATURE, QA_TOP_K
from knowledge.llm import chat_local, check_ollama_available
from knowledge.search import (
    get_all_guests,
    get_all_topics,
    get_random_insight,
    get_random_quote,
    hybrid_search,
    search_books,
    search_by_guest,
    search_by_topic,
    search_mental_models,
)
from knowledge.store import get_all_episodes, get_db

# ---------------------------------------------------------------------------
# Page configuration
# ---------------------------------------------------------------------------

st.set_page_config(page_title="Knowledge Explorer", layout="wide")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _has_sqlite_data() -> bool:
    """Return True if the SQLite knowledge DB has at least one episode."""
    try:
        conn = get_db()
        row = conn.execute("SELECT COUNT(*) AS cnt FROM episodes").fetchone()
        conn.close()
        return row["cnt"] > 0
    except Exception:
        return False


@st.cache_data(show_spinner=False)
def _cached_guests() -> list[dict]:
    try:
        return get_all_guests()
    except Exception:
        return []


@st.cache_data(show_spinner=False)
def _cached_topics() -> list[dict]:
    try:
        return get_all_topics()
    except Exception:
        return []


def _build_answer(query: str, results: list[dict]) -> str:
    """Build an LLM answer from search results using chat_local."""
    if not results:
        return "No relevant results found for your query."

    # Build context from search results
    context_parts: list[str] = []
    for i, r in enumerate(results, 1):
        meta = r.get("metadata", {})
        guest = meta.get("guest", "Unknown")
        ep_num = meta.get("episode_number", "?")
        title = meta.get("title", "")
        source_label = f"[Source {i}: {guest}, Ep. {ep_num}"
        if title:
            source_label += f" - {title}"
        source_label += "]"
        context_parts.append(f"{source_label}\n{r['text']}")

    context = "\n\n---\n\n".join(context_parts)

    system_prompt = (
        "You are a knowledgeable assistant for The Knowledge Project podcast by Shane Parrish. "
        "Answer the user's question based ONLY on the provided source excerpts. "
        "Place a [Source N] citation immediately after each sentence or claim that draws from that source. "
        "Do not group citations at the end — each sentence should be followed by its own [Source N] inline. "
        "If the sources do not contain enough information, say so honestly. "
        "Be concise but thorough."
    )

    messages = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": f"Context:\n{context}\n\nQuestion: {query}",
        },
    ]

    answer = chat_local(messages, model=QA_MODEL_LOCAL, temperature=QA_TEMPERATURE)

    # Replace [Source N] with [[Source N]](url) where URL is available
    source_urls = {
        i: r["metadata"]["url"]
        for i, r in enumerate(results, 1)
        if r.get("metadata", {}).get("url")
    }

    def _linkify(m: re.Match) -> str:
        n = int(m.group(1))
        url = source_urls.get(n)
        return f"[Source {n}]({url})" if url else m.group(0)

    return re.sub(r"\[Source (\d+)\]", _linkify, answer)


def _render_source_card(result: dict, index: int) -> None:
    """Render an expandable source card for a search result."""
    meta = result.get("metadata", {})
    guest = meta.get("guest", "Unknown")
    ep_num = meta.get("episode_number", "?")
    title = meta.get("title", "")
    topic = meta.get("topic", "")
    similarity = result.get("similarity", 0)
    source_type = result.get("source", "")

    header = f"Source {index} -- {guest} (Ep. {ep_num})"
    if title:
        header += f" -- {title}"

    with st.expander(header):
        cols = st.columns([3, 1])
        with cols[0]:
            st.markdown(result["text"])
        with cols[1]:
            episode_url = meta.get("url", "")
            if episode_url:
                st.markdown(f"[Listen to episode]({episode_url})")
            if topic:
                st.caption(f"Topic: {topic}")
            st.caption(f"Relevance: {similarity:.2f}")
            st.caption(f"Source: {source_type}")


# ---------------------------------------------------------------------------
# Sidebar navigation
# ---------------------------------------------------------------------------

st.sidebar.title("Knowledge Explorer")
st.sidebar.caption("The Knowledge Project")

page = st.sidebar.radio(
    "Navigate",
    ["Ask", "Browse", "Discover", "Guests"],
    label_visibility="collapsed",
)

# Status checks
ollama_ok = check_ollama_available()
sqlite_ok = _has_sqlite_data()

if not ollama_ok:
    st.sidebar.warning("Ollama is not running. LLM answers will be unavailable, but browsing still works.")

if not sqlite_ok:
    st.sidebar.info(
        "No extracted knowledge found in the database. Run knowledge extraction first. "
        "You can still search transcript chunks via ChromaDB."
    )

# ---------------------------------------------------------------------------
# Page: Ask
# ---------------------------------------------------------------------------

if page == "Ask":
    st.header("Ask the Knowledge Base")

    # Guest filter
    guests = _cached_guests()
    guest_names = ["All guests"] + [g["guest"] for g in guests if g.get("guest")]
    selected_guest = st.selectbox("Filter by guest (optional)", guest_names)
    guest_filter = None if selected_guest == "All guests" else selected_guest

    query = st.text_input("Your question", placeholder="e.g. What are the best mental models for decision making?")

    if query:
        with st.spinner("Searching and generating answer..."):
            results = hybrid_search(query, top_k=QA_TOP_K, guest_filter=guest_filter)

            # Enrich results with episode URLs for source linking
            if results:
                conn = get_db()
                for r in results:
                    ep_num = r.get("metadata", {}).get("episode_number")
                    if ep_num:
                        row = conn.execute(
                            "SELECT url FROM episodes WHERE episode_number = ?", (ep_num,)
                        ).fetchone()
                        if row and row["url"]:
                            r["metadata"]["url"] = row["url"]
                conn.close()

            # Generate LLM answer if Ollama is available
            if ollama_ok and results:
                answer = _build_answer(query, results)
            else:
                answer = None

        if answer:
            st.subheader("Answer")
            st.markdown(answer)

        if not ollama_ok and results:
            st.info("Ollama is not running -- showing raw search results only.")

        if results:
            st.subheader(f"Sources ({len(results)})")
            for i, r in enumerate(results, 1):
                _render_source_card(r, i)
        elif not results:
            st.warning("No results found. Try a different query or check that data has been indexed.")

# ---------------------------------------------------------------------------
# Page: Browse
# ---------------------------------------------------------------------------

elif page == "Browse":
    st.header("Browse the Knowledge Base")

    tab_topics, tab_guests, tab_models, tab_books = st.tabs(
        ["Topics", "Guests", "Mental Models", "Books"]
    )

    # --- Topics tab ---
    with tab_topics:
        if sqlite_ok:
            topics = _cached_topics()
            if topics:
                # Render as a grid of badges
                cols_per_row = 4
                for row_start in range(0, len(topics), cols_per_row):
                    cols = st.columns(cols_per_row)
                    for col_idx, topic in enumerate(topics[row_start : row_start + cols_per_row]):
                        with cols[col_idx]:
                            count = topic.get("episode_count", 0)
                            st.metric(label=topic["name"], value=f"{count} episodes")
            else:
                st.info("No topics found. Run knowledge extraction first.")
        else:
            st.info("No extracted data available. Run knowledge extraction to see topics.")

    # --- Guests tab ---
    with tab_guests:
        if sqlite_ok:
            guests_list = _cached_guests()
            if guests_list:
                for g in guests_list:
                    ep_num = g.get("episode_number", "?")
                    title = g.get("title", "")
                    summary = g.get("summary", "")
                    label = f"**{g['guest']}** -- Ep. {ep_num}"
                    if title:
                        label += f" -- {title}"
                    with st.expander(label):
                        if summary:
                            st.write(summary)
                        else:
                            st.caption("No summary available.")
            else:
                st.info("No guests found.")
        else:
            st.info("No extracted data available. Run knowledge extraction to see guests.")

    # --- Mental Models tab ---
    with tab_models:
        if sqlite_ok:
            mm_query = st.text_input("Search mental models", key="mm_search", placeholder="e.g. inversion")
            models = search_mental_models(query=mm_query, top_k=100)
            if models:
                for m in models:
                    name = m.get("name", "Unnamed")
                    desc = m.get("description", "")
                    context = m.get("context", "")
                    guest = m.get("guest", "")
                    ep = m.get("episode_number", "?")
                    with st.expander(f"{name} -- {guest} (Ep. {ep})"):
                        if desc:
                            st.write(desc)
                        if context:
                            st.caption(f"Context: {context}")
            else:
                st.info("No mental models found." + (" Try a different search." if mm_query else ""))
        else:
            st.info("No extracted data available. Run knowledge extraction to see mental models.")

    # --- Books tab ---
    with tab_books:
        if sqlite_ok:
            book_query = st.text_input("Search books", key="book_search", placeholder="e.g. Thinking, Fast and Slow")
            books = search_books(query=book_query, top_k=100)
            if books:
                for b in books:
                    title = b.get("title", "Untitled")
                    author = b.get("author", "Unknown author")
                    guest = b.get("guest", "")
                    ep = b.get("episode_number", "?")
                    st.markdown(f"- **{title}** by {author} -- mentioned by {guest} (Ep. {ep})")
            else:
                st.info("No books found." + (" Try a different search." if book_query else ""))
        else:
            st.info("No extracted data available. Run knowledge extraction to see books.")

# ---------------------------------------------------------------------------
# Page: Discover
# ---------------------------------------------------------------------------

elif page == "Discover":
    st.header("Discover")
    st.write("Surface random wisdom from across the podcast episodes.")

    if not sqlite_ok:
        st.info("No extracted data available. Run knowledge extraction to enable discovery.")
    else:
        col1, col2 = st.columns(2)

        with col1:
            st.subheader("Random Insight")
            if st.button("Get a random insight", key="btn_insight"):
                insight = get_random_insight()
                if insight:
                    st.markdown(f"> {insight['text']}")
                    st.caption(
                        f"Type: {insight.get('type', 'insight')} | "
                        f"Topic: {insight.get('topic', '-')} | "
                        f"Guest: {insight.get('guest', 'Unknown')} | "
                        f"Ep. {insight.get('episode_number', '?')} -- {insight.get('episode_title', '')}"
                    )
                else:
                    st.info("No insights available yet.")

        with col2:
            st.subheader("Random Quote")
            if st.button("Get a random quote", key="btn_quote"):
                quote = get_random_quote()
                if quote:
                    speaker = quote.get("speaker", "guest")
                    st.markdown(f'> "{quote["text"]}"')
                    st.caption(
                        f"Speaker: {speaker} | "
                        f"Topic: {quote.get('topic', '-')} | "
                        f"Guest: {quote.get('guest', 'Unknown')} | "
                        f"Ep. {quote.get('episode_number', '?')} -- {quote.get('episode_title', '')}"
                    )
                else:
                    st.info("No quotes available yet.")

# ---------------------------------------------------------------------------
# Page: Guests
# ---------------------------------------------------------------------------

elif page == "Guests":
    st.header("Guest Knowledge Profile")

    if not sqlite_ok:
        st.info("No extracted data available. Run knowledge extraction to explore guest profiles.")
    else:
        guests = _cached_guests()
        guest_names = [g["guest"] for g in guests if g.get("guest")]

        if not guest_names:
            st.info("No guests found in the database.")
        else:
            selected = st.selectbox("Select a guest", guest_names)

            if selected:
                profile = search_by_guest(selected)
                if not profile:
                    st.warning(f"No data found for {selected}.")
                else:
                    # Episode info
                    ep = profile.get("episode", {})
                    st.subheader(f"{ep.get('guest', selected)}")
                    st.caption(f"Episode {ep.get('episode_number', '?')} -- {ep.get('title', '')}")

                    if ep.get("summary"):
                        st.markdown("**Summary**")
                        st.write(ep["summary"])

                    if ep.get("guest_expertise"):
                        st.markdown(f"**Expertise:** {ep['guest_expertise']}")

                    # Topics
                    topics = profile.get("topics", [])
                    if topics:
                        st.markdown("**Topics:** " + ", ".join(topics))

                    st.divider()

                    # Tabs for different knowledge types
                    tab_ins, tab_quo, tab_mm, tab_bk = st.tabs(
                        ["Insights", "Quotes", "Mental Models", "Books"]
                    )

                    with tab_ins:
                        insights = profile.get("insights", [])
                        if insights:
                            for ins in insights:
                                topic_tag = f" [{ins.get('topic', '')}]" if ins.get("topic") else ""
                                type_tag = f" ({ins.get('type', '')})" if ins.get("type") else ""
                                st.markdown(f"- {ins['text']}{topic_tag}{type_tag}")
                        else:
                            st.info("No insights extracted for this guest.")

                    with tab_quo:
                        quotes = profile.get("quotes", [])
                        if quotes:
                            for q in quotes:
                                speaker = q.get("speaker", "guest")
                                topic = q.get("topic", "")
                                st.markdown(f'> "{q["text"]}"')
                                if topic:
                                    st.caption(f"Speaker: {speaker} | Topic: {topic}")
                                else:
                                    st.caption(f"Speaker: {speaker}")
                        else:
                            st.info("No quotes extracted for this guest.")

                    with tab_mm:
                        models = profile.get("mental_models", [])
                        if models:
                            for m in models:
                                st.markdown(f"**{m.get('name', 'Unnamed')}**")
                                if m.get("description"):
                                    st.write(m["description"])
                                if m.get("context"):
                                    st.caption(f"Context: {m['context']}")
                                st.markdown("---")
                        else:
                            st.info("No mental models extracted for this guest.")

                    with tab_bk:
                        books = profile.get("books", [])
                        if books:
                            for b in books:
                                author = b.get("author", "Unknown author")
                                st.markdown(f"- **{b.get('title', 'Untitled')}** by {author}")
                        else:
                            st.info("No books extracted for this guest.")
