import itertools
from importlib.resources import files

import yaml
import pytest

from parrot.flows.dev_loop.task_scheduler import TaskRef
from parrot.flows.dev_loop.sdd_coder import ChunkAssigner, RosterConfig, RosterProbe, RosterSeat, available_seats
from parrot.flows.dev_loop.sdd_coder.roster import eligible_seats, eligible_seats_for_tier, is_strong_seat
from parrot.flows.dev_loop.sdd_coder.complexity_models import (
    CheapModelIdentity,
    ComplexityAssessment,
    ComplexityContract,
    ComplexityEvidence,
    ComplexityPolicy,
    MetricEvidence,
    StrongModelIdentity,
)
from parrot.knowledge.wiki.ledger.coder_suspensions import ModelKey


def _roster(n):
    seats = [
        RosterSeat(label="q", backend="nova"),
        RosterSeat(label="g", backend="nvidia"),
        RosterSeat(label="c", backend="codex"),
        RosterSeat(label="h", kind="native"),
    ]
    return RosterConfig(seats=seats[:n])


def _wave(n):
    return [TaskRef(id=f"TASK-{i:04d}", status="pending") for i in range(n)]


@pytest.mark.parametrize("tasks,seats", list(itertools.product(range(1, 21), range(1, 5))))
def test_assign_distinct_seats_per_chunk(tasks, seats):
    chunks = ChunkAssigner(_roster(seats).seats).assign(_wave(tasks), {})
    for ch in chunks:
        labels = [t.seat_label for t in ch.tasks]
        assert len(labels) == len(set(labels)) and len(labels) <= seats


def test_assign_rotates_start_between_chunks():
    chunks = ChunkAssigner(_roster(4).seats).assign(_wave(5), {})
    assert chunks[1].tasks[0].seat_label == _roster(4).seats[1].label


def test_assign_single_seat_is_serial():
    assert all(len(c.tasks) == 1 for c in ChunkAssigner(_roster(1).seats).assign(_wave(6), {}))


def test_retry_seat_is_different():
    a = ChunkAssigner(_roster(3).seats)
    assert a.retry_seat("q", {"q"}).label != "q"
    assert a.retry_seat("q", {"q", "g", "c"}) is None


async def test_probe_drops_seat_without_key():
    probe = RosterProbe(config_getter=lambda k, fallback=None: None, which=lambda b: None)
    res = await probe.probe(_roster(4))
    by = {r.label: r for r in res}
    assert not by["q"].available and "BEDROCK_MANTLE_API_KEY" in by["q"].reason
    assert not by["c"].available and by["h"].available


async def test_probe_codex_requires_binary():
    probe = RosterProbe(config_getter=lambda k, fallback=None: "x", which=lambda b: None)
    res = await probe.probe(RosterConfig(seats=[RosterSeat(label="c", backend="codex")]))
    assert not res[0].available and "not found" in res[0].reason


async def test_roster_key_rule_google_antigravity():
    probe = RosterProbe(config_getter=lambda k, fallback=None: None, which=lambda b: None)
    seat = RosterSeat(label="ag", backend="google_antigravity", model="gemini-4-carbon")

    result = (await probe.probe(RosterConfig(seats=[seat])))[0]

    assert not result.available
    assert "GEMINI_API_KEY" in result.reason
    assert "GOOGLE_API_KEY" in result.reason


async def test_roster_refuses_snap_agy(tmp_path):
    wrapper = tmp_path / "agy"
    wrapper.write_text('#!/bin/sh\nexec snap run agy "$@"\n', encoding="utf-8")
    probe = RosterProbe(config_getter=lambda k, fallback=None: "x", which=lambda b: str(wrapper))
    seat = RosterSeat(label="agy", backend="google_coding", model="auto")

    result = (await probe.probe(RosterConfig(seats=[seat])))[0]

    assert not result.available
    assert "snap" in result.reason
    assert "curl -fsSL https://antigravity.google/cli/install.sh | bash" in result.reason


async def test_probe_native_always_available():
    probe = RosterProbe(config_getter=lambda k, fallback=None: None, which=lambda b: None)
    res = await probe.probe(RosterConfig(seats=[RosterSeat(label="h", kind="native")]))
    assert res[0].available


