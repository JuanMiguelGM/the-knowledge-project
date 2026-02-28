# The Knowledge Project — task runner
VENV = .venv/bin
PYTHON = $(VENV)/python
STREAMLIT = $(VENV)/streamlit

.PHONY: help install fetch extract-status extract-pending extract-import ask web init-db

help:  ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}'

install:  ## Install Python dependencies
	python3.13 -m venv .venv
	$(VENV)/pip install -e ".[dev]"

fetch:  ## Fetch new podcast transcripts (Ruby)
	bundle exec ruby scripts/fetch_transcripts.rb

init-db:  ## Initialize SQLite knowledge database
	$(PYTHON) scripts/init_db.py


extract-status:  ## Show knowledge extraction progress
	$(PYTHON) scripts/extract_knowledge.py --status

extract-pending:  ## List episodes needing extraction
	$(PYTHON) scripts/extract_knowledge.py --pending

extract-import:  ## Import all extraction.json files to database
	$(PYTHON) scripts/extract_knowledge.py --import

ask:  ## Ask a question (usage: make ask QUERY="your question")
	$(PYTHON) scripts/ask_fast.py "$(QUERY)"

web:  ## Launch Streamlit web UI
	$(STREAMLIT) run app/web.py

