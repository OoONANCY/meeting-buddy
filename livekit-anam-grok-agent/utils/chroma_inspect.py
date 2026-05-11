#!/usr/bin/env python3
"""Inspect the local Chroma knowledge-base store with simple commands."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from utils.kb_ingest import KnowledgeBase


DEFAULT_COLLECTION = "meeting-agent-kb"
DEFAULT_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"


def build_kb(args: argparse.Namespace) -> KnowledgeBase:
    return KnowledgeBase(
        kb_dir=Path(args.kb_dir),
        persist_dir=Path(args.persist_dir),
        collection_name=args.collection_name,
        embedding_model=args.embedding_model,
    )


def get_all_rows(kb: KnowledgeBase) -> dict:
    collection = kb._get_collection()
    return collection.get(include=["documents", "metadatas"])


def command_stats(args: argparse.Namespace) -> int:
    kb = build_kb(args)
    collection = kb._get_collection()
    rows = get_all_rows(kb)
    metadatas = rows.get("metadatas", [])
    documents = rows.get("documents", [])

    per_source = Counter(metadata.get("source", "unknown") for metadata in metadatas)
    print(f"collection: {args.collection_name}")
    print(f"persist_dir: {Path(args.persist_dir).resolve()}")
    print(f"kb_dir: {Path(args.kb_dir).resolve()}")
    print(f"total_chunks: {collection.count()}")
    print(f"unique_sources: {len(per_source)}")
    print(f"nonempty_documents: {sum(1 for doc in documents if doc and doc.strip())}")
    print()
    print("chunks_per_source:")
    for source, count in per_source.most_common():
        print(f"  {count:>4}  {source}")
    return 0


def command_list(args: argparse.Namespace) -> int:
    kb = build_kb(args)
    rows = get_all_rows(kb)
    ids = rows.get("ids", [])
    metadatas = rows.get("metadatas", [])
    documents = rows.get("documents", [])

    shown = 0
    for index, (doc_id, metadata, document) in enumerate(zip(ids, metadatas, documents), start=1):
        source = metadata.get("source", "unknown")
        if args.source and source != args.source:
            continue

        text = (document or "").strip()
        preview = text[: args.preview_chars]
        print(f"--- chunk {index} ---")
        print(f"id: {doc_id}")
        print(f"source: {source}")
        print(f"metadata: {json.dumps(metadata, ensure_ascii=False)}")
        print("text:")
        print(preview)
        print()

        shown += 1
        if args.limit and shown >= args.limit:
            break

    if shown == 0:
        print("No chunks matched the filter.")
    return 0


def command_search(args: argparse.Namespace) -> int:
    kb = build_kb(args)
    results = kb.search(args.query, limit=args.limit)
    if not results:
        print("No search results.")
        return 0

    for index, result in enumerate(results, start=1):
        print(f"--- result {index} ---")
        print(f"score: {result.score:.6f}")
        print(f"metadata: {json.dumps(result.metadata, ensure_ascii=False)}")
        print("text:")
        print(result.text[: args.preview_chars])
        print()
    return 0


def command_sources(args: argparse.Namespace) -> int:
    kb = build_kb(args)
    rows = get_all_rows(kb)
    per_source = Counter(metadata.get("source", "unknown") for metadata in rows.get("metadatas", []))
    for source, count in per_source.most_common():
        print(f"{count:>4}  {source}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Inspect a local Chroma knowledge-base store.")
    parser.add_argument("--kb-dir", default="knowledge_base")
    parser.add_argument("--persist-dir", default=".chroma")
    parser.add_argument("--collection-name", default=DEFAULT_COLLECTION)
    parser.add_argument("--embedding-model", default=DEFAULT_EMBEDDING_MODEL)

    subparsers = parser.add_subparsers(dest="command", required=True)

    stats_parser = subparsers.add_parser("stats", help="Show collection stats and chunk counts by source.")
    stats_parser.set_defaults(func=command_stats)

    sources_parser = subparsers.add_parser("sources", help="List sources present in the collection.")
    sources_parser.set_defaults(func=command_sources)

    list_parser = subparsers.add_parser("list", help="List stored chunks.")
    list_parser.add_argument("--source", help="Only show chunks from one exact source path.")
    list_parser.add_argument("--limit", type=int, default=10, help="Maximum chunks to print. Use 0 for all.")
    list_parser.add_argument("--preview-chars", type=int, default=1000)
    list_parser.set_defaults(func=command_list)

    search_parser = subparsers.add_parser("search", help="Run semantic search against the collection.")
    search_parser.add_argument("query")
    search_parser.add_argument("--limit", type=int, default=5)
    search_parser.add_argument("--preview-chars", type=int, default=1200)
    search_parser.set_defaults(func=command_search)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
