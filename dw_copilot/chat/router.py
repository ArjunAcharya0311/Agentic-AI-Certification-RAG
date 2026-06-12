"""Small-model router for metadata vs aggregate analysis requests."""
from __future__ import annotations

from functools import lru_cache
import importlib
import re
from typing import Literal

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

import config

config = importlib.reload(config)

from .analysis.duckdb_client import catalog_text

_METADATA_DISCOVERY_RE = re.compile(
    r"\b(what should i (be )?us(e|ing)|which (table|tables|column|columns)|"
    r"what data|where should i look|where can i find|what model|which model)\b",
    re.IGNORECASE,
)
_ANALYSIS_ACTION_RE = re.compile(
    r"\b(calculate|compute|compare|rank|trend|total|average|avg|count|sum|"
    r"group|show|break down|highest|lowest|top|bottom)\b",
    re.IGNORECASE,
)
_MISSING_TABLE_COLUMN_RE = re.compile(
    r"\b(table|tables|column|columns)\b.*\b(not specify|missing|unspecified|ambiguous)\b|"
    r"\b(not specify|missing|unspecified|ambiguous)\b.*\b(table|tables|column|columns)\b",
    re.IGNORECASE,
)
_IMPACT_ANALYSIS_RE = re.compile(
    r"\b(change|rename|replace|map|reclassify|convert)\b.*\b(break|impact|affect|downstream|upstream)\b|"
    r"\b(break|impact|affect|downstream|upstream)\b.*\b(change|rename|replace|map|reclassify|convert)\b",
    re.IGNORECASE,
)


class RouteDecision(BaseModel):
    route: Literal["metadata", "analysis", "clarify"] = Field(
        description="Where the user request should be routed."
    )
    needs_vector_context: bool = Field(
        description="True only when semantic vector context would help resolve fuzzy or business-language terms."
    )
    vector_search_query: str | None = Field(
        default=None,
        description="A concise search query for vector retrieval when needs_vector_context is true.",
    )
    confidence: float = Field(ge=0, le=1)
    reason: str


def _post_process_decision(question: str, decision: RouteDecision) -> RouteDecision:
    """Correct router contradictions around semantic discovery.

    The router should not ask the user for exact table/column names when it has
    already determined vector context is useful. Missing exact metadata is a
    retrieval problem, not a clarification problem.
    """
    if decision.route == "clarify" and _IMPACT_ANALYSIS_RE.search(question):
        return RouteDecision(
            route="metadata",
            needs_vector_context=True,
            vector_search_query=decision.vector_search_query or question,
            confidence=max(decision.confidence, 0.85),
            reason=(
                "Routed to metadata impact analysis because the user asked how a value/category "
                "change could affect downstream warehouse objects."
            ),
        )

    if decision.route != "clarify" or not decision.needs_vector_context:
        return decision

    missing_exact_metadata = _MISSING_TABLE_COLUMN_RE.search(decision.reason or "")
    if not missing_exact_metadata and not _METADATA_DISCOVERY_RE.search(question):
        return decision

    route: Literal["metadata", "analysis"] = "metadata"
    if _ANALYSIS_ACTION_RE.search(question) and not _METADATA_DISCOVERY_RE.search(question):
        route = "analysis"

    return RouteDecision(
        route=route,
        needs_vector_context=True,
        vector_search_query=decision.vector_search_query or question,
        confidence=max(decision.confidence, 0.8),
        reason=(
            "Routed to semantic discovery because the user expressed a clear business goal "
            "but did not specify exact tables or columns."
        ),
    )


@lru_cache(maxsize=1)
def get_router_llm():
    if not config.OPENAI_API_KEY:
        raise RuntimeError(
            "OPENAI_API_KEY is not configured. Add it to .env before using the router."
        )
    return ChatOpenAI(model=config.ROUTER_MODEL, temperature=0).with_structured_output(RouteDecision)


def route_question(question: str) -> RouteDecision:
    prompt = f"""Classify this DW Copilot user request.

Routes:
- metadata: questions about dbt model meaning, table/column descriptions, joins, lineage, layers, dependencies, SQL transformation logic, or warehouse documentation.
- analysis: aggregate questions that require querying actual data in DuckDB, such as totals, averages, rankings, trends, comparisons, distributions, or KPI summaries.
- clarify: requests where the business intent itself is unclear or unsupported.

Only route to analysis for aggregate analysis. Row-level extracts are not supported.

Important:
- Do NOT ask for clarification merely because the user did not specify exact tables or columns. Discovering relevant tables/columns is the purpose of vector context and downstream tools.
- If the user asks "what should I use", "which table/columns", "where should I look", or "what data supports X", route to metadata with needs_vector_context=true unless they explicitly ask for computed results.
- If the user asks what could break, what is impacted, or what is affected by changing/renaming/reclassifying a category or value, route to metadata with needs_vector_context=true. This is lineage/impact analysis, not clarification.
- If the user asks to calculate, compare, rank, trend, total, average, count, group, or show aggregate results, route to analysis.
- Use clarify only when the request lacks a usable business subject/metric, asks for row-level extracts, or cannot be answered as metadata or aggregate analysis.

Vector context policy:
- Set needs_vector_context=false for direct questions that name exact tables, columns, layers, joins, or obvious aggregate dimensions/measures.
- Set needs_vector_context=true for fuzzy, broad, or business-language questions where semantic discovery of relevant tables, columns, metrics, or SQL logic would help.
- Examples that do NOT need vector context:
  "What tables are in the reporting layer?"
  "What is the logic behind fct_transactions.customer_key?"
  "Which columns join fct_transactions to dim_customer?"
  "Which customer segment has the highest number of customers?"
- Examples that DO need vector context:
  "How do we calculate margin?"
  "What data should I use for customer profitability?"
  "Which tables help analyze retention?"
  "What should I be using to get deposits by type of account?"
  "If I change the category checking to check what could I break downstream?"
  "Show lending performance by product."

DuckDB catalog:
{catalog_text()}

User request:
{question}
"""
    decision = get_router_llm().invoke(prompt)
    return _post_process_decision(question, decision)
