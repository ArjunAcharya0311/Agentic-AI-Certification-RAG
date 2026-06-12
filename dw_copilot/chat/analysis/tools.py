"""LangChain tools for aggregate-only DuckDB analysis."""
from __future__ import annotations

import json
import re
from typing import Any

import sqlglot
from langchain_core.tools import tool
from sqlglot import exp

from .duckdb_client import catalog_text, query, quote_ident, table_names

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_BLOCKED_SQL = re.compile(
    r"\b(create|insert|update|delete|drop|alter|copy|export|attach|detach|install|load|pragma|call)\b",
    re.IGNORECASE,
)
_DATEADD_RE = re.compile(
    r"dateadd\s*\(\s*(?P<unit>[A-Za-z_]+)\s*,\s*(?P<amount>[+-]?\d+)\s*,\s*(?P<expr>[^)]+?)\s*\)",
    re.IGNORECASE,
)


def _json(data: Any) -> str:
    return json.dumps(data, indent=2, default=str)


def _require_ident(name: str) -> str:
    if not _IDENT_RE.match(name):
        raise ValueError(f"Invalid identifier: {name}")
    return name


def _rewrite_common_dialects(sql: str) -> str:
    """Rewrite a few common non-DuckDB SQL idioms into DuckDB syntax."""

    def _dateadd(match: re.Match) -> str:
        unit = match.group("unit").upper()
        amount = int(match.group("amount"))
        expr = match.group("expr").strip()
        op = "-" if amount < 0 else "+"
        return f"{expr} {op} INTERVAL {abs(amount)} {unit}"

    return _DATEADD_RE.sub(_dateadd, sql)


def _validate_aggregate_select(sql: str) -> str:
    stripped = _rewrite_common_dialects(sql).strip().rstrip(";")
    if _BLOCKED_SQL.search(stripped):
        raise ValueError("Only read-only aggregate SELECT queries are allowed.")
    statements = sqlglot.parse(stripped, dialect="duckdb")
    if len(statements) != 1:
        raise ValueError("Only one SQL statement is allowed.")
    root = statements[0]
    select = root if isinstance(root, exp.Select) else root.find(exp.Select)
    if select is None:
        raise ValueError("Only SELECT queries are allowed.")
    has_aggregate = bool(select.find(exp.AggFunc))
    has_group = select.args.get("group") is not None
    if not (has_aggregate or has_group):
        raise ValueError("Only aggregate analysis queries are allowed. Use aggregate functions or GROUP BY.")
    if root.find(exp.Limit) is None:
        stripped = f"{stripped}\nLIMIT 100"
    return stripped


@tool
def list_duckdb_tables() -> str:
    """Use this to list physical DuckDB tables available for data analysis.

    This is useful before writing SQL, especially because reporting tables in
    DuckDB use names such as `rpt_profitability_monthly`.
    """
    return _json({"tables": table_names()})


@tool
def get_duckdb_catalog() -> str:
    """Use this to see all DuckDB tables and columns for SQL generation.

    Returns a compact catalog of physical table names and column data types.
    Use this when deciding which tables or columns to query for aggregate
    analysis.
    """
    return catalog_text()


@tool
def get_duckdb_table_schema(table_name: str) -> str:
    """Use this to inspect columns and data types for one DuckDB table.

    Input must be the exact physical DuckDB table name, for example
    `fct_transactions`, `dim_customer`, or `rpt_profitability_monthly`.
    """
    table_name = _require_ident(table_name)
    if table_name not in table_names():
        return _json({"status": "not_found", "table_name": table_name})
    _, rows = query(f"DESCRIBE {quote_ident(table_name)}")
    return _json({
        "table_name": table_name,
        "columns": [
            {"name": r[0], "type": r[1], "nullable": r[2]}
            for r in rows
        ],
    })


@tool
def get_distinct_values(table_name: str, column_name: str, limit: int = 50) -> str:
    """Use this before filtering on qualitative/category columns.

    Input must include exact DuckDB table and column names. This is the best
    tool for discovering valid filter values such as customer segments, product
    categories, transaction types, states, channels, or statuses.
    """
    table_name = _require_ident(table_name)
    column_name = _require_ident(column_name)
    limit = max(1, min(int(limit), 100))
    cols, rows = query(
        f"""
        SELECT {quote_ident(column_name)} AS value, count(*) AS row_count
        FROM {quote_ident(table_name)}
        GROUP BY 1
        ORDER BY row_count DESC, value
        LIMIT ?
        """,
        [limit],
    )
    return _json({
        "table_name": table_name,
        "column_name": column_name,
        "values": [dict(zip(cols, row)) for row in rows],
    })


@tool
def run_aggregate_duckdb_query(sql: str) -> str:
    """Run a read-only aggregate SELECT query against DuckDB.

    Use this only after choosing the correct physical tables and columns.
    Queries must be aggregate analysis queries, not row-level extracts. The tool
    rejects mutation commands and non-aggregate SELECTs, adds a safety LIMIT when
    needed, and returns a compact result table.
    """
    try:
        validated = _validate_aggregate_select(sql)
        cols, rows = query(validated)
        return _json({
            "status": "ok",
            "sql": validated,
            "columns": cols,
            "row_count": len(rows),
            "rows": [dict(zip(cols, row)) for row in rows[:100]],
            "truncated": len(rows) > 100,
        })
    except Exception as exc:
        rewritten = _rewrite_common_dialects(sql).strip().rstrip(";")
        return _json({
            "status": "error",
            "sql": sql,
            "rewritten_sql": rewritten,
            "error": str(exc),
            "hint": "Inspect the table schema and retry with exact DuckDB column names. For date windows, prefer CURRENT_DATE - INTERVAL 6 MONTH instead of DATEADD.",
        })


DUCKDB_TOOLS = [
    list_duckdb_tables,
    get_duckdb_catalog,
    get_duckdb_table_schema,
    get_distinct_values,
    run_aggregate_duckdb_query,
]
