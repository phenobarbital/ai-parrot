"""Unit tests for the deterministic consolidation gate (FEAT-942 M7)."""

from __future__ import annotations

import itertools
import math
import random
from datetime import datetime, timedelta, timezone

import pytest

from parrot.memory.gate import GateAnchor, GateConfig, GateItem, _cosine, connected_components, run_gate

_T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _item(
    item_id: str,
    *,
    group: str = "pref:units",
    partition: str = "ctx",
    session: str = "s1",
    day: int = 0,
    vector: tuple[float, ...] | None = None,
    dedup: str | None = None,
) -> GateItem:
    return GateItem(
        item_id=item_id,
        dedup_key=dedup or item_id,
        group_key=group,
        partition=partition,
        session_key=session,
        observed_at=_T0 + timedelta(days=day),
        vector=vector,
    )


def test_order_independence() -> None:
    """Shuffled input gives the same GateResult (AC14)."""
    items = [
        _item("a", session="s1", day=0, vector=(1.0, 0.0)),
        _item("b", session="s2", day=1, vector=(0.866, 0.5)),
        _item("c", session="s2", day=2, vector=(0.5, 0.866)),
        _item("d", group="workflow", partition="project", session="s1", day=0),
        _item("e", group="workflow", partition="project", session="s2", day=2),
    ]
    config = GateConfig(min_support=2, min_sessions=2, min_span_days=1)
    expected = run_gate(items, config, run_id="stable")

    for permutation in itertools.islice(itertools.permutations(items), 30):
        assert run_gate(permutation, config, run_id="stable") == expected


def test_stage_reasons() -> None:
    """Each stop reason and its counts, with and without vectors (AC15-AC17)."""
    insufficient = run_gate([_item("a"), _item("b")], GateConfig(), run_id="insufficient")
    assert [(receipt.stage, receipt.reason) for receipt in insufficient.receipts] == [
        ("triage", "insufficient_new_evidence")
    ]
    assert insufficient.receipts[0].counts == {"items": 2}

    below_support = run_gate(
        [_item("a"), _item("b"), _item("c")],
        GateConfig(),
        run_id="below",
    )
    assert below_support.receipts[-1].reason == "below_support"
    assert below_support.receipts[-1].counts == {"clusters": 1, "admitted": 0}

    exact_dedup = run_gate(
        [_item("a", dedup="same"), _item("b", dedup="same"), _item("c")],
        GateConfig(),
        run_id="exact-dedup",
    )
    assert exact_dedup.receipts[1].counts == {"items": 2, "duplicates": 1}

    cosine_dedup = run_gate(
        [
            _item("a", vector=(1.0, 0.0)),
            _item("b", vector=(1.0, 0.0)),
            _item("c", vector=(0.0, 1.0)),
        ],
        GateConfig(),
        run_id="cosine-dedup",
    )
    assert cosine_dedup.receipts[1].counts == {"items": 2, "duplicates": 1}

    without_vectors = run_gate(
        [
            _item("a", session="s1", day=0),
            _item("b", session="s2", day=7),
            _item("c", session="s2", day=8),
        ],
        GateConfig(),
        run_id="keys",
    )
    assert without_vectors.receipts[-2].reason == "admitted"
    assert without_vectors.admitted[0].sessions == 2
    assert without_vectors.admitted[0].span_days == 8

    with_vectors = run_gate(
        [
            _item("a", session="s1", day=0, vector=(1.0, 0.0)),
            _item("b", session="s2", day=7, vector=(0.866, 0.5)),
            _item("c", session="s2", day=8, vector=(0.5, 0.866)),
        ],
        GateConfig(),
        run_id="vectors",
    )
    assert with_vectors.receipts[-2].reason == "admitted"
    assert with_vectors.admitted[0].item_ids == ("a", "b", "c")


def test_partition_never_mixes() -> None:
    """Items of different partition never share a cluster."""
    result = run_gate(
        [
            _item("a", partition="home", session="s1", day=0),
            _item("b", partition="home", session="s2", day=1),
            _item("c", partition="work", session="s1", day=0),
            _item("d", partition="work", session="s2", day=1),
        ],
        GateConfig(min_new_items=1, min_support=2, min_sessions=1, min_span_days=1),
        run_id="partitions",
    )

    assert [(cluster.partition, cluster.item_ids) for cluster in result.admitted] == [
        ("home", ("a", "b")),
        ("work", ("c", "d")),
    ]


def test_equal_claims_survive_in_each_partition() -> None:
    """An exact dedup key held in two partitions is kept once per partition, not collapsed across them."""
    result = run_gate(
        [
            _item("a", partition="home", session="s1", day=0, dedup="claim"),
            _item("h2", partition="home", session="s2", day=1, dedup="other-home"),
            _item("b", partition="work", session="s1", day=0, dedup="claim"),
            _item("w2", partition="work", session="s2", day=1, dedup="other-work"),
        ],
        GateConfig(min_new_items=1, min_support=2, min_sessions=2, min_span_days=1),
        run_id="exact-across-partitions",
    )

    assert result.receipts[1].counts == {"items": 4, "duplicates": 0}
    assert [(cluster.partition, cluster.item_ids) for cluster in result.admitted] == [
        ("home", ("a", "h2")),
        ("work", ("b", "w2")),
    ]


