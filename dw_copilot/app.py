"""Streamlit chat UI for the dbt DW Copilot."""
from __future__ import annotations

import importlib
import json
import re
from typing import Any

import streamlit as st
from langchain_core.messages import AIMessage, HumanMessage

import config
import chat.graph as copilot_graph
from chat.metadata.graph_client import read_query

config = importlib.reload(config)
copilot_graph = importlib.reload(copilot_graph)

_SQL_TABLE_RE = re.compile(r"\b(?:from|join)\s+\"?([A-Za-z_][A-Za-z0-9_]*)\"?", re.IGNORECASE)


def _walk(value: Any):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def _json_output(tool_call: dict[str, Any]) -> Any:
    if tool_call.get("output_json") is not None:
        return tool_call["output_json"]
    text = tool_call.get("output_text")
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:
        return None


def _extract_tables(tools: list[dict[str, Any]], vector_context: list[dict[str, Any]] | None = None) -> list[str]:
    tables: set[str] = set()
    key_names = {
        "table", "table_name", "from_table", "to_table", "target_table",
        "physical_table", "source_table",
    }

    for tool_call in tools:
        for obj in _walk(tool_call.get("args", {})):
            for key, value in obj.items():
                if key in key_names and isinstance(value, str):
                    tables.add(value)
                if key == "sql" and isinstance(value, str):
                    tables.update(_SQL_TABLE_RE.findall(value))

        output = _json_output(tool_call)
        for obj in _walk(output):
            for key, value in obj.items():
                if key in key_names and isinstance(value, str):
                    tables.add(value)
                if key in {"sql", "rewritten_sql"} and isinstance(value, str):
                    tables.update(_SQL_TABLE_RE.findall(value))

    for chunk in vector_context or []:
        table = chunk.get("table_name")
        if table:
            tables.add(table)

    return sorted(t for t in tables if t)


def _analysis_result(tools: list[dict[str, Any]]) -> dict[str, Any] | None:
    for tool_call in reversed(tools):
        if tool_call.get("name") != "run_aggregate_duckdb_query":
            continue
        output = _json_output(tool_call)
        if isinstance(output, dict) and output.get("status") == "ok":
            return output
    return None


def _workflow_label(route: str | None, vector_used: bool | None, tools: list[dict[str, Any]]) -> str:
    parts = ["Router"]
    if vector_used:
        parts.append("Vector RAG")
    if route == "analysis":
        parts.extend(["Analysis Agent", "DuckDB"])
    elif route == "metadata":
        parts.extend(["Metadata Agent", "Neo4j"])
    elif route == "clarify":
        parts.append("Clarify")
    elif route:
        parts.append(route)
    return " -> ".join(parts)


def _compact(value: Any, max_len: int = 120) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        text = json.dumps(value, default=str)
    else:
        text = str(value)
    text = " ".join(text.split())
    return text if len(text) <= max_len else text[: max_len - 3] + "..."


def _tool_summary(tool_call: dict[str, Any]) -> str:
    name = tool_call.get("name") or "tool"
    args = tool_call.get("args") or {}
    output = _json_output(tool_call)

    if name == "route_question":
        return (
            f"route={args.get('route')}; "
            f"vector_needed={args.get('needs_vector_context')}; "
            f"confidence={args.get('confidence')}"
        )

    if name == "semantic_search_dbt_context":
        status = args.get("status", "used")
        score = args.get("top_score")
        score_text = f"; top_score={score:.3f}" if isinstance(score, (float, int)) else ""
        return f"{status}; matches={args.get('matches', '')}{score_text}"

    if name == "run_aggregate_duckdb_query":
        if isinstance(output, dict):
            if output.get("status") == "ok":
                return f"executed SQL; rows={output.get('row_count')}; columns={', '.join(output.get('columns') or [])}"
            return f"SQL error: {_compact(output.get('error'), 160)}"
        return "executed aggregate query"

    if name == "get_duckdb_table_schema":
        return f"schema for `{args.get('table_name')}`"

    if name == "get_distinct_values":
        return f"distinct values for `{args.get('table_name')}.{args.get('column_name')}`"

    if name == "get_duckdb_catalog":
        return "read DuckDB table/column catalog"

    if name == "list_duckdb_tables":
        return "listed physical DuckDB tables"

    if name == "get_tables_by_layer":
        return f"listed tables in `{args.get('layer')}` layer"

    if name == "get_table_profile":
        return f"profile for `{args.get('table_name')}`"

    if name == "get_column_profile":
        return f"profile for `{args.get('table_name')}.{args.get('column_name')}`"

    if name == "get_table_relationships":
        return f"relationships for `{args.get('table_name')}`"

    if name == "get_join_path":
        return f"join path `{args.get('from_table')}` -> `{args.get('to_table')}`"

    if name == "search_models":
        return f"searched metadata for `{args.get('query')}`"

    return _compact(args)


