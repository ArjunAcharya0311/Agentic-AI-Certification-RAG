"""LangChain agent factory for the Streamlit app."""
from __future__ import annotations

from functools import lru_cache

from langchain.agents import create_agent
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from config import OPENAI_API_KEY, OPENAI_MODEL

from chat.common import AgentResponse, tool_trace

from .prompts import SYSTEM_PROMPT
from .tools import GRAPH_TOOLS


@lru_cache(maxsize=1)
def get_llm() -> ChatOpenAI:
    if not OPENAI_API_KEY:
        raise RuntimeError(
            "OPENAI_API_KEY is not configured. Add it to .env before using the chat agent."
        )
    return ChatOpenAI(model=OPENAI_MODEL, temperature=0)


@lru_cache(maxsize=1)
def get_agent():
    return create_agent(
        model=get_llm(),
        tools=GRAPH_TOOLS,
        system_prompt=SYSTEM_PROMPT,
    )


def ask_with_trace(
    question: str,
    history: list[BaseMessage] | None = None,
    vector_context: str | None = None,
) -> AgentResponse:
    """Ask the graph-aware agent and include the tools it selected."""
    messages = list(history or [])
    if vector_context:
        messages.append(SystemMessage(content=vector_context))
    messages.append(HumanMessage(content=question))
    result = get_agent().invoke({"messages": messages})
    final = result["messages"][-1]
    return AgentResponse(
        answer=str(final.content),
        tools=tool_trace(result["messages"]),
    )


def ask(question: str, history: list[BaseMessage] | None = None) -> str:
    """Ask the graph-aware agent a question and return the final text answer."""
    return ask_with_trace(question, history=history).answer
