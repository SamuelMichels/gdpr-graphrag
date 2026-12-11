"""Project paths and environment configuration."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]

# .env is read here and nowhere else. Without this call every NEO4J_* below silently
# falls back to its default and the driver fails at connect time with a bare auth error.
load_dotenv(ROOT / ".env")

DATA_RAW = ROOT / "data" / "raw"
DATA_OUT = ROOT / "data" / "out"

SOURCE_HTML = DATA_RAW / "gdpr.html"
CORPUS_JSON = DATA_OUT / "gdpr.json"
PARSE_REPORT = DATA_OUT / "parse_report.json"
EVAL_QUESTIONS = ROOT / "evals" / "questions.json"
EVAL_REPORT = DATA_OUT / "eval.json"

# Official source. The TXT/XML endpoint returns a Cellar metadata notice,
# not the legal text — use TXT/HTML.
SOURCE_URL = "https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32016R0679"
SOURCE_LABEL = "EUR-Lex CELEX:32016R0679 (OJ L 119, 4.5.2016)"

# Expected counts — the parser is only trusted if these hold.
EXPECTED_ARTICLES = 99
EXPECTED_RECITALS = 173
EXPECTED_CHAPTERS = 11

NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "")
NEO4J_DATABASE = os.getenv("NEO4J_DATABASE", "neo4j")

# Gemini. No default: an empty key fails at the first embed call with a clear auth
# error, which is better than a placeholder that looks configured.
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")
