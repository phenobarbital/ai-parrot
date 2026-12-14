"""Fragment matrix identity and localization regressions."""

import asyncio
import hashlib
import json
from pathlib import Path
from typing import NoReturn

import numpy as np
import pytest

from parrot.knowledge.pageindex.embedding_store import NodeEmbeddingStore
from parrot.knowledge.pageindex.hybrid_search import HybridPageIndexSearch
from parrot.knowledge.pageindex.partial import (
    OffsetManifest,
    PartialSearchError,
    _build_windows,
    _units_from_pages,
)

DIM = 4


def _manifest(
    pages: list[tuple[int, str]],
    *,
    doc_id: str = "doc",
    manifest_id: str = "m" * 64,
) -> OffsetManifest:
    """Manifest built from the real unit/window producers."""
    units = _units_from_pages(pages)
    windows = [w for unit in units for w in _build_windows(unit)]
    return OffsetManifest(doc_id=doc_id, revision="rev", manifest_id=manifest_id, units=units, windows=windows)


def _texts(manifest: OffsetManifest) -> dict[str, str]:
    units = {u.unit_id: u.text for u in manifest.units}
    return {w.window_id: units[w.unit_id][w.start : w.end] for w in manifest.windows}


class FakeEmbed:
    """Deterministic embedder with a call counter."""

    def __init__(self, dim: int = DIM) -> None:
        self.dim = dim
        self.calls: list[list[str]] = []

    def __call__(self, texts: list[str]) -> np.ndarray:
        self.calls.append(list(texts))
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, text in enumerate(texts):
            digest = hashlib.sha256(text.encode()).digest()
            out[i] = [(digest[j] + 1) / 256.0 for j in range(self.dim)]
        return out


LONG = "word " * 600  # one 3000-char block -> overlapping windows with a short tail
PAGES = [(1, "First paragraph.\n\nSecond paragraph."), (2, LONG.strip()), (3, "Final page tail.")]


def _store(tmp_path: Path, model: str = "m1", dim: int = DIM) -> NodeEmbeddingStore:
    return NodeEmbeddingStore(tmp_path, model, dim)


def test_fragment_matrix_roundtrip(tmp_path: Path) -> None:
    """Fake vectors preserve immutable matrix identity and exact window order."""
    manifest = _manifest(PAGES)
    assert len(manifest.windows) > 4
    embed = FakeEmbed()
    store = _store(tmp_path)
    matrix_id = store.build_fragment_matrix("tree", manifest, embed)
    loaded = store.load_fragment_matrix("tree", matrix_id)
    assert loaded is not None
    matrix, window_ids = loaded
    assert window_ids == [w.window_id for w in manifest.windows]
    assert matrix.shape == (len(manifest.windows), DIM)
    texts = _texts(manifest)
    for row, wid in zip(matrix, window_ids):
        np.testing.assert_allclose(row, embed([texts[wid]])[0])
    # Final window is present and row-aligned.
    assert window_ids[-1] == manifest.windows[-1].window_id
    base = tmp_path / "tree" / "embeddings" / "fragments"
    assert (base / f"{matrix_id}.npy").exists() and (base / f"{matrix_id}.json").exists()

    # Same inputs reuse artifacts: identical id, no further embedding, bytes untouched.
    before = (base / f"{matrix_id}.npy").read_bytes()
    n_calls = len(embed.calls)
    assert store.build_fragment_matrix("tree", manifest, embed) == matrix_id
    assert len(embed.calls) == n_calls
    assert (base / f"{matrix_id}.npy").read_bytes() == before

    # A fresh store (cold cache) reloads identical data.
    again = _store(tmp_path).load_fragment_matrix("tree", matrix_id)
    assert again is not None and again[1] == window_ids
    np.testing.assert_array_equal(again[0], matrix)


