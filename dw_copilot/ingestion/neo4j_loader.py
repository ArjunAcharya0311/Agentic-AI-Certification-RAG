"""Push an in-memory `Graph` into Neo4j with idempotent, batched MERGEs."""
from __future__ import annotations

from pathlib import Path

from neo4j import Driver

from .graph_model import Graph

_SCHEMA_FILE = Path(__file__).resolve().parent / "schema.cypher"

_LAYER_DESCRIPTIONS = {
    "staging": "Lightly-cleaned 1:1 copies of raw source tables.",
    "marts": "Conformed dimensions and facts built from staging.",
    "reporting": "Semantic-layer KPI tables built from facts and dimensions.",
}


def apply_schema(driver: Driver, database: str) -> None:
    statements = [s.strip() for s in _SCHEMA_FILE.read_text(encoding="utf-8").split(";")]
    with driver.session(database=database) as session:
        for stmt in statements:
            # drop // comment-only / blank fragments
            body = "\n".join(l for l in stmt.splitlines() if not l.strip().startswith("//")).strip()
            if body:
                session.run(body)


def _table_params(graph: Graph) -> list[dict]:
    rows = []
    for t in graph.tables.values():
        rows.append({
            "name": t.name, "layer": t.layer, "subtype": t.subtype,
            "materialization": t.materialization, "grain": t.grain,
            "purpose": t.purpose, "description": t.description,
            "file_path": t.file_path, "raw_sql": t.raw_sql,
        })
    return rows


def _column_params(graph: Graph) -> list[dict]:
    rows = []
    for t in graph.tables.values():
        for c in t.columns.values():
            rows.append({
                "id": c.id, "table": c.table, "name": c.name, "ordinal": c.ordinal,
                "role": c.role, "description": c.description, "expression": c.expression,
                "transform_type": c.transform_type, "data_type": c.data_type,
                "tests": c.tests, "is_primary_key": c.is_primary_key,
                "references": c.references,
            })
    return rows


def _edge_params(edges) -> list[dict]:
    return [{"source": e.source, "target": e.target, "props": e.props_dict()} for e in edges]


def load_graph(driver: Driver, database: str, graph: Graph, wipe: bool = True) -> dict:
    layers = sorted({t.layer for t in graph.tables.values()})
    layer_rows = [{"name": l, "description": _LAYER_DESCRIPTIONS.get(l)} for l in layers]

    with driver.session(database=database) as session:
        if wipe:
            session.run("MATCH (n) WHERE n:Table OR n:Column OR n:Layer DETACH DELETE n")

        session.run(
            """
            UNWIND $rows AS row
            MERGE (l:Layer {name: row.name})
            SET l.description = row.description
            """,
            rows=layer_rows,
        )

        session.run(
            """
            UNWIND $rows AS row
            MERGE (t:Table {name: row.name})
            SET t += {layer: row.layer, subtype: row.subtype,
                      materialization: row.materialization, grain: row.grain,
                      purpose: row.purpose, description: row.description,
                      file_path: row.file_path, raw_sql: row.raw_sql}
            WITH t, row
            MATCH (l:Layer {name: row.layer})
            MERGE (t)-[:IN_LAYER]->(l)
            """,
            rows=_table_params(graph),
        )

        session.run(
            """
            UNWIND $rows AS row
            MERGE (c:Column {id: row.id})
            SET c += {table: row.table, name: row.name, ordinal: row.ordinal,
                      role: row.role, description: row.description,
                      expression: row.expression, transform_type: row.transform_type,
                      data_type: row.data_type, tests: row.tests,
                      is_primary_key: row.is_primary_key, references: row.references}
            WITH c, row
            MATCH (t:Table {name: row.table})
            MERGE (t)-[:HAS_COLUMN]->(c)
            """,
            rows=_column_params(graph),
        )

        session.run(
            """
            UNWIND $rows AS row
            MATCH (a:Table {name: row.source})
            MATCH (b:Table {name: row.target})
            MERGE (a)-[:DEPENDS_ON]->(b)
            """,
            rows=_edge_params(graph.depends_on),
        )

        session.run(
            """
            UNWIND $rows AS row
            MATCH (a:Column {id: row.source})
            MATCH (b:Column {id: row.target})
            MERGE (a)-[r:DERIVED_FROM]->(b)
            SET r += row.props
            """,
            rows=_edge_params(graph.derived_from),
        )

        session.run(
            """
            UNWIND $rows AS row
            MATCH (a:Column {id: row.source})
            MATCH (b:Column {id: row.target})
            MERGE (a)-[r:JOINS_TO]->(b)
            SET r += row.props
            """,
            rows=_edge_params(graph.joins_to),
        )

    return graph.stats()
