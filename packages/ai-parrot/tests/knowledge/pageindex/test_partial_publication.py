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


# --------------------------------------------------------------------------- toolkit: imports, rebuild, lifecycle
# (TASK-6454) Real PageIndexToolkit writes; only the PDF builder and the embedding provider are stubbed.

import copy  # noqa: E402
from contextlib import asynccontextmanager  # noqa: E402

from parrot.knowledge.pageindex import generation as generation_module  # noqa: E402
from parrot.knowledge.pageindex.segments import revision_id, segment_pages as _segment_pages  # noqa: E402
from parrot.knowledge.pageindex.toolkit import PageIndexToolkit  # noqa: E402
from parrot.knowledge.pageindex.utils import structure_to_list  # noqa: E402

OTHER_PAGES = [
    (1, "# Ch 1\n\nOther intro.\n\n## 1.1 Scope\n\nOther scope."),
    (2, "# Ch 2\n\nOther second chapter."),
    (3, ""),
]
BOOK_PAGES = [(1, "# Ch 1\n\nIntro.\n\n## 1.1 Scope\n\nScope."), (2, "# Ch 2\n\nSecond chapter text."), (3, "")]
MD = "# Guide\n\nOpening paragraph of the guide.\n\n## Setup\n\nInstall the tool.\n\nThen configure it.\n"
EBOOK = [
    {"section_id": "s1", "title": "Book", "content": "Opening words.", "toc_order": 0, "source_uri": "book.epub"},
    {
        "section_id": "s2",
        "title": "Chapter",
        "content": "Chapter text.\n\nSecond paragraph.",
        "parent_id": "s1",
        "toc_order": 1,
        "source_uri": "book.epub",
    },
]


@pytest.fixture
def stubbed(monkeypatch: pytest.MonkeyPatch) -> None:
    approx = lambda text, model="gpt-4o": max(1, len(text or ""))  # noqa: E731
    monkeypatch.setattr("parrot.knowledge.pageindex.utils.count_tokens", approx)
    monkeypatch.setattr("parrot.knowledge.pageindex.md_builder.count_tokens", approx)
    monkeypatch.setattr(
        "parrot.knowledge.pageindex.toolkit.get_injection_scoring_engine", lambda force_reresolve=False: None
    )


class Embedder:
    """Counting embedding provider that can fail on demand and probe the tree lock while it runs."""

    def __init__(self) -> None:
        self.calls = 0
        self.fail = 0
        self.probe: Any = None

    def __call__(self, texts: list[str]) -> np.ndarray:
        self.calls += 1
        if self.probe is not None:
            self.probe()
        if self.fail:
            self.fail -= 1
            raise RuntimeError("provider down")
        return _embed(texts)


def _toolkit(tmp_path: Path, *, vec: bool = True, **kwargs: Any) -> tuple[PageIndexToolkit, Embedder]:
    tk = PageIndexToolkit(
        storage_dir=tmp_path, use_vec_rank=vec, embedding_model="m1", embedding_dimension=DIM, **kwargs
    )
    embedder = Embedder()
    if vec:
        tk._embed_fn = embedder
    return tk, embedder


def _book_structure() -> list[dict[str, Any]]:
    return [
        {
            "title": "Ch 1",
            "node_id": "0000",
            "start_index": 1,
            "end_index": 1,
            "structure_source": "layout",
            "anchor": {"page": 1, "ordinal": 0},
            "nodes": [
                {
                    "title": "1.1 Scope",
                    "node_id": "0001",
                    "start_index": 1,
                    "end_index": 1,
                    "structure_source": "layout",
                    "anchor": {"page": 1, "ordinal": 2},
                }
            ],
        },
        {
            "title": "Ch 2",
            "node_id": "0002",
            "start_index": 2,
            "end_index": 2,
            "structure_source": "layout",
            "anchor": {"page": 2, "ordinal": 0},
        },
    ]