def _render_workflow_details(
    *,
    route: str | None,
    vector_used: bool | None,
    vector_confidence: float | None,
    tools: list[dict[str, Any]],
) -> None:
    with st.expander("Workflow details", expanded=False):
        st.caption(_workflow_label(route, vector_used, tools))
        cols = st.columns(3)
        cols[0].metric("Route", route or "unknown")
        cols[1].metric("Vector RAG", "used" if vector_used else "not used")
        cols[2].metric(
            "Vector confidence",
            f"{vector_confidence:.3f}" if vector_confidence is not None else "n/a",
        )

        if tools:
            rows = [
                {
                    "Step": idx,
                    "Tool": tool_call.get("name") or "tool",
                    "Summary": _tool_summary(tool_call),
                }
                for idx, tool_call in enumerate(tools, start=1)
            ]
            st.dataframe(rows, hide_index=True, use_container_width=True)

            with st.expander("Raw tool trace", expanded=False):
                st.json(tools)


def _render_assistant_response(
    content: str,
    *,
    route: str | None,
    tools: list[dict[str, Any]],
    vector_used: bool | None,
    vector_confidence: float | None,
    vector_context: list[dict[str, Any]] | None,
) -> None:
    st.caption(_workflow_label(route, vector_used, tools))

    tables = _extract_tables(tools, vector_context)
    if tables:
        st.caption("Tables referenced: " + ", ".join(f"`{t}`" for t in tables))

    if vector_used is not None:
        if vector_confidence is not None:
            st.caption(f"Vector RAG: {'used' if vector_used else 'not used'} | confidence {vector_confidence:.3f}")
        else:
            st.caption(f"Vector RAG: {'used' if vector_used else 'not used'}")

    st.markdown(content)

    result = _analysis_result(tools)
    if result:
        rows = result.get("rows") or []
        if rows:
            st.dataframe(rows, use_container_width=True)

    if result and result.get("sql"):
        st.markdown("**SQL Query**")
        st.code(result["sql"], language="sql")

    _render_workflow_details(
        route=route,
        vector_used=vector_used,
        vector_confidence=vector_confidence,
        tools=tools,
    )


@st.cache_data(ttl=60)
def _load_layer_tables() -> list[dict[str, Any]]:
    rows = read_query(
        """
        MATCH (l:Layer)<-[:IN_LAYER]-(t:Table)
        WITH l, t
        ORDER BY t.subtype, t.name
        WITH l, collect({
            name: t.name,
            subtype: t.subtype,
            materialization: t.materialization,
            grain: t.grain,
            purpose: t.purpose,
            description: t.description
        }) AS tables
        RETURN {
            name: l.name,
            description: l.description,
            tables: tables,
            count: size(tables)
        } AS layer
        ORDER BY
            CASE l.name
                WHEN 'staging' THEN 1
                WHEN 'marts' THEN 2
                WHEN 'reporting' THEN 3
                ELSE 9
            END,
            l.name
        """
    )
    return [row["layer"] for row in rows]


