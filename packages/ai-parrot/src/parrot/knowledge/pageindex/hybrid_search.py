"""Hybrid search over a PageIndex tree.

Combines three signals:

* **BM25** lexical search over flattened node text (title + summary + text).
  Backed by the ``bm25s`` library (an optional extra).
* **LLM tree walk** via :class:`PageIndexRetriever` — the existing
  reasoning-based retriever that selects a list of relevant node ids.
* **Dense cosine-similarity** via ``_vec_rank`` over a pre-built node
  embedding matrix (Phase A of FEAT-237, enabled with ``use_vec=True``).
* **Reciprocal Rank Fusion** to combine up to three rankings.

An :class:`AbstractReranker` may optionally be supplied to rerank the
fused candidate set with a cross-encoder.

The BM25 index is rebuilt lazily — every mutation calls ``mark_dirty``,
and the next ``search`` rebuilds before scoring.  The embedding matrix
uses the same dirty / invalidate pattern via :class:`NodeEmbeddingStore`.
"""

from __future__ import annotations

import asyncio
import logging
import math
import multiprocessing
import re
import threading
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable, Optional, Sequence

import numpy as np

from parrot._imports import lazy_import
from .llm_adapter import PageIndexLLMAdapter
from .llm_walk import LLMWalkSettings
from .partial import FragmentHit, OffsetManifest, PartialSearchError
from .retriever import PageIndexRetriever
from .utils import find_node_by_id, get_nodes, structure_to_list

if TYPE_CHECKING:
    from .embedding_store import NodeEmbeddingStore


logger = logging.getLogger("parrot.knowledge.pageindex.hybrid_search")

# bm25s pulls in ``jax.lax`` for its top-k selection, which emits noisy
# DEBUG/INFO/WARNING messages about TPU/CUDA backend probing and every
# jit compilation. None of that is actionable for PageIndex users, so we
# pin the ``jax`` logger tree to WARNING at import time.
for _jax_logger in ("jax", "jax._src", "jax._src.xla_bridge", "jax._src.interpreters.pxla"):
    logging.getLogger(_jax_logger).setLevel(logging.WARNING)

_RRF_K = 60
_RERANK_TEXT_LIMIT = 2000
_BM25_TEXT_LIMIT = 4000
_FRAGMENT_CACHE_SIZE = 8

_fragment_pool: Optional[ProcessPoolExecutor] = None
_fragment_pool_lock = threading.Lock()


@dataclass(frozen=True)
class _FragmentToken:
    """Case-folded token plus its exact span in the original window text."""

    value: str
    start: int
    end: int


@dataclass(frozen=True)
class _FragmentCandidate:
    """One eligible canonical window prepared for deterministic ranking."""

    doc_id: str
    manifest_id: str
    window_id: str
    unit_id: str
    start: int
    end: int
    text: str
    tokens: tuple[_FragmentToken, ...]


@dataclass(frozen=True)
class _FragmentCorpus:
    """Cached eligible windows and per-document term sets for one snapshot/filter."""

    candidates: tuple[_FragmentCandidate, ...]
    document_terms: tuple[tuple[str, frozenset[str]], ...]


def _fragment_executor() -> ProcessPoolExecutor:
    """Return the process pool used by fragment-only CPU work."""
    global _fragment_pool
    with _fragment_pool_lock:
        if _fragment_pool is None:
            _fragment_pool = ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
        return _fragment_pool


def _tokenize_fragment(text: str) -> tuple[_FragmentToken, ...]:
    """Tokenize Unicode words with case folding while retaining original spans."""
    return tuple(
        _FragmentToken(value=match.group(0).casefold(), start=match.start(), end=match.end())
        for match in re.finditer(r"\w+", text)
    )


def _prepare_fragment_corpus(
    raw_candidates: tuple[tuple[str, str, str, str, int, int, str], ...],
) -> _FragmentCorpus:
    """Tokenize eligible windows and collect document-frequency inputs in a worker process."""
    candidates = tuple(
        _FragmentCandidate(
            doc_id=doc_id,
            manifest_id=manifest_id,
            window_id=window_id,
            unit_id=unit_id,
            start=start,
            end=end,
            text=text,
            tokens=_tokenize_fragment(text),
        )
        for doc_id, manifest_id, window_id, unit_id, start, end, text in raw_candidates
    )
    by_document: dict[str, set[str]] = {}
    for candidate in candidates:
        by_document.setdefault(candidate.doc_id, set()).update(token.value for token in candidate.tokens)
    document_terms = tuple((doc_id, frozenset(terms)) for doc_id, terms in sorted(by_document.items()))
    return _FragmentCorpus(candidates=candidates, document_terms=document_terms)


