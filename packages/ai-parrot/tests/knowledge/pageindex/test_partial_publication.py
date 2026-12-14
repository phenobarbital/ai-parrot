"""Atomic partial artifact publication and document lifecycle (FEAT-1028, M2)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from parrot.knowledge.pageindex.content_store import NodeContentStore
from parrot.knowledge.pageindex.embedding_store import NodeEmbeddingStore
from parrot.knowledge.pageindex.generation import StaleGenerationError, WriteTransaction
from parrot.knowledge.pageindex.partial import (
    OffsetManifest,
    PartialSearchError,
    _manifest_id,
    _units_from_revision,
    build_offset_manifest,
    canonical_revision_id,
)
from parrot.knowledge.pageindex.segment_store import SegmentStore
from parrot.knowledge.pageindex.segments import DocumentRevision, SourceInfo, segment_pages
from parrot.knowledge.pageindex.store import JSONTreeStore

TREE = "t"
DIM = 4
PAGES = [(1, "First paragraph.\n\nSecond paragraph."), (2, "word " * 500), (3, "Final page tail.")]


def _embed(texts: list[str]) -> np.ndarray:
    out = np.zeros((len(texts), DIM), dtype=np.float32)
    for i, text in enumerate(texts):
        digest = hashlib.sha256(text.encode()).digest()
        out[i] = [(digest[j] + 1) / 256.0 for j in range(DIM)]
    return out


def _v2_revision(doc_id: str = "doc", pages: list[tuple[int, str]] | None = None) -> DocumentRevision:
    """Revision and canonical units from the real producers (``segment_pages`` + ``_units_from_revision``)."""
    segments = segment_pages(pages or PAGES)
    draft = DocumentRevision(
        doc_id=doc_id,
        revision="0" * 16,
        source=SourceInfo(name="x.pdf", kind="pdf"),
        segmenter="v2",
        created_at="2026-01-01T00:00:00Z",
        segments=segments,
    )
    revision = canonical_revision_id(segments, _units_from_revision(draft))
    return draft.model_copy(update={"revision": revision})


def _manifest(rev: DocumentRevision) -> OffsetManifest:
    return build_offset_manifest(rev, _units_from_revision(rev))


def _with_matrix(manifest: OffsetManifest, matrix_id: str) -> OffsetManifest:
    manifest_id = _manifest_id(
        manifest.doc_id, manifest.revision, manifest.units, manifest.windows, matrix_id, "m1", DIM
    )
    return manifest.model_copy(
        update={"matrix_id": matrix_id, "embedding_model": "m1", "embedding_dimension": DIM, "manifest_id": manifest_id}
    )


def _base_tree(rev: DocumentRevision, other: DocumentRevision | None = None) -> dict[str, Any]:
    """Two roots of the same document (plus one of another) and a nested child."""
    roots: list[dict[str, Any]] = [
        {
            "title": "A",
            "node_id": "0001",
            "doc_id": rev.doc_id,
            "revision": rev.revision,
            "nodes": [{"title": "A1", "node_id": "0002", "doc_id": rev.doc_id, "revision": rev.revision, "nodes": []}],
        },
        {"title": "B", "node_id": "0003", "doc_id": rev.doc_id, "revision": rev.revision, "nodes": []},
    ]
    if other is not None:
        roots.append({"title": "O", "node_id": "0004", "doc_id": other.doc_id, "revision": other.revision, "nodes": []})
    return {"doc_name": "t", "structure": roots}


class Env:
    """One storage dir with a saved base tree and helpers to open transactions."""

    def __init__(self, tmp_path: Path, tree: dict[str, Any]) -> None:
        self.dir = tmp_path
        self.store = JSONTreeStore(tmp_path)
        self.segments = SegmentStore(tmp_path)
        self.store.save(TREE, tree)
        self.tree = tree

    def tx(self, grace_s: int = 3600) -> WriteTransaction:
        return WriteTransaction(
            tree_name=TREE,
            base_tree=self.store.load(TREE),
            base_signature=self.store.signature(TREE),
            store=self.store,
            content_store=NodeContentStore(self.dir),
            storage_dir=self.dir,
            lock_timeout_s=1.0,
            grace_s=grace_s,
            projector=lambda tree, name: False,
            segment_store=self.segments,
        )

    def tree_bytes(self) -> bytes:
        return (self.dir / f"{TREE}.json").read_bytes()

    def publish(self, tx: WriteTransaction) -> Any:
        return asyncio.run(tx.publish())


def _env(tmp_path: Path, rev: DocumentRevision | None = None) -> tuple[Env, DocumentRevision]:
    rev = rev or _v2_revision()
    other = _v2_revision("other", [(1, "Other doc.")])
    env = Env(tmp_path, _base_tree(rev, other))
    env.segments.save_revision(TREE, other)
    return env, rev


def _roots(tree: dict[str, Any], doc_id: str = "doc") -> list[dict[str, Any]]:
    return [n for n in tree["structure"] if n.get("doc_id") == doc_id]


def _age(path: Path, seconds: float) -> None:
    stamp = time.time() - seconds
    os.utime(path, (stamp, stamp))


# --------------------------------------------------------------------------- store: manifests


def test_save_load_roundtrip_is_immutable_and_exact(tmp_path: Path) -> None:
    store = SegmentStore(tmp_path)
    rev = _v2_revision()
    manifest = _manifest(rev)
    assert store.load_partial(TREE, "doc", manifest.manifest_id) is None
    store.save_revision(TREE, rev)
    path = store.save_partial(TREE, manifest)
    assert path == tmp_path / TREE / "segments" / "partial" / f"doc.{manifest.manifest_id}.json"
    assert store.load_partial(TREE, "doc", manifest.manifest_id) == manifest
    before = path.stat().st_mtime_ns
    assert store.save_partial(TREE, manifest) == path  # identical bytes: idempotent, untouched
    assert path.stat().st_mtime_ns == before
    # partial files are never listed as revisions
    assert store.list_revisions(TREE) == [("doc", rev.revision)]


def test_incompatible_bytes_and_bad_artifacts_abort(tmp_path: Path) -> None:
    store = SegmentStore(tmp_path)
    rev = _v2_revision()
    manifest = _manifest(rev)
    with pytest.raises(ValueError, match="missing revision"):
        store.save_partial(TREE, manifest)
    store.save_revision(TREE, rev)
    path = store.save_partial(TREE, manifest)
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="incompatible"):
        store.save_partial(TREE, manifest)
    assert path.read_text(encoding="utf-8") == "{}"  # never replaced by convenience
    with pytest.raises(ValueError):
        store.load_partial(TREE, "doc", manifest.manifest_id)

    tampered = manifest.model_copy(update={"windows": manifest.windows[:-1]})
    with pytest.raises(PartialSearchError):
        store.save_partial(TREE, tampered)  # manifest_id no longer matches its content
    wrong_rev = manifest.model_copy(update={"revision": "f" * 16})
    with pytest.raises(ValueError):
        store.save_partial(TREE, wrong_rev)
    other = _v2_revision("doc", [(1, "Different text.")])
    store.save_revision(TREE, other)
    with pytest.raises(PartialSearchError):
        store.save_partial(TREE, manifest.model_copy(update={"revision": other.revision}))


def test_v1_revision_cannot_carry_a_manifest_nor_be_overwritten(tmp_path: Path) -> None:
    store = SegmentStore(tmp_path)
    v2 = _v2_revision()
    v1 = v2.model_copy(update={"segmenter": "v1"})
    store.save_revision(TREE, v1)
    with pytest.raises(PartialSearchError) as err:
        store.save_partial(TREE, _manifest(v2))
    assert err.value.code == "reindex_required"
    # a v2 revision with the same hash but another segmenter/content never overwrites stored bytes
    path = store.revision_path(TREE, v1.doc_id, v1.revision)
    stored = path.read_bytes()
    with pytest.raises(ValueError, match="incompatible"):
        store.save_revision(TREE, v2)
    changed = v2.model_copy(update={"segments": v2.segments[:-1]})
    store.save_revision(TREE, v2.model_copy(update={"segmenter": "v1"}))  # v1 path is unchanged
    with pytest.raises(ValueError, match="incompatible"):
        store.save_revision(TREE, changed)
    assert path.read_bytes() == stored


def test_hostile_names_and_symlinks_are_rejected(tmp_path: Path) -> None:
    store = SegmentStore(tmp_path / "store")
    rev = _v2_revision()
    manifest = _manifest(rev)
    store.save_revision(TREE, rev)
    for doc_id, manifest_id in (
        ("../x", manifest.manifest_id),
        ("doc", "../" + "a" * 61),
        ("a.b", "a" * 64),
        ("doc", "A" * 64),
    ):
        with pytest.raises(ValueError):
            store.load_partial(TREE, doc_id, manifest_id)
    with pytest.raises(ValueError):
        store.load_partial("../t", "doc", manifest.manifest_id)
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "store" / TREE / "segments" / "partial").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        store.save_partial(TREE, manifest)
    with pytest.raises(ValueError, match="symlink"):
        store.load_partial(TREE, "doc", manifest.manifest_id)
    assert list(outside.iterdir()) == []


def test_symlinked_manifest_file_is_not_followed(tmp_path: Path) -> None:
    store = SegmentStore(tmp_path)
    rev = _v2_revision()
    manifest = _manifest(rev)
    store.save_revision(TREE, rev)
    target = tmp_path / "elsewhere.json"
    target.write_text(manifest.model_dump_json(), encoding="utf-8")
    directory = tmp_path / TREE / "segments" / "partial"
    directory.mkdir(parents=True)
    (directory / f"doc.{manifest.manifest_id}.json").symlink_to(target)
    with pytest.raises(ValueError, match="symlink"):
        store.load_partial(TREE, "doc", manifest.manifest_id)
    assert store._list_partials(TREE) == []


# --------------------------------------------------------------------------- publication


def test_publish_pins_every_root_of_the_document(tmp_path: Path) -> None:
    env, rev = _env(tmp_path)
    manifest = _manifest(rev)
    tx = env.tx()
    tx.set_revision(rev)
    tx.set_partial(manifest)
    ref = {"revision": rev.revision, "manifest_id": manifest.manifest_id}
    assert [r["partial_ref"] for r in _roots(tx.tree)] == [ref, ref]
    assert "partial_ref" not in _roots(tx.tree, "other")[0]
    assert env.store.load(TREE) == env.tree  # staging alone publishes nothing
    report = env.publish(tx)
    tree = env.store.load(TREE)
    assert report.generation == 1
    assert [r["partial_ref"] for r in _roots(tree)] == [ref, ref]
    assert env.segments.load_partial(TREE, "doc", manifest.manifest_id) == manifest
    assert env.segments.has_revision(TREE, "doc", rev.revision)


def test_set_partial_rejects_inconsistent_staging(tmp_path: Path) -> None:
    env, rev = _env(tmp_path)
    manifest = _manifest(rev)
    tx = env.tx()
    with pytest.raises(ValueError, match="missing revision"):
        tx.set_partial(manifest)  # revision neither staged nor stored
    tx.set_revision(rev)
    tx.tree["structure"][0]["revision"] = "e" * 16
    with pytest.raises(ValueError, match="does not match"):
        tx.set_partial(manifest)
    stranger = _manifest(_v2_revision("nodoc", [(1, "Nothing here.")]))
    tx.set_revision(_v2_revision("nodoc", [(1, "Nothing here.")]))
    with pytest.raises(ValueError, match="no root"):
        tx.set_partial(stranger)
    assert all("partial_ref" not in n for n in tx.tree["structure"])  # nothing mutated on failure


def _fail(*_a: Any, **_k: Any) -> None:
    raise OSError("injected failure")


@pytest.mark.parametrize(
    "point", ["save_partial", "fsync_partial_dir", "save_revision", "stale", "missing_matrix", "bad_matrix"]
)
def test_publication_failure_keeps_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, point: str) -> None:
    """Injected artifact/fsync/stale-generation failures preserve the old snapshot and old readers."""
    env, rev = _env(tmp_path)
    # an old, already published snapshot with manifest M0 that readers still hold
    old_manifest = _manifest(rev)
    tx0 = env.tx()
    tx0.set_revision(rev)
    tx0.set_partial(old_manifest)
    env.publish(tx0)
    before = env.tree_bytes()
    old_files = sorted(p.name for p in (tmp_path / TREE / "segments" / "partial").iterdir())

    store = NodeEmbeddingStore(tmp_path, "m1", DIM)
    new_manifest = _with_matrix(_manifest(rev), store.build_fragment_matrix(TREE, _manifest(rev), _embed))
    tx = env.tx()
    tx.set_partial(new_manifest)
    if point == "save_partial":
        monkeypatch.setattr(SegmentStore, "save_partial", _fail)
    elif point == "fsync_partial_dir":
        real = WriteTransaction._fsync_bodies_dir

        def flaky(path: Path) -> None:
            if path.name == "partial":
                raise OSError("injected fsync failure")
            real(path)

        monkeypatch.setattr(WriteTransaction, "_fsync_bodies_dir", staticmethod(flaky))
    elif point == "save_revision":
        tx.set_revision(rev)
        monkeypatch.setattr(SegmentStore, "save_revision", _fail)
    elif point == "stale":
        rival = env.tx()
        rival.tree["structure"].append({"title": "rival", "node_id": "0009", "nodes": []})
        env.publish(rival)
        before = env.tree_bytes()
    elif point == "missing_matrix":
        (tmp_path / TREE / "embeddings" / "fragments" / f"{new_manifest.matrix_id}.json").unlink()
    elif point == "bad_matrix":
        npy = tmp_path / TREE / "embeddings" / "fragments" / f"{new_manifest.matrix_id}.npy"
        npy.write_bytes(npy.read_bytes()[:-4] + b"\x00\x00\x00\x00")

    expected = (
        StaleGenerationError
        if point == "stale"
        else (OSError if point != "missing_matrix" and point != "bad_matrix" else ValueError)
    )
    with pytest.raises(expected):
        env.publish(tx)
    assert env.tree_bytes() == before  # the previous snapshot file is untouched
    snapshot = env.store.load(TREE)
    if point != "stale":
        assert [r["partial_ref"]["manifest_id"] for r in _roots(snapshot)] == [old_manifest.manifest_id] * 2
    assert env.segments.load_partial(TREE, "doc", old_manifest.manifest_id) == old_manifest
    monkeypatch.undo()
    # no tree ever pointed at the new manifest, and the old artifacts are intact
    assert all(r.get("partial_ref", {}).get("manifest_id") != new_manifest.manifest_id for r in _roots(snapshot))
    assert set(old_files) <= {p.name for p in (tmp_path / TREE / "segments" / "partial").iterdir()}


def test_retry_after_failed_publication_succeeds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env, rev = _env(tmp_path)
    manifest = _manifest(rev)
    tx = env.tx()
    tx.set_revision(rev)
    tx.set_partial(manifest)
    real = WriteTransaction._fsync_bodies_dir

    def flaky(path: Path) -> None:
        if path.name == "partial":
            raise OSError("boom")
        real(path)

    monkeypatch.setattr(WriteTransaction, "_fsync_bodies_dir", staticmethod(flaky))
    with pytest.raises(OSError):
        env.publish(tx)
    monkeypatch.undo()
    # the manifest file was written before the failure; an identical retry reuses it
    retry = env.tx()
    retry.set_revision(rev)
    retry.set_partial(manifest)
    assert env.publish(retry).generation == 1
    assert _roots(env.store.load(TREE))[0]["partial_ref"]["manifest_id"] == manifest.manifest_id


def test_missing_referenced_manifest_blocks_unrelated_publication(tmp_path: Path) -> None:
    env, rev = _env(tmp_path)
    manifest = _manifest(rev)
    tx = env.tx()
    tx.set_revision(rev)
    tx.set_partial(manifest)
    env.publish(tx)
    env.segments._partial_path(TREE, "doc", manifest.manifest_id).unlink()
    before = env.tree_bytes()
    follow = env.tx()
    follow.tree["structure"].append({"title": "n", "node_id": "0010", "nodes": []})
    with pytest.raises(ValueError, match="missing manifest"):
        env.publish(follow)
    assert env.tree_bytes() == before


def test_no_provider_call_during_publication(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env, rev = _env(tmp_path)
    store = NodeEmbeddingStore(tmp_path, "m1", DIM)
    prepared = _manifest(rev)
    manifest = _with_matrix(prepared, store.build_fragment_matrix(TREE, prepared, _embed))  # prepared outside the lock

    def forbidden(*_a: Any, **_k: Any) -> None:
        raise AssertionError("provider/embedding call during publication")

    monkeypatch.setattr(NodeEmbeddingStore, "build_fragment_matrix", forbidden)
    monkeypatch.setattr(NodeEmbeddingStore, "get_or_embed", forbidden)
    tx = env.tx()
    tx.set_revision(rev)
    tx.set_partial(manifest)
    assert env.publish(tx).generation == 1
    assert env.segments.load_partial(TREE, "doc", manifest.manifest_id).matrix_id == manifest.matrix_id


def test_concurrent_writers_do_not_both_publish(tmp_path: Path) -> None:
    env, rev = _env(tmp_path)
    manifest = _manifest(rev)
    txs = []
    for _ in range(2):
        tx = env.tx()
        tx.set_revision(rev)
        tx.set_partial(manifest)
        txs.append(tx)

    async def race() -> list[Any]:
        return await asyncio.gather(*(tx.publish() for tx in txs), return_exceptions=True)

    results = asyncio.run(race())
    assert sum(isinstance(r, StaleGenerationError) for r in results) == 1
    assert sum(not isinstance(r, BaseException) for r in results) == 1
    assert _roots(env.store.load(TREE))[0]["partial_ref"]["manifest_id"] == manifest.manifest_id


# --------------------------------------------------------------------------- retention


def _two_generations(tmp_path: Path) -> tuple[Env, DocumentRevision, OffsetManifest, OffsetManifest]:
    """Generation 1 pins M1; generation 2 reindexes the same revision with a matrix-bearing M2."""
    env, rev = _env(tmp_path)
    first = _manifest(rev)
    tx = env.tx()
    tx.set_revision(rev)
    tx.set_partial(first)
    env.publish(tx)
    store = NodeEmbeddingStore(tmp_path, "m1", DIM)
    second = _with_matrix(first, store.build_fragment_matrix(TREE, first, _embed))
    assert second.manifest_id != first.manifest_id and second.revision == first.revision
    return env, rev, first, second


def test_manifest_retention_and_paths(tmp_path: Path) -> None:
    """Same revision, new manifest: grace restarts at dereference; shared matrices outlive old manifests."""
    env, rev, first, second = _two_generations(tmp_path)
    first_path = env.segments._partial_path(TREE, "doc", first.manifest_id)
    _age(first_path, 10_000)  # M1 was published long ago
    tx = env.tx(grace_s=3600)
    tx.set_partial(second)
    env.publish(tx)
    assert time.time() - first_path.stat().st_mtime < 60  # grace restarted when M2 replaced it
    assert first_path.exists()  # a reader of the previous snapshot still finds it
    assert env.segments.has_revision(TREE, "doc", rev.revision)  # same-revision reindex keeps the revision live

    tree = env.store.load(TREE)
    second_path = env.segments._partial_path(TREE, "doc", second.manifest_id)
    matrix_files = sorted((tmp_path / TREE / "embeddings" / "fragments").iterdir())
    assert len(matrix_files) == 2
    for path in (first_path, second_path, *matrix_files):
        _age(path, 10_000)
    # inside the grace period nothing is deleted; the live M2 and its matrix stay forever
    _age(first_path, 100)
    assert env.segments.sweep_unreferenced(TREE, tree, max_age_s=3600) == 0
    _age(first_path, 10_000)
    removed = env.segments.sweep_unreferenced(TREE, tree, max_age_s=3600)
    assert removed == 1 and not first_path.exists()
    assert second_path.exists() and all(p.exists() for p in matrix_files)
    assert env.segments.load_partial(TREE, "doc", second.manifest_id) == second


def test_shared_matrix_is_kept_while_any_retained_manifest_references_it(tmp_path: Path) -> None:
    env, rev, first, second = _two_generations(tmp_path)
    store = NodeEmbeddingStore(tmp_path, "m1", DIM)
    matrix_files = sorted((tmp_path / TREE / "embeddings" / "fragments").iterdir())
    # a third manifest of another (retained) revision sharing the very same matrix id
    third = second.model_copy(update={"manifest_id": "c" * 64})
    third_path = env.segments._partial_dir(TREE) / f"zdoc.{'c' * 64}.json"
    third_path.parent.mkdir(parents=True, exist_ok=True)
    third_path.write_text(third.model_dump_json(), encoding="utf-8")
    bare_tree = {"structure": []}
    for path in matrix_files:
        _age(path, 10_000)
    _age(env.segments._partial_path(TREE, "doc", first.manifest_id), 10_000)
    # nothing in the tree references anything: only the grace period of retained manifests protects them
    assert env.segments.sweep_unreferenced(TREE, bare_tree, max_age_s=3600) == 1  # only the aged M1
    # M2 (young) and the zdoc manifest are retained, so the shared matrix survives
    assert all(p.exists() for p in matrix_files)
    # once every manifest that names the matrix is aged out, the matrix goes too
    for path in env.segments._partial_dir(TREE).iterdir():
        _age(path, 10_000)
    env.segments.sweep_unreferenced(TREE, bare_tree, max_age_s=3600)
    assert not any(p.exists() for p in matrix_files)
    assert store.load_fragment_matrix(TREE, second.matrix_id) is None


def test_fresh_unreferenced_matrix_survives_cleanup_while_being_prepared(tmp_path: Path) -> None:
    """A matrix prepared outside the lock (not yet published) is protected by the grace period."""
    env, rev = _env(tmp_path)
    store = NodeEmbeddingStore(tmp_path, "m1", DIM)
    matrix_id = store.build_fragment_matrix(TREE, _manifest(rev), _embed)
    assert env.segments.sweep_unreferenced(TREE, {"structure": []}, max_age_s=3600) == 0
    assert store.load_fragment_matrix(TREE, matrix_id) is not None
    fragments = tmp_path / TREE / "embeddings" / "fragments"
    for path in fragments.iterdir():
        _age(path, 10_000)
    assert env.segments.sweep_unreferenced(TREE, {"structure": []}, max_age_s=3600) == 2
    assert store.load_fragment_matrix(TREE, matrix_id) is None


def test_unreadable_retained_manifest_blocks_matrix_deletion(tmp_path: Path) -> None:
    env, rev, first, second = _two_generations(tmp_path)
    broken = env.segments._partial_dir(TREE) / f"zdoc.{'d' * 64}.json"
    broken.write_text("not json", encoding="utf-8")
    matrices = list((tmp_path / TREE / "embeddings" / "fragments").iterdir())
    for path in matrices:
        _age(path, 10_000)
    env.segments.sweep_unreferenced(TREE, {"structure": []}, max_age_s=3600)
    assert all(p.exists() for p in matrices)  # conservative: the broken manifest may name any matrix


def test_mark_superseded_only_touches_valid_existing_manifests(tmp_path: Path) -> None:
    env, rev, first, _second = _two_generations(tmp_path)
    path = env.segments._partial_path(TREE, "doc", first.manifest_id)
    _age(path, 10_000)
    touched = env.segments.mark_superseded(
        TREE, [], partials=[("doc", first.manifest_id), ("doc", "e" * 64), ("../x", "bad"), ("doc", "short")]
    )
    assert touched == 1
    assert time.time() - path.stat().st_mtime < 60


def test_delete_tree_cleans_its_namespace_only(tmp_path: Path) -> None:
    env, rev, first, second = _two_generations(tmp_path)
    mine = env.segments
    # another tree sharing the storage dir must not be touched
    other_rev = _v2_revision("keep", [(1, "Keep me.")])
    mine.save_revision("other", other_rev)
    mine.save_partial("other", _manifest(other_rev))
    removed = mine.delete_tree(TREE)
    assert removed >= 3  # revision(s) + manifest + matrix artifacts
    assert not (tmp_path / TREE / "segments").exists()
    assert not (tmp_path / TREE / "embeddings" / "fragments").exists()
    assert mine.list_revisions("other") == [("keep", other_rev.revision)]
    assert len(mine._list_partials("other")) == 1


def test_manifest_json_is_plain_data(tmp_path: Path) -> None:
    store = SegmentStore(tmp_path)
    rev = _v2_revision()
    manifest = _manifest(rev)
    store.save_revision(TREE, rev)
    path = store.save_partial(TREE, manifest)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["manifest_id"] == manifest.manifest_id and data["revision"] == rev.revision
