"""Build the DW knowledge graph from the dbt project and load it into Neo4j.

Usage:
    python -m ingestion.build_graph --dry-run        # parse only, dump JSON + stats
    python -m ingestion.build_graph                  # parse + load into Neo4j (uses .env)
    python -m ingestion.build_graph --no-wipe        # load without clearing existing graph

The dry-run path needs no database and no OpenAI key — it fully exercises the
parsing/lineage so you can validate the graph before pointing at AuraDB.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Allow running as a script (python ingestion/build_graph.py) or module.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ingestion.graph_model import (  # noqa: E402
    Graph, Edge, ROLE_ATTRIBUTE, ROLE_DERIVED_MEASURE,
    LAYER_STAGING, LAYER_MARTS, LAYER_REPORTING,
)
from ingestion.metadata_loader import load_metadata  # noqa: E402
from ingestion.sql_parser import render_sql, column_lineage  # noqa: E402

_DERIVED_MEASURE_TRANSFORMS = {"aggregate", "window", "calc", "case"}


def _infer_layer_subtype(name: str) -> tuple[str, str]:
    if name.startswith("stg_"):
        return LAYER_STAGING, "staging"
    if name.startswith("dim_"):
        return LAYER_MARTS, "dimension"
    if name.startswith("fct_"):
        return LAYER_MARTS, "fact"
    if name.endswith("_monthly"):
        return LAYER_REPORTING, "reporting"
    return LAYER_STAGING, "staging"


def _resolve_pk_column(table) -> str | None:
    for c in table.columns.values():
        if c.is_primary_key:
            return c.name
    # fall back to a single *_key column
    key_cols = [c.name for c in table.columns.values() if c.name.endswith("_key")]
    return key_cols[0] if len(key_cols) == 1 else None


def build_graph(models_dir: Path) -> tuple[Graph, list[str]]:
    graph = Graph()
    load_metadata(models_dir, graph)
    warnings: list[str] = []

    # --- column lineage + table dependencies (sqlglot) ---
    for table in list(graph.tables.values()):
        if not table.raw_sql:
            continue
        rendered, refs = render_sql(table.raw_sql)
        ref_set = set(refs)

        for ref in refs:
            layer, subtype = _infer_layer_subtype(ref)
            graph.get_or_add_table(ref, layer, subtype)
            graph.depends_on.add(Edge.make("DEPENDS_ON", table.name, ref))

        col_names = list(table.columns.keys())
        if not col_names:
            continue
        lineage_map, warns = column_lineage(rendered, col_names, table.name)
        warnings.extend(warns)

        for col_name, cl in lineage_map.items():
            col = table.columns[col_name]
            col.expression = cl.expression
            col.transform_type = cl.transform_type
            if col.role == ROLE_ATTRIBUTE and cl.transform_type in _DERIVED_MEASURE_TRANSFORMS:
                col.role = ROLE_DERIVED_MEASURE

            for ptable_name, pcol_name in cl.parents:
                # a column can only derive from a table the model actually ref()s;
                # this drops CTE-internal artifacts (e.g. generate_series in dim_date).
                if ptable_name not in ref_set:
                    continue
                layer, subtype = _infer_layer_subtype(ptable_name)
                ptable = graph.get_or_add_table(ptable_name, layer, subtype)
                pcol = ptable.get_or_add_column(pcol_name)
                if pcol.id == col.id:
                    continue
                graph.derived_from.add(Edge.make(
                    "DERIVED_FROM", col.id, pcol.id,
                    transform_type=cl.transform_type, transform=cl.expression,
                ))

    # --- fact -> dimension joins from the curated FK prose ---
    for table in graph.tables.values():
        for col in table.columns.values():
            if not col.references:
                continue
            target = graph.tables.get(col.references)
            if target is None:
                warnings.append(f"{col.id}: FK target {col.references} not found")
                continue
            pk = _resolve_pk_column(target)
            if pk is None:
                warnings.append(f"{col.id}: no PK resolved on {col.references}")
                continue
            graph.joins_to.add(Edge.make(
                "JOINS_TO", col.id, f"{col.references}.{pk}", target_table=col.references,
            ))

    return graph, warnings


def _dump_json(graph: Graph, out_path: Path) -> None:
    out_path.write_text(json.dumps(graph.to_dict(), indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the DW knowledge graph into Neo4j.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Parse only; write JSON + print stats, no DB connection.")
    parser.add_argument("--out", default="build_graph_output.json",
                        help="Where to write the JSON dump (dry-run).")
    parser.add_argument("--no-wipe", action="store_true",
                        help="Do not clear the existing graph before loading.")
    parser.add_argument("--models-dir", default=None,
                        help="Override the dbt models/ directory.")
    args = parser.parse_args()

    from config import MODELS_DIR  # imported here so --dry-run needs no env

    models_dir = Path(args.models_dir) if args.models_dir else MODELS_DIR
    if not models_dir.exists():
        print(f"ERROR: models dir not found: {models_dir}", file=sys.stderr)
        return 2

    print(f"Parsing dbt models from: {models_dir}")
    graph, warnings = build_graph(models_dir)
    stats = graph.stats()
    print("Graph stats:", json.dumps(stats))
    if warnings:
        print(f"\n{len(warnings)} warning(s):")
        for w in warnings[:40]:
            print(f"  - {w}")
        if len(warnings) > 40:
            print(f"  ... and {len(warnings) - 40} more")

    out_path = Path(args.out)
    _dump_json(graph, out_path)
    print(f"\nWrote graph JSON to {out_path.resolve()}")

    if args.dry_run:
        print("\nDry run complete — no database written.")
        return 0

    # --- load into Neo4j ---
    from config import neo4j_settings
    from neo4j import GraphDatabase
    from ingestion.neo4j_loader import apply_schema, load_graph

    settings = neo4j_settings()
    print(f"\nConnecting to Neo4j at {settings.uri} (db={settings.database}) ...")
    driver = GraphDatabase.driver(settings.uri, auth=(settings.user, settings.password))
    try:
        driver.verify_connectivity()
        apply_schema(driver, settings.database)
        loaded = load_graph(driver, settings.database, graph, wipe=not args.no_wipe)
        print("Loaded into Neo4j:", json.dumps(loaded))
    finally:
        driver.close()
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
