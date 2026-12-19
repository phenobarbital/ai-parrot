"""FEAT-910 focused regression tests for skill routing."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from parrot.skills.models import Skill, SkillDefinition, SkillMetadata, SkillSearchResult, SkillSource
from parrot.skills.mixin import SkillRegistryMixin
from parrot.skills.file_registry import SkillFileRegistry
from parrot.skills.routing import RoutedSkill, SkillRouter, SkillRoutingIndex, render_routed_skills
from parrot.skills.store import SkillRegistry
from parrot.skills.tenancy import SkillView, bind_skill_tenant, reset_skill_tenant, set_active_skill


def test_probe_threshold_matches_measured_calibration() -> None:
    """The default separates the labelled pairs, and cross-skill misroutes are reported."""
    calibration_path = Path(__file__).resolve().parents[4] / "examples/skills/routing_calibration.json"
    calibration = json.loads(calibration_path.read_text(encoding="utf-8"))

    assert calibration["schema_version"] == 1
    assert calibration["model"] == "sentence-transformers/all-mpnet-base-v2"
    assert calibration["threshold"] == SkillRegistryMixin.skill_routing_threshold

    pairs = calibration["pairs"]
    assert pairs
    assert {pair["related"] for pair in pairs} == {True, False}
    assert all(isinstance(pair["cosine"], (int, float)) and math.isfinite(pair["cosine"]) for pair in pairs)
    assert all(pair["cosine"] >= calibration["threshold"] for pair in pairs if pair["related"])
    assert all(pair["cosine"] < calibration["threshold"] for pair in pairs if not pair["related"])

    # The full question x skill matrix does not separate; the artifact must say so.
    cross_pairs = calibration["cross_skill_pairs"]
    assert {(pair["question"], pair["skill"]) for pair in cross_pairs} == {
        (pair["question"], other) for pair in pairs for other in {item["skill"] for item in pairs} - {pair["skill"]}
    }
    assert all(math.isfinite(pair["cosine"]) and not pair["related"] for pair in cross_pairs)
    lowest_related = min(pair["cosine"] for pair in pairs if pair["related"])
    highest_unrelated = max(pair["cosine"] for pair in [*pairs, *cross_pairs] if not pair["related"])
    assert calibration["separates_all_pairs"] is (highest_unrelated < lowest_related)
    false_matches = [pair for pair in cross_pairs if pair["cosine"] >= calibration["threshold"]]
    assert len(false_matches) == len(calibration["known_misroutes"])


def _file_skill(
    tmp_path: Path,
    name: str,
    *,
    token_count: int = 1,
    content: str | None = None,
) -> SkillDefinition:
    """Build a minimal file-backed skill definition."""
    return SkillDefinition(
        name=name,
        description=f"{name} description",
        triggers=[f"/{name}"],
        template_body=content or f"{name} body",
        token_count=token_count,
        file_path=tmp_path / f"{name}.md",
    )


def _registry_result(name: str, similarity: float, usefulness: float, content: str) -> SkillSearchResult:
    """Build one DB-registry result with independent cosine and usefulness scores."""
    skill = Skill(
        metadata=SkillMetadata(name=name, description=f"{name} description"),
        usefulness_score=usefulness,
    )
    return SkillSearchResult(
        skill=skill,
        content=content,
        similarity_score=similarity,
        relevance_score=0.7 * similarity + 0.3 * (usefulness / 10.0),
    )


class RecordingRegistry:
    """Small registry-shaped fake that records supplied query embeddings."""

    def __init__(self, results: list[SkillSearchResult]) -> None:
        self.results = results
        self._skill_ids = [result.skill.skill_id for result in results]
        self._skills: dict[str, Skill] = {}
        self.calls: list[tuple[str, int, np.ndarray]] = []
        self.kwargs: list[dict[str, Any]] = []

    async def search_skills(
        self,
        query: str,
        *,
        max_results: int,
        query_embedding: np.ndarray,
        **kwargs: Any,
    ) -> list[SkillSearchResult]:
        """Return deterministic results while recording the shared vector and keywords."""
        self.calls.append((query, max_results, query_embedding.copy()))
        self.kwargs.append(kwargs)
        return self.results[:max_results]


class _MixinRegistry:
    """Registry-shaped router dependency with controllable embeddings."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.fail = False
        self._skill_ids: list[str] = []
        self._skills: dict[str, Skill] = {}

    async def embed_text(self, text: str) -> np.ndarray:
        """Return deterministic vectors for the lifecycle fixture."""
        self.calls.append(text)
        if self.fail:
            raise RuntimeError("embedding unavailable")
        name = text.split("\n", maxsplit=1)[0]
        if name in {"tenant-a", "question"}:
            return np.array([1.0, 0.0], dtype=np.float32)
        return np.array([0.0, 1.0], dtype=np.float32)

    async def search_skills(self, *_args: Any, **_kwargs: Any) -> list[SkillSearchResult]:
        """Return no registry candidates so view indexes drive this fixture."""
        return []


