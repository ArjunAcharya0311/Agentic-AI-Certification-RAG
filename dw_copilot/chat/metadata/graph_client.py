"""Neo4j access helpers for chat tools.

The deterministic tools use the official Neo4j driver so their Cypher stays
parameterized and predictable. The fallback chain uses LangChain's Neo4jGraph
wrapper only when the agent cannot answer through the curated tools.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any

from neo4j import GraphDatabase

from config import neo4j_settings


@lru_cache(maxsize=1)
def driver():
    settings = neo4j_settings()
    return GraphDatabase.driver(settings.uri, auth=(settings.user, settings.password))


def read_query(cypher: str, **params: Any) -> list[dict[str, Any]]:
    """Run a read query against the configured Neo4j database."""
    settings = neo4j_settings()
    with driver().session(database=settings.database) as session:
        result = session.run(cypher, **params)
        return [record.data() for record in result]


@lru_cache(maxsize=1)
def langchain_graph():
    """Return the LangChain Neo4jGraph wrapper for fallback text-to-Cypher."""
    from langchain_neo4j import Neo4jGraph

    settings = neo4j_settings()
    graph = Neo4jGraph(
        url=settings.uri,
        username=settings.user,
        password=settings.password,
        database=settings.database,
        enhanced_schema=True,
    )
    graph.refresh_schema()
    return graph
