"""Deterministic consolidation gate (FEAT-942): decides what may reach a consolidation LLM.

Pure: no I/O, no clock, no randomness. Each executed stage emits a ``GateReceipt`` holding a reason
code and integer counts only — never content or record ids.
"""

from __future__ import annotations

import math
import operator
from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

GateStage = Literal["triage", "dedup", "cluster", "attach", "admission", "budget", "filter", "induce"]
_INT_FIELDS = ("min_new_items", "min_support", "min_sessions", "min_span_days", "max_clusters", "max_items")


class GateConfig(BaseModel):
    """Thresholds of the gate. Provisional v1 defaults (spec §8 Q1), tunable per agent."""

    model_config = ConfigDict(extra="forbid")

    min_new_items: int = 3
    min_support: int = 3
    min_sessions: int = 2
    min_span_days: int = 7
    dup_threshold: float = 0.92
    link_threshold: float = 0.75
    attach_threshold: float = 0.80
    max_clusters: int = 5
    max_items: int = Field(
        default=200,
        description=(
            "Most items a caller loads into one run. The gate's dedup and cluster stages are quadratic in "
            "pure Python, so callers bound their load by this value (UserConsolidator keeps the most recently "
            "updated atoms); run_gate itself does not truncate its input."
        ),
    )

    @model_validator(mode="after")
    def _validate_coherence(self) -> GateConfig:
        """Reject ints below 1, thresholds outside (0, 1] and link > attach > dup orderings (AC33)."""
        for name in _INT_FIELDS:
            if getattr(self, name) < 1:
                raise ValueError(f"{name} must be >= 1")
        for name in ("dup_threshold", "link_threshold", "attach_threshold"):
            if not 0.0 < getattr(self, name) <= 1.0:
                raise ValueError(f"{name} must be in (0, 1]")
        if not self.link_threshold <= self.attach_threshold <= self.dup_threshold:
            raise ValueError("thresholds must satisfy link_threshold <= attach_threshold <= dup_threshold")
        return self


class GateItem(BaseModel):
    """One candidate item; ``vector`` is optional."""

    model_config = ConfigDict(frozen=True)

    item_id: str
    dedup_key: str
    group_key: str
    partition: str
    session_key: str
    observed_at: datetime
    vector: tuple[float, ...] | None = None


class GateAnchor(BaseModel):
    """An existing consolidated unit a new cluster may attach to."""

    model_config = ConfigDict(frozen=True)

    anchor_id: str
    partition: str
    group_key: str
    vector: tuple[float, ...] | None = None


class GateReceipt(BaseModel):
    """Reason code and integer counts of one executed stage."""

    model_config = ConfigDict(frozen=True)

    stage: GateStage
    reason: str
    counts: dict[str, int]


class GateCluster(BaseModel):
    """An admitted cluster."""

    model_config = ConfigDict(frozen=True)

    item_ids: tuple[str, ...]
    partition: str
    sessions: int
    span_days: int


class GateResult(BaseModel):
    """Outcome of one gate run."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    admitted: tuple[GateCluster, ...] = ()
    attached: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    receipts: tuple[GateReceipt, ...] = ()


def _norm(vector: Sequence[float]) -> float:
    """Euclidean norm of ``vector``, computed once per vector by the pairwise stages."""
    return math.sqrt(sum(value * value for value in vector))


def _cosine_normed(a: Sequence[float], norm_a: float, b: Sequence[float], norm_b: float) -> float:
    """Cosine similarity from precomputed norms; 0.0 for a zero vector or a length mismatch.

    Same products, summation order and final division as recomputing both norms per pair, so the
    result is bit-identical to ``_cosine`` while each norm is computed only once per vector.

    Args:
        a: First vector.
        norm_a: ``_norm(a)``.
        b: Second vector.
        norm_b: ``_norm(b)``.

    Returns:
        The cosine similarity of ``a`` and ``b``.
    """
    if len(a) != len(b) or norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return sum(map(operator.mul, a, b)) / (norm_a * norm_b)


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity; 0.0 for a zero vector or a length mismatch."""
    return _cosine_normed(a, _norm(a), b, _norm(b))


def _centroid(vectors: Sequence[Sequence[float]]) -> tuple[float, ...]:
    """Component-wise mean of equal-length vectors."""
    size = len(vectors)
    return tuple(sum(vector[index] for vector in vectors) / size for index in range(len(vectors[0])))


