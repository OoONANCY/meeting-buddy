#!/usr/bin/env python3
"""Ingest local files into Chroma for semantic retrieval."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable

import chromadb
from chromadb.api.models.Collection import Collection
from pypdf import PdfReader
from sentence_transformers import SentenceTransformer


SUPPORTED_SUFFIXES = {".md", ".txt", ".pdf"}


@dataclass(slots=True)
class SearchHit:
    text: str
    metadata: dict
    score: float


@dataclass(slots=True)
class DocumentChunk:
    chunk_id: str
    text: str
    metadata: dict


class KnowledgeBase:
    def __init__(
        self,
        kb_dir: Path,
        persist_dir: Path,
        collection_name: str,
        embedding_model: str,
        chunk_size: int = 1200,
        chunk_overlap: int = 200,
    ) -> None:
        self.kb_dir = Path(kb_dir)
        self.persist_dir = Path(persist_dir)
        self.collection_name = collection_name
        self.embedding_model_name = embedding_model
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self._embedder: SentenceTransformer | None = None
        self._client: chromadb.PersistentClient | None = None
        self._collection: Collection | None = None
        self._manifest_path = self.persist_dir / f"{self.collection_name}.manifest.json"

    def ingest_if_needed(self) -> None:
        if self._is_index_current():
            return
        self.ingest(force=True)

    def ingest(self, force: bool = False) -> None:
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        client = self._get_client()
        if force:
            try:
                client.delete_collection(self.collection_name)
            except Exception:
                pass
            self._collection = None

        collection = self._get_collection()
        chunks = list(self.iter_document_chunks())
        if not chunks:
            return

        embeddings = self._embed([chunk.text for chunk in chunks])
        collection.upsert(
            ids=[chunk.chunk_id for chunk in chunks],
            documents=[chunk.text for chunk in chunks],
            metadatas=[chunk.metadata for chunk in chunks],
            embeddings=embeddings,
        )
        self._write_manifest(chunks)

    def search(self, query: str, limit: int = 4) -> list[SearchHit]:
        collection = self._get_collection()
        if collection.count() == 0:
            self.ingest(force=True)
        if collection.count() == 0:
            return []

        query_embedding = self._embed([query])[0]
        result = collection.query(
            query_embeddings=[query_embedding],
            n_results=limit,
            include=["documents", "metadatas", "distances"],
        )

        documents = result.get("documents", [[]])[0]
        metadatas = result.get("metadatas", [[]])[0]
        distances = result.get("distances", [[]])[0]

        hits: list[SearchHit] = []
        for text, metadata, distance in zip(documents, metadatas, distances):
            hits.append(SearchHit(text=text, metadata=metadata or {}, score=1 - float(distance or 0)))
        return hits

    def build_static_context(self, max_chars: int = 7000) -> str:
        blocks: list[str] = []
        total = 0
        for chunk in self.iter_document_chunks():
            block = f"[{chunk.metadata['source']}]\n{chunk.text.strip()}\n"
            if total + len(block) > max_chars:
                break
            blocks.append(block)
            total += len(block)
        return "\n".join(blocks).strip()

    def iter_document_chunks(self) -> Iterable[DocumentChunk]:
        if not self.kb_dir.exists():
            return []

        chunks: list[DocumentChunk] = []
        for path in sorted(self.kb_dir.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in SUPPORTED_SUFFIXES:
                continue
            text = self._read_document(path)
            if not text:
                continue
            for index, chunk_text in enumerate(self._chunk_text(text)):
                chunk_id = hashlib.sha1(f"{path}:{index}:{chunk_text}".encode("utf-8")).hexdigest()
                metadata = self._build_metadata(path, index)
                chunks.append(DocumentChunk(chunk_id=chunk_id, text=chunk_text, metadata=metadata))
        return chunks

    def _get_client(self) -> chromadb.PersistentClient:
        if self._client is None:
            self._client = chromadb.PersistentClient(path=str(self.persist_dir))
        return self._client

    def _is_index_current(self) -> bool:
        collection = self._get_collection()
        if collection.count() == 0 or not self._manifest_path.exists():
            return False

        try:
            manifest = json.loads(self._manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False

        current_signature = self._source_signature()
        return manifest.get("source_signature") == current_signature

    def _write_manifest(self, chunks: list[DocumentChunk]) -> None:
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "collection_name": self.collection_name,
            "source_signature": self._source_signature(),
            "chunk_count": len(chunks),
            "updated_at": datetime.utcnow().isoformat(),
        }
        self._manifest_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _source_signature(self) -> str:
        parts: list[str] = []
        if not self.kb_dir.exists():
            return "missing"

        for path in sorted(self.kb_dir.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in SUPPORTED_SUFFIXES:
                continue
            stats = path.stat()
            parts.append(
                "|".join(
                    [
                        path.relative_to(self.kb_dir).as_posix(),
                        str(int(stats.st_mtime)),
                        str(stats.st_size),
                    ]
                )
            )

        return hashlib.sha1("\n".join(parts).encode("utf-8")).hexdigest()

    def _get_collection(self) -> Collection:
        if self._collection is None:
            self._collection = self._get_client().get_or_create_collection(
                name=self.collection_name,
                metadata={"hnsw:space": "cosine"},
            )
        return self._collection

    def _get_embedder(self) -> SentenceTransformer:
        if self._embedder is None:
            self._embedder = SentenceTransformer(self.embedding_model_name)
        return self._embedder

    def _embed(self, texts: list[str]) -> list[list[float]]:
        vectors = self._get_embedder().encode(texts, normalize_embeddings=True)
        return [vector.tolist() for vector in vectors]

    def _read_document(self, path: Path) -> str:
        if path.suffix.lower() == ".pdf":
            return self._read_pdf(path)
        return path.read_text(encoding="utf-8", errors="ignore").strip()

    def _read_pdf(self, path: Path) -> str:
        reader = PdfReader(str(path))
        pages = []
        for page in reader.pages:
            pages.append((page.extract_text() or "").strip())
        return "\n\n".join(page for page in pages if page)

    def _chunk_text(self, text: str) -> list[str]:
        cleaned = re.sub(r"\n{3,}", "\n\n", text).strip()
        if len(cleaned) <= self.chunk_size:
            return [cleaned]

        chunks: list[str] = []
        start = 0
        while start < len(cleaned):
            end = min(start + self.chunk_size, len(cleaned))
            chunks.append(cleaned[start:end].strip())
            if end >= len(cleaned):
                break
            start = max(0, end - self.chunk_overlap)
        return chunks

    def _build_metadata(self, path: Path, chunk_index: int) -> dict:
        relative_path = path.relative_to(self.kb_dir).as_posix()
        stats = path.stat()
        guessed_date_match = re.search(r"(20\d{2}[-_]\d{2}[-_]\d{2})", relative_path)
        guessed_date = guessed_date_match.group(1).replace("_", "-") if guessed_date_match else "unknown"

        participants = []
        for token in re.split(r"[^A-Za-z]+", path.stem):
            if token and token[0].isupper():
                participants.append(token)

        return {
            "source": relative_path,
            "chunk_index": chunk_index,
            "suffix": path.suffix.lower(),
            "modified_at": datetime.fromtimestamp(stats.st_mtime).isoformat(),
            "guessed_date": guessed_date,
            "participants": ", ".join(participants) or "unknown",
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest a knowledge base into Chroma.")
    parser.add_argument("--kb-dir", default="knowledge_base")
    parser.add_argument("--persist-dir", default=".chroma")
    parser.add_argument("--collection-name", default="meeting-agent-kb")
    parser.add_argument("--embedding-model", default="sentence-transformers/all-MiniLM-L6-v2")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    kb = KnowledgeBase(
        kb_dir=Path(args.kb_dir),
        persist_dir=Path(args.persist_dir),
        collection_name=args.collection_name,
        embedding_model=args.embedding_model,
    )
    kb.ingest(force=args.force)
    print(
        f"Ingested knowledge base from {args.kb_dir} into {args.persist_dir} "
        f"collection={args.collection_name}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