async def test_probe_switches_to_fallback_model():
    async def smoke(seat, model):
        return model == "fb"

    probe = RosterProbe(config_getter=lambda k, fallback=None: "x", which=lambda b: "/bin/x", smoke=smoke)
    seat = RosterSeat(label="c", backend="codex", model="primary", fallback_model="fb")
    res = (await probe.probe(RosterConfig(seats=[seat])))[0]
    assert res.available and res.fallback_used and res.model_used == "fb"
    assert available_seats(RosterConfig(seats=[seat]), [res])[0].model == "fb"


async def test_probe_never_raises():
    async def smoke(seat, model):
        raise RuntimeError("boom")

    probe = RosterProbe(config_getter=lambda k, fallback=None: "x", which=lambda b: "/bin/x", smoke=smoke)
    # An explicit model is required here (FEAT-559): an empty `model` is now excluded
    # as `model_identity_required` *before* any smoke call, which this test is not about.
    seat = RosterSeat(label="q", backend="nova", model="m")
    res = (await probe.probe(RosterConfig(seats=[seat])))[0]
    assert not res.available and "boom" in res.reason


def test_assign_exclusive_tasks_run_alone_and_first():
    wave = _wave(4)
    wave[2] = TaskRef(id="TASK-0002", status="pending", parallel=False)
    chunks = ChunkAssigner(_roster(4).seats).assign(wave, {})
    assert [[t.task_id for t in c.tasks] for c in chunks] == [["TASK-0002"], ["TASK-0000", "TASK-0001", "TASK-0003"]]


def _assessment(classification: str) -> ComplexityAssessment:
    evidence = ComplexityEvidence(
        task_id="TASK-0001",
        contract=ComplexityContract(targets=()),
        metrics={},
        head_sha="abc",
        task_sha256="abc",
        index_sha256="abc",
        policy_sha256="abc",
        target_hashes={},
        wiki_evidence_hashes={},
        collector_versions={},
        details={},
    )
    return ComplexityAssessment(
        policy_version="v1",
        task_id="TASK-0001",
        classification=classification,
        total_points=0 if classification == "standard" else 10,
        component_points={},
        reason_codes=(),
        evidence=evidence,
        assessment_id="abc",
    )


def test_eligible_seats_standard_excludes_strong_seats():
    """FEAT-987: a strong seat never serves a standard task; order is kept."""
    policy = ComplexityPolicy(
        strong_models=(StrongModelIdentity(canonical_model="sonnet-5", backend="codex", model="claude-3-5-sonnet"),)
    )
    seats = [
        RosterSeat(label="q", backend="nova", model="nova-model"),
        RosterSeat(label="c", backend="codex", model="claude-3-5-sonnet"),
        RosterSeat(label="h", kind="native", model="haiku"),
    ]
    res = eligible_seats(_assessment("standard"), seats, policy)
    assert [s.label for s in res] == ["q", "h"]


def test_eligible_seats_standard_all_seats_without_strong_models():
    """FEAT-987 AC3: an empty strong_models keeps the old behaviour."""
    seats = [
        RosterSeat(label="q", backend="nova", model="nova-model"),
        RosterSeat(label="c", backend="codex", model="claude-3-5-sonnet"),
    ]
    assert eligible_seats(_assessment("standard"), seats, ComplexityPolicy()) == seats


def test_is_strong_seat_mcp_and_native():
    """FEAT-987: exact (backend, model) match; native seats match backend 'native'."""
    policy = ComplexityPolicy(
        strong_models=(
            StrongModelIdentity(canonical_model="codex-strong", backend="codex", model="gpt-strong"),
            StrongModelIdentity(canonical_model="native-strong", backend="native", model="opus"),
        )
    )

    assert is_strong_seat(RosterSeat(label="codex", backend="codex", model="gpt-strong"), policy)
    assert is_strong_seat(RosterSeat(label="native", kind="native", model="opus"), policy)
    assert not is_strong_seat(RosterSeat(label="other", backend="nova", model="gpt-strong"), policy)
    assert not is_strong_seat(RosterSeat(label="codex-strong", backend="codex", model="gpt-mini"), policy)