def _stub_builder(monkeypatch: pytest.MonkeyPatch, pages: list[tuple[int, str]] = BOOK_PAGES) -> None:
    """Replace only the PDF extraction; ``_segments`` come from the real ``segment_pages`` like the builder's."""

    async def fake_build(doc: Any, adapter: Any, options: Any = None, **kwargs: Any) -> dict[str, Any]:
        return {
            "doc_name": "book.pdf",
            "structure": _book_structure(),
            "_node_markdown": {},
            "_pages": list(pages),
            "_segments": _segment_pages(pages),
            "structure_source": "layout",
            "structure_report": {"source": "layout", "confidence": 0.9},
        }

    monkeypatch.setattr("parrot.knowledge.pageindex.toolkit.build_page_index", fake_build)


async def _import_book(tk: PageIndexToolkit, tmp_path: Path, name: str = "book.pdf", body: bytes = b"%PDF-1") -> dict:
    pdf = tmp_path / name
    pdf.write_bytes(body)
    return await tk.import_pdf("t", str(pdf), structure_mode="layout")


def _doc_roots(tk: PageIndexToolkit, doc_id: str) -> list[dict[str, Any]]:
    return [n for n in tk._load_tree("t")["structure"] if n.get("doc_id") == doc_id]


def _generation(tk: PageIndexToolkit) -> int:
    return tk._load_tree("t")["generation"]["id"]


def _tree_file(tmp_path: Path) -> bytes:
    return (tmp_path / "t.json").read_bytes()


def _lock_spy(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """Count how often, and for how long, the real tree lock is held."""
    state = {"held": 0, "entered": 0}
    real = generation_module.tree_lock

    @asynccontextmanager
    async def spy(*args: Any, **kwargs: Any):
        async with real(*args, **kwargs):
            state["held"] += 1
            state["entered"] += 1
            try:
                yield
            finally:
                state["held"] -= 1

    monkeypatch.setattr(generation_module, "tree_lock", spy)
    return state


@pytest.mark.asyncio
@pytest.mark.parametrize("optimize", [True, False])
async def test_partial_index_lifecycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stubbed: None, optimize: bool
) -> None:
    """Canonical rebuild is explicit, idempotent and denied under read-only."""
    _stub_builder(monkeypatch)
    lock = _lock_spy(monkeypatch)
    tk, embedder = _toolkit(tmp_path, optimize_on_import=optimize)
    held_seen: list[int] = []
    embedder.probe = lambda: held_seen.append(lock["held"])
    await tk.create_tree("t")

    result = await _import_book(tk, tmp_path)

    # AC-1: the import published a v2 revision, its manifest and a reference on EVERY root, atomically.
    assert result["partial_ready"] is True and "partial_action" not in result
    doc_id = result["doc_id"]
    rev = SegmentStore(tmp_path).load_revision("t", doc_id, result["revision"])
    assert rev is not None and rev.segmenter == "v2"
    assert result["revision"] != revision_id(rev.segments)  # layout is part of the identity
    # the trailing blank page exists only in the captured extraction: segments alone cannot rebuild it
    assert [u.unit_id for u in _units_from_revision(rev)] == ["page:1", "page:2"]
    roots = _doc_roots(tk, doc_id)
    assert len(roots) == 2
    refs = {(r["partial_ref"]["revision"], r["partial_ref"]["manifest_id"]) for r in roots}
    assert len(refs) == 1 and next(iter(refs))[0] == rev.revision
    manifest = tk._segment_store.load_partial("t", doc_id, next(iter(refs))[1])
    assert manifest is not None and manifest.matrix_id is not None and manifest.embedding_model == "m1"
    assert canonical_revision_id(rev.segments, manifest.units) == rev.revision
    # canonical text is exact, blank pages are kept, and every span maps verbatim (no str.find involved)
    assert [u.unit_id for u in manifest.units] == ["page:1", "page:2", "page:3"]
    assert [u.text for u in manifest.units[:2]] == [BOOK_PAGES[0][1], BOOK_PAGES[1][1]]
    assert manifest.units[2].text == "" and manifest.units[2].spans == []
    by_seq = {s.seq: s for s in rev.segments}
    for unit in manifest.units:
        for span in unit.spans:
            assert (
                unit.text[span.unit_start : span.unit_end]
                == by_seq[span.seq].text[span.segment_start : span.segment_end]
            )
    # the provider ran, and never while the tree lock was held; the publication itself did take the lock
    assert embedder.calls >= 1 and held_seen and set(held_seen) == {0} and lock["entered"] >= 1

    # explicit rebuild of unchanged content is idempotent: same artifacts, no new generation, no provider call
    generation, calls, tree_bytes = _generation(tk), embedder.calls, _tree_file(tmp_path)
    first = await tk.index_partial("t", doc_id)
    second = await tk.index_partial("t", doc_id)
    assert first == second
    assert set(first) == {"tree_name", "doc_id", "revision", "manifest_id", "generation", "windows", "semantic_status"}
    assert first["manifest_id"] == manifest.manifest_id and first["windows"] == len(manifest.windows)
    assert first["revision"] == rev.revision and first["generation"] == generation
    assert first["semantic_status"] == "ready"
    assert _generation(tk) == generation and _tree_file(tmp_path) == tree_bytes and embedder.calls == calls


