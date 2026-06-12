"""Text-to-Cypher fallback for questions outside deterministic tool coverage."""
from __future__ import annotations

from functools import lru_cache

from langchain_neo4j import GraphCypherQAChain
from langchain_core.prompts import PromptTemplate
from langchain_openai import ChatOpenAI

from config import OPENAI_MODEL

from .graph_client import langchain_graph
from .prompts import FALLBACK_ANSWER_PROMPT, FALLBACK_CYPHER_PROMPT


@lru_cache(maxsize=1)
def get_fallback_chain():
    """Build a guarded GraphCypherQAChain for unusual read-only graph questions."""
    llm = ChatOpenAI(model=OPENAI_MODEL, temperature=0)
    return GraphCypherQAChain.from_llm(
        graph=langchain_graph(),
        cypher_llm=llm,
        qa_llm=llm,
        cypher_prompt=PromptTemplate(
            input_variables=["schema", "question"],
            template=FALLBACK_CYPHER_PROMPT,
        ),
        qa_prompt=PromptTemplate(
            input_variables=["question", "context"],
            template=FALLBACK_ANSWER_PROMPT,
        ),
        validate_cypher=True,
        return_intermediate_steps=True,
        top_k=25,
        allow_dangerous_requests=True,
    )


def ask_with_fallback_cypher(question: str) -> dict:
    """Run the fallback text-to-Cypher chain and return answer plus evidence."""
    return get_fallback_chain().invoke({"query": question})