def test_eligible_seats_partition():
    """FEAT-987: standard and complex results are disjoint and cover every seat."""
    policy = ComplexityPolicy(
        strong_models=(
            StrongModelIdentity(canonical_model="codex-strong", backend="codex", model="gpt-strong"),
            StrongModelIdentity(canonical_model="native-strong", backend="native", model="opus"),
        )
    )
    seats = [
        RosterSeat(label="plain-a", backend="nova", model="qwen"),
        RosterSeat(label="strong-a", backend="codex", model="gpt-strong"),
        RosterSeat(label="plain-b", kind="native", model="haiku"),
        RosterSeat(label="strong-b", kind="native", model="opus"),
    ]

    standard_labels = {seat.label for seat in eligible_seats(_assessment("standard"), seats, policy)}
    complex_labels = {seat.label for seat in eligible_seats(_assessment("complex"), seats, policy)}

    assert standard_labels.isdisjoint(complex_labels)
    assert standard_labels | complex_labels == {seat.label for seat in seats}


def test_eligible_seats_for_tier_plain_only():
    """FEAT-987 AC4: standard and cheap hints return plain seats; complex returns strong seats."""
    policy = ComplexityPolicy(
        strong_models=(
            StrongModelIdentity(canonical_model="codex-strong", backend="codex", model="gpt-strong"),
            StrongModelIdentity(canonical_model="native-strong", backend="native", model="opus"),
        )
    )
    seats = [
        RosterSeat(label="strong-a", backend="codex", model="gpt-strong"),
        RosterSeat(label="plain-a", backend="nova", model="qwen"),
        RosterSeat(label="strong-b", kind="native", model="opus"),
        RosterSeat(label="plain-b", kind="native", model="haiku"),
    ]
    config = RosterConfig(seats=seats)

    assert [seat.label for seat in eligible_seats_for_tier("balanced", seats, policy, config)] == [
        "plain-a",
        "plain-b",
    ]
    assert [seat.label for seat in eligible_seats_for_tier("templated", seats, policy, config)] == [
        "plain-a",
        "plain-b",
    ]
    assert [seat.label for seat in eligible_seats_for_tier("judgment", seats, policy, config)] == [
        "strong-a",
        "strong-b",
    ]


def test_eligible_seats_complex_restricts_to_strong_models():
    policy = ComplexityPolicy(
        strong_models=(
            StrongModelIdentity(canonical_model="sonnet-5", backend="codex", model="claude-3-5-sonnet"),
            StrongModelIdentity(canonical_model="native-sonnet", backend="native", model="claude-3-5-sonnet-native"),
        )
    )
    seats = [
        RosterSeat(label="q", backend="nova", model="nova-model"),
        RosterSeat(label="c", backend="codex", model="claude-3-5-sonnet"),
        RosterSeat(label="h", kind="native", model="claude-3-5-sonnet-native"),
    ]
    res = eligible_seats(_assessment("complex"), seats, policy)
    assert [s.label for s in res] == ["c", "h"]


def test_eligible_seats_unknown_restricts_to_strong_models():
    """unknown requires the strong-model allowlist, exactly like complex.

    Spec §2: "Both complex and unknown require the strong-model allowlist."
    An unmeasured signal may be hiding a complex task, so it routes
    conservatively rather than to the full roster.
    """
    policy = ComplexityPolicy(
        strong_models=(
            StrongModelIdentity(canonical_model="sonnet-5", backend="codex", model="claude-3-5-sonnet"),
            StrongModelIdentity(canonical_model="native-sonnet", backend="native", model="claude-3-5-sonnet-native"),
        )
    )
    seats = [
        RosterSeat(label="q", backend="nova", model="nova-model"),
        RosterSeat(label="c", backend="codex", model="claude-3-5-sonnet"),
        RosterSeat(label="h", kind="native", model="claude-3-5-sonnet-native"),
    ]
    res = eligible_seats(_assessment("unknown"), seats, policy)
    assert [s.label for s in res] == ["c", "h"]


def test_eligible_seats_unknown_excludes_every_weak_seat():
    """Regression (ledger issue:e01c03baf493): when no seat is strong, an
    `unknown` task gets an EMPTY eligible set -- so `plan()` raises a
    `complex_model_unavailable` routing block instead of assigning a nova seat
    that `_run_attempt`'s admission check would then refuse forever."""
    policy = ComplexityPolicy(
        strong_models=(StrongModelIdentity(canonical_model="sonnet-5", backend="codex", model="claude-3-5-sonnet"),)
    )
    seats = [
        RosterSeat(label="glm", backend="nova", model="glm-4.6"),
        RosterSeat(label="mistral", backend="nova", model="mistral-large"),
        RosterSeat(label="qwen", backend="nova", model="qwen-3"),
    ]
    assert eligible_seats(_assessment("unknown"), seats, policy) == []