def _render_model_browser() -> None:
    st.subheader("Data Warehouse Layers")
    st.caption("Browse the dbt model layers and the tables registered in Neo4j.")

    try:
        layers = _load_layer_tables()
    except Exception as exc:
        st.error(f"Unable to load model layers from Neo4j: {exc}")
        return

    if not layers:
        st.info("No layers found in Neo4j.")
        return

    for layer in layers:
        title = f"{layer['name']} ({layer['count']} tables)"
        with st.expander(title, expanded=layer["name"] == "reporting"):
            if layer.get("description"):
                st.caption(layer["description"])

            for table in layer.get("tables", []):
                st.markdown(f"**`{table['name']}`**")
                meta = []
                if table.get("subtype"):
                    meta.append(table["subtype"])
                if table.get("materialization"):
                    meta.append(f"materialized: {table['materialization']}")
                if meta:
                    st.caption(" | ".join(meta))
                if table.get("grain"):
                    st.caption(f"Grain: {table['grain']}")
                if table.get("purpose"):
                    st.write(table["purpose"])
                elif table.get("description"):
                    st.write(table["description"])
                st.divider()


st.set_page_config(page_title="Banking Data Warehouse Copilot", layout="wide")

st.title("Banking Data Warehouse Copilot")

model_tab, chat_tab = st.tabs(["Model Layers", "Chat"])

with model_tab:
    _render_model_browser()

if "messages" not in st.session_state:
    st.session_state.messages = []
if "tool_traces" not in st.session_state:
    st.session_state.tool_traces = {}
if "route_traces" not in st.session_state:
    st.session_state.route_traces = {}
if "vector_traces" not in st.session_state:
    st.session_state.vector_traces = {}
if "vector_confidence_traces" not in st.session_state:
    st.session_state.vector_confidence_traces = {}
if "vector_context_traces" not in st.session_state:
    st.session_state.vector_context_traces = {}

with chat_tab:
    chat_history = st.container()
    prompt = st.chat_input("Ask about a dbt table, column, join, or model dependency")

    with chat_history:
        for idx, message in enumerate(st.session_state.messages):
            role = "assistant" if isinstance(message, AIMessage) else "user"
            with st.chat_message(role):
                if role == "assistant":
                    route = st.session_state.route_traces.get(idx)
                    tools = st.session_state.tool_traces.get(idx, [])
                    vector_used = st.session_state.vector_traces.get(idx)
                    vector_confidence = st.session_state.vector_confidence_traces.get(idx)
                    vector_context = st.session_state.vector_context_traces.get(idx, [])
                    _render_assistant_response(
                        message.content,
                        route=route,
                        tools=tools,
                        vector_used=vector_used,
                        vector_confidence=vector_confidence,
                        vector_context=vector_context,
                    )
                else:
                    st.markdown(message.content)

    if prompt:
        user_message = HumanMessage(content=prompt)
        st.session_state.messages.append(user_message)
        with chat_history:
            with st.chat_message("user"):
                st.markdown(prompt)

            with st.chat_message("assistant"):
                with st.spinner("Querying the warehouse knowledge graph..."):
                    try:
                        response = copilot_graph.ask_with_trace(
                            prompt,
                            history=st.session_state.messages[:-1],
                        )
                        answer = response.answer
                        tools = response.tools
                        route = response.route
                        vector_used = response.vector_used
                        vector_confidence = response.vector_confidence
                        vector_context = response.vector_context or []
                    except RuntimeError as exc:
                        answer = str(exc)
                        tools = []
                        route = "error"
                        vector_used = False
                        vector_confidence = None
                        vector_context = []
                _render_assistant_response(
                    answer,
                    route=route,
                    tools=tools,
                    vector_used=vector_used,
                    vector_confidence=vector_confidence,
                    vector_context=vector_context,
                )

        assistant_index = len(st.session_state.messages)
        st.session_state.messages.append(AIMessage(content=answer))
        st.session_state.tool_traces[assistant_index] = tools
        st.session_state.route_traces[assistant_index] = route
        st.session_state.vector_traces[assistant_index] = vector_used
        st.session_state.vector_confidence_traces[assistant_index] = vector_confidence
        st.session_state.vector_context_traces[assistant_index] = vector_context