@pytest.mark.asyncio
async def test_index_partial_is_a_write_tool_denied_before_any_provider_or_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stubbed: None
) -> None:
    _stub_builder(monkeypatch)
    tk, embedder = _toolkit(tmp_path)
    await tk.create_tree("t")
    doc_id = (await _import_book(tk, tmp_path))["doc_id"]
    assert "pageindex_index_partial" in PageIndexToolkit.write_tools
    read_only, ro_embedder = _toolkit(tmp_path, read_only=True)
    assert "pageindex_index_partial" not in {tool.name for tool in read_only.get_tools()}
    assert "pageindex_index_partial" in {tool.name for tool in tk.get_tools()}
    before, calls = _tree_file(tmp_path), ro_embedder.calls
    from parrot.knowledge.pageindex import PageIndexWriteDenied

    with pytest.raises(PageIndexWriteDenied):
        await read_only.index_partial("t", doc_id)
    assert _tree_file(tmp_path) == before and ro_embedder.calls == calls == 0


@pytest.mark.asyncio
async def test_rebuild_retries_after_provider_failure_and_never_resurrects_edited_docs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stubbed: None
) -> None:
    _stub_builder(monkeypatch)
    lock = _lock_spy(monkeypatch)
    tk, embedder = _toolkit(tmp_path)
    await tk.create_tree("t")
    tk._embed_fn = None  # imported while no provider is configured: lexical-only manifest
    result = await _import_book(tk, tmp_path)
    doc_id = result["doc_id"]
    ref = _doc_roots(tk, doc_id)[0]["partial_ref"]
    assert tk._segment_store.load_partial("t", doc_id, ref["manifest_id"]).matrix_id is None

    tk._embed_fn = embedder
    embedder.fail = 1
    before, generation = _tree_file(tmp_path), _generation(tk)
    with pytest.raises(RuntimeError, match="provider down"):
        await tk.index_partial("t", doc_id)
    assert _tree_file(tmp_path) == before and _generation(tk) == generation  # snapshot untouched
    assert lock["held"] == 0  # a failed attempt leaves nothing locked

    done = await tk.index_partial("t", doc_id)  # retry succeeds
    assert done["semantic_status"] == "ready" and done["generation"] == generation + 1
    assert done["manifest_id"] != ref["manifest_id"]
    assert {r["partial_ref"]["manifest_id"] for r in _doc_roots(tk, doc_id)} == {done["manifest_id"]}
    assert (await tk.index_partial("t", doc_id)) == done  # and the retry itself is idempotent

    # an edit that lands first wins: the rebuild must not resurrect eligibility
    child = next(n for n in structure_to_list(tk._load_tree("t")["structure"]) if n["title"] == "1.1 Scope")
    await tk.update_node_content("t", child["node_id"], "edited")
    with pytest.raises(PartialSearchError) as err:
        await tk.index_partial("t", doc_id)
    assert err.value.code == "reindex_required"
    assert all("partial_ref" not in r for r in _doc_roots(tk, doc_id))