@pytest.mark.parametrize("classification", ["standard", "complex", "unknown"])
def test_eligible_seats_agrees_with_dispatch_admission(classification: str):
    """Planner-side eligibility and dispatch-time admission must never disagree.

    `SddCoderEngine._run_attempt` admits a strong seat only for complex/unknown
    tasks and a plain seat only for standard tasks. A seat this function yields
    but admission rejects is an undispatchable assignment -- the exact shape of
    ledger issue:e01c03baf493.
    """
    policy = ComplexityPolicy(
        strong_models=(StrongModelIdentity(canonical_model="sonnet-5", backend="codex", model="claude-3-5-sonnet"),)
    )
    seats = [
        RosterSeat(label="q", backend="nova", model="nova-model"),
        RosterSeat(label="c", backend="codex", model="claude-3-5-sonnet"),
    ]
    for seat in eligible_seats(_assessment(classification), seats, policy):
        admitted = is_strong_seat(seat, policy) == (classification in ("complex", "unknown"))
        assert admitted, f"{classification} task: seat {seat.label!r} is planned but dispatch would reject it"


def test_eligible_seats_no_alias_match():
    """A seat model that merely resembles a strong candidate (e.g. 'sonnet'
    instead of the exact configured 'claude-3-5-sonnet') is never eligible."""
    policy = ComplexityPolicy(
        strong_models=(StrongModelIdentity(canonical_model="sonnet-5", backend="codex", model="claude-3-5-sonnet"),)
    )
    seats = [RosterSeat(label="c", backend="codex", model="sonnet")]
    assert eligible_seats(_assessment("complex"), seats, policy) == []


def test_assign_with_eligible_labels_distinct_seats_per_chunk():
    seats = [
        RosterSeat(label="q", backend="nova", model="nova-model"),
        RosterSeat(label="c", backend="codex", model="claude-3-5-sonnet"),
    ]
    assigner = ChunkAssigner(seats)
    wave = _wave(3)
    eligible_labels = {
        "TASK-0000": {"q", "c"},
        "TASK-0001": {"c"},
        "TASK-0002": {"q"},
    }
    chunks = assigner.assign(wave, {}, eligible_labels=eligible_labels)
    assert [[(t.task_id, t.seat_label) for t in c.tasks] for c in chunks] == [
        [("TASK-0000", "q"), ("TASK-0001", "c")],
        [("TASK-0002", "q")],
    ]


def test_assign_closes_chunk_early_when_eligible_seat_already_used():
    """When the only eligible seat for the next task is already used in the
    current chunk, that chunk is closed early rather than filling the gap
    with an ineligible seat (spec "Models and dispatch rules")."""
    seats = [
        RosterSeat(label="q", backend="nova", model="nova-model"),
        RosterSeat(label="c", backend="codex", model="claude-3-5-sonnet"),
    ]
    assigner = ChunkAssigner(seats)
    wave = _wave(2)
    # Both tasks are only eligible for "c" -- the second cannot share a chunk
    # with the first since a chunk uses each seat at most once.
    eligible_labels = {"TASK-0000": {"c"}, "TASK-0001": {"c"}}
    chunks = assigner.assign(wave, {}, eligible_labels=eligible_labels)
    assert [[(t.task_id, t.seat_label) for t in c.tasks] for c in chunks] == [
        [("TASK-0000", "c")],
        [("TASK-0001", "c")],
    ]


def test_assign_with_missing_eligible_labels_raises():
    seats = [RosterSeat(label="q", backend="nova", model="nova-model")]
    assigner = ChunkAssigner(seats)
    wave = _wave(2)
    with pytest.raises(ValueError):
        assigner.assign(wave, {}, eligible_labels={"TASK-0000": {"q"}})


def test_assign_with_empty_eligible_labels_raises():
    seats = [RosterSeat(label="q", backend="nova", model="nova-model")]
    assigner = ChunkAssigner(seats)
    wave = _wave(1)
    with pytest.raises(ValueError):
        assigner.assign(wave, {}, eligible_labels={"TASK-0000": set()})


