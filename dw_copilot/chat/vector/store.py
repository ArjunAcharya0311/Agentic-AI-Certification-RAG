"""Neo4j vector storage and retrieval for metadata chunks."""
from __future__ import annotations

import importlib
from typing import Any

import config

from chat.metadata.graph_client import driver
from .nebius_embeddings import embed_query, embed_texts
from .chunks import VectorChunk

config = importlib.reload(config)


def _database() -> str:
    return config.neo4j_settings().database


def apply_vector_schema(dimensions: int) -> None:
    index_name = config.VECTOR_INDEX_NAME
    label = config.VECTOR_CHUNK_LABEL
    with driver().session(database=_database()) as session:
        session.run(
            f"CREATE CONSTRAINT document_chunk_id IF NOT EXISTS "
            f"FOR (c:{label}) REQUIRE c.id IS UNIQUE"
        )
        session.run(
            f"""
            CREATE VECTOR INDEX {index_name} IF NOT EXISTS
            FOR (c:{label})
            ON (c.embedding)
            OPTIONS {{
              indexConfig: {{
                `vector.dimensions`: $dimensions,
                `vector.similarity_function`: 'cosine'
              }}
            }}
            """,
            dimensions=dimensions,
        )


def clear_chunks() -> None:
    label = config.VECTOR_CHUNK_LABEL
    with driver().session(database=_database()) as session:
        session.run(f"MATCH (c:{label}) DETACH DELETE c")


def _upsert_batch(rows: list[dict[str, Any]]) -> None:
    label = config.VECTOR_CHUNK_LABEL
    with driver().session(database=_database()) as session:
        session.run(
            f"""
            UNWIND $rows AS row
            MERGE (c:{label} {{id: row.id}})
            SET c += row.props
            SET c.embedding = row.embedding
            """,
            rows=rows,
        )
        session.run(
            f"""
            UNWIND $rows AS row
            WITH row WHERE row.props.table_name IS NOT NULL
            MATCH (c:{label} {{id: row.id}})
            MATCH (t:Table {{name: row.props.table_name}})
            MERGE (c)-[:DESCRIBES_TABLE]->(t)
            """,
            rows=rows,
        )
        session.run(
            f"""
            UNWIND $rows AS row
            WITH row WHERE row.props.table_name IS NOT NULL AND row.props.column_name IS NOT NULL
            MATCH (c:{label} {{id: row.id}})
            MATCH (col:Column {{id: row.props.table_name + '.' + row.props.column_name}})
            MERGE (c)-[:DESCRIBES_COLUMN]->(col)
            """,
            rows=rows,
        )


def index_chunks(chunks: list[VectorChunk], batch_size: int = 32, rebuild: bool = False) -> dict[str, Any]:
    if not chunks:
        return {"chunks": 0, "dimensions": None}

    if rebuild:
        clear_chunks()

    total = 0
    dimensions = None
    for start in range(0, len(chunks), batch_size):
        batch = chunks[start:start + batch_size]
        embeddings = embed_texts([c.text for c in batch])
        if dimensions is None:
            dimensions = len(embeddings[0])
            apply_vector_schema(dimensions)
        rows = [
            {"id": chunk.id, "props": chunk.to_neo4j_props(), "embedding": embedding}
            for chunk, embedding in zip(batch, embeddings)
        ]
        _upsert_batch(rows)
        total += len(rows)

    return {"chunks": total, "dimensions": dimensions, "index": config.VECTOR_INDEX_NAME}


def vector_search(query: str, limit: int = 5) -> list[dict[str, Any]]:
    embedding = embed_query(query)
    with driver().session(database=_database()) as session:
        result = session.run(
            f"""
            CALL db.index.vector.queryNodes($index_name, $limit, $embedding)
            YIELD node, score
            RETURN node.id AS id,
                   node.text AS text,
                   node.chunk_type AS chunk_type,
                   node.source_type AS source_type,
                   node.table_name AS table_name,
                   node.column_name AS column_name,
                   node.cte_name AS cte_name,
                   node.layer AS layer,
                   node.file_path AS file_path,
                   node.token_count AS token_count,
                   node.metadata_json AS metadata_json,
                   score
            ORDER BY score DESC
            """,
            index_name=config.VECTOR_INDEX_NAME,
            limit=limit,
            embedding=embedding,
        )
        return [record.data() for record in result]
