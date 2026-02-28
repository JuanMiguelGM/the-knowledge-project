# The Knowledge Project — Personal Knowledge Base

A local knowledge extraction and search tool for [The Knowledge Project](https://fs.blog/knowledge-project/) podcast by Shane Parrish.

**Requires a [Farnam Street Prime](https://fs.blog/prime/) subscription** to access transcripts.

---

<!-- Record with: File > New Screen Recording in QuickTime, then convert:
     ffmpeg -i recording.mov -vf "fps=10,scale=960:-1" -loop 0 demo.gif       -->
![App demo](demo.gif)

---

## System Overview

```
┌─────────────────────────────────────────────────────────────┐
│                    DATA INGESTION (Ruby)                     │
│                                                              │
│  fetch_transcripts.rb ──> episodes/XXXX-guest/transcript.md │
│                                                              │
└─────────────────────┬───────────────────────────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────────────────────────┐
│               KNOWLEDGE EXTRACTION (Python)                  │
│                                                              │
│  For each episode:                                           │
│    1. Read transcript                                        │
│    2. Extract key insights, mental models, quotes            │
│    3. Identify topics, themes, book references               │
│    4. Generate episode summary                               │
│    5. Save structured JSON (extraction.json)                 │
│                                                              │
└─────────────────────┬───────────────────────────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────────────────────────┐
│                    KNOWLEDGE STORE                            │
│                                                              │
│  SQLite database:                                            │
│    episodes · insights · quotes · mental_models              │
│    books · topics · episode_topics                           │
│  + Full-text search (FTS5)                                   │
│                                                              │
│  ChromaDB vector store:                                      │
│    transcript chunk embeddings + insight embeddings          │
│                                                              │
└─────────────────────┬───────────────────────────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────────────────────────┐
│                    RETRIEVAL LAYER                            │
│                                                              │
│  Hybrid search: vector similarity + keyword (FTS5)           │
│  Metadata filtering by guest, topic                          │
│  Context assembly with inline source citations               │
│                                                              │
└─────────────────────┬───────────────────────────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────────────────────────┐
│                    STREAMLIT WEB APP                          │
│                                                              │
│  Ask  · Browse by topic/guest/mental model/book              │
│  Discover (random insight/quote) · Guest profiles            │
│                                                              │
└─────────────────────────────────────────────────────────────┘
```

---

## Prerequisites

| Tool | Purpose |
|------|---------|
| **Ruby 3.x** | Fetching transcripts |
| **Python 3.13** | Extraction pipeline + web app |
| **[Ollama](https://ollama.com)** | Local LLM inference (embeddings + Q&A) |
| **Node.js** | Browser automation for login |
| **1Password CLI** *(optional)* | Automatic credential management |

---

## Setup

### 1. Install dependencies

```bash
# Ruby gems (transcript fetcher)
bundle install

# Node / Playwright (login automation)
npm install
npx playwright install chromium

# Python virtual environment
python3.13 -m venv .venv
source .venv/bin/activate
pip install -e .
```

### 2. Pull Ollama models

```bash
ollama pull nomic-embed-text   # embeddings (~274 MB)
ollama pull llama3.2:3b        # Q&A answers (~2 GB)
```

### 3. Configure credentials

Store your Farnam Street Prime credentials in 1Password:
- Vault: `Shared` · Item: `Farnam Street` · Fields: `username`, `password`

Or edit `scripts/fetch_transcripts.rb` to supply credentials directly.

```bash
cp .env.example .env   # only needed if using OpenAI for embeddings
```

### 4. Initialise the database

```bash
make init-db
```

---

## Usage

### Step 1 — Fetch transcripts

```bash
# One-time: generate a session cookie (re-run when it expires)
HEADLESS=0 node scripts/login_and_save_cookies.js

# Fetch all transcripts (idempotent — already-fetched episodes are skipped)
make fetch
```

This creates `episodes/XXXX-guest-name/transcript.md` for each episode.

### Step 2 — Extract structured knowledge

Run the extraction using Claude Code (high quality, high rate limits):

```bash
make extract-status   # see how many episodes are pending
```

Then ask Claude Code to read and extract each transcript (see extraction format below).
Once extraction JSONs exist, import them:

```bash
make extract-import
```

### Step 3 — Launch the web app

```bash
make web
# → http://localhost:8501
```

---

## Web app

| Page | What you can do |
|------|----------------|
| **Ask** | Natural language Q&A with inline clickable source citations |
| **Browse** | Explore topics, guests, mental models, books |
| **Discover** | Surface random insights and quotes |
| **Guests** | Full knowledge profile per guest |

---

## Extraction format

Each episode produces an `extraction.json` with this structure:

```json
{
  "summary": "2-3 paragraph episode summary",
  "guest_expertise": "What the guest is known for",
  "key_insights": [
    {
      "text": "The insight in clear language",
      "topic": "decision-making",
      "type": "principle",
      "source_quote": "Exact supporting quote from transcript"
    }
  ],
  "mental_models": [
    {
      "name": "Inversion",
      "description": "How the guest described it",
      "context": "What problem it was applied to"
    }
  ],
  "notable_quotes": [
    {
      "text": "The exact quote",
      "speaker": "guest",
      "topic": "related topic"
    }
  ],
  "books_mentioned": [
    {"title": "Thinking, Fast and Slow", "author": "Daniel Kahneman"}
  ],
  "topics": ["decision-making", "cognitive-biases", "rationality"]
}
```

---

## Project layout

```
the_knowledge_project/
├── knowledge/                  # Core Python package
│   ├── config.py               # Configuration
│   ├── models.py               # Data models
│   ├── store.py                # SQLite + ChromaDB
│   ├── llm.py                  # LLM clients (Ollama)
│   ├── extract.py              # Extraction utilities
│   └── search.py               # Hybrid search engine
├── app/
│   └── web.py                  # Streamlit web app
├── scripts/
│   ├── fetch_transcripts.rb    # Transcript fetcher (requires Prime subscription)
│   ├── login_and_save_cookies.js  # Browser login for session cookie
│   ├── extract_knowledge.py    # Extraction CLI (--status, --import)
│   ├── batch_extract.py        # Batch extraction via OpenAI API (optional)
│   ├── ask_fast.py             # Quick CLI Q&A
│   └── init_db.py              # Database initialiser
├── .agents/                    # Architecture and planning docs
├── config.yml                  # Model and pipeline settings
├── pyproject.toml
└── Makefile                    # make help for all commands
```

---

## Make commands

```bash
make help             # all available commands
make init-db          # initialise SQLite database
make fetch            # fetch new transcripts
make extract-status   # check extraction progress
make extract-import   # import extraction.json files into DB
make web              # launch Streamlit app
make ask QUERY="..."  # quick CLI query
```

---

## Ollama model options

| Model | Size | Use for |
|-------|------|---------|
| `nomic-embed-text` | 274 MB | Embeddings (required) |
| `llama3.2:3b` | 2 GB | Q&A — recommended balance |
| `llama3.2:1b` | 1.3 GB | Q&A — faster, less accurate |
| `mistral` | 4.1 GB | Q&A — higher quality, needs more RAM |

Configure in `config.yml` under `local_llm`.

---

## Copyright notice

This tool is for **personal use only**. Transcripts are property of Farnam Street Media Inc. and accessible only to Prime subscribers. Do not redistribute transcripts, extraction JSONs, or any derivative data. This repository contains **only code** — no transcript content.