def test_retry_seat_with_eligible_labels():
    seats = [
        RosterSeat(label="q", backend="nova", model="nova-model"),
        RosterSeat(label="g", backend="nvidia", model="nvidia-model"),
        RosterSeat(label="c", backend="codex", model="claude-3-5-sonnet"),
    ]
    assigner = ChunkAssigner(seats)
    res = assigner.retry_seat("q", {"q"}, eligible_labels={"c"})
    assert res is not None
    assert res.label == "c"


def test_retry_seat_with_eligible_labels_none_match_returns_none():
    seats = [
        RosterSeat(label="q", backend="nova", model="nova-model"),
        RosterSeat(label="g", backend="nvidia", model="nvidia-model"),
    ]
    assigner = ChunkAssigner(seats)
    assert assigner.retry_seat("q", {"q"}, eligible_labels={"c"}) is None


def test_duplicate_preferred_labels_with_exhaustion():
    """Force duplicate preferred labels, exhaustion and plain fallback in the same chunk."""
    seats = [
        RosterSeat(label="cheap1", backend="nova", model="cheap-model"),
        RosterSeat(label="cheap2", backend="nova", model="cheap-model"),
        RosterSeat(label="plain1", backend="nova", model="plain-model"),
    ]
    assigner = ChunkAssigner(seats)
    wave = [
        TaskRef(id="TASK-0000", status="pending"),
        TaskRef(id="TASK-0001", status="pending"),
        TaskRef(id="TASK-0002", status="pending"),
    ]

    # All tasks prefer the same cheap seats, but there are only 2 cheap seats for 3 tasks
    preferred_labels = {
        "TASK-0000": {"cheap1", "cheap2"},
        "TASK-0001": {"cheap1", "cheap2"},
        "TASK-0002": {"cheap1", "cheap2"},
    }

    chunks = assigner.assign(wave, {}, preferred_labels=preferred_labels)

    # Should create 1 chunk with all 3 tasks: 2 on cheap seats, 1 on plain seat (fallback)
    assert len(chunks) == 1
    assert len(chunks[0].tasks) == 3

    # Check that the first two tasks got cheap seats and the third got plain seat
    task_labels = [task.seat_label for task in chunks[0].tasks]
    assert "cheap1" in task_labels
    assert "cheap2" in task_labels
    assert "plain1" in task_labels

    # Verify that preferred seats were used first (cheap seats come before plain in assignment)
    cheap_count = sum(1 for label in task_labels if label.startswith("cheap"))
    plain_count = sum(1 for label in task_labels if label.startswith("plain"))
    assert cheap_count == 2
    assert plain_count == 1


def test_rotation_with_no_preferred_labels():
    """Compare rotation with no preferred labels vs with preferred labels."""
    seats = [
        RosterSeat(label="seat1", backend="nova", model="model1"),
        RosterSeat(label="seat2", backend="nova", model="model2"),
        RosterSeat(label="seat3", backend="nova", model="model3"),
    ]
    assigner = ChunkAssigner(seats)
    wave = [
        TaskRef(id="TASK-0000", status="pending"),
        TaskRef(id="TASK-0001", status="pending"),
        TaskRef(id="TASK-0002", status="pending"),
    ]

    # Test without preferred labels - should rotate through all seats
    chunks_no_pref = assigner.assign(wave, {})
    assert len(chunks_no_pref) == 1
    assert len(chunks_no_pref[0].tasks) == 3

    # Test with preferred labels (each task prefers a different seat)
    assigner_with_pref = ChunkAssigner(seats)
    preferred_labels = {
        "TASK-0000": {"seat1"},
        "TASK-0001": {"seat2"},
        "TASK-0002": {"seat3"},
    }
    chunks_with_pref = assigner_with_pref.assign(wave, {}, preferred_labels=preferred_labels)

    # Should create 1 chunk with all tasks on their preferred seats
    assert len(chunks_with_pref) == 1
    assert len(chunks_with_pref[0].tasks) == 3

    # Verify each task got its preferred seat
    task_seats = {task.task_id: task.seat_label for task in chunks_with_pref[0].tasks}
    assert task_seats["TASK-0000"] == "seat1"
    assert task_seats["TASK-0001"] == "seat2"
    assert task_seats["TASK-0002"] == "seat3"


