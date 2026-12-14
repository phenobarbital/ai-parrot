"""GraphIndexBuilder against Protocol doubles (FEAT-540 M2)."""

from typing import Any

import pytest

from parrot.knowledge.graphindex.builder import GraphIndexBuilder
from parrot.knowledge.graphindex.schema import SourceConfig
from parrot.knowledge.ontology.schema import MergedOntology, TenantContext


class _Embedder:
    """Minimal Embedder protocol double with durable vectors."""

    async def embed_nodes(self, nodes: list[Any], batch_size: int = 64) -> list[Any]:
        """Return embedded nodes unchanged."""
        return nodes

    def get_embedding(self, node_id: str) -> None:
        """Return no vector for graph-resolution lookups."""
        return None

    async def search_similar(self, query: str, /, top_k: int = 10) -> list[tuple[str, float]]:
        """Return no similar nodes."""
        return []

    def vectors(self) -> dict[str, list[float]]:
        """Return vectors available for durable persistence."""
        return {"sample": [0.1, 0.2]}


class _Persistence:
    """Persistence double deliberately lacking IncrementalPersistence."""

    async def persist_graph(self, ctx: TenantContext, nodes: list[Any], edges: list[Any]) -> dict[str, int]:
        """Record a successful graph persistence operation."""
        return {"nodes_persisted": len(nodes), "edges_persisted": len(edges)}


class _EmbeddingPersistence(_Persistence):
    """Persistence double that records the vector hand-off."""

    def __init__(self) -> None:
        """Initialize the captured vector call."""
        self.received: tuple[TenantContext, dict[str, list[float]]] | None = None
        self.model = ""
        self.nodes: list[Any] | None = None
        self.calls = 0

    async def upsert_embeddings(
        self,
        ctx: TenantContext,
        vectors: dict[str, list[float]],
        *,
        model: str = "",
        nodes: list[Any] | None = None,
    ) -> int:
        """Capture vectors, model and nodes supplied by the builder."""
        self.received = (ctx, vectors)
        self.model = model
        self.nodes = nodes
        self.calls += 1
        return len(vectors)


class _StalePersistence(_Persistence):
    """Persistence double that records the context given to ``is_stale``."""

    def __init__(self) -> None:
        """Initialize the captured contexts."""
        self.stale_ctxs: list[Any] = []

    async def is_stale(self, ctx: Any, source_uri: str, mtime: float, sha1: str) -> bool:
        """Record the context and report the file as stale."""
        self.stale_ctxs.append(ctx)
        return True


class _RefEmbedder(_Embedder):
    """Embedder double that sets ``embedding_ref`` and exposes a vector per node plus an unrelated one."""

    def __init__(self, fail: bool = False) -> None:
        """Remember whether the batch must fail."""
        self.fail = fail
        self._ids: list[str] = []
        self.model_key = "huggingface:test"

    async def embed_nodes(self, nodes: list[Any], batch_size: int = 64) -> list[Any]:
        """Set ``embedding_ref`` (or ``None`` on failure) for every node."""
        for index, node in enumerate(nodes):
            node.embedding_ref = None if self.fail else f"faiss:{index}"
        self._ids = [node.node_id for node in nodes]
        return nodes

    def vectors(self) -> dict[str, list[float]]:
        """Return a vector for every node of the run and one of an unrelated node."""
        found = {node_id: [0.1, 0.2] for node_id in self._ids}
        found["unrelated"] = [0.3, 0.4]
        return found


def _context() -> TenantContext:
    """Create the minimal context required by GraphIndexBuilder."""
    ontology = MergedOntology.model_construct(
        name="test",
        version="1.0",
        entities={},
        relations={},
        traversal_patterns={},
        layers=[],
        merge_timestamp=None,
    )
    return TenantContext(
        tenant_id="test",
        arango_db="test",
        pgvector_schema="test",
        ontology=ontology,
    )


@pytest.mark.asyncio
async def test_builder_runs_with_protocol_doubles(tmp_path) -> None:
    """A persistence double without is_stale still permits a complete build."""
    (tmp_path / "sample.py").write_text("def sample() -> None:\n    return None\n")
    builder = GraphIndexBuilder(
        persistence=_Persistence(),
        embedder=_Embedder(),
        output_dir=tmp_path / "output",
    )

    result = await builder.build(SourceConfig(code_paths=[str(tmp_path)], tenant_id="test"), _context())

    assert result.tenant_id == "test"


@pytest.mark.asyncio
async def test_vectors_carry_model_and_nodes(tmp_path) -> None:
    """The backend receives only the nodes of the run, with the embedder's model."""
    (tmp_path / "sample.py").write_text("def sample() -> None:\n    return None\n")
    persistence = _EmbeddingPersistence()
    builder = GraphIndexBuilder(
        persistence=persistence,
        embedder=_RefEmbedder(),
        output_dir=tmp_path / "output",
    )
    context = _context()

    await builder.build(SourceConfig(code_paths=[str(tmp_path)], tenant_id="test"), context)

    assert persistence.received is not None
    received_ctx, vectors = persistence.received
    assert received_ctx is context
    assert persistence.nodes
    ids = {node.node_id for node in persistence.nodes}
    assert set(vectors) == ids
    assert "unrelated" not in vectors
    assert persistence.model == "huggingface:test"


@pytest.mark.asyncio
async def test_failed_batch_is_not_sent(tmp_path) -> None:
    """Nodes whose embedding failed (``embedding_ref=None``) are not sent."""
    (tmp_path / "sample.py").write_text("def sample() -> None:\n    return None\n")
    persistence = _EmbeddingPersistence()
    builder = GraphIndexBuilder(
        persistence=persistence,
        embedder=_RefEmbedder(fail=True),
        output_dir=tmp_path / "output",
    )

    await builder.build(SourceConfig(code_paths=[str(tmp_path)], tenant_id="test"), _context())

    assert persistence.calls == 0


@pytest.mark.asyncio
async def test_is_stale_receives_ctx(tmp_path) -> None:
    """``is_stale`` receives the tenant context given to ``build``."""
    (tmp_path / "sample.py").write_text("def sample() -> None:\n    return None\n")
    persistence = _StalePersistence()
    builder = GraphIndexBuilder(
        persistence=persistence,
        embedder=_Embedder(),
        output_dir=tmp_path / "output",
    )
    context = _context()

    await builder.build(SourceConfig(code_paths=[str(tmp_path)], tenant_id="test"), context)

    assert persistence.stale_ctxs
    assert all(c is context for c in persistence.stale_ctxs)
