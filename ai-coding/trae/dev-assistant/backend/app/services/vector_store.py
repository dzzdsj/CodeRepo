import math
from typing import Any, Protocol

from app.core.config import Settings


class VectorStore(Protocol):
    def upsert(
        self,
        ids: list[str],
        embeddings: list[list[float]],
        documents: list[str],
        metadatas: list[dict[str, Any]],
    ) -> None: ...

    def query(
        self,
        embedding: list[float],
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]: ...

    def delete(self, where: dict[str, Any] | None = None, ids: list[str] | None = None) -> None: ...

    def ids(self) -> list[str]: ...


def _matches(metadata: dict[str, Any], where: dict[str, Any]) -> bool:
    return all(metadata.get(key) == value for key, value in where.items())


def _cosine(left: list[float], right: list[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


class MemoryVectorStore:
    """进程内向量库，用于本地开发与测试；重启后数据清空。"""

    def __init__(self) -> None:
        self._data: dict[str, dict[str, Any]] = {}

    def upsert(
        self,
        ids: list[str],
        embeddings: list[list[float]],
        documents: list[str],
        metadatas: list[dict[str, Any]],
    ) -> None:
        for index, chunk_id in enumerate(ids):
            self._data[str(chunk_id)] = {
                "embedding": embeddings[index],
                "document": documents[index],
                "metadata": metadatas[index],
            }

    def query(
        self,
        embedding: list[float],
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        results = []
        for chunk_id, item in self._data.items():
            if where and not _matches(item["metadata"], where):
                continue
            results.append(
                {
                    "id": chunk_id,
                    "score": _cosine(embedding, item["embedding"]),
                    "document": item["document"],
                    "metadata": item["metadata"],
                }
            )
        results.sort(key=lambda item: item["score"], reverse=True)
        return results[:top_k]

    def delete(self, where: dict[str, Any] | None = None, ids: list[str] | None = None) -> None:
        if ids:
            for chunk_id in ids:
                self._data.pop(str(chunk_id), None)
        if where:
            for chunk_id, item in list(self._data.items()):
                if _matches(item["metadata"], where):
                    self._data.pop(chunk_id, None)

    def count(self) -> int:
        return len(self._data)

    def ids(self) -> list[str]:
        return list(self._data.keys())


class ChromaVectorStore:
    """Chroma 适配器，支持本地持久化与远程 HTTP 服务两种模式。"""

    def __init__(
        self,
        collection: str,
        *,
        path: str | None = None,
        host: str | None = None,
        port: int = 8001,
        ssl: bool = False,
    ) -> None:
        import chromadb

        if host:
            self._client = chromadb.HttpClient(host=host, port=port, ssl=ssl)
            self._mode = "http"
        else:
            if not path:
                raise ValueError("ChromaVectorStore 需要 path（本地模式）或 host（HTTP 模式）")
            self._client = chromadb.PersistentClient(path=path)
            self._mode = "persistent"
        self._collection = self._client.get_or_create_collection(
            name=collection, metadata={"hnsw:space": "cosine"}
        )

    def health_check(self) -> bool:
        """心跳检测：返回 True 表示服务可达。"""
        try:
            self._client.heartbeat()
            return True
        except Exception:
            return False

    @property
    def mode(self) -> str:
        return self._mode

    def upsert(
        self,
        ids: list[str],
        embeddings: list[list[float]],
        documents: list[str],
        metadatas: list[dict[str, Any]],
    ) -> None:
        self._collection.upsert(
            ids=[str(chunk_id) for chunk_id in ids],
            embeddings=embeddings,
            documents=documents,
            metadatas=metadatas,
        )

    def query(
        self,
        embedding: list[float],
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        raw = self._collection.query(
            query_embeddings=[embedding], n_results=top_k, where=where or None
        )
        ids = (raw.get("ids") or [[]])[0]
        documents = (raw.get("documents") or [[]])[0]
        metadatas = (raw.get("metadatas") or [[]])[0]
        distances = (raw.get("distances") or [[]])[0]
        results = []
        for index, chunk_id in enumerate(ids):
            distance = distances[index] if index < len(distances) else 0.0
            results.append(
                {
                    "id": chunk_id,
                    "score": 1.0 - distance,
                    "document": documents[index] if index < len(documents) else "",
                    "metadata": metadatas[index] if index < len(metadatas) else {},
                }
            )
        return results

    def delete(self, where: dict[str, Any] | None = None, ids: list[str] | None = None) -> None:
        if ids:
            self._collection.delete(ids=[str(chunk_id) for chunk_id in ids])
        if where:
            self._collection.delete(where=where)

    def ids(self) -> list[str]:
        return list(self._collection.get(include=[])["ids"])


_STORES: dict[tuple[str, str, str], VectorStore] = {}


def get_vector_store(settings: Settings) -> VectorStore:
    vs = settings.vector_store
    backend = vs.backend.lower()
    mode = "http" if vs.chroma_host else "persistent"
    key = (backend, vs.collection, f"{mode}:{vs.chroma_host or vs.chroma_path}")
    if key not in _STORES:
        if backend == "memory":
            _STORES[key] = MemoryVectorStore()
        elif backend == "chroma":
            _STORES[key] = ChromaVectorStore(
                collection=vs.collection,
                path=vs.chroma_path,
                host=vs.chroma_host,
                port=vs.chroma_port,
                ssl=vs.chroma_ssl,
            )
        else:
            raise ValueError(f"未支持的向量库后端: {backend}")
    return _STORES[key]


def reset_vector_stores() -> None:
    _STORES.clear()
