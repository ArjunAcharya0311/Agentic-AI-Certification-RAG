"""Nebius OpenAI-compatible embedding client."""
from __future__ import annotations

from functools import lru_cache
import importlib

from openai import OpenAI

import config

config = importlib.reload(config)


@lru_cache(maxsize=1)
def client() -> OpenAI:
    if not config.NEBIUS_API_KEY:
        raise RuntimeError(
            "NEBIUS_API_KEY is not configured. Add it to .env before embedding chunks."
        )
    return OpenAI(
        api_key=config.NEBIUS_API_KEY,
        base_url=config.NEBIUS_BASE_URL,
    )


def embed_texts(texts: list[str]) -> list[list[float]]:
    response = client().embeddings.create(
        model=config.NEBIUS_EMBEDDING_MODEL,
        input=texts,
    )
    return [item.embedding for item in response.data]


def embed_query(text: str) -> list[float]:
    return embed_texts([text])[0]