def test_absent_returns_none_and_empty_manifest_skips_embedding(tmp_path: Path) -> None:
    store = _store(tmp_path)
    assert store.load_fragment_matrix("tree", "0" * 64) is None
    empty = OffsetManifest(doc_id="d", revision="r", manifest_id="m" * 64, units=[], windows=[])
    embed = FakeEmbed()
    matrix_id = store.build_fragment_matrix("tree", empty, embed)
    assert embed.calls == []
    loaded = store.load_fragment_matrix("tree", matrix_id)
    assert loaded is not None and loaded[0].shape == (0, DIM) and loaded[1] == []


def test_models_do_not_mix_cache_or_identity(tmp_path: Path) -> None:
    manifest = _manifest(PAGES)
    e1, e2 = FakeEmbed(), FakeEmbed()
    id1 = _store(tmp_path, "m1").build_fragment_matrix("tree", manifest, e1)
    id2 = _store(tmp_path, "m2").build_fragment_matrix("tree", manifest, e2)
    assert id1 != id2
    assert e2.calls, "second model must embed itself, not reuse the first model's vectors"
    # Loading with the wrong model never yields the other model's matrix.
    assert _store(tmp_path, "m2").load_fragment_matrix("tree", id2) is not None
    with pytest.raises(ValueError):
        _store(tmp_path, "m3").load_fragment_matrix("tree", id1)
    # Different dimension is a different identity and cannot load either.
    with pytest.raises(ValueError):
        _store(tmp_path, "m1", dim=DIM + 1).load_fragment_matrix("tree", id1)


def _built(tmp_path: Path) -> tuple[NodeEmbeddingStore, OffsetManifest, str, Path]:
    manifest = _manifest(PAGES)
    store = _store(tmp_path)
    matrix_id = store.build_fragment_matrix("tree", manifest, FakeEmbed())
    return store, manifest, matrix_id, tmp_path / "tree" / "embeddings" / "fragments"


def test_matrix_identity_and_degradation(tmp_path: Path) -> None:
    """Bad checksum, shape, model or ordering cannot return usable evidence."""
    store, manifest, matrix_id, base = _built(tmp_path)
    npy, side = base / f"{matrix_id}.npy", base / f"{matrix_id}.json"
    good_npy, good_side = npy.read_bytes(), side.read_text()

    # Corrupt bytes -> checksum failure.
    npy.write_bytes(good_npy[:-4] + b"\x00\x00\x00\x00")
    with pytest.raises(ValueError, match="checksum"):
        store.load_fragment_matrix("tree", matrix_id)
    with pytest.raises(ValueError):  # rebuild aborts on incompatible bytes, never overwrites
        store.build_fragment_matrix("tree", manifest, FakeEmbed())
    assert npy.read_bytes() != good_npy
    npy.write_bytes(good_npy)

    # Reordered windows in the sidecar.
    meta = json.loads(good_side)
    swapped = dict(meta, window_ids=[meta["window_ids"][1], meta["window_ids"][0], *meta["window_ids"][2:]])
    side.write_text(json.dumps(swapped))
    with pytest.raises(ValueError, match="order"):
        store.load_fragment_matrix("tree", matrix_id)

    # Wrong model / dimension / shape metadata.
    for key, value in (("model_id", "other"), ("dimension", DIM + 1), ("shape", [1, DIM])):
        side.write_text(json.dumps(dict(meta, **{key: value})))
        with pytest.raises(ValueError):
            store.load_fragment_matrix("tree", matrix_id)

    # Sidecar for another matrix id copied under this id.
    side.write_text(json.dumps(dict(meta, matrix_id="f" * 64)))
    with pytest.raises(ValueError):
        store.load_fragment_matrix("tree", matrix_id)

    # Intact again.
    side.write_text(good_side)
    assert store.load_fragment_matrix("tree", matrix_id) is not None


@pytest.mark.parametrize("bad", [np.nan, np.inf])
def test_non_finite_embeddings_rejected(tmp_path: Path, bad: float) -> None:
    manifest = _manifest(PAGES)

    def embed(texts: list[str]) -> np.ndarray:
        out = np.ones((len(texts), DIM), dtype=np.float32)
        out[0, 0] = bad
        return out

    with pytest.raises(ValueError):
        _store(tmp_path).build_fragment_matrix("tree", manifest, embed)
    assert not (tmp_path / "tree" / "embeddings" / "fragments").exists()


