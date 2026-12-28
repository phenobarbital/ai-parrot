"""FEAT-707 — SkillRegistryMixin tenant core (TASK-4499)."""

import asyncio
import logging
import threading
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace

import numpy as np
import psutil
import pytest

from parrot.embeddings.registry import EmbeddingRegistry
from parrot.skills.mixin import SkillRegistryMixin
from parrot.skills.tenancy import bind_skill_tenant, current_skill_tenant, reset_skill_tenant
from parrot.utils.helpers import RequestContext


def _skill(path: Path, name: str, trigger: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nname: {name}\ndescription: {name} desc\ntriggers:\n  - /{trigger}\n---\n\nBody of {name}\n")


@pytest.fixture
def agent_tree(tmp_path):
    root = tmp_path / "troc_finance"
    _skill(root / "skills" / "glob.md", "glob", "glob")
    _skill(root / "tenants" / "pokemon" / "skills" / "poke.md", "poke", "poke")
    _skill(root / "tenants" / "pokemon" / "skills" / "learned" / "x.md", "lx", "lx")
    _skill(root / "tenants" / "epson" / "skills" / "eps.md", "eps", "eps")
    _skill(root / "tenants" / "skills" / "skills" / "bad.md", "bad", "bad")
    return tmp_path


def make_host(tmp_path, **kw):
    class Host(SkillRegistryMixin):
        name = "troc_finance"
        enable_skill_registry = False

    host = Host(**kw)
    host._agents_dir = tmp_path
    return host


@pytest.mark.asyncio
async def test_tenant_based_false_no_scan(agent_tree):
    host = make_host(agent_tree)
    await host._configure_skill_file_registry()
    assert host.known_tenants() == frozenset()
    assert host.current_skill_view() is host._global_view
    assert host._global_view.get("/glob") is not None


# ---------------------------------------------------------------------------
# FEAT-1035 (TASK-6519) — shared encoder across live agents
# ---------------------------------------------------------------------------


class _CountingEncoder:
    """Deterministic offline encoder with a known dimension and a load counter."""

    loads = 0

    def __init__(self, model_name: str, dimension: int = 8) -> None:
        type(self).loads += 1
        self.model_name = model_name
        self.dimension = dimension
        self.freed = False

    def get_sentence_embedding_dimension(self) -> int:
        return self.dimension

    def encode(self, texts, convert_to_numpy: bool = True, normalize_embeddings: bool = True):
        vectors = []
        for text in texts:
            seed = sum(text.encode("utf-8")) or 1
            vector = np.array(
                [((seed + 7 * (index + 1)) % 97) + 1 for index in range(self.dimension)],
                dtype=np.float32,
            )
            vectors.append(vector)
        result = np.stack(vectors)
        if normalize_embeddings:
            norms = np.linalg.norm(result, axis=1, keepdims=True)
            result = result / norms
        return result

    def free(self) -> None:
        self.freed = True


def _patch_encoder_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    """Patch the trusted factory so every encoder construction is counted offline."""
    module = SimpleNamespace(SentenceTransformer=lambda name, **kwargs: _CountingEncoder(name))
    monkeypatch.setattr("parrot._imports.lazy_import", lambda *a, **k: module)


@pytest.fixture
def clean_embedding_registry():
    """Reset shared raw-encoder state so each test starts from empty slots."""
    registry = EmbeddingRegistry.instance()
    with registry._skill_lock:
        registry._skill_entries = {}
    yield registry
    with registry._skill_lock:
        registry._skill_entries = {}


@pytest.mark.asyncio
async def test_tenant_scope_cleanup(agent_tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate tenant retrieval and drain all children even on persistence failure."""
    _patch_encoder_factory(monkeypatch)
    _CountingEncoder.loads = 0
    registry = EmbeddingRegistry.instance()
    with registry._skill_lock:
        registry._skill_entries = {}

    host = make_host(agent_tree, tenant_based=True)
    host.enable_skill_registry = True
    try:
        await host._configure_skill_registry()
        parent = host._skill_registry
        assert parent._encoder_lease is not None
        assert _CountingEncoder.loads == 1
        assert set(host._tenant_store_registries) == {"epson", "pokemon"}
        for child in host._tenant_store_registries.values():
            # Children borrow the parent pin and never own a lease themselves.
            assert child._borrowed_encoder_lease is parent._encoder_lease
            assert child._encoder_lease is None
            assert child._embedding_model is parent._embedding_model

        # Tenant isolation: a skill stored in one tenant is invisible to the
        # other tenant and to the global store.
        pokemon = host._tenant_store_registries["pokemon"]
        epson = host._tenant_store_registries["epson"]
        await pokemon.upload_skill(name="poke-only", content="pokemon scoped skill", agent_id="tester")
        assert [r.skill.metadata.name for r in await pokemon.search_skills("pokemon scoped")] == ["poke-only"]
        assert await epson.search_skills("pokemon scoped") == []
        assert await parent.search_skills("pokemon scoped") == []

        # Concurrent tenant inference observes the same four-worker bound and
        # keeps the shared encoder alive through cancellation.
        entered = 0
        entered_lock = threading.Lock()
        four_running = threading.Event()
        release = threading.Event()
        freed = threading.Event()
        original_free = parent._embedding_model.free

        def blocking_free() -> None:
            freed.set()
            original_free()

        def blocking_encode(texts, convert_to_numpy: bool = True, normalize_embeddings: bool = True):
            nonlocal entered
            with entered_lock:
                entered += 1
                if entered >= 4:
                    four_running.set()
            release.wait(timeout=10)
            return np.ones((len(texts), 8), dtype=np.float32)

        parent._embedding_model.free = blocking_free
        parent._embedding_model.encode = blocking_encode
        tasks = [asyncio.create_task(pokemon.embed_text(f"concurrent-{i}")) for i in range(4)]
        # The fifth call is queued behind the four-worker gate on the same
        # shared encoder, borrowed through the tenant's pin.
        fifth = asyncio.create_task(epson.embed_text("concurrent-fifth"))
        await asyncio.to_thread(four_running.wait, 10)
        # Cancelling a running worker's awaiter must not unpin the encoder
        # while its worker (and the queued fifth call) is still protected.
        tasks[0].cancel()
        with pytest.raises(asyncio.CancelledError):
            await tasks[0]
        await parent._encoder_lease.release()
        registry.clear()
        await asyncio.sleep(0.05)
        assert not freed.is_set(), "shared encoder freed while gated workers were still running"
        release.set()
        await asyncio.gather(*tasks[1:], fifth, return_exceptions=True)
        for _ in range(200):
            if freed.is_set():
                break
            await asyncio.sleep(0.01)
        assert freed.is_set(), "retired shared encoder was not freed after the workers drained"
        parent._encoder_lease = None  # released above; keep cleanup idempotent

        # A failing child save still drains every other child and the parent.
        original_save = epson._save_to_disk

        async def failing_save() -> None:
            raise OSError("disk full")

        epson._save_to_disk = failing_save
        with pytest.raises(OSError, match="disk full"):
            await host._cleanup_skill_registry()
        assert host._tenant_store_registries == {}
        assert host._skill_registry is None
        assert pokemon._borrowed_encoder_lease is None
        assert parent._encoder_lease is None
        epson._save_to_disk = original_save

        # A second cleanup is a safe no-op.
        await host._cleanup_skill_registry()

        # Cancellation during setup unwinds the partially initialized stores.
        host2 = make_host(agent_tree / "second", tenant_based=True)
        host2.enable_skill_registry = True
        blocker = threading.Event()

        from parrot.skills.store import SkillRegistry

        original_configure = SkillRegistry.configure

        async def slow_configure(self, *args, **kwargs):
            await asyncio.to_thread(blocker.wait, 10)
            return await original_configure(self, *args, **kwargs)

        monkeypatch.setattr(SkillRegistry, "configure", slow_configure)
        setup = asyncio.create_task(host2._configure_skill_registry())
        await asyncio.sleep(0.05)
        setup.cancel()
        with pytest.raises(asyncio.CancelledError):
            await setup
        monkeypatch.setattr(SkillRegistry, "configure", original_configure)
        blocker.set()
        assert host2._skill_registry is None
        assert host2._tenant_store_registries == {}
        with registry._skill_lock:
            assert registry._skill_entries == {}
    finally:
        await host._cleanup_skill_registry()
        with registry._skill_lock:
            registry._skill_entries = {}


@pytest.mark.asyncio
@pytest.mark.parametrize("shared", [True, False])
async def test_two_agents_one_encoder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    shared: bool,
) -> None:
    """Measure startup plus two live bots and verify the construction count."""
    _patch_encoder_factory(monkeypatch)
    _CountingEncoder.loads = 0
    registry = EmbeddingRegistry.instance()
    with registry._skill_lock:
        registry._skill_entries = {}

    process = psutil.Process()
    agents = []
    try:
        for i in range(3):
            host = make_host(tmp_path / str(i))
            host.enable_skill_registry = True
            if not shared:
                host.share_embedding_model = False
            agents.append(host)
            start = perf_counter()
            await host._configure_skill_registry()
            elapsed = perf_counter() - start
            rss = process.memory_info().rss
            print(  # noqa: T201 — AC5 diagnostic, visible with pytest -s
                f"mode={'shared' if shared else 'private'} session={i} "
                f"constructions={_CountingEncoder.loads} elapsed={elapsed:.4f}s rss={rss}B"
            )
        expected = 1 if shared else 3
        assert _CountingEncoder.loads == expected
        models = [host._skill_registry._embedding_model for host in agents]
        if shared:
            assert models[0] is models[1] is models[2]
            assert all(host._skill_registry._encoder_lease is not None for host in agents)
        else:
            assert models[0] is not models[1] and models[1] is not models[2] and models[0] is not models[2]
            assert all(host._skill_registry._encoder_lease is None for host in agents)
        # Distinct FAISS indexes and persistence trees per agent.
        indexes = [host._skill_registry._faiss_index for host in agents]
        assert len({id(index) for index in indexes}) == 3
        paths = [host._skill_registry.persistence_path for host in agents]
        assert len(set(paths)) == 3

        # Scoped hits: each agent sees only its own skills.
        for i, host in enumerate(agents):
            await host._skill_registry.upload_skill(
                name=f"skill-{i}", content=f"agent {i} scoped content", agent_id="tester"
            )
        for i, host in enumerate(agents):
            hits = await host._skill_registry.search_skills("scoped content")
            assert [r.skill.metadata.name for r in hits] == [f"skill-{i}"]

        # Closing one agent leaves the survivors fully usable.
        middle = agents.pop(1)
        await middle._cleanup_skill_registry()
        for i, host in enumerate(agents):
            hits = await host._skill_registry.search_skills("scoped content")
            expected_name = f"skill-{i if i == 0 else 2}"
            assert [r.skill.metadata.name for r in hits] == [expected_name]
        if shared:
            assert agents[0]._skill_registry._embedding_model is agents[1]._skill_registry._embedding_model
    finally:
        # Reverse shutdown order; every cleanup drains its own owner.
        for host in reversed(agents):
            await host._cleanup_skill_registry()
        with registry._skill_lock:
            assert registry._skill_entries == {}


@pytest.mark.asyncio
async def test_configure_loads_tenant_trees_eagerly(agent_tree, caplog):
    host = make_host(agent_tree, tenant_based=True)
    with caplog.at_level(logging.INFO):
        await host._configure_skill_file_registry()
    assert host.known_tenants() == frozenset({"pokemon", "epson"})
    msgs = [r.getMessage() for r in caplog.records]
    assert any(m.startswith("tenant=pokemon skills=1") for m in msgs)
    assert any(m.startswith("tenant=epson skills=1") for m in msgs)
    assert host.current_skill_view("pokemon").get("/poke") is not None
    assert host.current_skill_view("pokemon").get("/eps") is None


@pytest.mark.asyncio
async def test_reserved_tenant_dir_skipped(agent_tree):
    host = make_host(agent_tree, tenant_based=True)
    await host._configure_skill_file_registry()
    assert "skills" not in host.known_tenants()


@pytest.mark.asyncio
async def test_tenant_learned_dir_ignored_with_warning(agent_tree, caplog):
    host = make_host(agent_tree, tenant_based=True)
    with caplog.at_level(logging.WARNING):
        await host._configure_skill_file_registry()
    assert host.current_skill_view("pokemon").get("/lx") is None
    assert any("learned/" in r.getMessage() for r in caplog.records)


def test_resolve_tenant_precedence():
    host = make_host(Path("."), tenant_based=True, tenant_id="dflt")
    assert host._resolve_tenant() == "dflt"
    token = bind_skill_tenant("ctxvar")
    try:
        assert host._resolve_tenant() == "ctxvar"
        ctx = RequestContext(tenant="fromctx")
        assert host._resolve_tenant(ctx=ctx) == "fromctx"
        assert host._resolve_tenant("explicit", ctx) == "explicit"
    finally:
        reset_skill_tenant(token)
    assert make_host(Path("."), tenant_based=True)._resolve_tenant() is None


def test_constructor_kwargs_tenant_based_and_tenant_id():
    host = make_host(Path("."), tenant_based=True, tenant_id="pokemon")
    assert host.tenant_based is True
    assert host._tenant_id == "pokemon"
    assert make_host(Path(".")).tenant_based is False
    assert not hasattr(make_host(Path(".")), "_tenant_id")


@pytest.mark.asyncio
async def test_unresolved_tenant_global_view_debug(agent_tree, caplog):
    host = make_host(agent_tree, tenant_based=True)
    await host._configure_skill_file_registry()
    with caplog.at_level(logging.DEBUG):
        assert host.current_skill_view() is host._global_view


@pytest.mark.asyncio
async def test_unknown_tenant_warns_once_per_instance(agent_tree, caplog):
    host = make_host(agent_tree, tenant_based=True)
    await host._configure_skill_file_registry()
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        assert host.current_skill_view("nope") is host._global_view
        assert host.current_skill_view("nope") is host._global_view
    assert len([r for r in caplog.records if "Unknown skill tenant" in r.getMessage()]) == 1


def test_invalid_tenant_raises():
    host = make_host(Path("."), tenant_based=True)
    with pytest.raises(ValueError):
        host._resolve_tenant("../etc")
    with pytest.raises(ValueError):
        host._resolve_tenant("skills")


def test_enter_exit_hooks_bind_and_reset():
    host = make_host(Path("."), tenant_based=True)
    token = host._enter_skill_tenant("pokemon", None)
    assert current_skill_tenant() == "pokemon"
    host._exit_skill_tenant(token)
    assert current_skill_tenant() is None
    assert make_host(Path("."))._enter_skill_tenant("pokemon", None) is None


@pytest.mark.asyncio
async def test_reload_tenant_skills_adds_new_tenant(agent_tree):
    host = make_host(agent_tree, tenant_based=True)
    await host._configure_skill_file_registry()
    _skill(agent_tree / "troc_finance" / "tenants" / "acme" / "skills" / "a.md", "acme_s", "acme")
    reports = await host.reload_tenant_skills()
    assert "acme" in reports
    assert "acme" in host.known_tenants()
    assert host.current_skill_view("acme").get("/acme") is not None
    reports = await host.reload_tenant_skills("acme")
    assert reports["acme"].loaded == 1


@pytest.mark.asyncio
async def test_skill_paths_only_agent_tenant_based_warns(tmp_path, caplog):
    sp = tmp_path / "sp"
    _skill(sp / "p.md", "pskill", "pskill")

    class Host(SkillRegistryMixin):
        name = "a"
        enable_skill_registry = False
        skill_paths = [sp]

    host = Host(tenant_based=True)
    host._resolve_agents_dir = lambda: None
    with caplog.at_level(logging.WARNING):
        await host._configure_skill_file_registry()
    assert any("global skills only" in r.getMessage() for r in caplog.records)
    assert host.current_skill_view("x").get("/pskill") is not None


def test_resolve_tenant_empty_string_raises(tmp_path):
    host = make_host(tmp_path, tenant_based=True)
    with pytest.raises(ValueError):
        host._resolve_tenant("")
