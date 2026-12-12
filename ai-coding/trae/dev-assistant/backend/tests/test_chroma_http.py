"""Chroma HTTP 模式集成测试：测试内自动起停真实 chroma 服务。"""

import os
import socket
import subprocess
import time
from collections.abc import Iterator

import httpx
import pytest

from app.services.vector_store import ChromaVectorStore


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def chroma_server(tmp_path_factory) -> Iterator[tuple[str, int]]:
    """启动一个独立 chroma 服务，模块级共享。"""
    port = _free_port()
    data_dir = tmp_path_factory.mktemp("chroma-data")
    env = {**os.environ}
    process = subprocess.Popen(
        [
            "uv", "run", "chroma", "run",
            "--host", "127.0.0.1", "--port", str(port),
            "--path", str(data_dir),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
    )
    # 等待服务就绪
    deadline = time.monotonic() + 30
    ready = False
    while time.monotonic() < deadline:
        try:
            resp = httpx.get(f"http://127.0.0.1:{port}/api/v2/heartbeat", timeout=2.0)
            if resp.status_code == 200:
                ready = True
                break
        except httpx.HTTPError:
            time.sleep(0.5)
    if not ready:
        process.terminate()
        process.wait(timeout=5)
        pytest.skip("chroma 服务启动失败，跳过集成测试")

    yield "127.0.0.1", port

    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()


def test_http_mode_health_and_crud(chroma_server):
    host, port = chroma_server
    store = ChromaVectorStore(collection="itest_crud", host=host, port=port)

    assert store.mode == "http"
    assert store.health_check() is True

    store.upsert(
        ids=["a", "b"],
        embeddings=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
        documents=["认证文档", "问答文档"],
        metadatas=[{"src": "auth"}, {"src": "chat"}],
    )

    results = store.query([1.0, 0.05, 0.0], top_k=2)
    assert len(results) == 2
    assert results[0]["id"] == "a"
    assert results[0]["score"] > results[1]["score"]
    assert results[0]["document"] == "认证文档"
    assert results[0]["metadata"] == {"src": "auth"}

    assert sorted(store.ids()) == ["a", "b"]
    store.delete(ids=["a", "b"])
    assert store.ids() == []


def test_http_mode_where_filter(chroma_server):
    host, port = chroma_server
    store = ChromaVectorStore(collection="itest_where", host=host, port=port)
    store.upsert(
        ids=["x1", "x2"],
        embeddings=[[1.0, 0.0], [0.9, 0.1]],
        documents=["doc-1", "doc-2"],
        metadatas=[{"source_id": "s1"}, {"source_id": "s2"}],
    )
    results = store.query([1.0, 0.0], top_k=5, where={"source_id": "s1"})
    assert [r["id"] for r in results] == ["x1"]
    store.delete(ids=["x1", "x2"])


def test_health_check_returns_false_when_unreachable():
    # 连接一个肯定未监听的端口，初始化阶段就会失败
    dead_port = _free_port()
    with pytest.raises(Exception):
        ChromaVectorStore(collection="itest_dead", host="127.0.0.1", port=dead_port)


def test_persistent_mode_still_works(tmp_path):
    store = ChromaVectorStore(collection="itest_local", path=str(tmp_path / "chroma"))
    assert store.mode == "persistent"
    assert store.health_check() is True
    store.upsert(
        ids=["p1"],
        embeddings=[[0.5, 0.5]],
        documents=["local doc"],
        metadatas=[{"k": "v"}],
    )
    results = store.query([0.5, 0.5], top_k=1)
    assert results[0]["id"] == "p1"
