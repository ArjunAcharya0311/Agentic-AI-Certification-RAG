"""Central configuration, loaded from environment / .env.

Nothing here is required for a `--dry-run` graph build; the Neo4j and OpenAI
settings are only read when we actually connect.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Repo root is the parent of dw_copilot/.
REPO_ROOT = Path(__file__).resolve().parent.parent

# Load .env from the package dir first, then the repo root. Real env vars and the
# first file found win (override=False), so dw_copilot/.env beats the root one.
for _candidate in (Path(__file__).resolve().parent / ".env", REPO_ROOT / ".env"):
    if _candidate.exists():
        load_dotenv(_candidate, override=False)


def _resolve_dbt_dir() -> Path:
    raw = os.getenv("DBT_PROJECT_DIR", "consumer_banking_dbt")
    p = Path(raw)
    if not p.is_absolute():
        # Try relative to this package dir first, then repo root.
        candidates = [Path(__file__).resolve().parent / p, REPO_ROOT / p]
        for c in candidates:
            if c.exists():
                return c.resolve()
        return (REPO_ROOT / Path(raw).name).resolve()
    return p.resolve()


@dataclass(frozen=True)
class Neo4jSettings:
    uri: str
    user: str
    password: str
    database: str


def neo4j_settings() -> Neo4jSettings:
    """Read Neo4j connection settings; raises if the required ones are missing."""
    uri = os.getenv("NEO4J_URI")
    password = os.getenv("NEO4J_PASSWORD")
    missing = [k for k, v in {"NEO4J_URI": uri, "NEO4J_PASSWORD": password}.items() if not v]
    if missing:
        raise RuntimeError(
            f"Missing required Neo4j settings: {', '.join(missing)}. "
            f"Copy .env.example to .env and fill them in (or run with --dry-run)."
        )
    # Accept either NEO4J_USER or Aura's NEO4J_USERNAME; default to neo4j.
    user = os.getenv("NEO4J_USER") or os.getenv("NEO4J_USERNAME") or "neo4j"
    return Neo4jSettings(
        uri=uri,
        user=user,
        password=password,
        database=os.getenv("NEO4J_DATABASE", "neo4j"),
    )


DBT_PROJECT_DIR = _resolve_dbt_dir()
MODELS_DIR = DBT_PROJECT_DIR / "models"

raw_duckdb_path = os.getenv("DUCKDB_PATH", "consumer_banking_final_tables/banking.duckdb")
DUCKDB_PATH = Path(raw_duckdb_path)
if not DUCKDB_PATH.is_absolute():
    DUCKDB_PATH = (REPO_ROOT / DUCKDB_PATH).resolve()

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
ROUTER_MODEL = os.getenv("ROUTER_MODEL", "gpt-4o-mini")

NEBIUS_API_KEY = os.getenv("NEBIUS_API_KEY")
NEBIUS_BASE_URL = os.getenv("NEBIUS_BASE_URL", "https://api.studio.nebius.com/v1")
NEBIUS_EMBEDDING_MODEL = os.getenv("NEBIUS_EMBEDDING_MODEL", "Qwen/Qwen3-Embedding-8B")

VECTOR_INDEX_NAME = os.getenv("VECTOR_INDEX_NAME", "document_chunk_embedding")
VECTOR_CHUNK_LABEL = os.getenv("VECTOR_CHUNK_LABEL", "DocumentChunk")