@pytest.mark.asyncio
async def test_concurrent_rebuild_and_edit_never_leave_a_stale_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stubbed: None
) -> None:
    _stub_builder(monkeypatch)
    tk, embedder = _toolkit(tmp_path)
    await tk.create_tree("t")
    tk._embed_fn = None
    doc_id = (await _import_book(tk, tmp_path))["doc_id"]
    tk._embed_fn = embedder  # the rebuild has real work (embeddings) to race the edit with
    child = next(n for n in structure_to_list(tk._load_tree("t")["structure"]) if n["title"] == "1.1 Scope")

    outcomes = await asyncio.gather(
        tk.index_partial("t", doc_id),
        tk.update_node_content("t", child["node_id"], "edited body"),
        return_exceptions=True,
    )

    assert not isinstance(outcomes[1], BaseException)  # the edit always lands
    if isinstance(outcomes[0], BaseException):
        assert isinstance(outcomes[0], PartialSearchError) and outcomes[0].code == "reindex_required"
    final = {r.get("partial_ref") and r["partial_ref"]["manifest_id"] for r in _doc_roots(tk, doc_id)}
    assert final == {None}  # whichever order won, the edited document is not partial-eligible
    tk._drop_cached("t")  # and the persisted tree says the same
    assert all("partial_ref" not in r for r in _doc_roots(tk, doc_id))


@pytest.mark.asyncio
async def test_markdown_and_ebook_imports_capture_canonical_sections(tmp_path: Path, stubbed: None) -> None:
    tk, embedder = _toolkit(tmp_path)
    await tk.create_tree("t")
    md = await tk.insert_markdown("t", MD, doc_name="Guide.md")
    ebook = await tk.insert_ebook("t", EBOOK)
    store = SegmentStore(tmp_path)
    for result in (md, ebook):
        assert result["partial_ready"] is True
        rev = store.load_revision("t", result["doc_id"], result["revision"])
        assert rev.segmenter == "v2"
        roots = _doc_roots(tk, result["doc_id"])
        manifest = store.load_partial("t", result["doc_id"], roots[0]["partial_ref"]["manifest_id"])
        assert manifest is not None and manifest.matrix_id is not None
        assert all(unit.unit_id.startswith("section:") and unit.page is None for unit in manifest.units)
        # every segment text is reachable verbatim through its span (no page invented for an unpaged source)
        covered = {span.seq for unit in manifest.units for span in unit.spans}
        assert covered == {segment.seq for segment in rev.segments}
    assert embedder.calls >= 2