def test_wrong_shape_embeddings_rejected(tmp_path: Path) -> None:
    manifest = _manifest(PAGES)
    with pytest.raises(ValueError):
        _store(tmp_path).build_fragment_matrix("tree", manifest, lambda texts: np.ones((len(texts) - 1, DIM)))
    with pytest.raises(ValueError):
        _store(tmp_path).build_fragment_matrix("tree", manifest, lambda texts: np.ones((len(texts), DIM + 1)))


def test_non_finite_stored_matrix_rejected(tmp_path: Path) -> None:
    store, _manifest_, matrix_id, base = _built(tmp_path)
    npy, side = base / f"{matrix_id}.npy", base / f"{matrix_id}.json"
    matrix, _ = store.load_fragment_matrix("tree", matrix_id)  # type: ignore[misc]
    bad = np.array(matrix)
    bad[0, 0] = np.nan
    import io

    buf = io.BytesIO()
    np.save(buf, bad)
    npy.write_bytes(buf.getvalue())
    meta = json.loads(side.read_text())
    meta["sha256"] = hashlib.sha256(buf.getvalue()).hexdigest()  # checksum consistent, values invalid
    side.write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="invalid"):
        store.load_fragment_matrix("tree", matrix_id)


def test_pickled_array_is_refused(tmp_path: Path) -> None:
    import io

    store, _m, matrix_id, base = _built(tmp_path)
    buf = io.BytesIO()
    np.save(buf, np.array([{"a": 1}], dtype=object), allow_pickle=True)
    (base / f"{matrix_id}.npy").write_bytes(buf.getvalue())
    side = base / f"{matrix_id}.json"
    meta = json.loads(side.read_text())
    meta["sha256"] = hashlib.sha256(buf.getvalue()).hexdigest()
    side.write_text(json.dumps(meta))
    with pytest.raises(ValueError):
        store.load_fragment_matrix("tree", matrix_id)


def test_traversal_ids_and_symlinks_rejected(tmp_path: Path) -> None:
    store, _m, matrix_id, base = _built(tmp_path)
    for bad in ("../x", "..", "a" * 63, matrix_id.upper(), matrix_id + "/../x", ""):
        with pytest.raises(ValueError):
            store.load_fragment_matrix("tree", bad)
    with pytest.raises(ValueError):
        store.load_fragment_matrix("../tree", matrix_id)

    outside = tmp_path.parent / (tmp_path.name + "_outside")
    outside.mkdir()
    (outside / "x.npy").write_bytes((base / f"{matrix_id}.npy").read_bytes())
    link_id = "b" * 64
    (base / f"{link_id}.npy").symlink_to(outside / "x.npy")
    (base / f"{link_id}.json").write_text((base / f"{matrix_id}.json").read_text())
    with pytest.raises(ValueError, match="symlink"):
        store.load_fragment_matrix("tree", link_id)

    # Fragment directory replaced by a symlink to an external directory.
    other = tmp_path / "tree2" / "embeddings"
    other.mkdir(parents=True)
    (other / "fragments").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        store.load_fragment_matrix("tree2", matrix_id)
    with pytest.raises(ValueError):
        store.build_fragment_matrix("tree2", _manifest(PAGES), FakeEmbed())


def test_interrupted_publication_is_not_loadable_and_recovers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest = _manifest(PAGES)
    store = _store(tmp_path)
    real = NodeEmbeddingStore._atomic_write
    state = {"n": 0}

    def flaky(path: Path, data: bytes) -> None:
        state["n"] += 1
        if state["n"] == 2:  # array written, sidecar write fails
            raise OSError("disk full")
        real(path, data)

    monkeypatch.setattr(NodeEmbeddingStore, "_atomic_write", staticmethod(flaky))
    with pytest.raises(OSError):
        store.build_fragment_matrix("tree", manifest, FakeEmbed())
    base = tmp_path / "tree" / "embeddings" / "fragments"
    npys = list(base.glob("*.npy"))
    assert len(npys) == 1 and not list(base.glob("*.json")) and not list(base.glob("*.tmp"))
    matrix_id = npys[0].stem
    assert store.load_fragment_matrix("tree", matrix_id) is None  # never half-visible

    monkeypatch.setattr(NodeEmbeddingStore, "_atomic_write", staticmethod(real))
    assert store.build_fragment_matrix("tree", manifest, FakeEmbed()) == matrix_id
    assert store.load_fragment_matrix("tree", matrix_id) is not None


