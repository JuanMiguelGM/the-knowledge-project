"""Configuration management for the knowledge pipeline."""

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def load_config() -> dict:
    """Load configuration from config.yml."""
    config_path = ROOT / "config.yml"
    with open(config_path) as f:
        return yaml.safe_load(f)


# Paths
EPISODES_DIR = ROOT / "episodes"
DATA_DIR = ROOT / "data"
CHROMA_DIR = DATA_DIR / "chroma"
DB_PATH = DATA_DIR / "knowledge.db"
INDEX_LOCAL_PATH = ROOT / "index_local" / "embeddings.jsonl"

# Ensure data directories exist
DATA_DIR.mkdir(exist_ok=True)
CHROMA_DIR.mkdir(exist_ok=True)

# API keys
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")

# Load config
CONFIG = load_config()

# Model settings
EMBEDDING_MODEL_OPENAI = CONFIG.get("openai", {}).get("embedding_model", "text-embedding-3-small")
EMBEDDING_MODEL_LOCAL = CONFIG.get("local_llm", {}).get("embedding_model", "nomic-embed-text")
QA_MODEL_LOCAL = CONFIG.get("local_llm", {}).get("qa_model", "llama3.2:3b")
QA_TEMPERATURE = float(CONFIG.get("local_llm", {}).get("temperature", 0.2))
QA_TOP_K = int(CONFIG.get("local_llm", {}).get("qa_top_k", 5))
EMBEDDING_CHUNK_CHARS = int(CONFIG.get("local_llm", {}).get("embedding_chunk_chars", 6000))
