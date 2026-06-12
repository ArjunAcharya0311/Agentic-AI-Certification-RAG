"""Load curated model/column metadata by parsing the dbt project files directly.

No `dbt compile` / manifest needed: we read each model's `.sql` (header comments +
config) and the per-folder `_*__models.yml` schema files (descriptions, data_tests,
foreign-key prose). This is the authoritative source for descriptions, tests,
primary keys, table grain, and the fact -> dimension FK relationships.

sqlglot lineage (in `sql_parser`) layers expressions + column lineage on top.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

import yaml

from .graph_model import (
    Graph, TableNode, ColumnNode,
    LAYER_STAGING, LAYER_MARTS, LAYER_REPORTING,
    ROLE_SURROGATE_KEY, ROLE_BUSINESS_KEY, ROLE_FOREIGN_KEY,
    ROLE_DEGENERATE, ROLE_DATE_KEY, ROLE_ATTRIBUTE,
)

# folder name under models/ -> (layer, subtype)
_FOLDER_MAP = {
    "dimensions": (LAYER_MARTS, "dimension"),
    "facts": (LAYER_MARTS, "fact"),
    "reporting": (LAYER_REPORTING, "reporting"),
    "staging": (LAYER_STAGING, "staging"),
}

_MATERIALIZED_RE = re.compile(r"materialized\s*=\s*['\"](\w+)['\"]")
# "Foreign key to dim_account" / "Foreign key to dim_date (...)"
_FK_RE = re.compile(r"foreign key to\s+([a-z_][a-z0-9_]*)", re.IGNORECASE)


def classify_path(sql_path: Path) -> tuple[str, str]:
    """Map a model file path to (layer, subtype) using its parent folder name."""
    for part in sql_path.parts:
        if part in _FOLDER_MAP:
            return _FOLDER_MAP[part]
    # Fallback on naming convention.
    name = sql_path.stem
    if name.startswith("stg_"):
        return _FOLDER_MAP["staging"]
    if name.startswith("dim_"):
        return _FOLDER_MAP["dimensions"]
    if name.startswith("fct_"):
        return _FOLDER_MAP["facts"]
    return (LAYER_REPORTING, "reporting")


def _parse_header(sql: str) -> tuple[Optional[str], Optional[str]]:
    """Pull `Grain:` and `Purpose:` out of the leading `-- ...` comment block."""
    grain_lines: list[str] = []
    purpose_lines: list[str] = []
    current: Optional[list[str]] = None
    for line in sql.splitlines():
        stripped = line.strip()
        if not stripped.startswith("--"):
            if stripped == "":
                continue
            break  # first real SQL line ends the header block
        text = stripped.lstrip("-").strip()
        low = text.lower()
        if low.startswith("grain:"):
            current = grain_lines
            current.append(text.split(":", 1)[1].strip())
        elif low.startswith("purpose:"):
            current = purpose_lines
            current.append(text.split(":", 1)[1].strip())
        elif low.startswith(("note:", "sources:", "source:")):
            current = None  # ignore these labels for the node properties
        elif current is not None:
            current.append(text)  # continuation line
    grain = " ".join(grain_lines).strip() or None
    purpose = " ".join(purpose_lines).strip() or None
    return grain, purpose


def _role_from_description(name: str, desc: Optional[str], tests: list[str]) -> tuple[str, bool, Optional[str]]:
    """Best-effort role from curated description + tests.

    Returns (role, is_primary_key, references_table).
    """
    d = (desc or "").lower()
    is_pk = "primary key" in d or ("unique" in tests and "not_null" in tests)
    references = None
    fk_match = _FK_RE.search(desc or "")
    if fk_match:
        references = fk_match.group(1)

    if "surrogate key" in d:
        role = ROLE_SURROGATE_KEY
    elif "degenerate dimension" in d:
        role = ROLE_DEGENERATE
    elif references:
        role = ROLE_DATE_KEY if references == "dim_date" else ROLE_FOREIGN_KEY
    elif "business key" in d or "natural/business key" in d or "natural key" in d:
        role = ROLE_BUSINESS_KEY
    else:
        role = ROLE_ATTRIBUTE
    return role, is_pk, references


def _normalize_tests(raw) -> list[str]:
    """data_tests entries may be plain strings or dicts (e.g. relationships)."""
    out: list[str] = []
    for t in raw or []:
        if isinstance(t, str):
            out.append(t)
        elif isinstance(t, dict):
            out.extend(t.keys())
    return out


def load_metadata(models_dir: Path, graph: Graph) -> Graph:
    """Populate `graph` with Table/Column nodes + curated metadata from the dbt project."""
    models_dir = Path(models_dir)

    # 1) Model .sql files -> Table nodes with header metadata.
    for sql_path in sorted(models_dir.rglob("*.sql")):
        name = sql_path.stem
        layer, subtype = classify_path(sql_path)
        sql = sql_path.read_text(encoding="utf-8")
        grain, purpose = _parse_header(sql)
        mat = None
        m = _MATERIALIZED_RE.search(sql)
        if m:
            mat = m.group(1)

        table = graph.get_or_add_table(name, layer, subtype)
        table.layer, table.subtype = layer, subtype
        table.materialization = mat
        table.grain = grain
        table.purpose = purpose
        table.file_path = str(sql_path)
        table.raw_sql = sql

    # 2) Schema YAML -> model + column descriptions, tests, roles, FK targets.
    for yml_path in sorted(models_dir.rglob("*.yml")):
        doc = yaml.safe_load(yml_path.read_text(encoding="utf-8")) or {}
        layer, subtype = classify_path(yml_path)
        for model in doc.get("models", []) or []:
            mname = model.get("name")
            if not mname:
                continue
            table = graph.get_or_add_table(mname, layer, subtype)
            if model.get("description"):
                table.description = model["description"].strip()

            for ordinal, col in enumerate(model.get("columns", []) or []):
                cname = col.get("name")
                if not cname:
                    continue
                cnode = table.get_or_add_column(cname)
                cnode.ordinal = ordinal
                if col.get("description"):
                    cnode.description = col["description"].strip()
                cnode.tests = _normalize_tests(col.get("data_tests") or col.get("tests"))
                role, is_pk, refs = _role_from_description(cname, cnode.description, cnode.tests)
                cnode.role = role
                cnode.is_primary_key = is_pk
                cnode.references = refs

    return graph
