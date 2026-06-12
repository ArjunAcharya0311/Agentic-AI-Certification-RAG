"""Entity-aware chunking for dbt metadata vector RAG.

The chunks are deliberately organized around warehouse entities instead of
generic fixed-width text windows. This keeps table, column, derivation, and CTE
context intact for retrieval.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from config import REPO_ROOT

try:
    import tiktoken
except Exception:  # pragma: no cover - optional fallback
    tiktoken = None


DEFAULT_GRAPH_JSON = REPO_ROOT / "dw_copilot" / "build_graph_output.json"
MAX_CHUNK_TOKENS = 700
CHUNK_OVERLAP_TOKENS = 80


@dataclass(frozen=True)
class VectorChunk:
    id: str
    text: str
    chunk_type: str
    source_type: str
    table_name: str | None = None
    column_name: str | None = None
    cte_name: str | None = None
    layer: str | None = None
    file_path: str | None = None
    token_count: int = 0
    metadata: dict[str, Any] | None = None

    def to_neo4j_props(self) -> dict[str, Any]:
        props = asdict(self)
        metadata = props.pop("metadata") or {}
        props["metadata_json"] = json.dumps(metadata, sort_keys=True, default=str)
        return props


def _encoding():
    if tiktoken is None:
        return None
    try:
        return tiktoken.get_encoding("cl100k_base")
    except Exception:
        return None


def token_count(text: str) -> int:
    enc = _encoding()
    if enc is not None:
        return len(enc.encode(text))
    return len(re.findall(r"\w+|[^\w\s]", text))


def _split_text(text: str, max_tokens: int = MAX_CHUNK_TOKENS) -> list[str]:
    enc = _encoding()
    if token_count(text) <= max_tokens:
        return [text]
    if enc is None:
        words = text.split()
        chunks = []
        step = max(1, max_tokens - CHUNK_OVERLAP_TOKENS)
        for start in range(0, len(words), step):
            chunks.append(" ".join(words[start:start + max_tokens]))
        return chunks

    tokens = enc.encode(text)
    chunks = []
    step = max(1, max_tokens - CHUNK_OVERLAP_TOKENS)
    for start in range(0, len(tokens), step):
        chunks.append(enc.decode(tokens[start:start + max_tokens]))
    return chunks


def _chunk_id(*parts: str | None) -> str:
    raw = "|".join(p or "" for p in parts)
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]
    return f"chunk:{digest}"


def _make_chunk(
    *,
    text: str,
    chunk_type: str,
    source_type: str,
    table_name: str | None = None,
    column_name: str | None = None,
    cte_name: str | None = None,
    layer: str | None = None,
    file_path: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> list[VectorChunk]:
    out = []
    for idx, part in enumerate(_split_text(text)):
        suffix = str(idx) if idx else "0"
        out.append(VectorChunk(
            id=_chunk_id(chunk_type, table_name, column_name, cte_name, suffix, part[:80]),
            text=part,
            chunk_type=chunk_type,
            source_type=source_type,
            table_name=table_name,
            column_name=column_name,
            cte_name=cte_name,
            layer=layer,
            file_path=file_path,
            token_count=token_count(part),
            metadata={**(metadata or {}), "part": idx},
        ))
    return out


def _load_graph(path: Path = DEFAULT_GRAPH_JSON) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _col_id(table: str, column: str) -> str:
    return f"{table}.{column}"


def _edge_map(edges: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for edge in edges:
        out.setdefault(edge["source"], []).append(edge)
    return out


def _reverse_edge_map(edges: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for edge in edges:
        out.setdefault(edge["target"], []).append(edge)
    return out


def _extract_ctes(sql: str) -> list[tuple[str, str]]:
    """Best-effort CTE extraction from dbt SQL for retrieval chunks."""
    chunks: list[tuple[str, str]] = []
    for match in re.finditer(r"(?im)^\s*,?\s*([A-Za-z_][A-Za-z0-9_]*)\s+as\s*\(", sql):
        name = match.group(1)
        start = match.start()
        pos = match.end()
        depth = 1
        while pos < len(sql) and depth:
            char = sql[pos]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            pos += 1
        if depth == 0:
            chunks.append((name, sql[start:pos].strip()))
    return chunks


def build_vector_chunks(graph_path: Path = DEFAULT_GRAPH_JSON) -> list[VectorChunk]:
    graph = _load_graph(graph_path)
    derived_by_source = _edge_map(graph.get("derived_from", []))
    derived_by_target = _reverse_edge_map(graph.get("derived_from", []))
    joins_by_source = _edge_map(graph.get("joins_to", []))
    columns_by_id: dict[str, dict] = {}
    chunks: list[VectorChunk] = []

    for table in graph["tables"]:
        for col in table.get("columns", []):
            columns_by_id[_col_id(table["name"], col["name"])] = col

    for table in graph["tables"]:
        table_name = table["name"]
        columns = table.get("columns", [])
        join_lines = []
        for col in columns:
            for edge in joins_by_source.get(_col_id(table_name, col["name"]), []):
                join_lines.append(f"{edge['source']} joins to {edge['target']}.")

        column_lines = [
            f"- {c['name']} ({c.get('role') or 'unknown role'}): {c.get('description') or 'No description.'}"
            for c in columns
        ]
        table_text = "\n".join([
            f"Table: {table_name}",
            f"Layer: {table.get('layer')}",
            f"Subtype: {table.get('subtype')}",
            f"Grain: {table.get('grain') or 'Not specified'}",
            f"Purpose: {table.get('purpose') or 'Not specified'}",
            f"Description: {table.get('description') or 'Not specified'}",
            "Columns:",
            *column_lines,
            "Joins:",
            *(join_lines or ["No explicit joins recorded."]),
        ])
        chunks.extend(_make_chunk(
            text=table_text,
            chunk_type="table_summary",
            source_type="graph_metadata",
            table_name=table_name,
            layer=table.get("layer"),
            file_path=table.get("file_path"),
            metadata={"subtype": table.get("subtype")},
        ))

        for col in columns:
            cid = _col_id(table_name, col["name"])
            upstream = derived_by_source.get(cid, [])
            downstream = derived_by_target.get(cid, [])
            joins = joins_by_source.get(cid, [])
            upstream_lines = [f"- {e['target']} via {e.get('transform_type')}: {e.get('transform')}" for e in upstream]
            downstream_lines = [f"- {e['source']} uses this column via {e.get('transform_type')}" for e in downstream]
            join_lines = [f"- {e['source']} joins to {e['target']}" for e in joins]
            col_text = "\n".join([
                f"Column: {cid}",
                f"Table: {table_name}",
                f"Layer: {table.get('layer')}",
                f"Role: {col.get('role') or 'Not specified'}",
                f"Primary key: {col.get('is_primary_key')}",
                f"References: {col.get('references') or 'None'}",
                f"Description: {col.get('description') or 'Not specified'}",
                f"Expression: {col.get('expression') or 'Not specified'}",
                f"Transform type: {col.get('transform_type') or 'Not specified'}",
                f"Tests: {', '.join(col.get('tests') or []) or 'None'}",
                "Upstream dependencies:",
                *(upstream_lines or ["No upstream column dependencies recorded."]),
                "Downstream usage:",
                *(downstream_lines or ["No downstream column usage recorded."]),
                "Join usage:",
                *(join_lines or ["No join usage recorded."]),
            ])
            chunks.extend(_make_chunk(
                text=col_text,
                chunk_type="column_summary",
                source_type="graph_metadata",
                table_name=table_name,
                column_name=col["name"],
                layer=table.get("layer"),
                file_path=table.get("file_path"),
                metadata={"role": col.get("role"), "references": col.get("references")},
            ))

            if upstream:
                dep_lines = []
                for edge in upstream:
                    parent = columns_by_id.get(edge["target"], {})
                    dep_lines.append(
                        f"- {edge['target']}: {parent.get('description') or 'No description.'}"
                    )
                derivation_text = "\n".join([
                    f"Derivation for column: {cid}",
                    f"Expression/code snippet: {col.get('expression') or upstream[0].get('transform')}",
                    f"Transform type: {col.get('transform_type') or upstream[0].get('transform_type')}",
                    "Upstream dependency columns:",
                    *dep_lines,
                    "Use this chunk to understand how the column is calculated and which source columns it depends on.",
                ])
                chunks.extend(_make_chunk(
                    text=derivation_text,
                    chunk_type="column_derivation",
                    source_type="graph_lineage",
                    table_name=table_name,
                    column_name=col["name"],
                    layer=table.get("layer"),
                    file_path=table.get("file_path"),
                    metadata={"upstream_column_ids": [e["target"] for e in upstream]},
                ))

        raw_sql = table.get("raw_sql") or ""
        for cte_name, cte_sql in _extract_ctes(raw_sql):
            cte_text = "\n".join([
                f"SQL CTE for table: {table_name}",
                f"CTE: {cte_name}",
                "SQL:",
                cte_sql,
            ])
            chunks.extend(_make_chunk(
                text=cte_text,
                chunk_type="sql_cte",
                source_type="dbt_sql",
                table_name=table_name,
                cte_name=cte_name,
                layer=table.get("layer"),
                file_path=table.get("file_path"),
            ))

    return chunks