async def test_identity_and_fallback_gate():
    """Excluded primary/fallback IDs and their aliases cause zero calls; an independently
    healthy configured fallback remains eligible."""
    call_count = 0

    async def smoke(seat, model):
        nonlocal call_count
        call_count += 1
        return model == "fb"  # Primary is excluded (never called here); fallback succeeds.

    probe = RosterProbe(config_getter=lambda k, fallback=None: "x", which=lambda b: "/bin/x", smoke=smoke)
    seat = RosterSeat(label="c", backend="codex", model="primary", fallback_model="fb")

    # Exclude primary, fallback should still be probed
    excluded = {ModelKey(backend="codex", model="primary")}
    res = (await probe.probe(RosterConfig(seats=[seat]), excluded=excluded))[0]

    # Primary was excluded, so 0 calls for primary; fallback should be called once
    assert call_count == 1, f"Expected 1 call (fallback only), got {call_count}"
    assert res.available and res.fallback_used and res.model_used == "fb"


async def test_empty_model_is_not_probed():
    """Empty model ID is excluded before a paid call (model_identity_required)."""
    call_count = 0

    async def smoke(seat, model):
        nonlocal call_count
        call_count += 1
        return True

    probe = RosterProbe(config_getter=lambda k, fallback=None: "x", which=lambda b: "/bin/x", smoke=smoke)
    seat = RosterSeat(label="c", backend="codex", model="", fallback_model="fb")

    res = (await probe.probe(RosterConfig(seats=[seat])))[0]

    # Empty model should be excluded, fallback should be probed
    assert call_count == 1, f"Expected 1 call (fallback only), got {call_count}"
    assert res.available and res.fallback_used and res.model_used == "fb"


async def test_failed_primary_is_reported_with_successful_fallback():
    """A failed primary is reported even when fallback succeeds (structured metadata)."""
    call_count = 0

    async def smoke(seat, model):
        nonlocal call_count
        call_count += 1
        if model == "primary":
            return False  # Primary fails
        return True  # Fallback succeeds

    probe = RosterProbe(config_getter=lambda k, fallback=None: "x", which=lambda b: "/bin/x", smoke=smoke)
    seat = RosterSeat(label="c", backend="codex", model="primary", fallback_model="fb")

    res = (await probe.probe(RosterConfig(seats=[seat])))[0]

    # Both primary and fallback should be called
    assert call_count == 2, f"Expected 2 calls, got {call_count}"
    assert res.available
    assert res.fallback_used
    assert res.model_used == "fb"
    # Primary failure metadata should be captured, even though a clean `False`
    # return (not a raised exception) legitimately leaves `probe_exception_class` empty.
    assert res.probe_uid  # Should have a UID from primary probe
    assert res.probe_exception_class == ""


async def test_one_model_failure_does_not_ban_same_backend():
    """One model failure does not ban other models of the same backend."""
    call_count = 0

    async def smoke(seat, model):
        nonlocal call_count
        call_count += 1
        return model != "bad_model"  # Only bad_model fails

    probe = RosterProbe(config_getter=lambda k, fallback=None: "x", which=lambda b: "/bin/x", smoke=smoke)
    seats = [
        RosterSeat(label="c1", backend="codex", model="bad_model"),
        RosterSeat(label="c2", backend="codex", model="good_model"),
    ]

    res = await probe.probe(RosterConfig(seats=seats))

    # Both seats should be probed
    assert call_count == 2, f"Expected 2 calls, got {call_count}"
    assert not res[0].available  # bad_model failed
    assert res[1].available  # good_model succeeded


async def test_excluded_native_seat():
    """Native seats with excluded model are not probed."""
    call_count = 0

    async def smoke(seat, model):
        nonlocal call_count
        call_count += 1
        return True

    probe = RosterProbe(config_getter=lambda k, fallback=None: "x", which=lambda b: "/bin/x", smoke=smoke)
    seat = RosterSeat(label="h", kind="native", model="haiku")

    # Exclude native/haiku
    excluded = {ModelKey(backend="native", model="haiku")}
    res = (await probe.probe(RosterConfig(seats=[seat]), excluded=excluded))[0]

    # Should not call smoke for excluded native seat
    assert call_count == 0, f"Expected 0 calls for excluded native, got {call_count}"
    assert not res.available and "excluded" in res.reason


