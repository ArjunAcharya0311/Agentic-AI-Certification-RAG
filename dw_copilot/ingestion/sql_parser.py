"""sqlglot-based column-level lineage + expression extraction.

dbt SQL contains Jinja (`{{ ref(...) }}`, `{{ config(...) }}`,
`{{ dbt_utils.generate_surrogate_key([...]) }}`) which sqlglot can't parse, so we
render it to plain DuckDB SQL first, then resolve column lineage over the AST.

We do NOT use `sqlglot.lineage()` because, without a populated schema, it resolves
single-source `select *` CTEs to a bare `*` node and loses the staging column name.
Instead we walk the CTE graph ourselves: for each output column we find its defining
projection, then resolve every column reference in that expression back through the
CTEs to the base `ref()` tables. Parents are restricted (by the caller) to the
model's actual ref targets, so CTE-internal artifacts never leak in.

For each model column we return:
  - the defining SQL expression snippet,
  - a classified transform_type,
  - the list of upstream (table, column) leaves it derives from.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

import sqlglot
from sqlglot import exp

_CONFIG_RE = re.compile(r"\{\{\s*config\([^}]*\)\s*\}\}", re.DOTALL)
_SURROGATE_RE = re.compile(
    r"\{\{\s*dbt_utils\.generate_surrogate_key\(\s*\[(?P<args>.*?)\]\s*\)\s*\}\}", re.DOTALL
)
_REF_RE = re.compile(r"\{\{\s*ref\(\s*['\"](?P<name>[^'\"]+)['\"]\s*\)\s*\}\}")
_GENERIC_JINJA_RE = re.compile(r"\{\{.*?\}\}", re.DOTALL)
_QUOTED_IDENT_RE = re.compile(r"['\"]([A-Za-z_][A-Za-z0-9_]*)['\"]")

SURROGATE_FN = "GENERATE_SURROGATE_KEY"
_MAX_EXPR_LEN = 600


@dataclass
class ColumnLineage:
    expression: Optional[str] = None
    transform_type: Optional[str] = None
    parents: list[tuple[str, str]] = field(default_factory=list)  # (table, column)


def render_sql(sql: str) -> tuple[str, list[str]]:
    """Render dbt Jinja to plain DuckDB SQL. Returns (sql, ref_table_names)."""
    refs = [m.group("name") for m in _REF_RE.finditer(sql)]

    sql = _CONFIG_RE.sub("", sql)

    def _sk(m: re.Match) -> str:
        ids = _QUOTED_IDENT_RE.findall(m.group("args"))
        return f"{SURROGATE_FN}(" + ", ".join(ids) + ")"

    sql = _SURROGATE_RE.sub(_sk, sql)
    sql = _REF_RE.sub(lambda m: m.group("name"), sql)
    sql = _GENERIC_JINJA_RE.sub("NULL", sql)  # any leftover macro -> harmless literal

    seen: dict[str, None] = {}
    for r in refs:
        seen.setdefault(r, None)
    return sql, list(seen.keys())


# --------------------------------------------------------------------------- #
# expression classification
# --------------------------------------------------------------------------- #
def _unwrap(expr: Optional[exp.Expression]) -> Optional[exp.Expression]:
    if isinstance(expr, exp.Alias):
        return expr.this
    return expr


def _transform_type(expr: Optional[exp.Expression]) -> Optional[str]:
    expr = _unwrap(expr)
    if expr is None:
        return None
    if SURROGATE_FN in expr.sql(dialect="duckdb").upper():
        return "surrogate_key"
    if isinstance(expr, exp.Column):
        return "passthrough"
    if expr.find(exp.Window):
        return "window"
    if expr.find(exp.AggFunc):
        return "aggregate"
    if isinstance(expr, exp.Case) or expr.find(exp.Case):
        return "case"
    if isinstance(expr, exp.Cast):
        return "cast"
    return "calc"


def _expr_snippet(expr: Optional[exp.Expression]) -> Optional[str]:
    expr = _unwrap(expr)
    if expr is None:
        return None
    text = " ".join(expr.sql(dialect="duckdb").split())
    if len(text) > _MAX_EXPR_LEN:
        text = text[:_MAX_EXPR_LEN] + " ..."
    return text


# --------------------------------------------------------------------------- #
# CTE-aware column resolution
# --------------------------------------------------------------------------- #
def _direct_sources(select: exp.Select) -> list[tuple[Optional[str], str, object]]:
    """FROM + JOIN sources of THIS select (not nested).

    Returns list of (alias, kind, ref) where kind is 'table' (ref=name str) or
    'subquery' (ref=inner Select).
    """
    out: list[tuple[Optional[str], str, object]] = []
    units: list[exp.Expression] = []
    from_ = select.args.get("from_") or select.args.get("from")
    if from_ is not None:
        this = from_.this if from_.this is not None else None
        if this is not None:
            units.append(this)
    for j in (select.args.get("joins") or []):
        if j.this is not None:
            units.append(j.this)
    for u in units:
        if isinstance(u, exp.Subquery):
            out.append((u.alias_or_name or None, "subquery", u.this))
        elif isinstance(u, exp.Table):
            out.append((u.alias_or_name or u.name, "table", u.name))
    return out


def _selects(select: exp.Select) -> list[exp.Expression]:
    try:
        return list(select.selects)
    except Exception:
        return list(select.expressions)


def _has_star(select: exp.Select) -> bool:
    return any(isinstance(e, exp.Star) for e in _selects(select))


def _find_projection(select: exp.Select, column: str) -> Optional[exp.Expression]:
    for e in _selects(select):
        if isinstance(e, exp.Star):
            continue
        if e.output_name == column:
            return e
    return None


def _unwrap_to_projection(select: exp.Select, column: str, cte_map: dict):
    """Skip `select * from <cte>` wrappers to the select that really defines `column`."""
    cur = select
    for _ in range(25):
        proj = _find_projection(cur, column)
        if proj is not None:
            return cur, proj
        srcs = _direct_sources(cur)
        if _has_star(cur) and len(srcs) == 1:
            _, kind, ref = srcs[0]
            if kind == "subquery":
                cur = ref
                continue
            if kind == "table" and ref in cte_map:
                cur = cte_map[ref]
                continue
        return cur, None
    return cur, None


def _resolve(scope: exp.Select, table_alias: Optional[str], column: str,
             cte_map: dict, seen: set) -> list[tuple[str, str]]:
    srcs = _direct_sources(scope)
    if table_alias:
        matched = [s for s in srcs if s[0] == table_alias]
        srcs = matched or srcs
    results: list[tuple[str, str]] = []
    for _alias, kind, ref in srcs:
        if kind == "subquery":
            results += _resolve_in_select(ref, column, cte_map, seen)
        elif ref in cte_map:
            results += _resolve_in_select(cte_map[ref], column, cte_map, seen)
        else:
            results.append((ref, column))  # base ref table -> leaf
    return results


def _resolve_in_select(select: exp.Select, column: str, cte_map: dict, seen: set):
    key = (id(select), column)
    if key in seen:
        return []
    seen.add(key)
    proj = _find_projection(select, column)
    if proj is None:
        if _has_star(select):
            return _resolve(select, None, column, cte_map, seen)
        return []
    expr = _unwrap(proj)
    results: list[tuple[str, str]] = []
    for c in expr.find_all(exp.Column):
        results += _resolve(select, c.table or None, c.name, cte_map, seen)
    return results


def column_lineage(
    rendered_sql: str, column_names: list[str], self_table: str
) -> tuple[dict[str, ColumnLineage], list[str]]:
    """Compute lineage for each output column. Returns (lineage_by_col, warnings)."""
    out: dict[str, ColumnLineage] = {}
    warnings: list[str] = []

    try:
        root = sqlglot.parse_one(rendered_sql, dialect="duckdb")
    except Exception as e:
        return out, [f"{self_table}: parse failed ({type(e).__name__})"]
    if not isinstance(root, exp.Select):
        sel = root.find(exp.Select)
        if sel is None:
            return out, [f"{self_table}: no SELECT found"]
        root = sel

    cte_map: dict[str, exp.Select] = {}
    with_ = root.args.get("with_") or root.args.get("with")
    if with_ is not None:
        for cte in with_.expressions:
            cte_map[cte.alias_or_name] = cte.this

    for col in column_names:
        try:
            scope, proj = _unwrap_to_projection(root, col, cte_map)
            if proj is None:
                continue
            expr = _unwrap(proj)
            cl = ColumnLineage(
                expression=_expr_snippet(proj),
                transform_type=_transform_type(proj),
            )
            seen_keys: set[tuple[str, str]] = set()
            for c in expr.find_all(exp.Column):
                for tbl, cname in _resolve(scope, c.table or None, c.name, cte_map, set()):
                    if not tbl or not cname or tbl == self_table:
                        continue
                    key = (tbl, cname)
                    if key not in seen_keys:
                        seen_keys.add(key)
                        cl.parents.append(key)
            out[col] = cl
        except Exception as e:  # never let one column break the whole model
            warnings.append(f"{self_table}.{col}: {type(e).__name__}: {e}")

    return out, warnings
