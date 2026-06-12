"""Shared chat response and trace helpers."""
from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any

from langchain_core.messages import BaseMessage


@dataclass(frozen=True)
class AgentResponse:
    answer: str
    tools: list[dict[str, Any]]


def tool_trace(messages: list[BaseMessage]) -> list[dict[str, Any]]:
    tools: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    for message in messages:
        for call in getattr(message, "tool_calls", []) or []:
            trace = {
                "id": call.get("id"),
                "name": call.get("name"),
                "args": call.get("args") or {},
            }
            tools.append(trace)
            if trace["id"]:
                by_id[trace["id"]] = trace

        tool_call_id = getattr(message, "tool_call_id", None)
        if tool_call_id:
            trace = by_id.get(tool_call_id)
            if trace is None:
                trace = {
                    "id": tool_call_id,
                    "name": getattr(message, "name", None),
                    "args": {},
                }
                tools.append(trace)
            content = getattr(message, "content", "")
            trace["output_text"] = content
            try:
                trace["output_json"] = json.loads(content)
            except Exception:
                trace["output_json"] = None
    return tools
