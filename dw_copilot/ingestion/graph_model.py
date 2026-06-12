"""In-memory representation of the knowledge graph.

The ingestion pipeline assembles a `Graph` of `TableNode`/`ColumnNode` plus typed
edges, which `neo4j_loader` then MERGEs into Neo4j. Keeping this as plain
dataclasses lets us build, inspect, and `--dry-run`-dump the whole graph without a
database connection.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Optional

# Column roles (see plan). Assigned from the curated YAML first, sqlglot second.
ROLE_SURROGATE_KEY = "surrogate_key"
ROLE_BUSINESS_KEY = "business_key"
ROLE_FOREIGN_KEY = "foreign_key"
ROLE_DEGENERATE = "degenerate_dimension"
ROLE_MEASURE = "measure"
ROLE_DERIVED_MEASURE = "derived_measure"
ROLE_ATTRIBUTE = "attribute"
ROLE_DATE_KEY = "date_key"

# Table subtypes / layers.
LAYER_STAGING = "staging"
LAYER_MARTS = "marts"
LAYER_REPORTING = "reporting"


@dataclass
class ColumnNode:
    table: str
    name: str
    ordinal: int = 0
    role: Optional[str] = None
    description: Optional[str] = None      # curated business meaning (YAML)
    expression: Optional[str] = None       # SQL snippet that builds it (sqlglot)
    transform_type: Optional[str] = None   # passthrough/case/aggregate/window/cast/calc/surrogate_key
    data_type: Optional[str] = None
    tests: list[str] = field(default_factory=list)
    is_primary_key: bool = False
    references: Optional[str] = None        # FK target table name, if any

    @property
    def id(self) -> str:
        return f"{self.table}.{self.name}"


@dataclass
class TableNode:
    name: str
    layer: str
    subtype: str
    materialization: Optional[str] = None
    grain: Optional[str] = None
    purpose: Optional[str] = None
    description: Optional[str] = None       # curated (YAML)
    file_path: Optional[str] = None
    raw_sql: Optional[str] = None
    columns: dict[str, ColumnNode] = field(default_factory=dict)

    def get_or_add_column(self, name: str) -> ColumnNode:
        col = self.columns.get(name)
        if col is None:
            col = ColumnNode(table=self.name, name=name, ordinal=len(self.columns))
            self.columns[name] = col
        return col


@dataclass(frozen=True)
class Edge:
    """A typed relationship between two node ids (table names or column ids)."""
    rel_type: str          # DEPENDS_ON | DERIVED_FROM | JOINS_TO
    source: str
    target: str
    props: tuple = ()      # tuple of (key, value) pairs, hashable for dedupe

    @staticmethod
    def make(rel_type: str, source: str, target: str, **props) -> "Edge":
        clean = tuple(sorted((k, v) for k, v in props.items() if v is not None))
        return Edge(rel_type=rel_type, source=source, target=target, props=clean)

    def props_dict(self) -> dict:
        return dict(self.props)


@dataclass
class Graph:
    tables: dict[str, TableNode] = field(default_factory=dict)
    depends_on: set[Edge] = field(default_factory=set)   # Table -> Table
    derived_from: set[Edge] = field(default_factory=set)  # Column -> Column
    joins_to: set[Edge] = field(default_factory=set)      # Column -> Column

    def get_or_add_table(self, name: str, layer: str, subtype: str) -> TableNode:
        t = self.tables.get(name)
        if t is None:
            t = TableNode(name=name, layer=layer, subtype=subtype)
            self.tables[name] = t
        return t

    def to_dict(self) -> dict:
        return {
            "tables": [
                {**{k: v for k, v in asdict(t).items() if k != "columns"},
                 "columns": [asdict(c) for c in t.columns.values()]}
                for t in self.tables.values()
            ],
            "depends_on": [{"source": e.source, "target": e.target} for e in self.depends_on],
            "derived_from": [
                {"source": e.source, "target": e.target, **e.props_dict()} for e in self.derived_from
            ],
            "joins_to": [
                {"source": e.source, "target": e.target, **e.props_dict()} for e in self.joins_to
            ],
        }

    def stats(self) -> dict:
        return {
            "tables": len(self.tables),
            "columns": sum(len(t.columns) for t in self.tables.values()),
            "depends_on": len(self.depends_on),
            "derived_from": len(self.derived_from),
            "joins_to": len(self.joins_to),
        }
