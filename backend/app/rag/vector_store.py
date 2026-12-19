from functools import lru_cache
from typing import Any

import httpx

from app.core.config import Settings, get_settings


class ChromaVectorStore:
    """Chroma HTTP client wrapper; vectors remain in the persistent Compose volume."""

    def __init__(self, settings: Settings) -> None:
        self.base_url = f"http://{settings.CHROMA_HOST}:{settings.CHROMA_PORT}/api/v2/tenants/default_tenant/databases/default_database"
        self.collection_name = settings.CHROMA_COLLECTION
        self._collection_id: str | None = None

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=30)

    async def _get_collection_id(self, client: httpx.AsyncClient) -> str:
        if self._collection_id is None:
            response = await client.post(
                f"{self.base_url}/collections",
                json={
                    "name": self.collection_name,
                    "get_or_create": True,
                    "metadata": {"hnsw:space": "cosine", "schema_version": "1"},
                },
            )
            response.raise_for_status()
            self._collection_id = response.json()["id"]
        return self._collection_id

    async def add_chunks(
        self,
        *,
        ids: list[str],
        texts: list[str],
        embeddings: list[list[float]],
        metadatas: list[dict[str, Any]],
    ) -> None:
        if ids:
            async with self._client() as client:
                collection_id = await self._get_collection_id(client)
                response = await client.post(
                    f"{self.base_url}/collections/{collection_id}/add",
                    json={"ids": ids, "documents": texts, "embeddings": embeddings, "metadatas": metadatas},
                )
                response.raise_for_status()

    async def query(
        self,
        *,
        embedding: list[float],
        user_id: str,
        session_id: str,
        top_k: int,
    ) -> list[dict[str, Any]]:
        async with self._client() as client:
            collection_id = await self._get_collection_id(client)
            response = await client.post(
                f"{self.base_url}/collections/{collection_id}/query",
                json={
                    "query_embeddings": [embedding],
                    "n_results": top_k,
                    "where": {"$and": [{"user_id": user_id}, {"session_id": session_id}]},
                    "include": ["documents", "metadatas", "distances"],
                },
            )
            response.raise_for_status()
            results = response.json()
        rows: list[dict[str, Any]] = []
        for i, metadata in enumerate((results.get("metadatas") or [[]])[0]):
            rows.append({
                "text": (results.get("documents") or [[]])[0][i],
                "metadata": metadata,
                "distance": (results.get("distances") or [[]])[0][i],
            })
        return rows

    async def delete_document(self, *, user_id: str, document_id: str) -> None:
        async with self._client() as client:
            collection_id = await self._get_collection_id(client)
            response = await client.post(
                f"{self.base_url}/collections/{collection_id}/delete",
                json={"where": {"$and": [{"user_id": user_id}, {"document_id": document_id}]}},
            )
            response.raise_for_status()


@lru_cache
def get_vector_store() -> ChromaVectorStore:
    return ChromaVectorStore(get_settings())
