"""LangGraph orchestration across metadata and analysis specialists."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph import END, START, StateGraph

from .metadata import agent as metadata_agent
from .analysis import agent as analysis_agent
from .router import route_question
from .vector.store import vector_search


@dataclass(frozen=True)
class CopilotResponse:
    answer: str
    route: str
    tools: list[dict[str, Any]]
    vector_used: bool = False
    vector_context: list[dict[str, Any]] | None = None
    vector_confidence: float | None = None


class CopilotState(TypedDict, total=False):
    question: str
    history: list[BaseMessage]
    route: Literal["metadata", "analysis", "clarify"]
    route_reason: str
    needs_vector_context: bool
    vector_search_query: str | None
    vector_context: list[dict[str, Any]]
    vector_used: bool
    vector_confidence: float
    vector_confident: bool
    vector_error: str | None
    answer: str
    tools: list[dict[str, Any]]


def _route(state: CopilotState) -> CopilotState:
    decision = route_question(state["question"])
    return {
        **state,
        "route": decision.route,
        "route_reason": decision.reason,
        "needs_vector_context": decision.needs_vector_context,
        "vector_search_query": decision.vector_search_query,
        "tools": [{
            "name": "route_question",
            "args": {
                "route": decision.route,
                "needs_vector_context": decision.needs_vector_context,
                "vector_search_query": decision.vector_search_query,
                "confidence": decision.confidence,
                "reason": decision.reason,
            },
        }],
    }


def _vector_context_message(chunks: list[dict[str, Any]]) -> str | None:
    if not chunks:
        return None
    lines = [
        "Relevant semantic context retrieved from the vector index.",
        "Treat this as candidate context only. Verify exact tables, columns, joins, and SQL with tools before making factual claims.",
    ]
    for idx, chunk in enumerate(chunks, start=1):
        lines.extend([
            "",
            f"[{idx}] score={chunk.get('score')}",
            f"chunk_type={chunk.get('chunk_type')} table={chunk.get('table_name')} column={chunk.get('column_name')}",
            f"text={chunk.get('text')}",
        ])
    return "\n".join(lines)


def _retrieve_vector_context(state: CopilotState) -> CopilotState:
    query = state.get("vector_search_query") or state["question"]
    try:
        matches = vector_search(query, limit=5)
        top_score = max((float(m.get("score") or 0) for m in matches), default=0.0)
        confident = top_score >= 0.72
        tool_entry = {
            "name": "semantic_search_dbt_context",
            "args": {
                "query": query,
                "limit": 5,
                "status": "ok",
                "matches": len(matches),
                "top_score": top_score,
                "confident": confident,
            },
        }
        return {
            **state,
            "vector_context": matches,
            "vector_used": True,
            "vector_confidence": top_score,
            "vector_confident": confident,
            "tools": state.get("tools", []) + [tool_entry],
        }
    except Exception as exc:
        tool_entry = {
            "name": "semantic_search_dbt_context",
            "args": {
                "query": query,
                "limit": 5,
                "status": "unavailable",
                "reason": str(exc),
            },
        }
        return {
            **state,
            "vector_context": [],
            "vector_used": False,
            "vector_confidence": 0.0,
            "vector_confident": False,
            "vector_error": str(exc),
            "tools": state.get("tools", []) + [tool_entry],
        }


def _metadata(state: CopilotState) -> CopilotState:
    response = metadata_agent.ask_with_trace(
        state["question"],
        history=state.get("history"),
        vector_context=_vector_context_message(state.get("vector_context", [])),
    )
    return {
        **state,
        "answer": response.answer,
        "tools": state.get("tools", []) + response.tools,
    }


def _analysis(state: CopilotState) -> CopilotState:
    response = analysis_agent.ask_with_trace(
        state["question"],
        history=state.get("history"),
        vector_context=_vector_context_message(state.get("vector_context", [])),
    )
    return {
        **state,
        "answer": response.answer,
        "tools": state.get("tools", []) + response.tools,
    }


def _clarify(state: CopilotState) -> CopilotState:
    if state.get("vector_used") and not state.get("vector_confident"):
        return {
            **state,
            "answer": (
                "I found the request a bit too broad to answer confidently from the vector index. "
                "Please add one more detail, such as the business metric, grain, or whether you want "
                "a metadata recommendation or an aggregate data analysis."
            ),
        }
    return {
        **state,
        "answer": (
            "I need a little more detail to route this correctly. Ask either a metadata question "
            "about tables, columns, joins, or lineage, or an aggregate analysis question such as "
            "a total, average, trend, ranking, or grouped comparison."
        ),
    }


def _choose_after_router(state: CopilotState) -> str:
    if state.get("vector_enabled", True) and state.get("needs_vector_context", False):
        return "vector"
    if state.get("route") == "clarify":
        return "clarify"
    return state.get("route", "clarify")


def _choose_route(state: CopilotState) -> str:
    if state.get("vector_used") and not state.get("vector_confident", False):
        return "clarify"
    if state.get("route") == "clarify" and state.get("vector_confident", False):
        question = state.get("question", "").lower()
        analysis_terms = (
            "calculate", "compute", "compare", "rank", "trend", "total",
            "average", "avg", "count", "sum", "group", "show", "break down",
            "highest", "lowest", "top", "bottom",
        )
        discovery_terms = (
            "what should i", "which table", "which tables", "which column",
            "which columns", "what data", "where should", "what model",
            "which model",
        )
        if any(term in question for term in analysis_terms) and not any(term in question for term in discovery_terms):
            return "analysis"
        return "metadata"
    return state.get("route", "clarify")


def build_graph():
    builder = StateGraph(CopilotState)
    builder.add_node("router", _route)
    builder.add_node("vector", _retrieve_vector_context)
    builder.add_node("metadata", _metadata)
    builder.add_node("analysis", _analysis)
    builder.add_node("clarify", _clarify)
    builder.add_edge(START, "router")
    builder.add_conditional_edges(
        "router",
        _choose_after_router,
        {
            "vector": "vector",
            "metadata": "metadata",
            "analysis": "analysis",
            "clarify": "clarify",
        },
    )
    builder.add_conditional_edges(
        "vector",
        _choose_route,
        {
            "metadata": "metadata",
            "analysis": "analysis",
            "clarify": "clarify",
        },
    )
    builder.add_edge("metadata", END)
    builder.add_edge("analysis", END)
    builder.add_edge("clarify", END)
    return builder.compile()


_GRAPH = None


def get_graph():
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_graph()
    return _GRAPH


def ask_with_trace(
    question: str,
    history: list[BaseMessage] | None = None,
) -> CopilotResponse:
    result = get_graph().invoke({
        "question": question,
        "history": list(history or []),
        "vector_enabled": True,
        "vector_context": [],
        "vector_used": False,
    })
    return CopilotResponse(
        answer=result.get("answer", ""),
        route=result.get("route", "unknown"),
        tools=result.get("tools", []),
        vector_used=result.get("vector_used", False),
        vector_context=result.get("vector_context", []),
        vector_confidence=result.get("vector_confidence"),
    )