def test_tampered_window_in_manifest_rejected(tmp_path: Path) -> None:
    manifest = _manifest(PAGES)
    first = manifest.windows[0]
    tampered = manifest.model_copy(
        update={"windows": [first.model_copy(update={"window_id": "0" * 16}), *manifest.windows[1:]]}
    )
    with pytest.raises(ValueError):
        _store(tmp_path).build_fragment_matrix("tree", tampered, FakeEmbed())
    dup = manifest.model_copy(update={"windows": [first, first]})
    with pytest.raises(ValueError):
        _store(tmp_path).build_fragment_matrix("tree", dup, FakeEmbed())


def test_node_matrix_untouched(tmp_path: Path) -> None:
    store = _store(tmp_path)
    nodes = [{"node_id": "a", "title": "A", "summary": "s"}]
    store.build_tree_matrix("tree", nodes, FakeEmbed())
    node_dir = tmp_path / "tree" / "embeddings"
    before = {p.name: p.read_bytes() for p in node_dir.glob("tree.*")}
    store.build_fragment_matrix("tree", _manifest(PAGES), FakeEmbed())
    assert {p.name: p.read_bytes() for p in node_dir.glob("tree.*")} == before
    loaded = store.load_tree_matrix("tree")
    assert loaded is not None and loaded[1] == ["a"]


def _eligible(manifest: OffsetManifest) -> set[int]:
    """All source sequences represented by one test manifest."""
    return {span.seq for unit in manifest.units for span in unit.spans}


def _must_not_run(*_args: object, **_kwargs: object) -> NoReturn:
    """Fail if a fragment query attempts a write/build path."""
    raise AssertionError("fragment search must not build indexes, write artifacts, or call an LLM")