def _lexical_fragment_ranking(corpus: _FragmentCorpus, query: str) -> list[int]:
    """Rank windows by distinct-term rarity coverage with BM25 as the tie-break."""
    query_terms = frozenset(token.value for token in _tokenize_fragment(query))
    if not query_terms or not corpus.candidates:
        return []

    document_count = len(corpus.document_terms)
    document_frequency = {
        term: sum(term in terms for _, terms in corpus.document_terms)
        for term in query_terms
    }
    candidate_term_sets = [frozenset(token.value for token in candidate.tokens) for candidate in corpus.candidates]
    window_count = len(corpus.candidates)
    average_length = sum(len(candidate.tokens) for candidate in corpus.candidates) / window_count
    window_frequency = {
        term: sum(term in terms for terms in candidate_term_sets)
        for term in query_terms
    }

    ranked: list[tuple[int, float, float]] = []
    for index, (candidate, candidate_terms) in enumerate(zip(corpus.candidates, candidate_term_sets, strict=True)):
        matched_terms = query_terms.intersection(candidate_terms)
        if not matched_terms:
            continue
        coverage = sum(
            math.log(1.0 + (document_count + 1.0) / (document_frequency[term] + 1.0))
            for term in matched_terms
        )
        token_values = [token.value for token in candidate.tokens]
        length_ratio = len(token_values) / average_length if average_length else 0.0
        bm25_score = 0.0
        for term in query_terms:
            frequency = token_values.count(term)
            if not frequency:
                continue
            inverse_document_frequency = math.log(
                1.0 + (window_count - window_frequency[term] + 0.5) / (window_frequency[term] + 0.5)
            )
            denominator = frequency + 1.5 * (1.0 - 0.75 + 0.75 * length_ratio)
            bm25_score += inverse_document_frequency * (frequency * 2.5) / denominator
        ranked.append((index, coverage, bm25_score))

    ranked.sort(
        key=lambda item: (
            -item[1],
            -item[2],
            corpus.candidates[item[0]].doc_id,
            corpus.candidates[item[0]].unit_id,
            corpus.candidates[item[0]].start,
        )
    )
    return [index for index, _, _ in ranked]


def _semantic_fragment_ranking(
    corpus: _FragmentCorpus,
    matrix: np.ndarray,
    candidate_indices: tuple[int, ...],
    query_vector: np.ndarray,
) -> list[int]:
    """Rank exact eligible matrix rows by finite positive cosine similarity."""
    query_norm = float(np.linalg.norm(query_vector))
    if query_norm <= 0.0 or not math.isfinite(query_norm):
        return []
    row_norms = np.linalg.norm(matrix, axis=1)
    scores = (matrix @ (query_vector / query_norm)) / np.where(row_norms > 0.0, row_norms, 1.0)
    ranked = [
        (candidate_index, float(score))
        for candidate_index, score in zip(candidate_indices, scores, strict=True)
        if float(score) > 0.0 and math.isfinite(float(score))
    ]
    ranked.sort(
        key=lambda item: (
            -item[1],
            corpus.candidates[item[0]].doc_id,
            corpus.candidates[item[0]].unit_id,
            corpus.candidates[item[0]].start,
        )
    )
    return [candidate_index for candidate_index, _ in ranked]


def key_item_text(node: dict) -> str:
    """Space-joined ``key_items`` labels of ``node`` or ``""``."""
    return " ".join(str(item.get("label", "")) for item in (node.get("key_items") or []) if item.get("label"))


