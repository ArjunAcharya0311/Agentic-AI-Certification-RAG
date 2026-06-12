"""LangChain tools for querying the dbt knowledge graph.

These tools intentionally cover the common analyst/data-engineer questions with
fixed, parameterized Cypher. They should be preferred over generated Cypher.
"""
from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import tool

from .graph_client import read_query


def _json(data: Any) -> str:
    return json.dumps(data, indent=2, default=str)


def _not_found(kind: str, **identity: str) -> str:
    return _json({"status": "not_found", "kind": kind, "identity": identity})


@tool
def get_tables_by_layer(layer: str) -> str:
    """Use this to list dbt models/tables in a specific warehouse layer.

    Input should be a layer name such as `staging`, `marts`, or `reporting`.
    This is the best tool for prompts like "what tables are in the reporting
    layer", "list marts tables", or "show me staging models".

    Returns matching tables with subtype, materialization, grain, purpose, and
    description.
    """
    rows = read_query(
        """
        MATCH (t:Table)-[:IN_LAYER]->(l:Layer)
        WHERE toLower(l.name) = toLower($layer)
           OR toLower(t.layer) = toLower($layer)
        RETURN {
            name: t.name,
            layer: t.layer,
            subtype: t.subtype,
            materialization: t.materialization,
            grain: t.grain,
            purpose: t.purpose,
            description: t.description
        } AS table
        ORDER BY table.subtype, table.name
        """,
        layer=layer,
    )
    return _json({
        "layer": layer,
        "tables": [row["table"] for row in rows],
        "count": len(rows),
    })


@tool
def get_table_profile(table_name: str) -> str:
    """Use this for questions about what a specific dbt model/table contains.

    Input must be the exact table/model name, such as `dim_customer`,
    `fct_transactions`, or `profitability_monthly`.

    Returns the table's layer, subtype, materialization, grain, purpose,
    description, dbt SQL file path, upstream/downstream dependency names, and a
    compact column list with each column's role and description.
    """
    rows = read_query(
        """
        MATCH (t:Table {name: $table_name})
        OPTIONAL MATCH (t)-[:IN_LAYER]->(l:Layer)
        OPTIONAL MATCH (t)-[:HAS_COLUMN]->(c:Column)
        WITH t, l, c ORDER BY c.ordinal
        WITH t, l, collect(CASE WHEN c IS NULL THEN NULL ELSE {
            name: c.name,
            role: c.role,
            data_type: properties(c).data_type,
            description: c.description,
            is_primary_key: c.is_primary_key,
            references: c.references
        } END) AS columns
        OPTIONAL MATCH (t)-[:DEPENDS_ON]->(upstream:Table)
        WITH t, l, columns, collect(DISTINCT upstream.name) AS upstream_tables
        OPTIONAL MATCH (downstream:Table)-[:DEPENDS_ON]->(t)
        WITH t, l, columns, upstream_tables, collect(DISTINCT downstream.name) AS downstream_tables
        RETURN {
            name: t.name,
            layer: t.layer,
            layer_description: l.description,
            subtype: t.subtype,
            materialization: t.materialization,
            grain: t.grain,
            purpose: t.purpose,
            description: t.description,
            file_path: t.file_path,
            columns: [col IN columns WHERE col IS NOT NULL],
            upstream_tables: upstream_tables,
            downstream_tables: downstream_tables
        } AS profile
        """,
        table_name=table_name,
    )
    if not rows:
        return _not_found("table", table_name=table_name)
    return _json(rows[0]["profile"])