def test_cosine_duplicates_survive_across_partitions() -> None:
    """A vector duplicate in another partition is not dropped; both partitions still cluster."""
    result = run_gate(
        [
            _item("a", partition="home", session="s1", day=0, vector=(1.0, 0.0)),
            _item("h2", partition="home", session="s2", day=1, vector=(0.866, 0.5)),
            _item("b", partition="work", session="s1", day=0, vector=(1.0, 0.0)),
            _item("w2", partition="work", session="s2", day=1, vector=(0.866, 0.5)),
        ],
        GateConfig(min_new_items=1, min_support=2, min_sessions=2, min_span_days=1),
        run_id="cosine-across-partitions",
    )

    assert result.receipts[1].counts == {"items": 4, "duplicates": 0}
    assert [(cluster.partition, cluster.item_ids) for cluster in result.admitted] == [
        ("home", ("a", "h2")),
        ("work", ("b", "w2")),
    ]


def test_attach_and_budget() -> None:
    """Anchored clusters are attached; overflow is deferred deterministically."""
    config = GateConfig(min_new_items=1, min_support=1, min_sessions=1, min_span_days=1)
    key_attached = run_gate(
        [_item("a"), _item("b", session="s2", day=1)],
        config,
        anchors=[GateAnchor(anchor_id="key-anchor", partition="ctx", group_key="pref:units")],
        run_id="key-attach",
    )
    assert key_attached.attached == {"key-anchor": ("a", "b")}
    assert key_attached.receipts[-1].counts == {"clusters": 1, "attached": 1}

    vector_attached = run_gate(
        [
            _item("a", vector=(1.0, 0.0)),
            _item("b", session="s2", day=1, vector=(0.866, 0.5)),
        ],
        config,
        anchors=[GateAnchor(anchor_id="vector-anchor", partition="ctx", group_key="other", vector=(1.0, 0.0))],
        run_id="vector-attach",
    )
    assert vector_attached.attached == {"vector-anchor": ("a", "b")}

    budgeted = run_gate(
        [
            _item("a", group="large", session="s1", day=0),
            _item("b", group="large", session="s2", day=1),
            _item("c", group="large", session="s2", day=2),
            _item("d", group="small", session="s1", day=0),
            _item("e", group="small", session="s2", day=1),
        ],
        GateConfig(min_new_items=1, min_support=2, min_sessions=2, min_span_days=1, max_clusters=1),
        run_id="budget",
    )
    assert [cluster.item_ids for cluster in budgeted.admitted] == [("a", "b", "c")]
    assert budgeted.receipts[-1].reason == "deferred"
    assert budgeted.receipts[-1].counts == {"admitted": 2, "deferred": 1}


@pytest.mark.parametrize(
    "overrides",
    [
        {"min_support": 0},
        {"max_items": 0},
        {"dup_threshold": 1.5},
        {"link_threshold": 0.0},
        {"link_threshold": 0.9, "attach_threshold": 0.8},
        {"attach_threshold": 0.95, "dup_threshold": 0.9},
    ],
)
def test_config_rejects_incoherent_values(overrides: dict[str, int | float]) -> None:
    """An int below 1, a threshold outside (0, 1], link > attach or attach > dup raises (AC33)."""
    with pytest.raises(ValueError):
        GateConfig(**overrides)


def test_connected_components_is_transitive() -> None:
    """a~b and b~c put a, b, c in one component even when a !~ c."""
    vectors = [(1.0, 0.0), (0.766, 0.643), (0.174, 0.985)]

    assert connected_components(vectors, 0.75) == [[0, 1, 2]]


def _reference_cosine(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    """The pre-optimisation cosine: both norms recomputed for every pair."""
    if len(a) != len(b):
        return 0.0
    dot = sum(left * right for left, right in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(value * value for value in a))
    norm_b = math.sqrt(sum(value * value for value in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _reference_components(vectors: list[tuple[float, ...]], threshold: float) -> list[list[int]]:
    """The pre-optimisation clustering: every pair compared with ``_reference_cosine``."""
    parents = list(range(len(vectors)))

    def find(index: int) -> int:
        while parents[index] != index:
            index = parents[index]
        return index

    for left in range(len(vectors)):
        for right in range(left + 1, len(vectors)):
            if _reference_cosine(vectors[left], vectors[right]) >= threshold:
                left_root, right_root = find(left), find(right)
                if left_root != right_root:
                    parents[max(left_root, right_root)] = min(left_root, right_root)
    grouped: dict[int, list[int]] = {}
    for index in range(len(vectors)):
        grouped.setdefault(find(index), []).append(index)
    return sorted(grouped.values(), key=lambda component: component[0])


def _vector_fixture() -> list[tuple[float, ...]]:
    """Deterministic noisy clusters plus a zero vector and a vector of another length."""
    rng = random.Random(942)
    centers = [tuple(rng.gauss(0.0, 1.0) for _ in range(16)) for _ in range(4)]
    vectors = [tuple(value + rng.gauss(0.0, 0.4) for value in centers[index % 4]) for index in range(40)]
    return [*vectors, (0.0,) * 16, (1.0, 0.0)]


def test_precomputed_norms_keep_cosine_bit_identical() -> None:
    """Norms computed once per vector give exactly the per-pair cosine, edge cases included."""
    vectors = _vector_fixture()

    for left, right in itertools.combinations(vectors, 2):
        assert _cosine(left, right) == _reference_cosine(left, right)


@pytest.mark.parametrize("threshold", [0.3, 0.5, 0.75, 0.9, 0.99])
def test_connected_components_match_per_pair_reference(threshold: float) -> None:
    """Precomputed norms and skipping already-joined pairs leave the components unchanged."""
    vectors = _vector_fixture()

    assert connected_components(vectors, threshold) == _reference_components(vectors, threshold)