class _RoutingHost(SkillRegistryMixin):
    """Skill mixin host with real composed views and a fake embedding registry."""

    tenant_based = True
    skill_registry_inject_context = True
    skill_registry_max_context_skills = 3
    skill_registry_max_context_tokens = 20


async def _routing_host(tmp_path: Path) -> tuple[_RoutingHost, _MixinRegistry]:
    """Build global plus tenant views without a request-path dependency."""
    global_registry = SkillFileRegistry(tmp_path / "global")
    tenant_a_registry = SkillFileRegistry(tmp_path / "tenant-a")
    tenant_b_registry = SkillFileRegistry(tmp_path / "tenant-b")
    for registry, skill in (
        (global_registry, _file_skill(tmp_path, "global")),
        (tenant_a_registry, _file_skill(tmp_path, "tenant-a")),
        (tenant_b_registry, _file_skill(tmp_path, "tenant-b")),
    ):
        registry.skills_dir.mkdir()
        registry.learned_dir.mkdir()
        registry.add(skill)

    host = _RoutingHost()
    host._resolve_agents_dir = lambda: None
    host._skill_file_registry = global_registry
    host._global_view = SkillView(global_registry)
    host._tenant_registries.update({"a": tenant_a_registry, "b": tenant_b_registry})
    host._tenant_views.update(
        {
            "a": SkillView(global_registry, tenant_a_registry, tenant="a"),
            "b": SkillView(global_registry, tenant_b_registry, tenant="b"),
        }
    )
    host._known_tenants.update({"a", "b"})
    registry = _MixinRegistry()
    host._skill_registry = registry
    await host._rebuild_skill_routing_indexes()
    return host, registry


@pytest.mark.asyncio
async def test_mixin_routing_follows_live_tenant_views(tmp_path: Path) -> None:
    """Per-request providers use composed tenant indexes and global fallback."""
    host, registry = await _routing_host(tmp_path)

    tenant_token = bind_skill_tenant("a")
    try:
        tenant_turn = await host._resolve_skill_turn("question")
    finally:
        reset_skill_tenant(tenant_token)
    assert [skill.name for skill in tenant_turn.routed] == ["tenant-a"]

    unknown_token = bind_skill_tenant("unknown")
    try:
        unknown_turn = await host._resolve_skill_turn("question")
    finally:
        reset_skill_tenant(unknown_token)
    assert unknown_turn.routed == []

    host._tenant_registries.pop("a")
    host._tenant_views.pop("a")
    host._known_tenants.remove("a")
    await host._after_tenant_reload({})
    removed_token = bind_skill_tenant("a")
    try:
        removed_turn = await host._resolve_skill_turn("question")
    finally:
        reset_skill_tenant(removed_token)
    assert removed_turn.routed == []
    assert registry.calls