@tool
def get_column_profile(table_name: str, column_name: str) -> str:
    """Use this for questions about the meaning or logic of one table column.

    Input must include the exact table/model name and exact column name. This is
    the best tool for prompts like "what is the logic behind
    fct_transactions.customer_key" or "explain dim_customer.customer_segment".

    Returns column description, role, tests, key/reference metadata, expression,
    transform type, upstream derived-from columns if available, downstream
    columns derived from it if available, and join targets if the column is a FK.
    """
    rows = read_query(
        """
        MATCH (t:Table {name: $table_name})-[:HAS_COLUMN]->(c:Column {name: $column_name})
        OPTIONAL MATCH (c)-[df:DERIVED_FROM]->(parent:Column)
        OPTIONAL MATCH (parent_table:Table)-[:HAS_COLUMN]->(parent)
        WITH t, c, collect(DISTINCT {
            table: parent_table.name,
            table_description: parent_table.description,
            column: parent.name,
            column_description: parent.description,
            role: parent.role,
            transform_type: properties(df).transform_type,
            transform: properties(df).transform
        }) AS upstream_columns
        OPTIONAL MATCH (child:Column)-[cdf:DERIVED_FROM]->(c)
        OPTIONAL MATCH (child_table:Table)-[:HAS_COLUMN]->(child)
        WITH t, c, upstream_columns, collect(DISTINCT {
            table: child_table.name,
            table_description: child_table.description,
            column: child.name,
            column_description: child.description,
            role: child.role,
            transform_type: properties(cdf).transform_type,
            transform: properties(cdf).transform
        }) AS downstream_columns
        OPTIONAL MATCH (c)-[j:JOINS_TO]->(target:Column)
        OPTIONAL MATCH (target_table:Table)-[:HAS_COLUMN]->(target)
        WITH t, c, upstream_columns, downstream_columns, collect(DISTINCT {
            table: target_table.name,
            column: target.name,
            target_table: j.target_table
        }) AS join_targets
        RETURN {
            table: t.name,
            table_description: t.description,
            table_grain: t.grain,
            column: c.name,
            role: c.role,
            description: c.description,
            expression: c.expression,
            transform_type: c.transform_type,
            data_type: properties(c).data_type,
            tests: c.tests,
            is_primary_key: c.is_primary_key,
            references: c.references,
            upstream_columns: [x IN upstream_columns WHERE x.table IS NOT NULL],
            downstream_columns: [x IN downstream_columns WHERE x.table IS NOT NULL],
            join_targets: [x IN join_targets WHERE x.table IS NOT NULL]
        } AS profile
        """,
        table_name=table_name,
        column_name=column_name,
    )
    if not rows:
        return _not_found("column", table_name=table_name, column_name=column_name)
    return _json(rows[0]["profile"])


@tool
def get_table_relationships(table_name: str) -> str:
    """Use this for lineage, dependency, and join questions about one table.

    Input must be the exact table/model name. This is the best tool for prompts
    like "what feeds profitability_monthly", "what dimensions join to
    fct_transactions", or "what downstream models depend on dim_customer".

    Returns upstream dependencies, downstream dependents, outgoing FK/PK joins,
    incoming joins from other tables, and the specific columns involved.
    """
    rows = read_query(
        """
        MATCH (t:Table {name: $table_name})
        OPTIONAL MATCH (t)-[:DEPENDS_ON]->(upstream:Table)
        WITH t, collect(DISTINCT upstream.name) AS upstream_tables
        OPTIONAL MATCH (downstream:Table)-[:DEPENDS_ON]->(t)
        WITH t, upstream_tables, collect(DISTINCT downstream.name) AS downstream_tables
        OPTIONAL MATCH (t)-[:HAS_COLUMN]->(source_col:Column)-[j:JOINS_TO]->(target_col:Column)
        OPTIONAL MATCH (target_table:Table)-[:HAS_COLUMN]->(target_col)
        WITH t, upstream_tables, downstream_tables, collect(DISTINCT {
            from_table: t.name,
            from_column: source_col.name,
            to_table: target_table.name,
            to_column: target_col.name,
            target_table: j.target_table
        }) AS outgoing_joins
        OPTIONAL MATCH (t)-[:HAS_COLUMN]->(target_col2:Column)<-[ij:JOINS_TO]-(incoming_col:Column)<-[:HAS_COLUMN]-(source_table:Table)
        WITH t, upstream_tables, downstream_tables, outgoing_joins, collect(DISTINCT {
            from_table: source_table.name,
            from_column: incoming_col.name,
            to_table: t.name,
            to_column: target_col2.name,
            target_table: ij.target_table
        }) AS incoming_joins
        RETURN {
            table: t.name,
            upstream_tables: upstream_tables,
            downstream_tables: downstream_tables,
            outgoing_joins: [x IN outgoing_joins WHERE x.from_column IS NOT NULL],
            incoming_joins: [x IN incoming_joins WHERE x.from_column IS NOT NULL]
        } AS relationships
        """,
        table_name=table_name,
    )
    if not rows:
        return _not_found("table", table_name=table_name)
    return _json(rows[0]["relationships"])