async def test_smoke_timeout_generates_typed_failure():
    """A smoke timeout generates typed failure evidence."""
    import asyncio

    async def slow_smoke(seat, model):
        await asyncio.sleep(10)  # Will timeout
        return True

    probe = RosterProbe(
        config_getter=lambda k, fallback=None: "x",
        which=lambda b: "/bin/x",
        smoke=slow_smoke,
        smoke_timeout_s=1,  # 1 second timeout
    )
    seat = RosterSeat(label="c", backend="codex", model="test_model")

    res = (await probe.probe(RosterConfig(seats=[seat])))[0]

    assert not res.available
    assert "timed out" in res.reason.lower() or "timeout" in res.reason.lower()
    assert res.probe_exception_class in ("asyncio.TimeoutError", "TimeoutError")


def test_shipped_template_has_two_retry_capable_strong_seats():
    """FEAT-588 AC-8: the default roster must not be the zero-retry roster.

    The retry ladder skips `kind: native`, so a template whose strong-model
    allowlist resolves to one MCP seat gives every complex/unknown task an
    empty retry set (issue:569e81756247).
    """
    template_path = files("parrot.mcp") / "_toolkit_templates" / "sdd-coder.yaml"
    template = yaml.safe_load(template_path.read_text())
    kwargs = template["sdd-coder"]["kwargs"]

    seats = [RosterSeat(**seat) for seat in kwargs["roster"]]
    policy = ComplexityPolicy(
        strong_models=tuple(StrongModelIdentity(**sm) for sm in kwargs["complexity"]["strong_models"])
    )

    strong_seats = eligible_seats(_assessment("complex"), seats, policy)
    retry_capable = [seat for seat in strong_seats if seat.kind != "native"]

    assert len(retry_capable) >= 2, f"expected >=2 non-native strong seats, got {[s.label for s in retry_capable]}"


def test_shipped_template_strong_plain_split():
    """FEAT-987 AC10: the shipped roster's strong seats are exactly the owner's list."""
    template_path = files("parrot.mcp") / "_toolkit_templates" / "sdd-coder.yaml"
    kwargs = yaml.safe_load(template_path.read_text())["sdd-coder"]["kwargs"]
    seats = [RosterSeat(**seat) for seat in kwargs["roster"]]
    policy = ComplexityPolicy(
        strong_models=tuple(StrongModelIdentity(**sm) for sm in kwargs["complexity"]["strong_models"])
    )

    strong = {seat.label for seat in eligible_seats(_assessment("complex"), seats, policy)}
    plain = {seat.label for seat in eligible_seats(_assessment("standard"), seats, policy)}

    assert strong == {"gpt-5.6-sol", "opus", "kimi-k3"}
    assert plain == {"qwen", "ergo", "minimax", "gemini", "gpt-5.6-terra", "haiku", "sonnet"}
    assert next(seat.model for seat in seats if seat.label == "qwen") == "qwen.qwen3-coder-next"


def test_two_point_component_vetoes_cheap_seat_under_any_ceiling():
    """A two-point metric keeps the task off cheap seats even when its total fits the ceiling."""
    seats = [
        RosterSeat(label="cheap", backend="nova", model="cheap-model"),
        RosterSeat(label="plain", backend="nova", model="plain-model"),
    ]
    policy = ComplexityPolicy(
        cheap_models=(CheapModelIdentity(canonical_model="c", backend="nova", model="cheap-model"),),
        cheap_max_points=10,
    )
    keys = list(policy.bands)
    metrics = {key: MetricEvidence(state="ok", value=0, reason="measured", source="test") for key in keys}

    def labels(points: int) -> list:
        components = {key: 0 for key in keys}
        components[keys[0]] = points
        base = _assessment("standard")
        assessment = base.model_copy(
            update={
                "evidence": base.evidence.model_copy(update={"metrics": metrics}),
                "component_points": components,
                "total_points": points,
            }
        )
        return [seat.label for seat in eligible_seats(assessment, seats, policy)]

    assert labels(1) == ["cheap", "plain"]
    assert labels(2) == ["plain"]