@pytest.mark.asyncio
async def test_reimport_readiness(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stubbed: None) -> None:
    """Legacy dedup reports required migration without duplicating a document."""
    _stub_builder(monkeypatch)
    tk, _embedder = _toolkit(tmp_path)
    await tk.create_tree("t")

    # first import is v2; importing the same source again is a dedup that reports readiness, adds nothing
    first = await _import_book(tk, tmp_path)
    shape, generation = _tree_file(tmp_path), _generation(tk)
    again = await _import_book(tk, tmp_path)
    assert again["reused"] is True and again["doc_id"] == first["doc_id"] and again["partial_ready"] is True
    assert _tree_file(tmp_path) == shape and _generation(tk) == generation

    # a legacy (v1) document: produced by the real v1 path (no canonical map prepared)
    async def no_map(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(tk, "_prepare_partial", no_map)
    legacy = await _import_book(tk, tmp_path, name="old.pdf", body=b"%PDF-legacy")
    assert legacy["partial_ready"] is False and legacy["partial_action"] == "reimport_required"
    rev = SegmentStore(tmp_path).load_revision("t", legacy["doc_id"], legacy["revision"])
    assert rev.segmenter == "v1" and rev.revision == revision_id(rev.segments)  # v1 hash/format untouched
    assert all("partial_ref" not in root for root in _doc_roots(tk, legacy["doc_id"]))

    shape, generation = _tree_file(tmp_path), _generation(tk)
    dedup = await _import_book(tk, tmp_path, name="old.pdf", body=b"%PDF-legacy")
    assert dedup["reused"] is True and dedup["doc_id"] == legacy["doc_id"] and dedup["revision"] == legacy["revision"]
    assert dedup["partial_ready"] is False and dedup["partial_action"] == "reimport_required"
    assert _tree_file(tmp_path) == shape and _generation(tk) == generation  # no duplicate, no migration claimed
    assert len(_doc_roots(tk, legacy["doc_id"])) == 2
    # the v1 document stays readable through the legacy readers
    read = await tk.read_segments("t", legacy["doc_id"])
    assert read["segments"] and read["revision"] == legacy["revision"]

    # explicit rebuild never invents the missing canonical text
    with pytest.raises(PartialSearchError) as err:
        await tk.index_partial("t", legacy["doc_id"])
    assert err.value.code == "reindex_required" and err.value.details["doc_id"] == legacy["doc_id"]
    assert _tree_file(tmp_path) == shape and _generation(tk) == generation
    assert not (tmp_path / "t" / "segments" / "partial" / f"{legacy['doc_id']}.json").exists()
    with pytest.raises(KeyError):
        await tk.index_partial("t", "missing-doc")

    # complete re-import: drop the legacy roots, import again, and the new revision is mapped
    monkeypatch.delattr(tk, "_prepare_partial")
    while _doc_roots(tk, legacy["doc_id"]):
        await tk.delete_node("t", _doc_roots(tk, legacy["doc_id"])[0]["node_id"])
    fresh = await _import_book(tk, tmp_path, name="old.pdf", body=b"%PDF-legacy")
    assert fresh["reused"] is False and fresh["partial_ready"] is True
    assert fresh["revision"] != legacy["revision"]


@pytest.mark.asyncio
async def test_legacy_index_segments_document_requires_reimport(tmp_path: Path, stubbed: None) -> None:
    """``index_segments`` never invents pages or canonical text; the rebuild reports reindex_required."""
    tk, embedder = _toolkit(tmp_path)
    await tk.create_tree("t")
    await tk.add_node("t", "Legacy", body="Legacy body text.\n\nSecond paragraph.")
    indexed = await tk.index_segments("t")
    doc_id = indexed["documents"][0]["doc_id"]
    before = _tree_file(tmp_path)
    with pytest.raises(PartialSearchError) as err:
        await tk.index_partial("t", doc_id)
    assert err.value.code == "reindex_required"
    assert _tree_file(tmp_path) == before and embedder.calls == 0
    assert tk._segment_store.load_revision("t", doc_id, indexed["documents"][0]["revision"]).segmenter == "v1"


@pytest.mark.asyncio
async def test_edit_delete_optimize_rename(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stubbed: None) -> None:
    """Document edits invalidate partial eligibility and tree mutations retain ownership."""
    _stub_builder(monkeypatch)
    tk, embedder = _toolkit(tmp_path)
    await tk.create_tree("t")
    book = await _import_book(tk, tmp_path)
    _stub_builder(monkeypatch, OTHER_PAGES)
    other = await _import_book(tk, tmp_path, name="other.pdf", body=b"%PDF-other")
    doc_id, other_id = book["doc_id"], other["doc_id"]
    manifest_id = _doc_roots(tk, doc_id)[0]["partial_ref"]["manifest_id"]
    matrix_id = tk._segment_store.load_partial("t", doc_id, manifest_id).matrix_id
    old_snapshot = copy.deepcopy(tk._load_tree("t"))  # a reader holding the previous generation

    # optimize keeps text and maps: references and artifacts of every document survive it
    await tk.optimize("t", apply=True)
    for identifier in (doc_id, other_id):
        roots = _doc_roots(tk, identifier)
        assert roots and all(r["partial_ref"]["manifest_id"] for r in roots)
        assert len({r["partial_ref"]["manifest_id"] for r in roots}) == 1
        assert tk._partial_ready("t", tk._load_tree("t"), identifier)
    manifest_id = _doc_roots(tk, doc_id)[0]["partial_ref"]["manifest_id"]

    # editing ONE child body retires EVERY root of that document, in one publication, and only that document
    generation = _generation(tk)
    child = next(
        n
        for n in structure_to_list(tk._load_tree("t")["structure"])
        if n["title"] == "1.1 Scope" and n["doc_id"] == doc_id
    )
    await tk.update_node_content("t", child["node_id"], "A different body.")
    assert _generation(tk) == generation + 1
    edited_roots = _doc_roots(tk, doc_id)
    assert len(edited_roots) == 2
    assert all("partial_ref" not in r and r["partial_invalid"] == "body_edited" for r in edited_roots)
    assert all("partial_ref" in r for r in _doc_roots(tk, other_id))
    assert tk._partial_ready("t", tk._load_tree("t"), doc_id) is False
    with pytest.raises(PartialSearchError) as err:
        await tk.index_partial("t", doc_id)
    assert err.value.code == "reindex_required"
    # the previous snapshot still resolves its manifest during the grace period
    old_ref = _doc_roots_of(old_snapshot, doc_id)[0]["partial_ref"]["manifest_id"]
    assert old_ref == manifest_id and tk._segment_store.load_partial("t", doc_id, old_ref) is not None
    # once aged past the grace period the superseded manifest and its matrix are swept
    store = tk._segment_store
    for path in list((tmp_path / "t" / "segments" / "partial").iterdir()) + list(
        (tmp_path / "t" / "embeddings" / "fragments").iterdir()
    ):
        _age(path, 10_000)
    assert store.sweep_unreferenced("t", tk._load_tree("t"), max_age_s=3600) >= 2
    assert store.load_partial("t", doc_id, manifest_id) is None
    assert NodeEmbeddingStore(tmp_path, "m1", DIM).load_fragment_matrix("t", matrix_id) is None
    other_ref = _doc_roots(tk, other_id)[0]["partial_ref"]["manifest_id"]
    assert store.load_partial("t", other_id, other_ref) is not None  # the untouched document keeps its artifacts

    # deleting one root keeps the remaining roots' references; deleting all of them drops the document
    first_root, second_root = _doc_roots(tk, other_id)
    await tk.delete_node("t", first_root["node_id"])
    assert [r["partial_ref"]["manifest_id"] for r in _doc_roots(tk, other_id)] == [other_ref]
    assert tk._partial_ready("t", tk._load_tree("t"), other_id)
    calls = embedder.calls
    await tk.rename_tree("t", "moved")
    moved = tk._load_tree("moved")
    moved_roots = _document_roots_of(moved, other_id)
    assert [r["partial_ref"]["manifest_id"] for r in moved_roots] == [other_ref]
    assert tk._segment_store.load_partial("moved", other_id, other_ref) is not None
    assert tk._segment_store.load_partial("t", other_id, other_ref) is None
    rebuilt = await tk.index_partial("moved", other_id)  # artifacts moved with the tree: nothing to embed again
    assert rebuilt["manifest_id"] == other_ref and embedder.calls == calls
    await tk.delete_tree("moved")
    assert not (tmp_path / "moved").exists()


def _doc_roots_of(tree: dict[str, Any], doc_id: str) -> list[dict[str, Any]]:
    return [n for n in tree["structure"] if n.get("doc_id") == doc_id]


_document_roots_of = _doc_roots_of


@pytest.mark.asyncio
async def test_unmappable_or_nested_imports_stay_legacy_and_never_fake_a_map(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stubbed: None, caplog: pytest.LogCaptureFixture
) -> None:
    """When no verbatim canonical map can be built the import still succeeds as v1, reporting the action."""
    _stub_builder(monkeypatch)
    tk, embedder = _toolkit(tmp_path)
    await tk.create_tree("t")

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise PartialSearchError("source_map_mismatch", {"doc_id": "draft", "limit": 0})

    with monkeypatch.context() as patch:
        patch.setattr("parrot.knowledge.pageindex.toolkit.build_offset_manifest", refuse)
        with caplog.at_level("WARNING", logger="parrot.knowledge.pageindex.toolkit"):
            result = await _import_book(tk, tmp_path)
    assert result["partial_ready"] is False and result["partial_action"] == "reimport_required"
    assert "importing without partial support" in caplog.text
    rev = SegmentStore(tmp_path).load_revision("t", result["doc_id"], result["revision"])
    assert rev.segmenter == "v1" and rev.revision == revision_id(rev.segments)
    assert embedder.calls == 0  # no embeddings are spent on a document that cannot be mapped
    assert all("partial_ref" not in root for root in _doc_roots(tk, result["doc_id"]))
    assert not (tmp_path / "t" / "segments" / "partial").exists()

    # an import nested under another node has no top-level root to carry the reference: legacy v1 as well
    folder = await tk.add_node("t", "Folder")
    nested = await tk.insert_markdown("t", MD, parent_node_id=folder["node_id"], doc_name="Nested.md")
    assert nested["partial_ready"] is False and nested["partial_action"] == "reimport_required"
    nested_rev = SegmentStore(tmp_path).load_revision("t", nested["doc_id"], nested["revision"])
    assert nested_rev.segmenter == "v1"
    with pytest.raises(PartialSearchError) as err:
        await tk.index_partial("t", nested["doc_id"])
    assert err.value.code == "reindex_required"