@pytest.mark.asyncio
async def test_tail_hit_and_distinct_terms(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tail evidence and distinct rare terms survive legacy node truncation."""
    prefix = "relleno español " * 340
    target = _manifest(
        [(1, f"{prefix}\n\nevidencia zafiro cóndor al final")],
        doc_id="doc-target",
        manifest_id=f"{1:064x}",
    )
    repeated = _manifest(
        [(1, "zafiro " * 700)],
        doc_id="doc-repeated",
        manifest_id=f"{2:064x}",
    )
    fillers = [
        _manifest(
            [(1, f"correo español de relleno número {index}")],
            doc_id=f"doc-{index:02d}",
            manifest_id=f"{index + 3:064x}",
        )
        for index in range(33)
    ]
    manifests = [target, repeated, *fillers]
    eligible_seqs = {manifest.manifest_id: _eligible(manifest) for manifest in manifests}
    tail_window = next(
        window
        for window in target.windows
        if "cóndor" in target.units[0].text[window.start : window.end]
    )
    assert tail_window.start > 4000

    monkeypatch.setattr(NodeEmbeddingStore, "build_fragment_matrix", _must_not_run)
    monkeypatch.setattr(NodeEmbeddingStore, "build_tree_matrix", _must_not_run)
    monkeypatch.setattr(HybridPageIndexSearch, "_llm_rank", _must_not_run)
    engine = HybridPageIndexSearch(
        tree={"doc_name": "tree", "structure": [{"node_id": "unrelated", "title": "No match"}]},
        default_bm25_k=1,
    )

    hits, semantic_status = await engine.search_fragments(
        "zafiro cóndor",
        manifests,
        eligible_seqs=eligible_seqs,
        top_k=5,
        use_vec=False,
    )

    assert semantic_status == "disabled"
    assert hits[0].doc_id == target.doc_id
    assert hits[0].window_id == tail_window.window_id
    assert hits[0].signals == ["lexical"]
    assert any(hit.doc_id == repeated.doc_id for hit in hits)

    tie_hits, _ = await engine.search_fragments(
        "correo español",
        manifests,
        eligible_seqs=eligible_seqs,
        top_k=3,
        use_vec=False,
    )
    assert [hit.doc_id for hit in tie_hits] == ["doc-00", "doc-01", "doc-02"]

    # Changing ownership without changing text must not reuse stale cached candidates.
    filtered = dict(eligible_seqs)
    filtered[target.manifest_id] = {0}
    filtered_hits, _ = await engine.search_fragments(
        "zafiro cóndor",
        manifests,
        eligible_seqs=filtered,
        top_k=5,
        use_vec=False,
    )
    assert all(hit.doc_id != target.doc_id for hit in filtered_hits)

    # A window crossing allowed and denied source spans is denied as a whole.
    mixed_window = target.windows[0].model_copy(update={"end": len(target.units[0].text)})
    mixed_manifest = target.model_copy(update={"windows": [mixed_window]})
    assert HybridPageIndexSearch._eligible_fragment_inputs([mixed_manifest], {target.manifest_id: {0}}) == ()

    # Concurrent cold-cache callers share one guarded corpus build.
    corpus_builds = 0
    original_inputs = HybridPageIndexSearch._eligible_fragment_inputs

    def counted_inputs(
        selected_manifests: list[OffsetManifest],
        selected_seqs: dict[str, set[int]],
    ) -> tuple[tuple[str, str, str, str, int, int, str], ...]:
        nonlocal corpus_builds
        corpus_builds += 1
        return original_inputs(selected_manifests, selected_seqs)

    monkeypatch.setattr(HybridPageIndexSearch, "_eligible_fragment_inputs", staticmethod(counted_inputs))
    concurrent_engine = HybridPageIndexSearch(tree={"doc_name": "tree", "structure": []})
    first, second = await asyncio.gather(
        concurrent_engine.search_fragments(
            "zafiro cóndor",
            manifests,
            eligible_seqs=eligible_seqs,
            top_k=1,
            use_vec=False,
        ),
        concurrent_engine.search_fragments(
            "zafiro cóndor",
            manifests,
            eligible_seqs=eligible_seqs,
            top_k=1,
            use_vec=False,
        ),
    )
    assert first == second
    assert corpus_builds == 1


@pytest.mark.asyncio
async def test_semantic_window_provenance(tmp_path: Path) -> None:
    """A token-disjoint paraphrase resolves the correct fake-vector window."""
    manifest = _manifest(
        [(1, "El vehículo veloz cruza la ciudad.\n\nLa factura vence mañana.")],
        doc_id="semantic-doc",
        manifest_id=f"{41:064x}",
    )
    query = "automóvil rápido"
    calls: list[list[str]] = []

    def embed(texts: list[str]) -> np.ndarray:
        calls.append(list(texts))
        vectors = np.zeros((len(texts), 2), dtype=np.float32)
        for index, text in enumerate(texts):
            if text == query or "vehículo veloz" in text:
                vectors[index] = [1.0, 0.0]
            elif "factura" in text:
                vectors[index] = [0.0, 1.0]
        return vectors

    store = NodeEmbeddingStore(tmp_path, "fake-model", 2)
    matrix_id = store.build_fragment_matrix("tree", manifest, embed)
    manifest = manifest.model_copy(
        update={"matrix_id": matrix_id, "embedding_model": "fake-model", "embedding_dimension": 2}
    )
    expected = next(
        window
        for window in manifest.windows
        if "vehículo veloz" in manifest.units[0].text[window.start : window.end]
    )
    before = {path.relative_to(tmp_path): path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    calls.clear()
    engine = HybridPageIndexSearch(
        tree={"doc_name": "tree", "structure": []},
        embedding_store=store,
        embed_fn=embed,
    )

    hits, semantic_status = await engine.search_fragments(
        query,
        [manifest],
        eligible_seqs={manifest.manifest_id: _eligible(manifest)},
        top_k=2,
        use_bm25=False,
        use_vec=True,
    )

    assert semantic_status == "available"
    assert calls == [[query]], "search may embed only the query, never document windows"
    assert [(hit.doc_id, hit.window_id, hit.signals) for hit in hits] == [
        (manifest.doc_id, expected.window_id, ["semantic"])
    ]
    after = {path.relative_to(tmp_path): path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    assert after == before


@pytest.mark.asyncio
async def test_filtered_localization_and_no_writes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Scope-limited statistics and semantic degradation never write indices."""
    manifest = _manifest(
        [(1, "evidencia española verificable")],
        doc_id="degraded-doc",
        manifest_id=f"{51:064x}",
    )
    eligible_seqs = {manifest.manifest_id: _eligible(manifest)}

    no_provider = HybridPageIndexSearch(tree={"doc_name": "tree", "structure": []})
    hits, status = await no_provider.search_fragments(
        "evidencia",
        [manifest],
        eligible_seqs=eligible_seqs,
        top_k=1,
    )
    assert hits and status == "not_configured"

    store = NodeEmbeddingStore(tmp_path, "fake-model", 2)

    def unavailable_embed(_texts: list[str]) -> np.ndarray:
        raise AssertionError("a missing matrix must degrade before embedding the query")

    unavailable = HybridPageIndexSearch(
        tree={"doc_name": "tree", "structure": []},
        embedding_store=store,
        embed_fn=unavailable_embed,
    )
    hits, status = await unavailable.search_fragments(
        "evidencia",
        [manifest],
        eligible_seqs=eligible_seqs,
        top_k=1,
    )
    assert hits and status == "unavailable"

    def document_embed(texts: list[str]) -> np.ndarray:
        return np.tile(np.array([[1.0, 0.0]], dtype=np.float32), (len(texts), 1))

    matrix_id = store.build_fragment_matrix("tree", manifest, document_embed)
    configured = manifest.model_copy(
        update={"matrix_id": matrix_id, "embedding_model": "fake-model", "embedding_dimension": 2}
    )

    def failed_query(_texts: list[str]) -> np.ndarray:
        raise RuntimeError("provider failed")

    failed = HybridPageIndexSearch(
        tree={"doc_name": "tree", "structure": []},
        embedding_store=store,
        embed_fn=failed_query,
    )
    before = {path.relative_to(tmp_path): path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    monkeypatch.setattr(NodeEmbeddingStore, "build_fragment_matrix", _must_not_run)
    monkeypatch.setattr(NodeEmbeddingStore, "build_tree_matrix", _must_not_run)
    monkeypatch.setattr(HybridPageIndexSearch, "_llm_rank", _must_not_run)
    hits, status = await failed.search_fragments(
        "evidencia",
        [configured],
        eligible_seqs=eligible_seqs,
        top_k=1,
    )
    assert hits and status == "failed"
    after = {path.relative_to(tmp_path): path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    assert after == before

    incompatible = configured.model_copy(update={"embedding_model": "other-model"})
    hits, status = await failed.search_fragments(
        "evidencia",
        [incompatible],
        eligible_seqs=eligible_seqs,
        top_k=1,
    )
    assert hits and status == "unavailable"

    with pytest.raises(PartialSearchError, match="no_localization_signal") as disabled:
        await failed.search_fragments(
            "evidencia",
            [configured],
            eligible_seqs=eligible_seqs,
            top_k=1,
            use_bm25=False,
            use_vec=False,
        )
    assert disabled.value.code == "no_localization_signal"

    with pytest.raises(PartialSearchError, match="no_localization_signal"):
        await unavailable.search_fragments(
            "evidencia",
            [manifest],
            eligible_seqs=eligible_seqs,
            top_k=1,
            use_bm25=False,
            use_vec=True,
        )
