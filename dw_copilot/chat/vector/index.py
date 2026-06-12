"""CLI for building and searching the Neo4j vector RAG index."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .chunks import DEFAULT_GRAPH_JSON, build_vector_chunks
from .store import index_chunks, vector_search


def main() -> int:
    parser = argparse.ArgumentParser(description="Build/search Neo4j vector RAG chunks.")
    parser.add_argument("--graph-json", default=str(DEFAULT_GRAPH_JSON))
    parser.add_argument("--dry-run", action="store_true", help="Build chunks but do not embed or write Neo4j.")
    parser.add_argument("--index", action="store_true", help="Embed chunks with Nebius and store in Neo4j.")
    parser.add_argument("--rebuild", action="store_true", help="Delete existing DocumentChunk nodes before indexing.")
    parser.add_argument("--limit", type=int, default=None, help="Limit chunks for test indexing.")
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--query", default=None, help="Search the existing vector index.")
    parser.add_argument("--search-limit", type=int, default=5)
    args = parser.parse_args()

    if args.query:
        print(json.dumps(vector_search(args.query, limit=args.search_limit), indent=2, default=str))
        return 0

    chunks = build_vector_chunks(Path(args.graph_json))
    if args.limit is not None:
        chunks = chunks[:args.limit]

    summary = {
        "chunks": len(chunks),
        "by_type": {},
        "sample": [c.to_neo4j_props() for c in chunks[:3]],
    }
    for chunk in chunks:
        summary["by_type"][chunk.chunk_type] = summary["by_type"].get(chunk.chunk_type, 0) + 1
    print(json.dumps(summary, indent=2, default=str))

    if args.dry_run or not args.index:
        return 0

    result = index_chunks(chunks, batch_size=args.batch_size, rebuild=args.rebuild)
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