class HybridPageIndexSearch:
    """BM25 + LLM-walk + dense-cosine hybrid retrieval wrapping a single tree.

    Args:
        tree: A PageIndex tree dict (``{doc_name, structure: [...]}``).
        adapter: The LLM adapter used by the inner :class:`PageIndexRetriever`.
            Optional: only needed for the LLM walk; BM25 and vector signals work without it.
        reranker: Optional reranker applied to the fused candidate set.
        model: Model passed through to :class:`PageIndexRetriever`.
        default_bm25_k: Number of candidates fetched from BM25 per query.
        content_loader: Optional per-node content loader for BM25 index.
        embedding_store: Optional :class:`NodeEmbeddingStore` for dense search
            (Phase A of FEAT-237).  When ``None``, ``use_vec=True`` in
            :meth:`search` silently returns empty dense rankings.
        embed_fn: Callable ``(list[str]) -> np.ndarray`` used to embed node
            texts and query strings for dense ranking.  Required when
            ``embedding_store`` is supplied.
        use_vec_rank: Default value of the ``use_vec`` flag in :meth:`search`.
        use_embedding_walk: Reserved for Phase B (beam walk).  Stored but
            unused in this implementation.
        walk_adapter: Optional dedicated LLM adapter for the tree walk.  When
            supplied it takes precedence over ``adapter`` for the LLM walk and
            its own ``model`` is never mutated by the retriever.
        walk_settings: Optional :class:`LLMWalkSettings` budgets for the walk;
            defaults to the spec's fixed budgets when ``None``.
    """

    def __init__(
        self,
        tree: dict[str, Any],
        adapter: Optional[PageIndexLLMAdapter] = None,
        reranker: Optional[Any] = None,
        model: Optional[str] = None,
        default_bm25_k: int = 20,
        content_loader: Optional[Callable[[str], Optional[str]]] = None,
        embedding_store: Optional["NodeEmbeddingStore"] = None,
        embed_fn: Optional[Callable[[list[str]], "np.ndarray"]] = None,
        use_vec_rank: bool = False,
        use_embedding_walk: bool = False,
        *,
        tree_name: Optional[str] = None,
        generation_id: int = 0,
        walk_adapter: Optional[PageIndexLLMAdapter] = None,
        walk_settings: Optional[LLMWalkSettings] = None,
    ) -> None:
        self._tree = tree
        self._adapter = adapter
        self._reranker = reranker
        self._model = model
        self._default_bm25_k = default_bm25_k
        self._content_loader = content_loader
        self._embedding_store = embedding_store
        self._embed_fn = embed_fn
        self._use_vec_rank = use_vec_rank
        self._use_embedding_walk = use_embedding_walk
        self._tree_name = tree_name
        self._generation_id = generation_id
        self._walk_adapter = walk_adapter
        self._walk_settings = walk_settings or LLMWalkSettings()

        self._bm25_index = None
        self._corpus_node_ids: list[str] = []
        self._dirty = True
        self._fragment_corpus_cache: dict[tuple[Any, ...], _FragmentCorpus] = {}
        self._fragment_cache_lock = asyncio.Lock()

    @property
    def tree_name(self) -> Optional[str]:
        """Tree name the indexes are keyed by, if explicitly supplied."""
        return self._tree_name

    @property
    def generation_id(self) -> int:
        """Generation for which this engine was built."""
        return self._generation_id

    def _index_name(self) -> str:
        """Return the explicit tree name or the legacy document-name key."""
        return self._tree_name or self._tree.get("doc_name") or ""

    def set_content_loader(
        self,
        loader: Optional[Callable[[str], Optional[str]]],
    ) -> None:
        """Swap the per-node content loader. Marks the BM25 index dirty."""
        self._content_loader = loader
        self.mark_dirty()

    def _load_body(self, node_id: Optional[str]) -> str:
        if not node_id or self._content_loader is None:
            return ""
        try:
            body = self._content_loader(node_id)
        except Exception as exc:  # noqa: BLE001 — loader is user-supplied.
            logger.warning("content_loader raised for %s: %s", node_id, exc)
            return ""
        return body or ""

    def mark_dirty(self) -> None:
        """Invalidate the BM25 index and embedding matrix.

        Both will be rebuilt lazily on the next :meth:`search` call.
        The per-tree embedding matrix is deleted via
        :meth:`NodeEmbeddingStore.invalidate_tree`; global-tier vectors
        (content-addressed) are preserved.
        """
        self._dirty = True
        if self._embedding_store is not None:
            tree_name = self._index_name()
            if tree_name:
                self._embedding_store.invalidate_tree(tree_name)

    def replace_tree(self, tree: dict[str, Any]) -> None:
        self._tree = tree
        self.mark_dirty()

    def _structure(self) -> list[dict[str, Any]]:
        structure = self._tree.get("structure", [])
        if isinstance(structure, dict):
            return [structure]
        return list(structure or [])

    # ---- BM25 ----------------------------------------------------------

    def _flatten_corpus(self) -> tuple[list[str], list[str]]:
        nodes = get_nodes(self._structure())
        texts: list[str] = []
        ids: list[str] = []
        for node in nodes:
            node_id = node.get("node_id")
            if not node_id:
                continue
            title = node.get("title") or ""
            summary = node.get("summary") or node.get("prefix_summary") or ""
            if self._content_loader is not None:
                body = self._load_body(node_id)[:_BM25_TEXT_LIMIT]
            else:
                body = node.get("text") or ""
            texts.append(f"{title} {summary} {key_item_text(node)} {body}".strip())
            ids.append(node_id)
        return ids, texts

    def _rebuild_bm25(self) -> None:
        bm25s = lazy_import("bm25s", package_name="bm25s", extra="embeddings")
        ids, texts = self._flatten_corpus()
        self._corpus_node_ids = ids
        if not texts:
            self._bm25_index = None
            self._dirty = False
            return
        retriever = bm25s.BM25()
        tokenized = bm25s.tokenize(texts, stopwords="en")
        retriever.index(tokenized)
        self._bm25_index = retriever
        self._dirty = False

    def _bm25_rank(self, query: str, top_k: int) -> list[str]:
        if self._dirty:
            self._rebuild_bm25()
        if self._bm25_index is None or not self._corpus_node_ids:
            return []
        bm25s = lazy_import("bm25s", package_name="bm25s", extra="embeddings")
        tokenized_query = bm25s.tokenize([query], stopwords="en")
        k = max(1, min(top_k, len(self._corpus_node_ids)))
        documents, _ = self._bm25_index.retrieve(tokenized_query, k=k)
        row = documents[0]
        try:
            row_iter = row.tolist()
        except AttributeError:
            row_iter = list(row)
        return [self._corpus_node_ids[int(i)] for i in row_iter if 0 <= int(i) < len(self._corpus_node_ids)]

    # ---- Dense vector ranking ------------------------------------------

    def _vec_rank(self, query: str, top_k: int) -> list[str]:
        """Rank nodes by cosine similarity to the query embedding.

        Uses the per-tree ``(N, d)`` matrix from :class:`NodeEmbeddingStore`.
        Lazily rebuilds the matrix if it has been invalidated.

        Args:
            query: Query string to embed.
            top_k: Number of top node ids to return.

        Returns:
            Ordered list of ``node_id`` strings (highest similarity first).
            Returns an empty list if ``embedding_store`` or ``embed_fn`` is
            ``None``, or if the tree has no embeddable nodes.
        """
        if self._embedding_store is None or self._embed_fn is None:
            return []

        tree_name = self._index_name()
        if not tree_name:
            logger.warning("_vec_rank: tree has no doc_name; skipping")
            return []

        # Lazy rebuild if the per-tree matrix was invalidated.
        result = self._embedding_store.load_tree_matrix(tree_name, generation_id=self._generation_id)
        if result is None:
            nodes = get_nodes(self._structure())
            if not nodes:
                return []
            try:
                result = self._embedding_store.build_tree_matrix(
                    tree_name, nodes, self._embed_fn, generation_id=self._generation_id
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("build_tree_matrix failed: %s", exc)
                return []

        matrix, node_order = result
        if matrix.shape[0] == 0:
            return []

        # Embed the query (sync call; embed_fn must be synchronous).
        try:
            q_vecs = self._embed_fn([query])
            q_vec = np.asarray(q_vecs[0], dtype=np.float32)
        except Exception as exc:  # noqa: BLE001
            logger.warning("embed_fn failed for query: %s", exc)
            return []

        # L2-normalise both query and matrix rows for cosine similarity.
        q_norm = np.linalg.norm(q_vec)
        if q_norm > 0.0:
            q_vec = q_vec / q_norm

        mat = np.asarray(matrix, dtype=np.float32)
        row_norms = np.linalg.norm(mat, axis=1, keepdims=True)
        row_norms = np.where(row_norms > 0.0, row_norms, 1.0)
        mat_normed = mat / row_norms

        scores = mat_normed @ q_vec  # (N,)
        k = min(top_k, len(node_order))
        top_indices = np.argsort(scores)[::-1][:k]
        return [node_order[int(i)] for i in top_indices]

    # ---- LLM walk ------------------------------------------------------

    async def _llm_rank(self, query: str, seeds: Sequence[str] = ()) -> list[str]:
        """Use the walk adapter or main adapter; require one to be configured.

        A dedicated ``walk_adapter`` takes precedence over the main adapter and
        is passed ``model=None`` so the retriever never overwrites its model.
        ``seeds`` are ordered candidate node ids (BM25 first, then vector)
        shown to the walk before the tree roots.
        """
        adapter = self._walk_adapter if self._walk_adapter is not None else self._adapter
        if adapter is None:
            raise ValueError("LLM walk requested but no LLM is configured for this toolkit")
        retriever = PageIndexRetriever(
            tree=self._tree,
            adapter=adapter,
            model=None if self._walk_adapter is not None else self._model or adapter.model,
            walk_settings=self._walk_settings,
        )
        result = await retriever.search(query, seeds=seeds)
        return list(result.node_list or [])

    # ---- RRF -----------------------------------------------------------

    @staticmethod
    def _rrf_fuse(rankings: list[list[str]], k: int = _RRF_K) -> list[tuple[str, float]]:
        scores: dict[str, float] = {}
        for ranking in rankings:
            for rank, node_id in enumerate(dict.fromkeys(ranking)):
                if not node_id:
                    continue
                scores[node_id] = scores.get(node_id, 0.0) + 1.0 / (k + rank + 1)
        return sorted(scores.items(), key=lambda kv: kv[1], reverse=True)

    # ---- Fragment ranking ---------------------------------------------

    def _fragment_cache_key(
        self,
        manifests: Sequence[OffsetManifest],
        eligible_seqs: dict[str, set[int]],
    ) -> tuple[Any, ...]:
        """Key the lexical corpus by snapshot, exact manifests, and ownership filter."""
        manifest_keys = tuple(
            sorted(
                (
                    manifest.doc_id,
                    manifest.revision,
                    manifest.manifest_id,
                    tuple(sorted(eligible_seqs.get(manifest.manifest_id, set()))),
                )
                for manifest in manifests
            )
        )
        return self._generation_id, manifest_keys

    @staticmethod
    def _eligible_fragment_inputs(
        manifests: Sequence[OffsetManifest],
        eligible_seqs: dict[str, set[int]],
    ) -> tuple[tuple[str, str, str, str, int, int, str], ...]:
        """Resolve window eligibility from source spans before corpus statistics."""
        raw_candidates: list[tuple[str, str, str, str, int, int, str]] = []
        for manifest in manifests:
            allowed = eligible_seqs.get(manifest.manifest_id, set())
            if not allowed:
                continue
            units = {unit.unit_id: unit for unit in manifest.units}
            for window in manifest.windows:
                unit = units[window.unit_id]
                if window.end > len(unit.text):
                    raise PartialSearchError(
                        "source_map_mismatch",
                        {"doc_id": manifest.doc_id, "manifest_id": manifest.manifest_id},
                    )
                overlapping_spans = [
                    span
                    for span in unit.spans
                    if span.unit_start < window.end and window.start < span.unit_end
                ]
                if not overlapping_spans or any(span.seq not in allowed for span in overlapping_spans):
                    continue
                raw_candidates.append(
                    (
                        manifest.doc_id,
                        manifest.manifest_id,
                        window.window_id,
                        window.unit_id,
                        window.start,
                        window.end,
                        unit.text[window.start : window.end],
                    )
                )
        raw_candidates.sort(key=lambda item: (item[0], item[3], item[4], item[2]))
        return tuple(raw_candidates)

    async def _fragment_corpus(
        self,
        manifests: Sequence[OffsetManifest],
        eligible_seqs: dict[str, set[int]],
    ) -> _FragmentCorpus:
        """Return the cached eligible lexical corpus, building it in a process once."""
        cache_key = self._fragment_cache_key(manifests, eligible_seqs)
        cached = self._fragment_corpus_cache.get(cache_key)
        if cached is not None:
            return cached
        async with self._fragment_cache_lock:
            cached = self._fragment_corpus_cache.get(cache_key)
            if cached is not None:
                return cached
            raw_candidates = self._eligible_fragment_inputs(manifests, eligible_seqs)
            loop = asyncio.get_running_loop()
            corpus = await loop.run_in_executor(_fragment_executor(), _prepare_fragment_corpus, raw_candidates)
            if len(self._fragment_corpus_cache) >= _FRAGMENT_CACHE_SIZE:
                self._fragment_corpus_cache.pop(next(iter(self._fragment_corpus_cache)))
            self._fragment_corpus_cache[cache_key] = corpus
            return corpus

    async def _semantic_fragment_rank(
        self,
        query: str,
        manifests: Sequence[OffsetManifest],
        corpus: _FragmentCorpus,
    ) -> tuple[list[int], str]:
        """Load exact matrices, embed only the query, and return semantic candidate order."""
        if self._embedding_store is None or self._embed_fn is None:
            return [], "not_configured"
        tree_name = self._index_name()
        if not tree_name:
            logger.warning("Fragment vectors unavailable: tree has no index name")
            return [], "unavailable"

        candidate_indices = {
            (candidate.manifest_id, candidate.window_id): index
            for index, candidate in enumerate(corpus.candidates)
        }
        rows: list[np.ndarray] = []
        row_candidates: list[int] = []
        dimension: Optional[int] = None
        store_model = getattr(self._embedding_store, "_model_id", None)
        store_dimension = getattr(self._embedding_store, "_dimension", None)
        for manifest in sorted(manifests, key=lambda item: (item.doc_id, item.manifest_id)):
            manifest_candidates = {
                window_id: index
                for (manifest_id, window_id), index in candidate_indices.items()
                if manifest_id == manifest.manifest_id
            }
            if not manifest_candidates:
                continue
            if (
                manifest.matrix_id is None
                or manifest.embedding_model is None
                or manifest.embedding_dimension is None
                or manifest.embedding_model != store_model
                or manifest.embedding_dimension != store_dimension
            ):
                logger.warning("Fragment matrix metadata unavailable for manifest %s", manifest.manifest_id)
                return [], "unavailable"
            try:
                loaded = await asyncio.to_thread(
                    self._embedding_store.load_fragment_matrix,
                    tree_name,
                    manifest.matrix_id,
                )
            except Exception as exc:  # noqa: BLE001 - corrupt/incompatible artifacts degrade explicitly.
                logger.warning("Fragment matrix unavailable for manifest %s: %s", manifest.manifest_id, exc)
                return [], "unavailable"
            if loaded is None:
                logger.warning("Fragment matrix missing for manifest %s", manifest.manifest_id)
                return [], "unavailable"
            matrix, window_ids = loaded
            expected_window_ids = [window.window_id for window in manifest.windows]
            if window_ids != expected_window_ids or matrix.shape != (
                len(expected_window_ids),
                manifest.embedding_dimension,
            ):
                logger.warning("Fragment matrix order or shape mismatch for manifest %s", manifest.manifest_id)
                return [], "unavailable"
            if dimension is None:
                dimension = manifest.embedding_dimension
            elif dimension != manifest.embedding_dimension:
                logger.warning("Fragment matrices use incompatible dimensions")
                return [], "unavailable"
            for row, window_id in zip(matrix, window_ids, strict=True):
                candidate_index = manifest_candidates.get(window_id)
                if candidate_index is not None:
                    rows.append(np.asarray(row, dtype=np.float32))
                    row_candidates.append(candidate_index)

        if not rows or dimension is None:
            return [], "unavailable"
        try:
            query_vectors = await asyncio.to_thread(self._embed_fn, [query])
            query_matrix = np.asarray(query_vectors, dtype=np.float32)
            if (
                query_matrix.shape != (1, dimension)
                or not np.isfinite(query_matrix).all()
                or float(np.linalg.norm(query_matrix[0])) <= 0.0
            ):
                raise ValueError("query embedding is not a finite nonzero vector of the configured dimension")
        except Exception as exc:  # noqa: BLE001 - provider/query failures are an explicit status.
            logger.warning("Fragment query embedding failed: %s", exc)
            return [], "failed"

        try:
            loop = asyncio.get_running_loop()
            ranking = await loop.run_in_executor(
                _fragment_executor(),
                _semantic_fragment_ranking,
                corpus,
                np.ascontiguousarray(np.stack(rows), dtype=np.float32),
                tuple(row_candidates),
                np.ascontiguousarray(query_matrix[0], dtype=np.float32),
            )
        except Exception as exc:  # noqa: BLE001 - numerical worker failures degrade explicitly.
            logger.warning("Fragment semantic ranking failed: %s", exc)
            return [], "failed"
        return ranking, "available"

    async def search_fragments(
        self,
        query: str,
        manifests: Sequence[OffsetManifest],
        *,
        eligible_seqs: dict[str, set[int]],
        top_k: int,
        use_bm25: bool = True,
        use_vec: bool = True,
    ) -> tuple[list[FragmentHit], str]:
        """Rank eligible source windows without rebuilding persisted indexes.

        Args:
            query: User query used for lexical and optional semantic ranking.
            manifests: Snapshot-pinned canonical manifests to search.
            eligible_seqs: Allowed source segment sequences keyed by manifest id.
            top_k: Maximum number of fragment hits to return.
            use_bm25: Enable distinct-term lexical coverage with BM25 tie-breaking.
            use_vec: Enable exact fragment-matrix cosine ranking.

        Returns:
            Ranked fragment hits and the explicit semantic status.

        Raises:
            PartialSearchError: If no enabled signal can localize evidence.
        """
        if not (use_bm25 or use_vec):
            raise PartialSearchError(
                "no_localization_signal",
                {"use_bm25": use_bm25, "use_vec": use_vec, "semantic_status": "disabled"},
            )
        if top_k <= 0:
            if not use_vec:
                return [], "disabled"
            if self._embedding_store is None or self._embed_fn is None:
                return [], "not_configured"
            return [], "available"

        corpus = await self._fragment_corpus(manifests, eligible_seqs)
        lexical_ranking: list[int] = []
        if use_bm25:
            lexical_ranking = await asyncio.get_running_loop().run_in_executor(
                _fragment_executor(),
                _lexical_fragment_ranking,
                corpus,
                query,
            )

        semantic_status = "disabled"
        semantic_ranking: list[int] = []
        if use_vec:
            semantic_ranking, semantic_status = await self._semantic_fragment_rank(query, manifests, corpus)

        rankings: list[tuple[str, list[int]]] = []
        if lexical_ranking:
            rankings.append(("lexical", lexical_ranking))
        if semantic_ranking:
            rankings.append(("semantic", semantic_ranking))
        if not rankings:
            raise PartialSearchError(
                "no_localization_signal",
                {"use_bm25": use_bm25, "use_vec": use_vec, "semantic_status": semantic_status},
            )

        scores: dict[int, float] = {}
        signals: dict[int, set[str]] = {}
        for signal, ranking in rankings:
            for rank, candidate_index in enumerate(dict.fromkeys(ranking)):
                scores[candidate_index] = scores.get(candidate_index, 0.0) + 1.0 / (_RRF_K + rank + 1)
                signals.setdefault(candidate_index, set()).add(signal)
        ordered = sorted(
            scores,
            key=lambda index: (
                -scores[index],
                corpus.candidates[index].doc_id,
                corpus.candidates[index].unit_id,
                corpus.candidates[index].start,
            ),
        )
        hits = [
            FragmentHit(
                doc_id=corpus.candidates[index].doc_id,
                manifest_id=corpus.candidates[index].manifest_id,
                window_id=corpus.candidates[index].window_id,
                score=scores[index],
                signals=[signal for signal in ("lexical", "semantic") if signal in signals[index]],
            )
            for index in ordered[:top_k]
        ]
        return hits, semantic_status

    # ---- Public search -------------------------------------------------

    async def search(
        self,
        query: str,
        top_k: int = 10,
        use_bm25: bool = True,
        use_llm_walk: bool = False,
        use_vec: Optional[bool] = None,
        use_embedding_walk: Optional[bool] = None,
        rerank: bool = False,
    ) -> list[dict[str, Any]]:
        """Run hybrid search and return a list of candidate node summaries.

        Each result is a dict with ``node_id``, ``title``, ``summary``,
        ``score`` and ``source`` (one of ``"bm25"``, ``"llm"``, ``"vec"``,
        ``"beam"``, ``"fused"``).

        When ``use_vec=False`` and ``use_embedding_walk`` is not set, the
        output is byte-identical to the pre-embedding baseline.

        Args:
            query: Query string.
            top_k: Maximum number of results to return.
            use_bm25: Include BM25 lexical ranking signal.
            use_llm_walk: Include the opt-in LLM tree-walk ranking signal
                (off by default).  When enabled, the walk is seeded with the
                deduplicated BM25-then-vector candidate ids, capped by
                ``walk_settings.max_seed_nodes``.
            use_vec: Include dense cosine-similarity ranking signal (Phase A).
                Requires ``embedding_store`` and ``embed_fn`` to be set.
            use_embedding_walk: Override Phase B beam walk flag.  When
                ``None`` (default), falls back to the ``use_embedding_walk``
                constructor flag.
            rerank: Apply cross-encoder reranking to the fused candidates.

        Raises:
            ValueError: When all signals are disabled.
        """
        if top_k <= 0:
            return []
        use_vec = self._use_vec_rank if use_vec is None else use_vec
        # Resolve Phase B flag: per-call override wins over constructor default.
        _use_beam = use_embedding_walk if use_embedding_walk is not None else self._use_embedding_walk

        if not (use_bm25 or use_llm_walk or use_vec or _use_beam):
            raise ValueError("At least one of use_bm25 / use_llm_walk / use_vec / use_embedding_walk must be True")

        bm25_ranking: list[str] = []
        llm_ranking: list[str] = []
        vec_ranking: list[str] = []
        beam_ranking: list[str] = []

        if use_bm25:
            bm25_ranking = self._bm25_rank(query, self._default_bm25_k)
        if use_vec:
            # Run synchronous _vec_rank in a thread to avoid blocking the loop.
            vec_ranking = await asyncio.to_thread(self._vec_rank, query, top_k)
        if use_llm_walk:
            # Seed the walk with deduplicated BM25-then-vector candidates so
            # nodes found by independent signals are shown first.
            seeds = list(dict.fromkeys([*bm25_ranking, *vec_ranking]))[: self._walk_settings.max_seed_nodes]
            llm_ranking = await self._llm_rank(query, seeds=seeds)
        if _use_beam and self._embedding_store is not None and self._embed_fn is not None:
            from .vector_walk import embedding_tree_walk

            try:
                q_vecs = await asyncio.to_thread(self._embed_fn, [query])
                q_vec = np.asarray(q_vecs[0], dtype=np.float32)
                beam_ranking = await embedding_tree_walk(
                    tree=self._tree,
                    query_vec=q_vec,
                    store=self._embedding_store,
                    embed_fn=self._embed_fn,
                    tree_name=self._index_name(),
                    generation_id=self._generation_id,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("embedding_tree_walk failed: %s", exc)

        # Build rankings list for RRF — only include signals that were requested.
        # Preserve byte-identical baseline when use_vec=False and _use_beam=False.
        rankings: list[list[str]] = []
        if use_bm25:
            rankings.append(bm25_ranking)
        if use_llm_walk:
            rankings.append(llm_ranking)
        if use_vec:
            rankings.append(vec_ranking)
        if _use_beam and beam_ranking:
            rankings.append(beam_ranking)

        if len(rankings) > 1:
            fused = self._rrf_fuse(rankings)
            source = "fused"
        elif use_bm25:
            fused = [(nid, 1.0 / (i + 1)) for i, nid in enumerate(bm25_ranking)]
            source = "bm25"
        elif use_llm_walk:
            fused = [(nid, 1.0 / (i + 1)) for i, nid in enumerate(llm_ranking)]
            source = "llm"
        elif use_vec:
            fused = [(nid, 1.0 / (i + 1)) for i, nid in enumerate(vec_ranking)]
            source = "vec"
        else:
            fused = [(nid, 1.0 / (i + 1)) for i, nid in enumerate(beam_ranking)]
            source = "beam"

        if not fused:
            return []

        nodes_by_id = {node.get("node_id"): node for node in structure_to_list(self._structure())}
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        for node_id, score in fused:
            if node_id in seen:
                continue
            seen.add(node_id)
            node = nodes_by_id.get(node_id)
            if not node:
                continue
            entry: dict[str, Any] = {
                "node_id": node_id,
                "title": node.get("title", ""),
                "summary": node.get("summary") or node.get("prefix_summary") or "",
                "score": score,
                "source": source,
            }
            if node.get("key_items"):
                entry["key_items"] = node["key_items"]
            results.append(entry)

        if rerank and self._reranker is not None and results:
            results = await self._apply_reranker(query, results, top_k)
        else:
            results = results[:top_k]

        return results

    async def _apply_reranker(
        self,
        query: str,
        candidates: list[dict[str, Any]],
        top_k: int,
    ) -> list[dict[str, Any]]:
        try:
            from parrot.models.stores import SearchResult
        except Exception as exc:
            logger.warning("Reranker unavailable: %s", exc)
            return candidates[:top_k]

        structure = self._structure()
        docs: list[SearchResult] = []
        for cand in candidates:
            node = find_node_by_id(structure, cand["node_id"]) or {}
            if self._content_loader is not None:
                body = self._load_body(cand["node_id"])[:_RERANK_TEXT_LIMIT]
            else:
                body = (node.get("text") or "")[:_RERANK_TEXT_LIMIT]
            content = "\n".join(part for part in (cand.get("title"), cand.get("summary"), body) if part)
            docs.append(
                SearchResult(
                    id=cand["node_id"],
                    content=content,
                    metadata={"node_id": cand["node_id"]},
                    score=float(cand["score"]),
                )
            )

        try:
            reranked = await self._reranker.rerank(query, docs, top_n=top_k)
        except Exception as exc:
            logger.warning("Reranker raised, falling back to fused order: %s", exc)
            return candidates[:top_k]

        cand_by_id = {c["node_id"]: c for c in candidates}
        ordered: list[dict[str, Any]] = []
        for item in reranked:
            doc_id = getattr(getattr(item, "document", item), "id", None) or getattr(item, "id", None)
            cand = cand_by_id.get(doc_id)
            if not cand:
                continue
            score = getattr(item, "rerank_score", None)
            new_cand = dict(cand)
            if isinstance(score, float):
                new_cand["score"] = score
            new_cand["source"] = "reranked"
            ordered.append(new_cand)
        return ordered[:top_k] if ordered else candidates[:top_k]
