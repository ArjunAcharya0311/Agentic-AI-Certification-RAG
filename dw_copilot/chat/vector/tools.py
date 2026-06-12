"""Standalone vector RAG search tool over dbt metadata chunks."""
from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import tool

from .store import vector_search


def _json(data: Any) -> str:
    return json.dumps(data, indent=2, default=str)


@tool
def semantic_search_dbt_context(query: str, limit: int = 5) -> str:
    """Search embedded dbt metadata chunks stored in Neo4j vector index.

    Use this to retrieve semantically relevant table, column, derivation, and SQL
    CTE context. This tool returns candidate context only; downstream agents
    should still verify exact schemas, joins, and SQL against Neo4j or DuckDB.
    """
    try:
        matches = vector_search(query, limit=limit)
    except Exception as exc:
        return _json({
            "status": "unavailable",
            "query": query,
            "reason": str(exc),
            "matches": [],
        })
    return _json({"status": "ok", "query": query, "matches": matches})
