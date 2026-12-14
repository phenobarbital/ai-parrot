"""Immutable document-revision files for PageIndex trees (FEAT-840)."""

from __future__ import annotations

import json
import logging
import re
import shutil
import time
import os
from collections import OrderedDict
from pathlib import Path
from typing import Any, Iterable, Optional

from parrot.knowledge.pageindex.content_store import _atomic_write
from parrot.knowledge.pageindex.partial import (
    OffsetManifest,
    PartialSearchError,
    _manifest_id,
    _validate_manifest_and_revision,
    _window_id,
    canonical_revision_id,
)
from parrot.knowledge.pageindex.segments import DocumentRevision
from parrot.knowledge.pageindex.utils import structure_to_list

logger = logging.getLogger("parrot.knowledge.pageindex.segment_store")

_TREE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_DOC_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_REVISION_RE = re.compile(r"^[0-9a-f]{16}$")
_MANIFEST_ID_RE = re.compile(r"^[0-9a-f]{64}$")
_PARTIAL_FILE_RE = re.compile(r"^([A-Za-z0-9_-]{1,64})\.([0-9a-f]{64})\.json$")
_MATRIX_FILE_RE = re.compile(r"^([0-9a-f]{64})\.(npy|json)$")


class SegmentStore:
    """``<storage_dir>/<tree>/segments/<doc_id>.<revision>.json``, written once, read through an LRU."""

    def __init__(self, storage_dir: str | Path, cache_size: int = 8) -> None:
        self._dir = Path(storage_dir)
        self._cache_size = max(1, int(cache_size))
        self._cache: "OrderedDict[tuple[str, str, str], DocumentRevision]" = OrderedDict()

    def segments_dir(self, tree_name: str) -> Path:
        """Return ``<storage_dir>/<tree_name>/segments``; ValueError on a bad name."""
        if not isinstance(tree_name, str) or not _TREE_NAME_RE.fullmatch(tree_name):
            raise ValueError(f"Invalid tree_name {tree_name!r}")
        return self._dir / tree_name / "segments"

    def revision_path(self, tree_name: str, doc_id: str, revision: str) -> Path:
        """Path of one revision file; ValueError on a malformed doc_id or revision."""
        directory = self.segments_dir(tree_name)
        if not isinstance(doc_id, str) or not _DOC_ID_RE.fullmatch(doc_id):
            raise ValueError(f"Invalid doc_id {doc_id!r}")
        if not isinstance(revision, str) or not _REVISION_RE.fullmatch(revision):
            raise ValueError(f"Invalid revision {revision!r}")
        return directory / f"{doc_id}.{revision}.json"

    def _cache_put(self, key: tuple[str, str, str], rev: DocumentRevision) -> None:
        self._cache[key] = rev
        self._cache.move_to_end(key)
        while len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)

    def _cache_evict(self, key: tuple[str, str, str]) -> None:
        self._cache.pop(key, None)

    @staticmethod
    def _scan_state(rev: DocumentRevision) -> tuple[Any, ...]:
        """Scan results of ``rev``: the scorer plus every segment's flags and injection mark."""
        return (
            rev.scored_by,
            [(seg.flags, seg.injection.model_dump() if seg.injection else None) for seg in rev.segments],
        )

    def save_revision(self, tree_name: str, rev: DocumentRevision) -> Path:
        """Write ``rev`` atomically.

        The revision id hashes segment texts only, so an existing file can hold the same text with
        different (or no) injection-scan results. An existing file is left untouched unless ``rev``
        carries scan results (``scored_by`` set) that differ from it, or it is unreadable; in that case it is
        replaced atomically and its cache entry evicted. An unscanned ``rev`` never overwrites a scanned one.
        """
        path = self.revision_path(tree_name, rev.doc_id, rev.revision)
        if path.is_file():
            if rev.segmenter != "v1":
                self._check_revision_identity(path, rev)
            if rev.scored_by is None:
                return path
            try:
                existing = DocumentRevision.model_validate_json(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                existing = None
            if existing is not None and self._scan_state(existing) == self._scan_state(rev):
                return path
            self._cache_evict((tree_name, rev.doc_id, rev.revision))
        _atomic_write(path, rev.model_dump_json())
        return path

    @staticmethod
    def _check_revision_identity(path: Path, rev: DocumentRevision) -> None:
        """Abort when the stored file under this hash holds another segmenter or other segment content."""
        try:
            existing = DocumentRevision.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return  # unreadable bytes are replaced by the caller's normal path

        def shape(item: DocumentRevision) -> list[tuple[Any, ...]]:
            return [(s.seq, s.kind, s.page, s.ordinal, s.section, s.level, s.text) for s in item.segments]

        if existing.segmenter != rev.segmenter or shape(existing) != shape(rev):
            raise ValueError(f"incompatible revision bytes already stored for {rev.doc_id}@{rev.revision}")

    def load_revision(self, tree_name: str, doc_id: str, revision: str) -> Optional[DocumentRevision]:
        """Return the cached/parsed revision, or ``None`` when the file is absent."""
        path = self.revision_path(tree_name, doc_id, revision)
        key = (tree_name, doc_id, revision)
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
            return cached
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        rev = DocumentRevision.model_validate_json(text)
        self._cache_put(key, rev)
        return rev

    # ---- partial manifests (FEAT-1028) ----------------------------------

    def _partial_dir(self, tree_name: str) -> Path:
        """``<storage>/<tree>/segments/partial`` (name-validated, not checked for symlinks)."""
        return self.segments_dir(tree_name) / "partial"

    def _fragments_dir(self, tree_name: str) -> Path:
        """Directory holding the tree's fragment matrices (owned by ``NodeEmbeddingStore``)."""
        self.segments_dir(tree_name)  # validates the name
        return self._dir / tree_name / "embeddings" / "fragments"

    def _assert_contained(self, *paths: Path) -> None:
        """Reject symlinked components and directories that resolve outside the storage root."""
        root = self._dir.resolve()
        for path in paths:
            if path.is_symlink():
                raise ValueError("partial artifacts must not be symlinks")
            if path.is_dir() and not path.resolve().is_relative_to(root):
                raise ValueError("partial artifact path escapes the storage root")

    def _partial_path(self, tree_name: str, doc_id: str, manifest_id: str) -> Path:
        """Validated path of one manifest; ValueError on bad names, symlinks or escapes."""
        directory = self._partial_dir(tree_name)
        if not isinstance(doc_id, str) or not _DOC_ID_RE.fullmatch(doc_id):
            raise ValueError(f"Invalid doc_id {doc_id!r}")
        if not isinstance(manifest_id, str) or not _MANIFEST_ID_RE.fullmatch(manifest_id):
            raise ValueError(f"Invalid manifest_id {manifest_id!r}")
        path = directory / f"{doc_id}.{manifest_id}.json"
        self._assert_contained(self._dir / tree_name, directory.parent, directory, path)
        return path

    @staticmethod
    def _validate_partial(manifest: OffsetManifest, rev: DocumentRevision) -> None:
        """Verify identity, v2 revision hash, model triple, ranges and window ids of ``manifest`` against ``rev``."""
        segments = _validate_manifest_and_revision(manifest, rev)
        if rev.segmenter != "v2":
            raise PartialSearchError("reindex_required", {"doc_id": rev.doc_id, "revision": rev.revision})
        if canonical_revision_id(rev.segments, manifest.units) != rev.revision:
            raise PartialSearchError("revision_mismatch", {"doc_id": rev.doc_id, "revision": rev.revision})
        model = (manifest.matrix_id, manifest.embedding_model, manifest.embedding_dimension)
        if any(item is None for item in model) and any(item is not None for item in model):
            raise ValueError("matrix_id, embedding_model and embedding_dimension must be set together")
        covered: set[int] = set()
        for unit in manifest.units:
            for span in unit.spans:
                segment = segments.get(span.seq)
                if segment is None or span.segment_end > len(segment.text) or span.unit_end > len(unit.text):
                    raise PartialSearchError(
                        "source_map_mismatch", {"doc_id": rev.doc_id, "unit_id": unit.unit_id, "seq": span.seq}
                    )
                if unit.text[span.unit_start : span.unit_end] != segment.text[span.segment_start : span.segment_end]:
                    raise PartialSearchError(
                        "source_map_mismatch", {"doc_id": rev.doc_id, "unit_id": unit.unit_id, "seq": span.seq}
                    )
                covered.add(span.seq)
        if covered != set(segments):
            raise PartialSearchError("source_map_mismatch", {"doc_id": rev.doc_id, "revision": rev.revision})
        units = {unit.unit_id: unit.text for unit in manifest.units}
        seen: set[str] = set()
        for window in manifest.windows:
            text = units[window.unit_id]
            if window.end > len(text) or window.window_id in seen:
                raise ValueError(f"invalid window {window.window_id!r}")
            if (
                _window_id(window.unit_id, window.start, window.end, text[window.start : window.end])
                != window.window_id
            ):
                raise ValueError(f"window {window.window_id!r} does not match its canonical text")
            seen.add(window.window_id)

    def save_partial(self, tree_name: str, manifest: OffsetManifest) -> Path:
        """Atomically write an immutable validated manifest or reject incompatible bytes.

        Raises:
            ValueError: On invalid names/paths, a missing or mismatching revision, a bad hash or range, or
                when different bytes already exist under the same manifest id (never overwritten).
        """
        if not isinstance(manifest, OffsetManifest):
            raise ValueError("manifest must be an OffsetManifest")
        path = self._partial_path(tree_name, manifest.doc_id, manifest.manifest_id)
        rev = self.load_revision(tree_name, manifest.doc_id, manifest.revision)
        if rev is None:
            raise ValueError(f"missing revision {manifest.doc_id}@{manifest.revision} for manifest")
        self._validate_partial(manifest, rev)
        payload = manifest.model_dump_json()
        if path.exists():
            try:
                existing = path.read_text(encoding="utf-8")
            except OSError as exc:
                raise ValueError("existing manifest is unreadable") from exc
            if existing != payload:
                raise ValueError(f"incompatible manifest bytes already stored for {manifest.manifest_id}")
            return path
        _atomic_write(path, payload)
        return path

    def load_partial(self, tree_name: str, doc_id: str, manifest_id: str) -> Optional[OffsetManifest]:
        """Read only the exact validated manifest; return None only when absent.

        Raises:
            ValueError: On invalid names/paths or when the stored bytes are corrupt or carry another identity.
        """
        path = self._partial_path(tree_name, doc_id, manifest_id)
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise ValueError("manifest is unreadable") from exc
        manifest = OffsetManifest.model_validate_json(text)
        if manifest.doc_id != doc_id or manifest.manifest_id != manifest_id:
            raise ValueError("stored manifest identity does not match its name")
        expected = _manifest_id(
            manifest.doc_id,
            manifest.revision,
            manifest.units,
            manifest.windows,
            manifest.matrix_id,
            manifest.embedding_model,
            manifest.embedding_dimension,
        )
        if expected != manifest_id:
            raise ValueError("stored manifest hash does not match its name")
        return manifest

    def _has_partial(self, tree_name: str, doc_id: str, manifest_id: str) -> bool:
        return self._partial_path(tree_name, doc_id, manifest_id).is_file()

    @staticmethod
    def _live_partials(tree: dict[str, Any]) -> set[tuple[str, str]]:
        """Every ``(doc_id, manifest_id)`` referenced by a ``partial_ref`` in ``tree``."""
        live: set[tuple[str, str]] = set()
        for node in structure_to_list(tree.get("structure", [])):
            ref = node.get("partial_ref")
            if (
                isinstance(ref, dict)
                and isinstance(node.get("doc_id"), str)
                and isinstance(ref.get("manifest_id"), str)
            ):
                live.add((node["doc_id"], ref["manifest_id"]))
        return live

    def _list_partials(self, tree_name: str) -> list[tuple[str, str]]:
        """``(doc_id, manifest_id)`` of every regular manifest file, sorted; symlinks are ignored."""
        directory = self._partial_dir(tree_name)
        if directory.is_symlink() or not directory.is_dir():
            return []
        pairs = []
        for entry in directory.iterdir():
            match = _PARTIAL_FILE_RE.fullmatch(entry.name)
            if match and entry.is_file() and not entry.is_symlink():
                pairs.append((match.group(1), match.group(2)))
        return sorted(pairs)

    def _list_matrices(self, tree_name: str) -> dict[str, list[Path]]:
        """Fragment matrix files grouped by matrix id; symlinks are ignored."""
        directory = self._fragments_dir(tree_name)
        if directory.is_symlink() or not directory.is_dir():
            return {}
        groups: dict[str, list[Path]] = {}
        for entry in directory.iterdir():
            match = _MATRIX_FILE_RE.fullmatch(entry.name)
            if match and entry.is_file() and not entry.is_symlink():
                groups.setdefault(match.group(1), []).append(entry)
        return groups

    @staticmethod
    def _manifest_refs(path: Path) -> Optional[tuple[str, Optional[str]]]:
        """``(revision, matrix_id)`` named by a manifest file, or ``None`` when it cannot be read."""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            revision, matrix_id = data["revision"], data.get("matrix_id")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None
        if not isinstance(revision, str) or not (matrix_id is None or isinstance(matrix_id, str)):
            return None
        return revision, matrix_id

    def _mark_partials_superseded(self, tree_name: str, partials: Iterable[tuple[str, str]]) -> int:
        """Restart the grace clock of manifests a new generation stopped referencing."""
        touched = 0
        for doc_id, manifest_id in partials:
            try:
                path = self._partial_path(tree_name, doc_id, manifest_id)
                os.utime(path, None)
                touched += 1
            except (ValueError, FileNotFoundError):
                continue
            except OSError as exc:
                logger.warning("could not mark manifest %s superseded: %s", manifest_id, exc)
        return touched

    def _sweep_partials(
        self, tree_name: str, live: set[tuple[str, str]], cutoff: float
    ) -> tuple[int, set[tuple[str, str]], set[str], bool]:
        """Delete aged unreferenced manifests; return ``(count, kept_revisions, kept_matrices, complete)``."""
        count = 0
        revisions: set[tuple[str, str]] = set()
        matrices: set[str] = set()
        complete = True
        has_matrices = bool(self._list_matrices(tree_name))
        for doc_id, manifest_id in self._list_partials(tree_name):
            path = self._partial_path(tree_name, doc_id, manifest_id)
            if (doc_id, manifest_id) in live:
                if not has_matrices:
                    continue  # nothing to protect: skip parsing a large live manifest on every publish
            else:
                try:
                    if path.stat().st_mtime < cutoff:
                        path.unlink()
                        count += 1
                        continue
                except FileNotFoundError:
                    continue
                except OSError as exc:
                    logger.warning("sweep could not remove %s: %s", path, exc)
            refs = self._manifest_refs(path)
            if refs is None:
                complete = False  # an unreadable retained manifest may reference any matrix
                continue
            revisions.add((doc_id, refs[0]))
            if refs[1]:
                matrices.add(refs[1])
        return count, revisions, matrices, complete

    def _sweep_matrices(self, tree_name: str, retained: set[str], cutoff: float) -> int:
        """Delete aged matrices that no retained manifest references; return files removed."""
        count = 0
        for matrix_id, files in self._list_matrices(tree_name).items():
            if matrix_id in retained:
                continue
            try:
                if max(f.stat().st_mtime for f in files) >= cutoff:
                    continue
                for file in files:
                    file.unlink(missing_ok=True)
                    count += 1
            except OSError as exc:
                logger.warning("sweep could not remove matrix %s: %s", matrix_id, exc)
        return count

    def has_revision(self, tree_name: str, doc_id: str, revision: str) -> bool:
        return self.revision_path(tree_name, doc_id, revision).is_file()

    def list_revisions(self, tree_name: str) -> list[tuple[str, str]]:
        """``(doc_id, revision)`` of every file on disk, sorted."""
        directory = self.segments_dir(tree_name)
        if not directory.is_dir():
            return []
        pairs: list[tuple[str, str]] = []
        for entry in directory.iterdir():
            if not entry.is_file() or entry.suffix != ".json":
                continue
            doc_id, _, revision = entry.stem.rpartition(".")
            if _DOC_ID_RE.fullmatch(doc_id) and _REVISION_RE.fullmatch(revision):
                pairs.append((doc_id, revision))
        return sorted(pairs)

    @staticmethod
    def live_revisions(tree: dict[str, Any]) -> set[tuple[str, str]]:
        """Every ``(doc_id, revision)`` named by a node of ``tree``."""
        return {
            (n["doc_id"], n["revision"])
            for n in structure_to_list(tree.get("structure", []))
            if isinstance(n.get("doc_id"), str) and isinstance(n.get("revision"), str)
        }

    def mark_superseded(
        self,
        tree_name: str,
        pairs: Iterable[tuple[str, str]],
        *,
        partials: Iterable[tuple[str, str]] = (),
    ) -> int:
        """Restart the grace clock (``os.utime``) of revisions and manifests a new generation stopped referencing.

        ``partials`` are ``(doc_id, manifest_id)`` pairs; matrices are protected by their manifests' clocks.
        """
        touched = self._mark_partials_superseded(tree_name, partials)
        for doc_id, revision in pairs:
            try:
                path = self.revision_path(tree_name, doc_id, revision)
            except ValueError:
                continue
            try:
                os.utime(path, None)
                touched += 1
            except FileNotFoundError:
                continue
            except OSError as exc:
                logger.warning("could not mark %s superseded: %s", path, exc)
        return touched

    def sweep_unreferenced(self, tree_name: str, tree: dict[str, Any], *, max_age_s: int) -> int:
        """Delete non-live files older than ``max_age_s``; return the count.

        Covers revisions, manifests and fragment matrices. A manifest is kept while the tree references it or
        its grace has not elapsed; revisions and matrices referenced by any kept manifest are kept too.
        """
        cutoff = time.time() - max_age_s
        count, kept_revisions, kept_matrices, complete = self._sweep_partials(
            tree_name, self._live_partials(tree), cutoff
        )
        live = self.live_revisions(tree) | kept_revisions
        for doc_id, revision in self.list_revisions(tree_name):
            if (doc_id, revision) in live:
                continue
            path = self.revision_path(tree_name, doc_id, revision)
            try:
                if path.stat().st_mtime >= cutoff:
                    continue
                path.unlink()
            except FileNotFoundError:
                continue
            except OSError as exc:
                logger.warning("sweep could not remove %s: %s", path, exc)
                continue
            self._cache_evict((tree_name, doc_id, revision))
            count += 1
        if complete:
            count += self._sweep_matrices(tree_name, kept_matrices, cutoff)
        return count

    def delete_tree(self, tree_name: str) -> int:
        """Remove ``segments/`` for ``tree_name`` and evict its cache entries; return files removed."""
        directory = self.segments_dir(tree_name)
        count = sum(1 for e in directory.iterdir() if e.is_file()) if directory.is_dir() else 0
        count += len(self._list_partials(tree_name)) + sum(len(f) for f in self._list_matrices(tree_name).values())
        shutil.rmtree(directory, ignore_errors=True)
        fragments = self._fragments_dir(tree_name)
        if fragments.is_dir() and not fragments.is_symlink():
            shutil.rmtree(fragments, ignore_errors=True)
        for key in [k for k in self._cache if k[0] == tree_name]:
            self._cache_evict(key)
        return count
