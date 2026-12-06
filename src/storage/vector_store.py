import hashlib
from pathlib import Path
from typing import cast
import chromadb
from chromadb.api.types import Metadata, PyEmbedding, Where


def collection_name_for_model(embed_model: str) -> str:
    digest = hashlib.sha256(embed_model.strip().encode("utf-8")).hexdigest()[:16]
    return f"rag_{digest}"


class VectorStore:
    def __init__(
        self, persist_dir: str | Path, collection_name: str = "study_rag"
    ) -> None:
        self.client = chromadb.PersistentClient(path=str(persist_dir))
        self.collection = self.client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    def upsert_file_chunks(
        self,
        file_path: str | Path,
        chunks: list[dict],
        embeddings: list[list[float]],
        batch_size: int = 500,
    ) -> None:
        if not chunks:
            return

        resolved_path = str(Path(file_path).resolve())
        ids = [
            hashlib.sha256(f"{resolved_path}::{idx}".encode("utf-8")).hexdigest()
            for idx in range(len(chunks))
        ]
        documents = [c["text"] for c in chunks]
        metadatas = [c["metadata"] for c in chunks]

        for i in range(0, len(chunks), batch_size):
            self.collection.upsert(
                ids=ids[i : i + batch_size],
                documents=documents[i : i + batch_size],
                embeddings=cast(list[PyEmbedding], embeddings[i : i + batch_size]),
                metadatas=cast(list[Metadata], metadatas[i : i + batch_size]),
            )

    def delete_by_file(self, file_path: str | Path) -> None:
        resolved_path = str(Path(file_path).resolve())
        self.collection.delete(where=cast(Where, {"file_path": resolved_path}))

    def search(
        self,
        query_embedding: list[float],
        allowed_folders: list[str],
        file_type: str | None = None,
        top_k: int = 20,
    ) -> list[dict]:
        total = self.collection.count()
        if total == 0 or not allowed_folders:
            return []

        if file_type:
            where_filter = cast(
                Where,
                {
                    "$and": [
                        {"folder_id": {"$in": allowed_folders}},
                        {"file_type": file_type},
                    ]
                },
            )
        else:
            where_filter = cast(Where, {"folder_id": {"$in": allowed_folders}})

        result = self.collection.query(
            query_embeddings=cast(list[PyEmbedding], [query_embedding]),
            n_results=min(top_k, total),
            where=where_filter,
            include=["documents", "metadatas", "distances"],
        )

        raw_docs = result.get("documents")
        raw_metas = result.get("metadatas")
        raw_dists = result.get("distances")
        if not raw_docs or not raw_metas or not raw_dists:
            return []

        return [
            {"text": doc, "metadata": meta, "distance": dist}
            for doc, meta, dist in zip(raw_docs[0], raw_metas[0], raw_dists[0])
        ]

    def get_file_chunks(
        self,
        allowed_folders: list[str],
        source: str | None = None,
        file_path: str | Path | None = None,
    ) -> list[dict]:
        if self.collection.count() == 0 or not allowed_folders:
            return []

        if file_path is not None:
            resolved_path = str(Path(file_path).resolve())
            where_filter = cast(
                Where,
                {
                    "$and": [
                        {"folder_id": {"$in": allowed_folders}},
                        {"file_path": resolved_path},
                    ]
                },
            )
        elif source is not None:
            where_filter = cast(
                Where,
                {
                    "$and": [
                        {"folder_id": {"$in": allowed_folders}},
                        {"source": source},
                    ]
                },
            )
        else:
            return []

        result = self.collection.get(
            where=where_filter,
            include=["documents", "metadatas"],
        )

        raw_docs = result.get("documents")
        raw_metas = result.get("metadatas")
        if not raw_docs or not raw_metas:
            return []

        items = [
            {"text": doc, "metadata": meta, "distance": 0.0}
            for doc, meta in zip(raw_docs, raw_metas)
        ]

        def _chunk_order(item: dict) -> int:
            val = item["metadata"].get("chunk_index", 0)
            return int(val) if isinstance(val, (int, float, str)) else 0

        return sorted(items, key=_chunk_order)