@pytest.mark.asyncio
async def test_mixin_routing_opt_out_failure_and_bypassed_init(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Routing is opt-in, fails open once, and trigger resolution needs no mixin init."""
    host, registry = await _routing_host(tmp_path)
    host.skill_registry_inject_context = False
    registry.calls.clear()
    await host._rebuild_skill_routing_indexes()
    disabled_turn = await host._resolve_skill_turn("/global question")
    assert disabled_turn.triggered == "global"
    assert disabled_turn.routed == []
    assert registry.calls == []
    set_active_skill(None)

    host.skill_registry_inject_context = True
    await host._rebuild_skill_routing_indexes()
    registry.fail = True
    caplog.set_level(logging.WARNING, logger="parrot.skills.mixin")
    await host._rebuild_skill_routing_indexes()
    await host._rebuild_skill_routing_indexes()
    failure_turn = await host._resolve_skill_turn("/global question")
    assert failure_turn.triggered == "global"
    assert failure_turn.routed == []
    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.name == "parrot.skills.mixin" and record.getMessage().startswith("Skill routing disabled:")
    ]
    assert warnings == ["Skill routing disabled: embedding unavailable"]
    set_active_skill(None)

    bypassed = object.__new__(_RoutingHost)
    bypassed.tenant_based = False
    bypassed._skill_file_registry = host._skill_file_registry
    bypassed._global_view = host._global_view
    bypassed._skill_registry = registry
    bypassed.skill_registry_inject_context = False
    bypassed_turn = await bypassed._resolve_skill_turn("/global question")
    assert bypassed_turn.triggered == "global"
    set_active_skill(None)

    from parrot.skills import (
        SkillLoadReport,
        SkillRouter,
        SkillRoutingIndex,
        SkillTurn,
        SkillTurnResolver,
        detect_trigger,
    )

    assert SkillLoadReport.__name__ == "SkillLoadReport"
    assert all((SkillRouter, SkillRoutingIndex, SkillTurn, SkillTurnResolver, detect_trigger))


@pytest.mark.asyncio
async def test_index_search_threshold_and_order(tmp_path: Path) -> None:
    """Cosine thresholding is deterministic and rebuild replaces atomically."""
    vectors = {
        "alpha": np.array([1.0, 0.0], dtype=np.float32),
        "beta": np.array([0.8, 0.6], dtype=np.float32),
        "delta": np.array([0.8, -0.6], dtype=np.float32),
        "below": np.array([0.0, 1.0], dtype=np.float32),
    }

    async def embed(text: str) -> np.ndarray:
        return vectors[text.split("\n", maxsplit=1)[0]]

    index = SkillRoutingIndex(embed)
    alpha = _file_skill(tmp_path, "alpha")
    beta = _file_skill(tmp_path, "beta")
    delta = _file_skill(tmp_path, "delta")
    below = _file_skill(tmp_path, "below")
    await index.rebuild([delta, below, beta, alpha])

    matches = index.search(np.array([2.0, 0.0]), threshold=0.75, max_results=10)
    assert [skill.name for skill, _score in matches] == ["alpha", "beta", "delta"]
    assert [score for _skill, score in matches] == pytest.approx([1.0, 0.8, 0.8])

    await index.rebuild([below])
    assert len(index) == 1
    assert [skill.name for skill, _score in index.search(np.array([0.0, 1.0]), threshold=1.0, max_results=1)] == [
        "below"
    ]

    with pytest.raises(KeyError):
        await index.rebuild([_file_skill(tmp_path, "missing")])
    assert len(index) == 1
    await index.rebuild([])
    assert len(index) == 0


@pytest.mark.asyncio
async def test_router_budget_exclude_and_dedup(tmp_path: Path) -> None:
    """Budget skips, exclusions, file precedence and usefulness ties compose."""
    file_vectors = {
        "oversized": np.array([1.0, 0.0]),
        "excluded": np.array([0.95, np.sqrt(1.0 - 0.95**2)]),
        "shared": np.array([0.9, np.sqrt(1.0 - 0.9**2)]),
    }

    async def file_embed(text: str) -> np.ndarray:
        return file_vectors[text.split("\n", maxsplit=1)[0]]

    index = SkillRoutingIndex(file_embed)
    await index.rebuild(
        [
            _file_skill(tmp_path, "oversized", token_count=5),
            _file_skill(tmp_path, "excluded"),
            _file_skill(tmp_path, "shared", token_count=2, content="full file body"),
        ]
    )
    registry = RecordingRegistry(
        [
            _registry_result("shared", 0.99, 10.0, "registry duplicate"),
            _registry_result("low", 0.8, 2.0, "low"),
            _registry_result("high", 0.8, 9.0, "high"),
        ]
    )
    embed_calls: list[str] = []

    async def question_embed(text: str) -> np.ndarray:
        embed_calls.append(text)
        return np.array([1.0, 0.0], dtype=np.float32)

    router = SkillRouter(
        embed=question_embed,
        index_provider=lambda: index,
        registry_provider=lambda: registry,
        max_skills=3,
        max_tokens=4,
        threshold=0.7,
    )
    routed = await router.route("question", exclude={"excluded"})

    assert embed_calls == ["question"]
    assert [skill.name for skill in routed] == ["shared", "high", "low"]
    assert routed[0].source == "file"
    assert routed[0].content == "full file body"
    assert registry.calls[0][1] >= len(registry.results)
    np.testing.assert_array_equal(registry.calls[0][2], np.array([1.0, 0.0], dtype=np.float32))

    rendered = render_routed_skills(routed)
    assert rendered.startswith("<relevant_skills>")
    assert rendered.index("### shared") < rendered.index("### high") < rendered.index("### low")
    assert "full file body" in rendered
    # Registry results are agent-authored: fenced, with one trailing security note (FEAT-1053 M5).
    assert rendered.count("<security_note>") == 1
    assert rendered.endswith("</security_note>")
    assert '<untrusted_skill name="high">' in rendered
    assert '<untrusted_skill name="shared">' not in rendered


@pytest.mark.asyncio
async def test_router_fails_open(tmp_path: Path) -> None:
    """Provider and embedding errors leave requests without routed content."""
    calls = 0

    async def failing_embed(_text: str) -> np.ndarray:
        nonlocal calls
        calls += 1
        raise RuntimeError("embedding unavailable")

    index = SkillRoutingIndex(failing_embed)
    index._entries = [(_file_skill(tmp_path, "present"), np.array([1.0, 0.0]))]
    router = SkillRouter(
        embed=failing_embed,
        index_provider=lambda: index,
        registry_provider=lambda: None,
        max_skills=2,
        max_tokens=20,
        threshold=0.5,
    )
    assert await router.route("question") == []
    assert calls == 1

    absent_router = SkillRouter(
        embed=failing_embed,
        index_provider=lambda: None,
        registry_provider=lambda: None,
        max_skills=2,
        max_tokens=20,
        threshold=0.5,
    )
    assert await absent_router.route("question") == []
    assert calls == 1

    class FailingRegistry:
        """Registry-shaped provider whose search fails."""

        _skill_ids = ["present"]
        _skills: dict[str, Skill] = {}

        async def search_skills(self, *_args: Any, **_kwargs: Any) -> list[SkillSearchResult]:
            raise RuntimeError("search unavailable")

    async def valid_embed(_text: str) -> np.ndarray:
        return np.array([1.0, 0.0])

    search_failure_router = SkillRouter(
        embed=valid_embed,
        index_provider=lambda: None,
        registry_provider=lambda: FailingRegistry(),
        max_skills=2,
        max_tokens=20,
        threshold=0.5,
    )
    assert await search_failure_router.route("question") == []


@pytest.mark.asyncio
async def test_search_skills_accepts_query_embedding(monkeypatch: pytest.MonkeyPatch) -> None:
    """A supplied query vector bypasses embedding and is copied before FAISS use."""

    class FakeFaiss:
        """Minimal in-place normalizer used by the registry search."""

        @staticmethod
        def normalize_L2(matrix: np.ndarray) -> None:
            matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)

    class FakeIndex:
        """Minimal index that records the normalized query."""

        ntotal = 1

        def __init__(self) -> None:
            self.query: np.ndarray | None = None

        def search(self, query: np.ndarray, _count: int) -> tuple[np.ndarray, np.ndarray]:
            self.query = query.copy()
            return np.array([[0.0]], dtype=np.float32), np.array([[-1]], dtype=np.int64)

    async def forbidden_embed(_text: str) -> np.ndarray:
        raise AssertionError("query was embedded again")

    registry = SkillRegistry(dimension=2)
    registry._configured = True
    index = FakeIndex()
    registry._faiss_index = index
    monkeypatch.setattr(registry, "_embed", forbidden_embed)
    monkeypatch.setattr("parrot.skills.store.faiss", FakeFaiss())
    supplied = np.array([3.0, 4.0], dtype=np.float32)

    assert await registry.search_skills("unused", query_embedding=supplied) == []
    np.testing.assert_array_equal(supplied, np.array([3.0, 4.0], dtype=np.float32))
    np.testing.assert_allclose(index.query, np.array([[0.6, 0.8]], dtype=np.float32))


@pytest.mark.asyncio
async def test_embed_text_awaits_native_async_models() -> None:
    """Async encode and callable APIs run directly on the event-loop thread."""
    event_loop_thread = threading.get_ident()

    class AsyncEncoder:
        """Record where an async encode method executes."""

        def __init__(self) -> None:
            self.thread_id: int | None = None

        async def encode(self, _texts: list[str], **_kwargs: Any) -> np.ndarray:
            self.thread_id = threading.get_ident()
            return np.array([[0.0, 5.0]])

    encoder = AsyncEncoder()
    registry = SkillRegistry(dimension=2)
    registry._embedding_model = encoder
    np.testing.assert_array_equal(await registry.embed_text("encode"), np.array([0.0, 1.0], dtype=np.float32))
    assert encoder.thread_id == event_loop_thread

    callable_thread: int | None = None

    async def async_callable(_text: str) -> list[float]:
        nonlocal callable_thread
        callable_thread = threading.get_ident()
        return [3.0, 4.0]

    registry._embedding_model = async_callable
    np.testing.assert_allclose(await registry.embed_text("call"), np.array([0.6, 0.8], dtype=np.float32))
    assert callable_thread == event_loop_thread


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "value",
    [
        np.array([], dtype=np.float32),
        np.array([0.0, 0.0], dtype=np.float32),
        np.array([np.nan, 1.0], dtype=np.float32),
        np.array([[1.0, 0.0], [0.0, 1.0]], dtype=np.float32),
    ],
)
async def test_embed_text_rejects_invalid_vectors(value: np.ndarray) -> None:
    """Malformed, zero and non-finite embeddings are routing errors."""

    async def embed(_text: str) -> np.ndarray:
        return value

    registry = SkillRegistry(dimension=2)
    registry._embedding_model = embed
    with pytest.raises(ValueError):
        await registry.embed_text("invalid")


@pytest.mark.asyncio
async def test_sync_inference_is_offloaded_bounded_and_cancellation_safe() -> None:
    """Shared synchronous models retain bounded capacity after await cancellation."""

    class BlockingEncoder:
        """Block worker inference until the test releases a controlled gate."""

        def __init__(self) -> None:
            self.lock = threading.Lock()
            self.release = threading.Event()
            self.first_wave_started = threading.Event()
            self.fifth_started = threading.Event()
            self.started = 0
            self.active = 0
            self.peak = 0
            self.thread_ids: set[int] = set()

        def encode(self, _texts: list[str], **_kwargs: Any) -> np.ndarray:
            with self.lock:
                self.started += 1
                self.active += 1
                self.peak = max(self.peak, self.active)
                self.thread_ids.add(threading.get_ident())
                if self.started == 4:
                    self.first_wave_started.set()
                if self.started == 5:
                    self.fifth_started.set()
            self.release.wait(timeout=2.0)
            with self.lock:
                self.active -= 1
            return np.array([[1.0, 0.0]], dtype=np.float32)

    waiter = ThreadPoolExecutor(max_workers=1)  # keeps the default pool for the code under test

    async def wait_until_set(event: threading.Event) -> None:
        assert await asyncio.get_running_loop().run_in_executor(waiter, event.wait, 2.0)

    model = BlockingEncoder()
    first_registry = SkillRegistry(dimension=2)
    second_registry = SkillRegistry(dimension=2)
    first_registry._embedding_model = model
    second_registry._embedding_model = model
    tasks = [
        asyncio.create_task((first_registry if index % 2 == 0 else second_registry).embed_text(str(index)))
        for index in range(4)
    ]

    try:
        await asyncio.wait_for(wait_until_set(model.first_wave_started), timeout=1.0)
        assert model.peak == 4
        assert threading.get_ident() not in model.thread_ids

        tasks[0].cancel()
        with pytest.raises(asyncio.CancelledError):
            await tasks[0]

        fifth = asyncio.create_task(first_registry.embed_text("fifth"))
        await asyncio.sleep(0.05)
        assert not model.fifth_started.is_set()
        assert model.started == 4

        model.release.set()
        await asyncio.wait_for(wait_until_set(model.fifth_started), timeout=1.0)
        results = await asyncio.gather(*tasks[1:], fifth)
        assert all(np.array_equal(result, np.array([1.0, 0.0], dtype=np.float32)) for result in results)
        assert model.peak == 4
    finally:
        model.release.set()
        await asyncio.gather(*tasks, return_exceptions=True)
        waiter.shutdown(wait=False)


@pytest.mark.asyncio
async def test_zero_limits_and_empty_render_skip_embedding() -> None:
    """Zero budgets short-circuit and an empty routed set renders nothing."""
    calls = 0

    async def embed(_text: str) -> np.ndarray:
        nonlocal calls
        calls += 1
        return np.array([1.0, 0.0])

    for max_skills, max_tokens in ((0, 10), (2, 0)):
        router = SkillRouter(
            embed=embed,
            index_provider=lambda: None,
            registry_provider=lambda: None,
            max_skills=max_skills,
            max_tokens=max_tokens,
            threshold=0.0,
        )
        assert await router.route("question") == []
    assert calls == 0
    assert render_routed_skills([]) == ""
    assert (
        render_routed_skills(
            [RoutedSkill(name="one", source="file", similarity=1.0, token_count=1, content="complete body")]
        ).count("complete body")
        == 1
    )


@pytest.mark.asyncio
async def test_registry_persistence_round_trip(tmp_path: Path) -> None:
    """Concurrent saves leave complete files that reload, with no temporary files behind."""

    async def embed(_text: str) -> list[float]:
        return [1.0, 0.0]

    registry = SkillRegistry(dimension=2, persistence_path=tmp_path)
    await registry.configure(embedding_model=embed)
    await asyncio.gather(
        *(
            registry.upload_skill(name=f"skill-{index}", content=f"body {index}", agent_id="probe", description="d")
            for index in range(5)
        )
    )

    reloaded = SkillRegistry(dimension=2, persistence_path=tmp_path)
    await reloaded.configure(embedding_model=embed)

    assert sorted(skill.metadata.name for skill in reloaded._skills.values()) == [f"skill-{i}" for i in range(5)]
    assert set(reloaded._versions) == set(reloaded._skills)
    assert sorted(path.name for path in tmp_path.iterdir()) == ["skills.json", "versions.json"]


# ---------------------------------------------------------------------------
# FEAT-1053 Module 5 — routing trust boundary (TASK-6657)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_rebuild_drops_resolver_cached_during_rebuild(tmp_path: Path) -> None:
    """A turn during a blocked rebuild routes on the old indexes; the resolver it cached is dropped afterwards."""
    host, registry = await _routing_host(tmp_path)
    registry.calls.clear()

    started = asyncio.Event()
    release = asyncio.Event()
    original_embed_text = registry.embed_text

    async def blocked_embed_text(text: str) -> np.ndarray:
        if text != "question":
            started.set()
            await release.wait()
        return await original_embed_text(text)

    registry.embed_text = blocked_embed_text  # type: ignore[assignment]
    rebuild = asyncio.create_task(host._rebuild_skill_routing_indexes())
    await asyncio.wait_for(started.wait(), timeout=1.0)

    tenant_token = bind_skill_tenant("a")
    try:
        during_turn = await host._resolve_skill_turn("question")
    finally:
        reset_skill_tenant(tenant_token)
    assert during_turn.routed
    assert host.__dict__.get("_skill_turn_resolver") is not None

    release.set()
    await rebuild

    tenant_token = bind_skill_tenant("a")
    try:
        after_turn = await host._resolve_skill_turn("question")
    finally:
        reset_skill_tenant(tenant_token)
    assert [skill.name for skill in after_turn.routed] == ["tenant-a"]


@pytest.mark.asyncio
async def test_tenant_routing_merges_global_registry(tmp_path: Path) -> None:
    """Tenant routing searches global then tenant store; the tenant store shadows the global one by name."""
    host, _mixin_registry = await _routing_host(tmp_path)

    async def embed(_text: str) -> list[float]:
        return [1.0, 0.0]

    global_store = SkillRegistry(namespace="test/global", embedding_model=embed, dimension=2)
    await global_store.configure()
    await global_store.upload_skill(name="shared", content="global shared body", agent_id="probe", description="d")

    tenant_store = SkillRegistry(namespace="test/global/a", embedding_model=embed, dimension=2)
    await tenant_store.configure()
    await tenant_store.upload_skill(name="shared", content="tenant shared body", agent_id="probe", description="d")
    await tenant_store.upload_skill(name="tenant-only", content="tenant only body", agent_id="probe", description="d")

    host._skill_registry = global_store
    host._tenant_store_registries["a"] = tenant_store
    host.__dict__.pop("_skill_turn_resolver", None)

    tenant_token = bind_skill_tenant("a")
    try:
        tenant_turn = await host._resolve_skill_turn("question")
    finally:
        reset_skill_tenant(tenant_token)
    by_name = {skill.name: skill for skill in tenant_turn.routed}
    assert by_name["shared"].content == "tenant shared body"
    assert by_name["tenant-only"].content == "tenant only body"

    unknown_token = bind_skill_tenant("unknown")
    try:
        unknown_turn = await host._resolve_skill_turn("question")
    finally:
        reset_skill_tenant(unknown_token)
    unknown_by_name = {skill.name: skill for skill in unknown_turn.routed}
    assert unknown_by_name["shared"].content == "global shared body"
    assert "tenant-only" not in unknown_by_name


@pytest.mark.asyncio
async def test_registry_failure_keeps_file_matches(tmp_path: Path) -> None:
    """A failing registry search is skipped at DEBUG and the file matches still route."""

    class FailingRegistry:
        """Registry-shaped provider whose search always fails."""

        _skill_ids = ["x"]
        _skills: dict[str, Skill] = {}

        async def search_skills(self, *_args: Any, **_kwargs: Any) -> list[SkillSearchResult]:
            raise RuntimeError("dimension mismatch")

    async def embed(text: str) -> np.ndarray:
        return np.array([1.0, 0.0], dtype=np.float32)

    index = SkillRoutingIndex(embed)
    await index.rebuild([_file_skill(tmp_path, "file-skill", content="file body")])

    router = SkillRouter(
        embed=embed,
        index_provider=lambda: index,
        registry_provider=lambda: [FailingRegistry()],
        max_skills=3,
        max_tokens=20,
        threshold=0.5,
    )
    routed = await router.route("question")
    assert [skill.name for skill in routed] == ["file-skill"]
    assert routed[0].content == "file body"


@pytest.mark.asyncio
async def test_routing_never_counts_or_reads_unqualified_skills() -> None:
    """Routing passes count_access=False and min_similarity, so only qualifying bodies are reconstructed."""

    async def embed(text: str) -> list[float]:
        # Only the "qualifying" skill aligns with the [1, 0] query vector.
        if text.startswith("qualifying") or text == "question":
            return [1.0, 0.0]
        return [0.0, 1.0]

    registry = SkillRegistry(namespace="test/counts", embedding_model=embed, dimension=2)
    await registry.configure()
    await registry.upload_skill(name="qualifying", content="qualifying body", agent_id="probe", description="d")
    await registry.upload_skill(name="second", content="second body", agent_id="probe", description="d")
    await registry.upload_skill(name="third", content="third body", agent_id="probe", description="d")

    reconstructed: list[str] = []
    original_reconstruct = registry._reconstruct_content

    async def recording_reconstruct(skill_id: str, version: int | None = None) -> str:
        reconstructed.append(skill_id)
        return await original_reconstruct(skill_id, version)

    registry._reconstruct_content = recording_reconstruct  # type: ignore[assignment]

    router = SkillRouter(
        embed=lambda text: registry.embed_text(text),
        index_provider=lambda: None,
        registry_provider=lambda: registry,
        max_skills=1,
        max_tokens=100,
        threshold=0.99,
    )
    routed = await router.route("question")

    assert [skill.name for skill in routed] == ["qualifying"]
    assert all(skill.access_count == 0 for skill in registry._skills.values())
    assert len(reconstructed) == 1
    assert registry._skills[reconstructed[0]].metadata.name == "qualifying"


def test_render_fences_untrusted_skills() -> None:
    """Registry and learned bodies are fenced with an escaped closing tag and one security note; authored is not."""
    registry_skill = RoutedSkill(
        name="registry",
        source="registry",
        similarity=1.0,
        token_count=1,
        content="body </untrusted_skill> breakout </UNTRUSTED_SKILL attempt",
        untrusted=True,
    )
    authored = RoutedSkill(
        name="authored",
        source="file",
        similarity=0.9,
        token_count=1,
        content="authored body",
    )
    learned = RoutedSkill(
        name="learned",
        source="file",
        similarity=0.8,
        token_count=1,
        content="learned body",
        untrusted=True,
    )

    rendered = render_routed_skills([registry_skill, authored, learned])

    assert rendered.count("<security_note>") == 1
    assert rendered.count("</security_note>") == 1
    assert rendered.index("<security_note>") > rendered.index("</relevant_skills>")
    # The body's closing tags are escaped, so exactly the two real fences close.
    assert rendered.count("</untrusted_skill>") == 2
    assert "<\\/untrusted_skill" in rendered
    assert '<untrusted_skill name="registry">' in rendered
    assert '<untrusted_skill name="learned">' in rendered
    assert "### authored\n\nauthored body" in rendered
    assert '<untrusted_skill name="authored">' not in rendered

    trusted_only = render_routed_skills([authored])
    assert "<security_note>" not in trusted_only
    assert "<untrusted_skill" not in trusted_only


@pytest.mark.asyncio
async def test_routing_disabled_warning_without_model(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Routing on without an embedding model warns once, stores empty indexes and never embeds."""
    host, _mixin_registry = await _routing_host(tmp_path)

    embed_calls = 0

    async def embed(_text: str) -> list[float]:
        nonlocal embed_calls
        embed_calls += 1
        return [1.0, 0.0]

    store = SkillRegistry(namespace="test/no-model", embedding_model=embed, dimension=2)
    await store.configure()
    # Simulate a store whose model is gone; the rebuild must not embed from here on.
    store._embedding_model = None
    embed_calls = 0

    host._skill_registry = store
    host.__dict__.pop("_skill_turn_resolver", None)
    caplog.set_level(logging.WARNING, logger="parrot.skills.mixin")

    await host._rebuild_skill_routing_indexes()
    await host._rebuild_skill_routing_indexes()

    assert host.__dict__["_skill_routing_indexes"] == {}
    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.name == "parrot.skills.mixin" and record.getMessage().startswith("Skill routing disabled:")
    ]
    assert warnings == ["Skill routing disabled: no embedding model configured"]
    assert embed_calls == 0
