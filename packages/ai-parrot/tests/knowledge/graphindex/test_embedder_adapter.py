"""GraphIndexEmbedder adapter (FEAT-540 M2)."""

import inspect
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest

from .._support.import_probe import run_import_probe


def test_old_path_is_same_class() -> None:
    from parrot.embeddings.graphindex import GraphIndexEmbedder as new
    from parrot.knowledge.graphindex.embed import GraphIndexEmbedder as old

    assert old is new


def test_adapter_satisfies_embedder() -> None:
    from parrot.embeddings.graphindex import GraphIndexEmbedder

    assert hasattr(GraphIndexEmbedder, "search_similar") and hasattr(GraphIndexEmbedder, "get_embedding")


def test_no_pgvector_dsn() -> None:
    from parrot.embeddings.graphindex import GraphIndexEmbedder

    assert "pgvector_dsn" not in inspect.signature(GraphIndexEmbedder).parameters
    assert not hasattr(GraphIndexEmbedder, "_persist_to_pgvector")


def test_old_path_import_does_not_load_adapter() -> None:
    result = run_import_probe("parrot.knowledge.graphindex.embed")
    assert result.error is None
    # faiss may already be pulled in by unrelated parrot package-root imports (parrot.memory);
    # what this module must not do is load the framework adapter (which imports faiss itself).
    assert not result.has("parrot.embeddings.graphindex")


def _build_embedder(encode: AsyncMock, model_type: str = "openai"):
    """Build a real ``GraphIndexEmbedder`` over a fake registry; return (embedder, registry_mock)."""
    from unittest.mock import patch

    from parrot.embeddings.graphindex import GraphIndexEmbedder

    model = MagicMock()
    model.encode = encode
    registry = MagicMock()
    registry.get_or_create_sync.return_value = model
    with patch("parrot.embeddings.graphindex.EmbeddingRegistry") as registry_cls:
        registry_cls.instance.return_value = registry
        embedder = GraphIndexEmbedder("m", 3, model_type=model_type)
    return embedder, registry


def _node(node_id: str, title: str, body: str | None = None):
    from parrot.knowledge.graphindex.schema import NodeKind, UniversalNode

    return UniversalNode(node_id=node_id, kind=NodeKind.DOCUMENT, title=title, source_uri="t.txt", body=body)


@pytest.mark.asyncio
async def test_accepts_list_vectors() -> None:
    """A provider returning plain lists works in embed_nodes and search_similar."""
    encode = AsyncMock(return_value=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    embedder, _ = _build_embedder(encode)
    nodes = await embedder.embed_nodes([_node("a", "A"), _node("b", "B")])
    assert all(n.embedding_ref for n in nodes)

    encode.return_value = [[0.0, 1.0, 0.0]]
    hits = await embedder.search_similar("q", top_k=1)
    assert hits and hits[0][0] == "b"


def test_model_type_and_key() -> None:
    """The provider reaches the registry and is part of the model key."""
    embedder, registry = _build_embedder(AsyncMock())
    registry.get_or_create_sync.assert_called_once_with("m", "openai")
    assert embedder.model_key == "openai:m"


@pytest.mark.asyncio
async def test_body_is_embedded() -> None:
    """Title and body are embedded together, cut at 8,000 characters; no body keeps the old text."""
    encode = AsyncMock(return_value=[[1.0, 0.0, 0.0]])
    embedder, _ = _build_embedder(encode)
    await embedder.embed_nodes([_node("a", "title", "body")])
    assert encode.call_args.args[0] == ["title\nbody"]

    await embedder.embed_nodes([_node("b", "title", "x" * 20_000)])
    assert len(encode.call_args.args[0][0]) == 8_000

    await embedder.embed_nodes([_node("c", "only title")])
    assert encode.call_args.args[0] == ["only title"]


def test_vectors_and_attach_hot_index() -> None:
    import faiss

    from parrot.embeddings.graphindex import GraphIndexEmbedder, attach_hot_index

    emb = GraphIndexEmbedder.__new__(GraphIndexEmbedder)
    emb.dimension = 4
    emb.model = MagicMock()
    emb.model.encode = AsyncMock()
    emb.index = faiss.IndexFlatL2(4)
    emb._node_id_map = []
    emb.index.add(np.eye(2, 4, dtype=np.float32))
    emb._node_id_map.extend(["a", "b"])

    vecs = emb.vectors()
    assert set(vecs) == {"a", "b"}
    assert np.allclose(vecs["b"], [0, 1, 0, 0])
    kwargs = attach_hot_index(emb)
    assert kwargs["faiss_index"] is emb.index
    assert kwargs["node_id_list"] == ["a", "b"]