def connected_components(vectors: Sequence[Sequence[float]], threshold: float) -> list[list[int]]:
    """Group indices whose cosine similarity is >= threshold, transitively (union-find).

    Independent of input order: each component is sorted and components are ordered by their
    smallest index. Norms are computed once per vector, and a pair already in one component is not
    compared again; neither changes the result.
    """
    parents = list(range(len(vectors)))
    norms = [_norm(vector) for vector in vectors]

    def find(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(left: int, right: int) -> None:
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            parents[max(left_root, right_root)] = min(left_root, right_root)

    for left in range(len(vectors)):
        left_vector = vectors[left]
        left_norm = norms[left]
        for right in range(left + 1, len(vectors)):
            if find(left) == find(right):
                continue
            if _cosine_normed(left_vector, left_norm, vectors[right], norms[right]) >= threshold:
                union(left, right)

    grouped: dict[int, list[int]] = {}
    for index in range(len(vectors)):
        grouped.setdefault(find(index), []).append(index)
    return sorted(grouped.values(), key=lambda component: component[0])


def run_gate(
    items: Sequence[GateItem],
    config: GateConfig,
    *,
    anchors: Sequence[GateAnchor] = (),
    run_id: str,
) -> GateResult:
    """Run triage, dedup, cluster, attach, admission and budget; stop when no cluster remains.

    No I/O, no clock, no randomness: the same items in any order give the same result.
    Every stage's reason codes and count keys are listed in ``wiki/memory/consolidation-gate.md``
    ("Stages and reason codes").
    """
    ordered = sorted(items, key=lambda item: item.item_id)
    ordered_anchors = sorted(anchors, key=lambda anchor: anchor.anchor_id)
    receipts: list[GateReceipt] = []

    triage_reason = "triaged"
    if len(ordered) < config.min_new_items:
        triage_reason = "insufficient_new_evidence"
    receipts.append(GateReceipt(stage="triage", reason=triage_reason, counts={"items": len(ordered)}))
    if triage_reason == "insufficient_new_evidence":
        return GateResult(run_id=run_id, receipts=tuple(receipts))

    deduplicated: list[GateItem] = []
    # Parallel to ``deduplicated``: each kept item's vector norm (0.0 without a vector, never read then).
    kept_norms: list[float] = []
    seen_keys: set[tuple[str, str]] = set()
    for item in ordered:
        # Duplicates are only ever detected inside one partition: equal claims in two contexts both survive.
        partition_key = (item.partition, item.dedup_key)
        if partition_key in seen_keys:
            continue
        seen_keys.add(partition_key)
        item_norm = _norm(item.vector) if item.vector is not None else 0.0
        if item.vector is not None and any(
            kept.partition == item.partition
            and kept.vector is not None
            and _cosine_normed(item.vector, item_norm, kept.vector, kept_norm) >= config.dup_threshold
            for kept, kept_norm in zip(deduplicated, kept_norms, strict=True)
        ):
            continue
        deduplicated.append(item)
        kept_norms.append(item_norm)
    receipts.append(
        GateReceipt(
            stage="dedup",
            reason="deduplicated",
            counts={"items": len(deduplicated), "duplicates": len(ordered) - len(deduplicated)},
        )
    )

    clusters: list[list[GateItem]] = []
    partitions = sorted({item.partition for item in deduplicated})
    for partition in partitions:
        partition_items = [item for item in deduplicated if item.partition == partition]
        vector_items = [item for item in partition_items if item.vector is not None]
        vector_components = connected_components(
            [item.vector for item in vector_items if item.vector is not None],
            config.link_threshold,
        )
        clusters.extend([[vector_items[index] for index in component] for component in vector_components])

        grouped_without_vectors: dict[str, list[GateItem]] = {}
        for item in partition_items:
            if item.vector is None:
                grouped_without_vectors.setdefault(item.group_key, []).append(item)
        clusters.extend(grouped_without_vectors.values())
    clusters.sort(key=lambda cluster: cluster[0].item_id)
    receipts.append(
        GateReceipt(
            stage="cluster",
            reason="clustered",
            counts={"items": len(deduplicated), "clusters": len(clusters)},
        )
    )

    attached: dict[str, tuple[str, ...]] = {}
    unattached: list[list[GateItem]] = []
    for cluster in clusters:
        partition_anchors = [anchor for anchor in ordered_anchors if anchor.partition == cluster[0].partition]
        selected: GateAnchor | None = None
        if cluster[0].vector is not None:
            centroid = _centroid([item.vector for item in cluster if item.vector is not None])
            matches = [
                (_cosine(centroid, anchor.vector), anchor)
                for anchor in partition_anchors
                if anchor.vector is not None and _cosine(centroid, anchor.vector) >= config.attach_threshold
            ]
            if matches:
                selected = min(matches, key=lambda match: (-match[0], match[1].anchor_id))[1]
        else:
            selected = next(
                (anchor for anchor in partition_anchors if anchor.group_key == cluster[0].group_key),
                None,
            )

        if selected is None:
            unattached.append(cluster)
            continue
        item_ids = tuple(item.item_id for item in cluster)
        attached[selected.anchor_id] = tuple(sorted((*attached.get(selected.anchor_id, ()), *item_ids)))

    attached_count = len(clusters) - len(unattached)
    receipts.append(
        GateReceipt(
            stage="attach",
            reason="attached",
            counts={"clusters": len(clusters), "attached": attached_count},
        )
    )
    if not unattached:
        return GateResult(run_id=run_id, attached=attached, receipts=tuple(receipts))

    admitted: list[GateCluster] = []
    for cluster in unattached:
        sessions = len({item.session_key for item in cluster})
        observed = [item.observed_at for item in cluster]
        span_days = (max(observed) - min(observed)).days
        if len(cluster) >= config.min_support and sessions >= config.min_sessions and span_days >= config.min_span_days:
            admitted.append(
                GateCluster(
                    item_ids=tuple(item.item_id for item in cluster),
                    partition=cluster[0].partition,
                    sessions=sessions,
                    span_days=span_days,
                )
            )

    admission_reason = "admitted" if admitted else "below_support"
    receipts.append(
        GateReceipt(
            stage="admission",
            reason=admission_reason,
            counts={"clusters": len(unattached), "admitted": len(admitted)},
        )
    )
    if not admitted:
        return GateResult(run_id=run_id, attached=attached, receipts=tuple(receipts))

    admitted.sort(key=lambda cluster: (-len(cluster.item_ids), cluster.item_ids[0]))
    kept = admitted[: config.max_clusters]
    deferred = len(admitted) - len(kept)
    receipts.append(
        GateReceipt(
            stage="budget",
            reason="deferred" if deferred else "within_budget",
            counts={"admitted": len(admitted), "deferred": deferred},
        )
    )
    return GateResult(
        run_id=run_id,
        admitted=tuple(kept),
        attached=attached,
        receipts=tuple(receipts),
    )