@tool
def get_join_path(from_table: str, to_table: str) -> str:
    """Use this when the user asks how two known dbt tables join.

    Inputs must be exact table/model names. This tool finds direct graph join
    metadata in either direction and reports the source/target columns. It does
    not infer joins that are absent from the knowledge graph.
    """
    rows = read_query(
        """
        MATCH (from:Table {name: $from_table})
        MATCH (to:Table {name: $to_table})
        OPTIONAL MATCH (from)-[:HAS_COLUMN]->(from_col:Column)-[j:JOINS_TO]->(to_col:Column)<-[:HAS_COLUMN]-(to)
        WITH from, to, collect(DISTINCT {
            from_table: from.name,
            from_column: from_col.name,
            to_table: to.name,
            to_column: to_col.name,
            direction: 'from_to'
        }) AS direct
        OPTIONAL MATCH (to)-[:HAS_COLUMN]->(reverse_from_col:Column)-[rj:JOINS_TO]->(reverse_to_col:Column)<-[:HAS_COLUMN]-(from)
        WITH from, to, direct, collect(DISTINCT {
            from_table: to.name,
            from_column: reverse_from_col.name,
            to_table: from.name,
            to_column: reverse_to_col.name,
            direction: 'to_from'
        }) AS reverse
        RETURN {
            from_table: from.name,
            to_table: to.name,
            direct_joins: [x IN direct WHERE x.from_column IS NOT NULL],
            reverse_joins: [x IN reverse WHERE x.from_column IS NOT NULL]
        } AS join_path
        """,
        from_table=from_table,
        to_table=to_table,
    )
    if not rows:
        return _not_found("join_path", from_table=from_table, to_table=to_table)
    return _json(rows[0]["join_path"])


@tool
def search_models(query: str, limit: int = 10) -> str:
    """Use this only when an exact table or column name is unclear.

    Searches table names, column names, and curated descriptions for a keyword or
    phrase. Prefer the exact-name tools whenever the user's question includes a
    specific known table or column.
    """
    rows = read_query(
        """
        WITH toLower($search_text) AS q
        MATCH (t:Table)
        OPTIONAL MATCH (t)-[:HAS_COLUMN]->(c:Column)
        WITH t, c, q
        WHERE toLower(t.name) CONTAINS q
           OR toLower(coalesce(t.description, '')) CONTAINS q
           OR toLower(coalesce(t.purpose, '')) CONTAINS q
           OR toLower(coalesce(c.name, '')) CONTAINS q
           OR toLower(coalesce(c.description, '')) CONTAINS q
        RETURN DISTINCT {
            table: t.name,
            table_description: t.description,
            table_purpose: t.purpose,
            matching_column: c.name,
            column_description: c.description
        } AS match
        LIMIT $limit
        """,
        search_text=query,
        limit=limit,
    )
    return _json({"query": query, "matches": [row["match"] for row in rows]})


@tool
def fallback_text_to_cypher(question: str) -> str:
    """Last-resort tool for graph questions not covered by the exact-name tools.

    Use this only when the user asks a question about the dbt model graph that
    cannot be answered by get_table_profile, get_column_profile,
    get_table_relationships, get_join_path, or search_models.

    This tool asks an LLM to generate read-only Cypher from the graph schema,
    executes it against Neo4j, and returns the final answer plus intermediate
    query evidence. Do not use this for questions outside the dbt knowledge graph.
    """
    from .fallback_cypher import ask_with_fallback_cypher

    result = ask_with_fallback_cypher(question)
    return _json({
        "answer": result.get("result"),
        "intermediate_steps": result.get("intermediate_steps"),
    })


GRAPH_TOOLS = [
    get_tables_by_layer,
    get_table_profile,
    get_column_profile,
    get_table_relationships,
    get_join_path,
    search_models,
    fallback_text_to_cypher,
]
