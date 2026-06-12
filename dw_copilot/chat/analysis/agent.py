"""LangChain agent for aggregate DuckDB analysis."""
from __future__ import annotations

from functools import lru_cache
import importlib

from langchain.agents import create_agent
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

import config

config = importlib.reload(config)

from chat.common import AgentResponse, tool_trace

from .prompts import ANALYSIS_SYSTEM_PROMPT
from .tools import DUCKDB_TOOLS


@lru_cache(maxsize=1)
def get_analysis_llm() -> ChatOpenAI:
    if not config.OPENAI_API_KEY:
        raise RuntimeError(
            "OPENAI_API_KEY is not configured. Add it to .env before using the analysis agent."
        )
    return ChatOpenAI(model=config.OPENAI_MODEL, temperature=0)


@lru_cache(maxsize=1)
def get_analysis_agent():
    return create_agent(
        model=get_analysis_llm(),
        tools=DUCKDB_TOOLS,
        system_prompt=ANALYSIS_SYSTEM_PROMPT,
    )


def ask_with_trace(
    question: str,
    history: list[BaseMessage] | None = None,
    vector_context: str | None = None,
) -> AgentResponse:
    messages = list(history or [])
    if vector_context:
        messages.append(SystemMessage(content=vector_context))
    messages.append(HumanMessage(content=question))
    result = get_analysis_agent().invoke({"messages": messages})
    final = result["messages"][-1]
    return AgentResponse(
        answer=str(final.content),
        tools=tool_trace(result["messages"]),
    )
