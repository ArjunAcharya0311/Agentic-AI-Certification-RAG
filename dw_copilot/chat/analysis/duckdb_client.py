"""DuckDB access helpers for aggregate analysis tools."""
from __future__ import annotations

from functools import lru_cache
from typing import Any
import importlib

import duckdb

import config

config = importlib.reload(config)


@lru_cache(maxsize=1)
def connection():
    return duckdb.connect(str(config.DUCKDB_PATH), read_only=True)


def query(sql: str, params: list[Any] | None = None) -> tuple[list[str], list[tuple]]:
    result = connection().execute(sql, params or [])
    return [d[0] for d in result.description], result.fetchall()


@lru_cache(maxsize=1)
def table_names() -> list[str]:
    _, rows = query("SHOW TABLES")
    return [r[0] for r in rows]


@lru_cache(maxsize=1)
def catalog_text() -> str:
    lines: list[str] = []
    for table in table_names():
        cols, rows = query(f"DESCRIBE {quote_ident(table)}")
        col_bits = [f"{row[0]} {row[1]}" for row in rows]
        lines.append(f"{table}: " + ", ".join(col_bits))
    return "\n".join(lines)


def quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'
