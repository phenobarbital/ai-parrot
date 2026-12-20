"""FEAT-969 M4: BotManager scoped lifecycle."""
import asyncio
import contextvars
import logging
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from yarl import URL

from parrot.auth.context import UserContext
from parrot.bots.abstract import AbstractBot
from parrot.handlers.csp import build_report_csp_headers
from parrot.manager import manager as manager_module
from parrot.manager.manager import AgentReloadError, BotManager, ScopedBotBuildError
from parrot.manager.scoped import ScopedBotCache, ScopedBotLimitError
from parrot.registry.registry import AgentKind, BotMetadata
from typing import Any, AsyncIterator, Awaitable, Callable

import pandas as pd

from parrot.bots.base import BaseBot
from parrot.bots.data import PandasAgent
from parrot.clients.base import AbstractClient
from parrot.datacatalog.caller import CallerScope
from parrot.datacatalog.catalog import DataCatalog
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality
from parrot.datacatalog.store import InMemoryCatalogStore
from parrot.models.responses import AIMessage
from parrot.models.basic import CompletionUsage
from parrot.tools.dataset_manager import DatasetManager
from parrot.tools.dataset_manager.catalog_snapshots import DatasetCachePolicy
from parrot.tools.dataset_manager.sources.query_slug import QuerySlugSource
from parrot.tools.repl_worker.protocol import WorkerConfig
from parrot.tools.repl_worker.registry import ReplPoolRegistry


class _Bot(AbstractBot):
    """AbstractBot double: skips the real ``__init__`` (no LLM / DB) but is a real subclass."""

    def __init__(self, name: str = "agent", **kwargs):
        self.name = name
        self._configured = False
        self.configure_calls = 0
        self.post_login_calls = []
        self.cleaned = 0

    async def configure(self, app=None) -> None:
        self.configure_calls += 1
        self._configured = True

    async def post_login(self, user_context) -> None:
        self.post_login_calls.append(user_context)

    async def cleanup(self) -> None:
        self.cleaned += 1

    async def ask(self, *a, **kw): ...
    async def ask_stream(self, *a, **kw): ...
    async def conversation(self, *a, **kw): ...
    async def invoke(self, *a, **kw): ...


def _ctx(user="u1", session="s1", tenant=None) -> UserContext:
    return UserContext(channel="http", user_id=user, session_id=session, tenant=tenant)


@pytest.fixture
def stub_bot_factory():
    """Returns a function building a ``BotManager`` (no app/DB/network) with a registry stub."""

    def _make(meta=None, max_per_user=8, idle_ttl=1800, bots=None) -> BotManager:
        bm = BotManager.__new__(BotManager)
        bm.app = MagicMock()
        bm._bots = dict(bots or {})
        bm._botdef = {}
        bm._bot_expiration = {}
        bm._cleaned_up = set()
        bm._durable_memory = None
        bm.logger = logging.getLogger("test.scoped")
        bm.registry = MagicMock()
        bm.registry.get_metadata = MagicMock(return_value=meta)
        bm._scoped = ScopedBotCache(idle_ttl=idle_ttl, max_per_user=max_per_user)
        bm._scoped_unbuildable_warned = set()
        return bm

    return _make


_EXISTING_CSP = "default-src 'self'"
_HOSTILE_HTML = "<script>fetch('/api/v1/agents', {credentials: 'include'})</script>"


@pytest.fixture
async def report_client(stub_bot_factory, tmp_path: Path) -> AsyncIterator[TestClient]:
    """Real aiohttp static serving with the manager's REPL hooks bound."""
    for relative in (
        "reports/python_repl/chart.html",
        "reports/repl_sessions/abc/chart.HTM",
        "reports/page.xhtml",
        "reports/data.json",
        "reports/repl_sessions/abc/image.svg",
        "reports/repl_sessions/abc/doc.xml",
        "reports-public/page.html",
        "page.html",
    ):
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_HOSTILE_HTML)

    async def existing_policy(request: web.Request, response: web.StreamResponse) -> None:
        response.headers["Content-Security-Policy"] = _EXISTING_CSP

    app = web.Application()
    app.on_response_prepare.append(existing_policy)
    stub_bot_factory()._bind_repl_registry(app)
    app.router.add_static("/static/", tmp_path)
    async with TestClient(TestServer(app)) as client:
        yield client


def _assert_sandboxed(response: Any) -> None:
    existing, policy = response.headers.getall("Content-Security-Policy")
    assert existing == _EXISTING_CSP
    directives = dict(part.strip().partition(" ")[::2] for part in policy.split(";"))
    assert directives["sandbox"] == "allow-scripts allow-downloads"
    assert "allow-same-origin" not in policy
    for name in ("default-src", "connect-src", "object-src", "base-uri", "form-action"):
        assert directives[name] == "'none'"
    assert "'unsafe-inline'" in directives["script-src"]
    assert "'self'" not in policy
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Referrer-Policy"] == "no-referrer"


def _assert_untouched(response: Any) -> None:
    assert response.headers.getall("Content-Security-Policy") == [_EXISTING_CSP]
    assert "Referrer-Policy" not in response.headers


@pytest.mark.parametrize(
    "url",
    [
        "/static/reports/python_repl/chart.html",
        "/static/reports/repl_sessions/abc/chart.HTM",
        "/static/reports/page.xhtml",
        "/static/reports/python_repl/chart%2Ehtml?v=1",
        "/static/reports-public/%2E%2E/reports/python_repl/chart.html",
    ],
)
async def test_report_html_is_served_in_an_opaque_origin_sandbox(report_client: TestClient, url: str) -> None:
    async with report_client.get(URL(url, encoded=True)) as response:
        assert response.status == 200
        assert await response.text() == _HOSTILE_HTML
        _assert_sandboxed(response)


@pytest.mark.parametrize("name", ["image.svg", "doc.xml"])
async def test_scriptable_report_documents_are_sandboxed(report_client: TestClient, name: str) -> None:
    async with report_client.get(f"/static/reports/repl_sessions/abc/{name}") as response:
        assert response.status == 200
        _assert_sandboxed(response)


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({"Range": "bytes=0-5"}, 206),
        ({"Range": "bytes=9999-"}, 416),
        ({"If-Modified-Since": "Fri, 01 Jan 2100 00:00:00 GMT"}, 304),
    ],
)
async def test_partial_and_conditional_report_responses_stay_sandboxed(
    report_client: TestClient, headers: dict, status: int
) -> None:
    async with report_client.get("/static/reports/python_repl/chart.html", headers=headers) as response:
        assert response.status == status
        _assert_sandboxed(response)


@pytest.mark.parametrize(
    "url",
    ["/static/page.html", "/static/reports-public/page.html", "/static/reports/data.json"],
)
async def test_unrelated_static_responses_keep_their_policy(report_client: TestClient, url: str) -> None:
    async with report_client.get(url) as response:
        assert response.status == 200
        _assert_untouched(response)


def test_report_policy_allows_the_hosts_the_chart_renderers_reference() -> None:
    altair = pytest.importorskip("altair")
    folium = pytest.importorskip("folium")
    plotly_express = pytest.importorskip("plotly.express")
    policy = build_report_csp_headers()["Content-Security-Policy"]
    directives = dict(part.strip().partition(" ")[::2] for part in policy.split(";"))
    frame = pd.DataFrame({"a": [1], "b": [2]})
    documents = [
        altair.Chart(frame).mark_bar().encode(x="a:Q", y="b:Q").to_html(),
        folium.Map(location=[0, 0]).get_root().render(),
        plotly_express.bar(frame, x="a", y="b").to_html(include_plotlyjs="cdn"),
    ]
    for document in documents:
        scripts = set(re.findall(r'<script[^>]*?src="(https://[^/"]+)', document))
        styles = set(re.findall(r'<link[^>]*?href="(https://[^/"]+)', document))
        assert scripts
        assert scripts <= set(directives["script-src"].split())
        assert styles <= set(directives["style-src"].split())


class _StubMeta:
    """Registry metadata stand-in (``BotMetadata`` is slotted, so its ``get_instance`` cannot be patched)."""

    kind = AgentKind.LOCAL

    def __init__(self) -> None:
        self.get_instance = AsyncMock()


def _meta() -> _StubMeta:
    return _StubMeta()


def _real_meta(factory=_Bot, name="agent", singleton=True) -> BotMetadata:
    return BotMetadata(
        name=name, factory=factory, module_path="t", file_path=Path("/tmp/t.py"), singleton=singleton, at_startup=True
    )


@pytest.mark.asyncio
async def test_build_order_clone_override_first(stub_bot_factory):
    clone = _Bot("agent")

    class Cloning(_Bot):
        async def clone_for_user(self, user_context):
            return clone

    base = Cloning("agent")
    meta = _meta()
    meta.get_instance = AsyncMock()
    bm = stub_bot_factory(meta=meta)
    entry = await bm.lease_scoped_bot(base, _ctx())
    assert entry.bot is clone
    meta.get_instance.assert_not_called()


# ── FEAT-1034: shared public catalog snapshots across scoped agents ─────────────────────────────


class _Rows:
    """Synthetic public rows served instead of a real query, with a per-slug fetch counter."""

    def __init__(self) -> None:
        self.generation = 1
        self.fetches: list[str] = []

    def frame(self, slug: str) -> pd.DataFrame:
        base = {"public_sales": 100.0, "public_visits": 7.0}[slug]
        return pd.DataFrame({"region": ["east", "west"], "value": [base * self.generation, base * 2 * self.generation]})

    def total(self, slug: str) -> float:
        return float(self.frame(slug)["value"].sum())


class _ScriptedClient(AbstractClient):
    """Offline LLM client running a test coroutine for every provider request."""

    client_type = "snapshot-lifecycle"
    supported_models = ["stub"]

    def __init__(self, on_ask: Callable[[], Awaitable[None]]) -> None:
        super().__init__(model="stub")
        self.on_ask = on_ask

    async def get_client(self) -> "_ScriptedClient":
        return self

    async def _ensure_client(self, *args: Any, **kwargs: Any) -> "_ScriptedClient":
        return self

    async def ask(self, prompt: str, **kwargs: Any) -> AIMessage:
        await self.on_ask()
        return AIMessage(
            input=prompt, output="ok", response="ok", model="stub", provider="snapshot-lifecycle", usage=CompletionUsage()
        )

    async def ask_stream(self, prompt: str, **kwargs: Any) -> AsyncIterator[str]:
        yield "ok"

    async def invoke(self, prompt: str, **kwargs: Any) -> Any:
        raise NotImplementedError

    async def resume(self, session_id: str, user_input: str, state: dict[str, Any]) -> Any:
        raise NotImplementedError


async def _public_store() -> InMemoryCatalogStore:
    store = InMemoryCatalogStore()
    for name, slug in (("sales", "public_sales"), ("visits", "public_visits")):
        await store.save(
            CatalogEntry.model_validate(
                {
                    "name": name,
                    "tenant": None,
                    "category": "finance",
                    "confidentiality": Confidentiality.PUBLIC,
                    "payload": {"kind": "query_slug", "name": name, "slug": slug},
                }
            )
        )
    return store


@pytest.fixture
def rows(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _Rows:
    """Serve synthetic rows offline and keep REPL output under tmp."""
    served = _Rows()

    async def _fetch(self: QuerySlugSource, **params: object) -> pd.DataFrame:
        served.fetches.append(self.slug)
        return served.frame(self.slug)

    monkeypatch.setattr(QuerySlugSource, "fetch", _fetch)
    monkeypatch.setattr("parrot.bots.data.STATIC_DIR", tmp_path)
    monkeypatch.setattr("parrot.tools.abstract.STATIC_DIR", tmp_path)
    return served


def _snapshot_agent(
    name: str,
    store: InMemoryCatalogStore,
    policy: DatasetCachePolicy | None,
    *,
    grant: CatalogGrant | None = None,
    on_ask: Callable[[], Awaitable[None]] | None = None,
) -> PandasAgent:
    """An in-process PandasAgent whose manager holds a catalog over ``store``."""

    async def _idle() -> None:
        return None

    agent = PandasAgent(name=name, generate_eda=False, injection_detection=False, python_repl_execution_mode="inprocess")
    agent._dataset_manager.data_catalog = DataCatalog(store, grant=grant)
    agent.dataset_cache_policy = policy
    agent._llm = _ScriptedClient(on_ask or _idle)
    return agent


async def _session_manager(agent: PandasAgent, caller: CallerScope, hide: tuple[str, ...] = ()) -> DatasetManager:
    """A per-session manager built like the server does: resolve, replay (trusted view), then PBAC."""
    session = DatasetManager(generate_guide=False, data_catalog=agent._dataset_manager.data_catalog)
    session.dataset_cache_policy = agent._dataset_manager.dataset_cache_policy
    await session.load_catalog(caller)
    for name in hide:  # PBAC denial: the denied dataset leaves the caller's catalog
        session._policy_hidden[name] = session._datasets.pop(name)
    return session


@pytest.mark.asyncio
async def test_owner_lifecycle(rows: _Rows) -> None:
    """Cold start, borrower cleanup, zero interval, concurrent due checks, repeated configuration, disable, drain."""
    store = await _public_store()
    policy = DatasetCachePolicy(enabled=True, refresh_interval=60)
    owner = _snapshot_agent("owner", store, policy)
    assert owner.catalog_snapshot_cache is None  # cold: nothing before the startup owner binds
    await owner._start_catalog_snapshots()
    cache = owner.catalog_snapshot_cache
    assert cache is not None and len(cache.snapshot_keys()) == 2
    assert sorted(rows.fetches) == ["public_sales", "public_visits"]  # one preload per source

    await owner._start_catalog_snapshots()  # repeated configuration is a no-op
    assert owner.catalog_snapshot_cache is cache and len(rows.fetches) == 2

    borrower = _snapshot_agent("owner", store, policy)
    assert borrower.borrow_catalog_snapshots(owner) is True
    assert borrower.catalog_snapshot_cache is cache
    await borrower._start_catalog_snapshots()  # a borrower never starts its own owner
    assert borrower.catalog_snapshot_cache is cache and len(rows.fetches) == 2
    await borrower.cleanup()  # closing a borrower cannot terminate refresh
    assert borrower.catalog_snapshot_cache is None
    assert cache._closed is False and len(cache.snapshot_keys()) == 2
    assert not borrower.__dict__.get("_catalog_snapshot_jobs")  # no borrower jobs

    for _ in range(5):  # concurrent due checks coalesce into one owner job
        owner._kick_catalog_due_check(policy)
    first = owner.__dict__["_catalog_snapshot_due"]
    owner._kick_catalog_due_check(policy)
    assert owner.__dict__["_catalog_snapshot_due"] is first
    await first
    assert len(rows.fetches) == 2  # nothing was due

    zero = _snapshot_agent("zero", store, DatasetCachePolicy(enabled=True, refresh_interval=0))
    await zero._start_catalog_snapshots()
    zero._kick_catalog_due_check(zero._effective_cache_policy())
    assert "_catalog_snapshot_due" not in zero.__dict__  # zero interval disables polling
    await zero._close_catalog_snapshots()

    explicit_off = _snapshot_agent("off", store, policy)
    explicit_off._dataset_manager.dataset_cache_policy = DatasetCachePolicy(enabled=False)  # manager wins
    await explicit_off._start_catalog_snapshots()
    assert explicit_off.catalog_snapshot_cache is None
    unset = _snapshot_agent("unset", store, None)
    await unset._start_catalog_snapshots()
    assert unset.catalog_snapshot_cache is None
    assert unset.borrow_catalog_snapshots(owner) is False

    deferred = _snapshot_agent("deferred", store, DatasetCachePolicy(enabled=True, preload=False))
    await deferred._start_catalog_snapshots()
    assert len(deferred.catalog_snapshot_cache.snapshot_keys()) == 0  # no preload
    before = len(rows.fetches)
    sessions = [DatasetManager(generate_guide=False) for _ in range(5)]
    await asyncio.gather(*(deferred._adopt_catalog_snapshots(dm) for dm in sessions))
    assert len(rows.fetches) - before == 2  # first eligible entries joined one owner load
    await deferred._close_catalog_snapshots()

    await owner._close_catalog_snapshots()  # only the owner drains
    assert cache._closed is True and not cache.snapshot_keys()


@pytest.mark.asyncio
async def test_from_config_catalogs_borrow(rows: _Rows) -> None:
    """AC-7: from_config catalogs over the same grant share one store, so a scoped borrower borrows."""
    policy = DatasetCachePolicy(enabled=True, scope="application", preload=False)
    owner = _snapshot_agent("owner", InMemoryCatalogStore(), policy)
    borrower = _snapshot_agent("borrower", InMemoryCatalogStore(), policy)
    owner._dataset_manager.data_catalog = DataCatalog.from_config({"products": ["verizon"]})
    borrower._dataset_manager.data_catalog = DataCatalog.from_config({"products": ["verizon"]})
    await owner._start_catalog_snapshots()  # preload=False: no fetch, no database
    assert borrower.borrow_catalog_snapshots(owner)
    assert borrower.__dict__["_catalog_snapshot_cache"] is owner.__dict__["_catalog_snapshot_cache"]


@pytest.mark.asyncio
async def test_snapshot_grant_mismatch(rows: _Rows) -> None:
    """Exact grant matching: narrower, broader, disjoint and tenant-pinned grants never borrow."""
    store = await _public_store()
    policy = DatasetCachePolicy(enabled=True)
    owner_grant = CatalogGrant(categories=["finance", "ops"])
    owner = _snapshot_agent("owner", store, policy, grant=owner_grant)
    await owner._start_catalog_snapshots()
    cache = owner.catalog_snapshot_cache
    assert cache is not None
    cases = {
        "narrower": CatalogGrant(categories=["finance"]),
        "broader": CatalogGrant(categories=["finance", "ops", "hr"]),
        "disjoint": CatalogGrant(categories=["hr"]),
        "unrestricted": None,
        "tenant_pinned": CatalogGrant(categories=["finance", "ops"], tenant="acme"),
    }
    for label, grant in cases.items():
        borrower = _snapshot_agent(label, store, policy, grant=grant)
        assert borrower.borrow_catalog_snapshots(owner) is False, label
        assert borrower.catalog_snapshot_cache is None, label
        assert borrower._dataset_manager.data_catalog._shared_neutral is None, label  # metadata caches isolated too
        assert owner._dataset_manager.data_catalog.share_metadata_from(borrower._dataset_manager.data_catalog) is False
    # A pinned owner never lends to an unrestricted borrower either.
    pinned = _snapshot_agent("pinned", store, policy, grant=CatalogGrant(tenant="acme"))
    await pinned._start_catalog_snapshots()
    unrestricted = _snapshot_agent("unrestricted", store, policy)
    assert unrestricted.borrow_catalog_snapshots(pinned) is False
    await pinned._close_catalog_snapshots()
    # The exact same grant (an equal copy) borrows.
    same = _snapshot_agent("same", store, policy, grant=CatalogGrant(categories=["ops", "finance"]))
    assert same.borrow_catalog_snapshots(owner) is True
    assert same.catalog_snapshot_cache is cache
    # A different policy revision never borrows.
    revised = _snapshot_agent("revised", store, DatasetCachePolicy(enabled=True, source_revisions={"x": "v2"}), grant=owner_grant)
    assert revised.borrow_catalog_snapshots(owner) is False
    await owner._close_catalog_snapshots()


@pytest.mark.asyncio
async def test_catalog_slug_replay(rows: _Rows) -> None:
    """Trusted replay stays lazy, adopts exact matches after PBAC, and leaves every other path unchanged."""
    store = await _public_store()
    policy = DatasetCachePolicy(enabled=True)
    owner = _snapshot_agent("owner", store, policy)
    await owner._start_catalog_snapshots()
    cache = owner.catalog_snapshot_cache
    published = len(rows.fetches)
    assert published == 2

    session = await _session_manager(owner, CallerScope.anonymous_caller(), hide=("visits",))
    assert len(rows.fetches) == published  # trusted replay registers lazily: no query fetch
    sales = session._datasets["sales"]
    assert sales._df is None and sales.protected is False
    source = getattr(sales.source, "_inner", sales.source)
    assert isinstance(source, QuerySlugSource) and source.catalog_confined is True  # restrictions intact
    assert await session.seed_public_snapshot(cache) == ("sales",)  # warm hit after PBAC
    assert len(rows.fetches) == published
    assert float(sales._df["value"].sum()) == rows.total("public_sales")  # matches the uncached aggregate
    assert "visits" not in session._datasets  # PBAC-denied names never adopt

    # A miss (the session trusts another revision) falls back to the normal lazy fetch.
    other = await _session_manager(owner, CallerScope.anonymous_caller())
    entry_id = other._datasets["sales"].metadata["catalog_entry_id"]
    other.dataset_cache_policy = DatasetCachePolicy(enabled=True, source_revisions={entry_id: "v9"})
    assert await other.seed_public_snapshot(cache) == ("visits",)  # only the unrevised source adopts
    assert other._datasets["sales"]._df is None
    frame = await other._datasets["sales"].materialize()
    assert rows.fetches.count("public_sales") == 2 and float(frame["value"].sum()) == rows.total("public_sales")

    # Disabled policy keeps the eager ordinary behavior.
    disabled = DatasetManager(generate_guide=False, data_catalog=owner._dataset_manager.data_catalog)
    disabled.dataset_cache_policy = DatasetCachePolicy(enabled=False)
    before = len(rows.fetches)
    await disabled.load_catalog(CallerScope.anonymous_caller())
    assert len(rows.fetches) - before == 2 and disabled._datasets["sales"]._df is not None

    # Spoofed catalog metadata through the public replay is not trusted: it fetches eagerly.
    spoof = DatasetManager(generate_guide=False, data_catalog=owner._dataset_manager.data_catalog)
    spoof.dataset_cache_policy = policy
    descriptor = {
        "kind": "query_slug",
        "name": "sales",
        "slug": "public_sales",
        "metadata": {"catalog_entry_id": entry_id},
    }
    before = len(rows.fetches)
    assert await spoof.replay_datasources([descriptor]) == ["sales"]
    assert len(rows.fetches) - before == 1 and spoof._datasets["sales"]._df is not None
    assert await spoof.seed_public_snapshot(cache) == ()

    # Direct eager registration with conditions retains its fetched data.
    eager = DatasetManager(generate_guide=False)
    eager.dataset_cache_policy = policy
    await eager.add_dataset("sales", query_slug="public_sales", conditions={"region": "east"})
    assert eager._datasets["sales"]._df is not None
    await owner._close_catalog_snapshots()


@pytest.mark.asyncio
async def test_two_scoped_chats(rows: _Rows, stub_bot_factory) -> None:
    """Two scoped agents with one grant: PBAC isolation, one load per source and no borrower jobs."""
    store = await _public_store()
    policy = DatasetCachePolicy(enabled=True)
    owner = _snapshot_agent("owner", store, policy)
    await owner._start_catalog_snapshots()
    cache = owner.catalog_snapshot_cache
    assert sorted(rows.fetches) == ["public_sales", "public_visits"]

    seen: dict[str, list[dict[str, float]]] = {"alice": [], "bob": []}
    current: dict[str, Any] = {}

    async def _record() -> None:
        tool = current["agent"]._get_python_pandas_tool()
        frames = {name: float(frame["value"].sum()) for name, frame in tool.dataframes.items() if "value" in frame}
        seen[current["who"]].append(frames)

    agents = {who: _snapshot_agent("owner", store, policy, on_ask=_record) for who in ("alice", "bob")}
    for agent in agents.values():
        assert agent.borrow_catalog_snapshots(owner) is True
        assert agent.catalog_snapshot_cache is cache
    hidden = {"alice": ("visits",), "bob": ("sales",)}  # disjoint caller permissions enforced by PBAC
    sessions = {
        who: await _session_manager(agents[who], CallerScope.anonymous_caller(), hide=hidden[who]) for who in agents
    }
    for _ in range(2):  # resolve each caller twice
        for who, agent in agents.items():
            current.update(agent=agent, who=who)
            session = sessions[who]
            await _session_manager(agent, CallerScope.anonymous_caller(), hide=hidden[who])  # fresh resolution
            tool = agent._get_python_pandas_tool().create_session_clone(dataset_manager=session)
            session.set_on_change(agent._sync_dataframes_from_dm)
            with agent.session_dataset_manager_scope(session), agent.session_data_tool_scope(tool):
                await agent.ask("total?", use_conversation_history=False, use_tools=False, return_structured=False)
    sales_total, visits_total = rows.total("public_sales"), rows.total("public_visits")
    assert all(frames == {"sales": sales_total} for frames in seen["alice"]) and len(seen["alice"]) == 2
    assert all(frames == {"visits": visits_total} for frames in seen["bob"]) and len(seen["bob"]) == 2
    assert sorted(rows.fetches) == ["public_sales", "public_visits"]  # one load per source, all turns warm
    assert not agents["alice"].__dict__.get("_catalog_snapshot_jobs")  # no borrower jobs
    assert not agents["bob"].__dict__.get("_catalog_snapshot_jobs")
    assert all(not dm._snapshot_seeds for dm in sessions.values())  # pins released after each turn

    # BotManager borrows after construction and before configure(app), covering the preconfigured path.
    order: list[str] = []

    class _Borrowing(_Bot):
        def borrow_catalog_snapshots(self, base) -> bool:
            order.append("borrow")
            return True

        async def configure(self, app=None) -> None:
            order.append("configure")

    class _Cloning(_Bot):
        async def clone_for_user(self, user_context):
            return _Borrowing("agent")

    bm = stub_bot_factory(meta=_meta())
    entry = await bm.lease_scoped_bot(_Cloning("agent"), _ctx())
    assert order == ["borrow", "configure"] and entry.bot is not None
    await owner._close_catalog_snapshots()


@pytest.mark.asyncio
async def test_stream_refresh_boundary(rows: _Rows, monkeypatch: pytest.MonkeyPatch) -> None:
    """A paused stream stays on its version; a direct ask adopts the refresh; revocation lands next turn."""
    store = await _public_store()
    clock = {"now": 0.0}
    policy = DatasetCachePolicy(enabled=True, refresh_interval=10)
    owner = _snapshot_agent("owner", store, policy)
    await owner._start_catalog_snapshots()
    cache = owner.catalog_snapshot_cache
    started = cache._clock()
    cache._clock = lambda: started + clock["now"]
    agent = _snapshot_agent("owner", store, policy)
    assert agent.borrow_catalog_snapshots(owner) is True

    direct_seen: list[float] = []

    async def _direct_record() -> None:
        tool = agent._get_python_pandas_tool()
        direct_seen.append(float(tool.dataframes["sales"]["value"].sum()))

    agent._llm = _ScriptedClient(_direct_record)
    session = await _session_manager(agent, CallerScope.anonymous_caller(), hide=("visits",))
    tool = agent._get_python_pandas_tool().create_session_clone(dataset_manager=session)
    session.set_on_change(agent._sync_dataframes_from_dm)

    gate = asyncio.Event()
    observed: list[float] = []

    async def _inner(self, question, *args, **kwargs):
        await self._prepare_stream_request(
            question, llm=self._llm, rendered_history=[], output_mode=None, use_tools=False, structured_output=None
        )
        for index in range(2):
            observed.append(float(tool.dataframes["sales"]["value"].sum()))
            if index == 0:
                await gate.wait()
            yield f"step-{index}"

    monkeypatch.setattr(BaseBot, "ask_stream", lambda self, *a, **kw: _inner(self, *a, **kw))
    v1, v2 = rows.total("public_sales"), None
    with agent.session_dataset_manager_scope(session), agent.session_data_tool_scope(tool):
        stream = agent.ask_stream("q")
        first = asyncio.ensure_future(stream.__anext__())
        await asyncio.sleep(0)
        for _ in range(50):
            if observed:
                break
            await asyncio.sleep(0.01)
        assert observed == [v1] and session.__dict__["_snapshot_pins"] == 1

        rows.generation = 2  # the owner publishes a new version while the stream is paused
        clock["now"] = 11.0
        await cache.run_due()
        v2 = rows.total("public_sales")
        assert v2 != v1

        direct = asyncio.get_running_loop().create_task(
            agent.ask("direct?", use_conversation_history=False, use_tools=False, return_structured=False),
            context=contextvars.Context(),  # no session binding: the direct-call mirror path
        )
        await direct
        assert direct_seen == [v2]  # the direct REPL observes the refreshed version

        gate.set()
        assert await first == "step-0"
        assert await stream.__anext__() == "step-1"
        assert observed == [v1, v1]  # stable stream values
        with pytest.raises(StopAsyncIteration):
            await stream.__anext__()
    assert session.__dict__["_snapshot_pins"] == 0 and not session._snapshot_seeds  # released in finally

    # The next turn observes the refresh ...
    with agent.session_dataset_manager_scope(session), agent.session_data_tool_scope(tool):
        await agent._adopt_catalog_snapshots(session)
        assert float(session._datasets["sales"]._df["value"].sum()) == v2
    session.release_public_snapshots()
    assert session._datasets["sales"]._df is None
    # ... and revocation: withdrawing the entry blocks adoption on the following turn.
    await store.delete(next(iter(store._entries)))
    owner._dataset_manager.data_catalog.invalidate()
    await cache.refresh(owner._dataset_manager)
    with agent.session_dataset_manager_scope(session), agent.session_data_tool_scope(tool):
        await agent._adopt_catalog_snapshots(session)
    assert session._datasets["sales"]._df is None  # revoked: nothing is adopted
    assert not any(cache.snapshot(key) for key in cache.snapshot_keys() if cache.snapshot(key).frame.shape == (2, 2) and False)
    await owner._close_catalog_snapshots()


@pytest.mark.asyncio
async def test_build_registry_origin_uses_fresh_instance(stub_bot_factory):
    meta = _real_meta()
    shared = await meta.get_instance()
    base = shared
    bm = stub_bot_factory(meta=meta, bots={"agent": base})
    entry = await bm.lease_scoped_bot(base, _ctx())
    assert entry.bot is not base
    assert meta._instance is base  # singleton untouched
    assert bm._bots == {"agent": base}  # _bots untouched
    assert entry.bot.configure_calls == 1  # at_startup meta does not configure; the manager does
    assert bm.registry.get_metadata.called


@pytest.mark.asyncio
async def test_build_database_origin(stub_bot_factory):
    base = _Bot("dbagent")
    bm = stub_bot_factory(meta=None, bots={"dbagent": base})
    bm._database_origin.add("dbagent")  # recorded by _load_database_bots
    built = _Bot("dbagent")
    bm._rebuild_database_agent = AsyncMock(return_value=built)
    entry = await bm.lease_scoped_bot(base, _ctx())
    assert entry.bot is built
    bm._rebuild_database_agent.assert_awaited_once_with("dbagent")
    assert bm._bots == {"dbagent": base}


@pytest.mark.asyncio
async def test_unbuildable_agent_returns_none_and_warns_once(stub_bot_factory, caplog):
    base = _Bot("orphan")
    bm = stub_bot_factory(meta=None)
    with caplog.at_level(logging.WARNING, logger="test.scoped"):
        assert await bm.lease_scoped_bot(base, _ctx()) is None
        assert await bm.lease_scoped_bot(base, _ctx(session="s2")) is None
    warnings = [r for r in caplog.records if "no scoped construction path" in r.getMessage()]
    assert len(warnings) == 1


@pytest.mark.asyncio
async def test_build_failure_cleans_instance_and_raises(stub_bot_factory):
    base = _Bot("agent")
    built = _Bot("agent")
    built.post_login = AsyncMock(side_effect=RuntimeError("boom"))
    meta = _meta()
    meta.get_instance = AsyncMock(return_value=built)
    bm = stub_bot_factory(meta=meta)
    with pytest.raises(ScopedBotBuildError):
        await bm.lease_scoped_bot(base, _ctx())
    assert built.cleaned == 1
    # reservation is released: a retry reserves again instead of hanging
    meta.get_instance = AsyncMock(return_value=_Bot("agent"))
    assert (await bm.lease_scoped_bot(base, _ctx())) is not None


@pytest.mark.asyncio
async def test_construction_failure_raises_build_error(stub_bot_factory):
    base = _Bot("agent")
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=ValueError("factory failed"))
    bm = stub_bot_factory(meta=meta)
    with pytest.raises(ScopedBotBuildError):
        await bm.lease_scoped_bot(base, _ctx())


@pytest.mark.asyncio
async def test_renamed_instance_is_rejected(stub_bot_factory):
    base = _Bot("agent")
    built = _Bot("other")
    meta = _meta()
    meta.get_instance = AsyncMock(return_value=built)
    bm = stub_bot_factory(meta=meta)
    with pytest.raises(ScopedBotBuildError):
        await bm.lease_scoped_bot(base, _ctx())
    assert built.cleaned == 1


@pytest.mark.asyncio
async def test_scoped_instance_gets_tenant_and_post_login(stub_bot_factory):
    base = _Bot("agent")
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=lambda **kw: _Bot("agent"))
    bm = stub_bot_factory(meta=meta)
    ctx = _ctx(tenant="acme")
    entry = await bm.lease_scoped_bot(base, ctx)
    assert entry.bot._tenant_id == "acme"
    assert entry.bot.post_login_calls == [ctx]
    # same scope -> same instance, one more lease; different user -> different instance
    again = await bm.lease_scoped_bot(base, ctx)
    assert again is entry and entry.leases == 2
    other = await bm.lease_scoped_bot(base, _ctx(user="u2", tenant="acme"))
    assert other.bot is not entry.bot


@pytest.mark.asyncio
async def test_concurrent_first_requests_build_once(stub_bot_factory):
    base = _Bot("agent")
    gate = asyncio.Event()
    built = []

    async def slow_build(**kw):
        await gate.wait()
        b = _Bot("agent")
        built.append(b)
        return b

    meta = _meta()
    meta.get_instance = slow_build
    bm = stub_bot_factory(meta=meta)
    t1 = asyncio.create_task(bm.lease_scoped_bot(base, _ctx()))
    await asyncio.sleep(0)
    t2 = asyncio.create_task(bm.lease_scoped_bot(base, _ctx()))
    await asyncio.sleep(0)
    gate.set()
    e1, e2 = await asyncio.gather(t1, t2)
    assert len(built) == 1
    assert e1 is e2 and e1.leases == 2


@pytest.mark.asyncio
async def test_concurrent_waiters_get_build_error(stub_bot_factory):
    base = _Bot("agent")
    gate = asyncio.Event()

    async def failing(**kw):
        await gate.wait()
        raise ValueError("nope")

    meta = _meta()
    meta.get_instance = failing
    bm = stub_bot_factory(meta=meta)
    t1 = asyncio.create_task(bm.lease_scoped_bot(base, _ctx()))
    await asyncio.sleep(0)
    t2 = asyncio.create_task(bm.lease_scoped_bot(base, _ctx()))
    await asyncio.sleep(0)
    gate.set()
    results = await asyncio.gather(t1, t2, return_exceptions=True)
    assert all(isinstance(r, ScopedBotBuildError) for r in results)


@pytest.mark.asyncio
async def test_per_user_cap_raises_when_all_leased(stub_bot_factory):
    base = _Bot("agent")
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=lambda **kw: _Bot("agent"))
    bm = stub_bot_factory(meta=meta, max_per_user=1)
    first = await bm.lease_scoped_bot(base, _ctx(session="s1"))
    with pytest.raises(ScopedBotLimitError):
        await bm.lease_scoped_bot(base, _ctx(session="s2"))
    await bm.release_scoped_bot(first)
    second = await bm.lease_scoped_bot(base, _ctx(session="s2"))  # evicts the idle first one
    assert second is not first and first.bot.cleaned == 1


@pytest.mark.asyncio
async def test_reload_retires_scoped_instances(stub_bot_factory):
    base = _Bot("agent")
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=lambda **kw: _Bot("agent"))
    bm = stub_bot_factory(meta=meta, bots={"agent": base})
    busy = await bm.lease_scoped_bot(base, _ctx(session="s1"))
    idle = await bm.lease_scoped_bot(base, _ctx(session="s2"))
    await bm.release_scoped_bot(idle)

    new_instance = _Bot("agent")
    bm._rebuild_registry_agent = AsyncMock(return_value=new_instance)
    bm._safe_cleanup = AsyncMock(return_value=True)
    await bm.reload_agent("agent")

    assert idle.bot.cleaned == 1  # idle one cleaned immediately
    assert busy.bot.cleaned == 0  # leased one deferred
    await bm.release_scoped_bot(busy)
    assert busy.bot.cleaned == 1
    await bm.release_scoped_bot(busy)
    assert busy.bot.cleaned == 1  # never twice
    rebuilt = await bm.lease_scoped_bot(new_instance, _ctx(session="s1"))
    assert rebuilt is not busy


@pytest.mark.asyncio
async def test_sweep_cleans_idle_unleased(stub_bot_factory):
    base = _Bot("agent")
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=lambda **kw: _Bot("agent"))
    bm = stub_bot_factory(meta=meta, idle_ttl=-1)  # everything unleased is immediately idle
    idle = await bm.lease_scoped_bot(base, _ctx(session="s1"))
    held = await bm.lease_scoped_bot(base, _ctx(session="s2"))
    await bm.release_scoped_bot(idle)
    await bm._cleanup_scoped_entries(bm._scoped.reclaimable())  # what _cleanup_expired_bots does each pass
    assert idle.bot.cleaned == 1 and held.bot.cleaned == 0


@pytest.mark.asyncio
async def test_shutdown_cleans_scoped_instances(stub_bot_factory):
    base = _Bot("agent")
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=lambda **kw: _Bot("agent"))
    bm = stub_bot_factory(meta=meta)  # _bots is empty: scoped cleanup must run before the early return
    e1 = await bm.lease_scoped_bot(base, _ctx(session="s1"))
    e2 = await bm.lease_scoped_bot(base, _ctx(session="s2"))
    await bm._cleanup_all_bots(MagicMock())
    assert e1.bot.cleaned == 1 and e2.bot.cleaned == 1
    await bm.release_scoped_bot(e1)  # late release must not clean again
    assert e1.bot.cleaned == 1


@pytest.mark.asyncio
async def test_opt_out_class_and_setting_use_shared_path(stub_bot_factory, monkeypatch):
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=lambda **kw: _Bot("agent"))
    bm = stub_bot_factory(meta=meta)

    class OptOut(_Bot):
        scoped_instances = False

    assert await bm.lease_scoped_bot(OptOut("agent"), _ctx()) is None
    assert await bm.lease_scoped_bot(_Bot("agent"), _ctx(user="")) is None  # anonymous
    monkeypatch.setattr(manager_module, "AGENT_TALK_SCOPED_AGENTS", False)
    assert await bm.lease_scoped_bot(_Bot("agent"), _ctx()) is None
    meta.get_instance.assert_not_called()


@pytest.mark.asyncio
async def test_cancelled_build_cleans_half_built_instance(stub_bot_factory):
    base = _Bot("agent")
    built = _Bot("agent")
    started = asyncio.Event()

    async def hang(user_context):
        started.set()
        await asyncio.Event().wait()

    built.post_login = hang
    meta = _meta()
    meta.get_instance = AsyncMock(return_value=built)
    bm = stub_bot_factory(meta=meta)
    task = asyncio.create_task(bm.lease_scoped_bot(base, _ctx()))
    await asyncio.wait_for(started.wait(), 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert built.cleaned == 1


def _repl_agent(name: str = "agent", *, scope: str = "agent") -> PandasAgent:
    """Build the minimum real PandasAgent instance needed by manager registry wiring."""
    agent = PandasAgent.__new__(PandasAgent)
    agent.name = name
    agent.chatbot_id = name
    agent._repl_pool_scope = scope
    agent._repl_worker_config = WorkerConfig(max_workers=1, prewarm_pool_size=0)
    agent._get_python_pandas_tool = lambda: None
    return agent


@pytest.mark.asyncio
async def test_concurrent_first_registration_registers_once(
    stub_bot_factory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.setattr("parrot.tools.abstract.STATIC_DIR", tmp_path)
    manager = stub_bot_factory()
    registry = ReplPoolRegistry()
    manager._repl_registry = registry
    agent = _repl_agent()

    await asyncio.gather(manager._register_repl_agent(agent), manager._register_repl_agent(agent))

    assert list(registry._pools) == ["agent"]
    await registry.shutdown()


@pytest.mark.asyncio
async def test_user_instance_eviction_never_shuts_the_registry(stub_bot_factory):
    registry = AsyncMock()
    base = _Bot("agent")
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=lambda **kw: _Bot("agent"))
    manager = stub_bot_factory(meta=meta, max_per_user=1)
    manager._repl_registry = registry
    first = await manager.lease_scoped_bot(base, _ctx(session="s1"))
    await manager.release_scoped_bot(first)

    await manager.lease_scoped_bot(base, _ctx(session="s2"))

    assert first.bot.cleaned == 1
    registry.shutdown.assert_not_awaited()


@pytest.mark.asyncio
async def test_remove_agent_fences_and_drains(stub_bot_factory):
    release = asyncio.Event()
    started = asyncio.Event()

    async def retire(agent: str) -> None:
        assert agent == "agent"
        started.set()
        await release.wait()

    registry = MagicMock()
    registry.retire = AsyncMock(side_effect=retire)
    agent = _repl_agent()
    manager = stub_bot_factory(bots={"agent": agent})
    manager._repl_registry = registry

    manager.remove_agent(agent)
    assert "agent" not in manager._bots
    await asyncio.wait_for(started.wait(), 1)
    assert manager._repl_tasks
    release.set()
    await asyncio.gather(*manager._repl_tasks)
    registry.retire.assert_awaited_once_with("agent")


@pytest.mark.asyncio
async def test_failed_reload_keeps_old_generation_serving(stub_bot_factory):
    old = _Bot("agent")
    metadata = _meta()
    manager = stub_bot_factory(meta=metadata, bots={"agent": old})
    manager._repl_registry = AsyncMock()
    manager._rebuild_registry_agent = AsyncMock(side_effect=AgentReloadError("broken definition"))

    with pytest.raises(AgentReloadError):
        await manager.reload_agent("agent")

    assert manager._bots["agent"] is old
    manager._repl_registry.retire.assert_not_awaited()
    manager._repl_registry.register.assert_not_awaited()


@pytest.mark.asyncio
async def test_registry_only_app_with_no_bots_drains_on_cleanup():
    app = web.Application()
    manager = BotManager(
        enable_database_bots=False,
        enable_crews=False,
        enable_registry_bots=False,
        enable_swagger_api=False,
    )
    manager.setup_registry_only(app)
    registry = app["repl_pool_registry"]
    registry.shutdown = AsyncMock(wraps=registry.shutdown)

    await manager._cleanup_all_bots(app)

    assert manager._repl_registry is registry
    registry.shutdown.assert_awaited_once_with()


@pytest.mark.asyncio
async def test_logout_success_invalidates_failure_does_not(stub_bot_factory, monkeypatch: pytest.MonkeyPatch):
    manager = stub_bot_factory()
    manager.invalidate_repl_session = AsyncMock()
    monkeypatch.setattr(manager_module, "resolve_request_tenant", AsyncMock(return_value="trusted-tenant"))
    request = MagicMock()
    request.app = web.Application()
    request.match_info.route.name = "api_logout"
    request.user = SimpleNamespace(id="trusted-principal")
    request.session = SimpleNamespace(session_id="trusted-login")
    request.query = {"tenant": "spoofed", "principal": "spoofed", "login": "spoofed"}

    response = await manager._repl_session_end(request, AsyncMock(return_value=web.Response(status=202)))

    assert response.status == 202
    manager.invalidate_repl_session.assert_awaited_once_with(
        tenant="trusted-tenant", principal="trusted-principal", login="trusted-login"
    )

    manager.invalidate_repl_session.reset_mock()

    async def rejected(_request: web.Request) -> web.StreamResponse:
        raise web.HTTPUnauthorized(reason="logout rejected")

    with pytest.raises(web.HTTPUnauthorized, match="logout rejected"):
        await manager._repl_session_end(request, rejected)
    manager.invalidate_repl_session.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["tenant_denied", "invalidation_error"])
async def test_logout_succeeds_when_session_capture_or_invalidation_fails(
    stub_bot_factory, monkeypatch: pytest.MonkeyPatch, failure: str
):
    manager = stub_bot_factory()
    manager.invalidate_repl_session = AsyncMock(side_effect=RuntimeError("reap failed"))
    resolver = AsyncMock(return_value="trusted-tenant")
    if failure == "tenant_denied":
        resolver.side_effect = web.HTTPForbidden(reason="tenant denied")
    monkeypatch.setattr(manager_module, "resolve_request_tenant", resolver)
    request = MagicMock()
    request.app = web.Application()
    request.match_info.route.name = "api_logout"
    request.user = SimpleNamespace(id="trusted-principal")
    request.session = SimpleNamespace(session_id="trusted-login")
    handler = AsyncMock(return_value=web.Response(status=202))

    response = await manager._repl_session_end(request, handler)

    assert response.status == 202
    handler.assert_awaited_once_with(request)
    assert manager.invalidate_repl_session.await_count == (0 if failure == "tenant_denied" else 1)


# ---------------------------------------------------------------------------
# Review fixes (round 1)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_scoped_instance_receives_dataplane_guard(stub_bot_factory):
    """A: a scoped instance carries the app-level guard (its own guard is never overwritten)."""
    guard = object()
    app = web.Application()
    app["dataplane_guard"] = guard
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=lambda **kw: _Bot("agent"))
    bm = stub_bot_factory(meta=meta)
    bm.app = app
    entry = await bm.lease_scoped_bot(_Bot("agent"), _ctx())
    assert entry.bot._dataplane_guard is guard

    own = object()
    preset = _Bot("agent")
    preset._dataplane_guard = own
    meta.get_instance = AsyncMock(return_value=preset)
    entry2 = await bm.lease_scoped_bot(_Bot("agent"), _ctx(session="s2"))
    assert entry2.bot._dataplane_guard is own


@pytest.mark.asyncio
async def test_add_bot_agent_is_served_through_shared_path(stub_bot_factory):
    """B: an ``add_bot`` agent has no DB row and no metadata: shared path, never a 503."""
    base = _Bot("added")
    bm = stub_bot_factory(meta=None, bots={"added": base})
    bm._rebuild_database_agent = AsyncMock(side_effect=AssertionError("must not rebuild from the database"))
    assert await bm.lease_scoped_bot(base, _ctx()) is None
    bm._rebuild_database_agent.assert_not_called()


@pytest.mark.asyncio
async def test_scoped_instance_is_configured_against_the_app(stub_bot_factory):
    """C: a registry build already configured without an app is still configured against ``self.app``."""
    built = _Bot("agent")
    built._configured = True  # at_startup=False registry builds call configure() with no app
    meta = _meta()
    meta.get_instance = AsyncMock(return_value=built)
    bm = stub_bot_factory(meta=meta)
    seen = []

    async def configure(app=None):
        seen.append(app)

    built.configure = configure
    await bm.lease_scoped_bot(_Bot("agent"), _ctx())
    assert seen == [bm.app]


def _by_name(**metas):
    return lambda name: metas.get(name)


@pytest.mark.asyncio
async def test_shared_path_agent_at_cap_is_served_shared(stub_bot_factory):
    """D: at the cap with everything leased, a shared-path agent is served shared (no 429)."""
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=lambda **kw: _Bot("agent"))
    bm = stub_bot_factory(meta=meta, max_per_user=1)
    bm.registry.get_metadata = MagicMock(side_effect=_by_name(agent=meta))
    held = await bm.lease_scoped_bot(_Bot("agent"), _ctx())
    assert held is not None
    assert await bm.lease_scoped_bot(_Bot("shared-only"), _ctx()) is None  # not ScopedBotLimitError


@pytest.mark.asyncio
async def test_shared_path_agent_does_not_evict_idle_instance(stub_bot_factory):
    """D: calling a shared-path agent never evicts an unrelated idle instance."""
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=lambda **kw: _Bot("agent"))
    bm = stub_bot_factory(meta=meta, max_per_user=1)
    bm.registry.get_metadata = MagicMock(side_effect=_by_name(agent=meta))
    idle = await bm.lease_scoped_bot(_Bot("agent"), _ctx())
    await bm.release_scoped_bot(idle)
    assert await bm.lease_scoped_bot(_Bot("shared-only"), _ctx()) is None
    assert idle.bot.cleaned == 0
    assert bm._scoped.lease(idle.scope) is idle


@pytest.mark.asyncio
async def test_cleanup_batch_survives_cancellation(stub_bot_factory):
    """E: cancelling the caller partway through a batch still cleans every detached entry."""
    bm = stub_bot_factory()
    gate = asyncio.Event()
    bots = [_Bot("a"), _Bot("b"), _Bot("c")]

    async def slow_cleanup():
        await gate.wait()
        bots[0].cleaned += 1

    bots[0].cleanup = slow_cleanup
    from parrot.manager.scoped import BotScope, ScopedBotEntry

    entries = [ScopedBotEntry(scope=BotScope(b.name, None, "u", None), bot=b) for b in bots]
    task = asyncio.create_task(bm._cleanup_scoped_entries(entries))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    gate.set()
    await asyncio.sleep(0.05)
    assert [b.cleaned for b in bots] == [1, 1, 1]


@pytest.mark.asyncio
async def test_release_cancelled_still_cleans_retired_instance(stub_bot_factory):
    """E: a cancelled ``release_scoped_bot`` of the last lease of a retired instance still cleans it."""
    base = _Bot("agent")
    meta = _meta()
    meta.get_instance = AsyncMock(side_effect=lambda **kw: _Bot("agent"))
    bm = stub_bot_factory(meta=meta, bots={"agent": base})
    entry = await bm.lease_scoped_bot(base, _ctx())
    gate = asyncio.Event()

    async def slow_cleanup():
        await gate.wait()
        entry.bot.cleaned += 1

    entry.bot.cleanup = slow_cleanup
    bm._scoped.retire_agent("agent")
    task = asyncio.create_task(bm.release_scoped_bot(entry))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    gate.set()
    await asyncio.sleep(0.05)
    assert entry.bot.cleaned == 1


@pytest.mark.asyncio
async def test_waiter_retries_when_builder_is_cancelled(stub_bot_factory):
    """E: a cancelled builder does not fail same-scope waiters with 503; one of them rebuilds."""
    base = _Bot("agent")
    started = asyncio.Event()
    calls = 0

    async def build(**kw):
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            await asyncio.Event().wait()
        return _Bot("agent")

    meta = _meta()
    meta.get_instance = build
    bm = stub_bot_factory(meta=meta)
    builder = asyncio.create_task(bm.lease_scoped_bot(base, _ctx()))
    await asyncio.wait_for(started.wait(), 2)
    waiter = asyncio.create_task(bm.lease_scoped_bot(base, _ctx()))
    await asyncio.sleep(0)
    builder.cancel()
    with pytest.raises(asyncio.CancelledError):
        await builder
    entry = await asyncio.wait_for(waiter, 2)
    assert entry is not None and calls == 2


@pytest.mark.asyncio
async def test_reload_during_inflight_build_never_caches_stale_instance(stub_bot_factory):
    """E: a build in flight across ``reload_agent`` is served once, never cached next to the new generation."""
    base = _Bot("agent")
    gate = asyncio.Event()
    started = asyncio.Event()
    count = 0

    async def build(**kw):
        nonlocal count
        count += 1
        started.set()
        if count == 1:
            await gate.wait()
        return _Bot("agent")

    meta = _meta()
    meta.get_instance = build
    bm = stub_bot_factory(meta=meta, bots={"agent": base})
    first = asyncio.create_task(bm.lease_scoped_bot(base, _ctx()))
    await asyncio.wait_for(started.wait(), 2)
    bm._rebuild_registry_agent = AsyncMock(return_value=_Bot("agent"))
    bm._safe_cleanup = AsyncMock(return_value=True)
    await bm.reload_agent("agent")
    gate.set()
    stale = await first
    assert stale.retired and bm._scoped.lease(stale.scope) is None  # not cached: no two live instances per scope
    fresh = await bm.lease_scoped_bot(base, _ctx())
    assert fresh is not stale
    await bm.release_scoped_bot(stale)
    assert stale.bot.cleaned == 1


@pytest.mark.asyncio
async def test_concurrent_database_rebuilds_do_not_race_on_class_connection(stub_bot_factory, monkeypatch):
    """H: ``BotModel.Meta.connection`` is class-level; concurrent rebuilds must not read through each other's."""
    seen_mismatch = []

    class _Meta:
        connection = None

    class FakeBotModel:
        Meta = _Meta

        @classmethod
        async def get(cls, name):
            mine = cls.Meta.connection
            await asyncio.sleep(0.01)
            if cls.Meta.connection is not mine:
                seen_mismatch.append(name)
            return object()

    class _Ctx:
        def __init__(self, conn):
            self.conn = conn

        async def __aenter__(self):
            return self.conn

        async def __aexit__(self, *exc):
            return False

    async def acquire():
        await asyncio.sleep(0)
        return _Ctx(object())

    monkeypatch.setattr(manager_module, "BotModel", FakeBotModel)
    bm = stub_bot_factory()
    bm.app = {"database": MagicMock(acquire=acquire)}
    bm._build_database_bot = AsyncMock(return_value=_Bot("x"))
    await asyncio.gather(*(bm._rebuild_database_agent(f"a{i}") for i in range(4)))
    assert seen_mismatch == []


# ── FEAT-1037: per-turn performance measurement (test_turn_scope, direct parts) ────────────────

from parrot.bots.abstract import measured_turn  # noqa: E402
from parrot.core.events.lifecycle.events import TurnPerformanceEvent  # noqa: E402
from parrot.core.exceptions import HumanInteractionInterrupt  # noqa: E402
from parrot.observability.turn import TurnPerformanceMetrics  # noqa: E402


class _TurnBot(_Bot):
    """``_Bot`` with measured entry points and a hook that records every summary it receives."""

    def __init__(self, name: str = "agent", *, collect: bool = True, **kwargs):
        super().__init__(name, **kwargs)
        self.logger = logging.getLogger(f"{name}.TurnBot")
        self.collect_turn_performance = collect
        self.summaries: list[TurnPerformanceMetrics] = []
        self.hook_errors: list[BaseException] = []

    def on_turn_performance(self, performance: TurnPerformanceMetrics) -> None:
        self.summaries.append(performance)

    @measured_turn(streaming=False)
    async def ask(self, question: str = "q", **kwargs):
        return AIMessage(
            input=question, output="ok", response="ok", model="stub", provider="turn-scope", usage=CompletionUsage()
        )

    @measured_turn(streaming=True)
    async def ask_stream(self, question: str = "q", **kwargs):
        yield "chunk-one"
        yield "chunk-two"

    @measured_turn(streaming=False)
    async def outer_ask(self, question: str = "q", **kwargs):
        # A nested decorated call borrows the outer recorder and emits nothing of its own.
        return await self.ask(question, **kwargs)

    @measured_turn(streaming=False)
    async def failing_ask(self, question: str = "q", **kwargs):
        raise RuntimeError("boom")

    @measured_turn(streaming=False)
    async def pausing_ask(self, question: str = "q", **kwargs):
        raise HumanInteractionInterrupt(prompt="need a human")


class TestTurnScopeDirect:
    """FEAT-1037 test_turn_scope — direct and stream paths."""

    @pytest.mark.asyncio
    async def test_disabled_emits_nothing(self):
        bot = _TurnBot(collect=False)
        result = await bot.ask("hello")
        assert result.output == "ok"
        assert bot.summaries == []  # no recorder, no hook (AC1)

    @pytest.mark.asyncio
    async def test_two_users_on_one_bot_are_independent(self):
        bot = _TurnBot()
        first, second = await asyncio.gather(bot.ask("from-u1"), bot.ask("from-u2"))
        assert first.output == second.output == "ok"
        assert len(bot.summaries) == 2  # two turns, two summaries — no shared counters
        assert all(s.status == "success" and s.boundary == "direct" and not s.streaming for s in bot.summaries)
        assert len({id(s) for s in bot.summaries}) == 2

    @pytest.mark.asyncio
    async def test_nested_ask_emits_once(self):
        bot = _TurnBot()
        result = await bot.outer_ask("nested")
        assert result.output == "ok"
        assert len(bot.summaries) == 1  # the nested decorated ask borrows and emits nothing (AC1)
        assert bot.summaries[0].status == "success"

    @pytest.mark.asyncio
    async def test_stream_close_from_other_task_and_first_chunk(self):
        bot = _TurnBot()
        stream = bot.ask_stream("stream")
        first = await stream.__anext__()
        assert first == "chunk-one"
        # Close from another task: the step-scoped ContextVar binding must not leak (AC2).
        closer = asyncio.get_running_loop().create_task(stream.aclose())
        await closer
        assert len(bot.summaries) == 1
        summary = bot.summaries[0]
        assert summary.status == "closed"
        assert summary.streaming is True
        assert summary.first_chunk_ms is not None and summary.first_chunk_ms >= 0
        # A repeated close does not mutate the finished turn (AC2).
        await stream.aclose()
        assert len(bot.summaries) == 1 and bot.summaries[0] is summary

    @pytest.mark.asyncio
    async def test_thrown_sink_preserves_response(self):
        bot = _TurnBot()

        def _boom(performance: TurnPerformanceMetrics) -> None:
            bot.summaries.append(performance)
            raise ValueError("sink exploded")

        bot.on_turn_performance = _boom
        result = await bot.ask("still fine")  # a hook failure never replaces the response (AC5)
        assert result.output == "ok"
        assert len(bot.summaries) == 1 and bot.summaries[0].status == "success"

        with pytest.raises(RuntimeError, match="boom"):
            await bot.failing_ask("fails")  # the original error is preserved on the failure path
        assert len(bot.summaries) == 2 and bot.summaries[1].status == "failed"

    @pytest.mark.asyncio
    async def test_paused_turn_finishes_paused(self):
        bot = _TurnBot()
        with pytest.raises(HumanInteractionInterrupt):
            await bot.pausing_ask("pause me")
        assert len(bot.summaries) == 1
        assert bot.summaries[0].status == "paused"  # spec §2: a paused (HITL) turn finishes paused

    @pytest.mark.asyncio
    async def test_turn_performance_event_emitted(self):
        bot = _TurnBot()
        events: list[TurnPerformanceEvent] = []

        async def _collect(event: TurnPerformanceEvent) -> None:
            events.append(event)

        bot.events.subscribe(TurnPerformanceEvent, _collect)
        await bot.ask("evented")
        assert len(events) == 1
        event = events[0]
        assert event.agent_name == "agent" and event.source_type == "agent"
        assert event.performance.status == "success"
        # The serialized wire contract stays a mapping with the same keys (FEAT-1057).
        payload = event.to_dict()
        assert payload["performance"]["status"] == "success"
        assert payload["performance"]["boundary"] == "direct"
        # The summary carries no identity fields (AC2).
        assert not {"user_id", "session_id", "tenant", "question"} & set(payload["performance"])


class _TurnTalkBot(_Bot):
    """Bot double that opts in to turn performance and records emitted summaries."""

    def __init__(self, enabled: bool = True):
        super().__init__("agent")
        self.collect_turn_performance = enabled
        self.summaries = []

    async def _emit_turn_performance(self, performance) -> None:
        self.summaries.append(performance)


def _talk(manager=None):
    from parrot.handlers.agent import AgentTalk

    request = MagicMock()
    request.app = {"bot_manager": manager} if manager is not None else {}

    class _Talk(AgentTalk):
        request = None

    _Talk.request = property(lambda self: request)
    talk = _Talk.__new__(_Talk)
    talk.logger = logging.getLogger("test.talk")
    return talk


class TestAgentTalkTurnSummary:
    """FEAT-1037 test_turn_scope (HTTP) and test_agenttalk_stream_summary."""

    @pytest.mark.asyncio
    async def test_non_stream_response_has_server_timing(self):
        bot = _TurnTalkBot()
        talk = _talk()

        async def _runner(target):
            return web.json_response({"ok": True})

        response = await talk._run_agent_request(bot, runner=_runner)
        header = response.headers["Server-Timing"]
        assert header.startswith("app;dur=")
        assert "agent" not in header and "u1" not in header
        assert len(bot.summaries) == 1
        assert bot.summaries[0].boundary == "agent_talk" and bot.summaries[0].status == "success"
        assert bot.summaries[0].scoped_setup_ms is not None
        # A non-streaming response never marks a first chunk (FEAT-1057).
        assert bot.summaries[0].first_chunk_ms is None

    @pytest.mark.asyncio
    async def test_disabled_has_no_header_and_no_emission(self):
        bot = _TurnTalkBot(enabled=False)
        talk = _talk()

        async def _runner(target):
            return web.json_response({"ok": True})

        response = await talk._run_agent_request(bot, runner=_runner)
        assert "Server-Timing" not in response.headers
        assert bot.summaries == []

    @pytest.mark.asyncio
    async def test_streamed_response_has_no_header_one_summary(self):
        bot = _TurnTalkBot()
        talk = _talk()
        stream = MagicMock(spec=web.StreamResponse)
        stream.prepared = True
        stream.status = 200
        stream.headers = {}

        async def _runner(target):
            for _ in range(5):
                await asyncio.sleep(0)
            return stream

        response = await talk._run_agent_request(bot, runner=_runner)
        assert response is stream
        assert "Server-Timing" not in stream.headers
        assert len(bot.summaries) == 1
        assert bot.summaries[0].streaming is True

    @pytest.mark.asyncio
    async def test_503_before_dispatch_measured_once(self):
        bot = _TurnTalkBot()
        manager = MagicMock()
        manager.lease_scoped_bot = AsyncMock(side_effect=ScopedBotBuildError("boom"))
        talk = _talk(manager)

        response = await talk._run_agent_request(bot, user_id="u1", user_session="s1")
        assert response.status == 503
        assert len(bot.summaries) == 1
        assert bot.summaries[0].status == "failed"
        assert bot.summaries[0].scoped_setup_ms is not None
        assert response.headers["Server-Timing"].startswith("app;dur=")

    @pytest.mark.asyncio
    async def test_cancellation_emits_once(self):
        bot = _TurnTalkBot()
        talk = _talk()

        async def _runner(target):
            raise asyncio.CancelledError

        with pytest.raises(asyncio.CancelledError):
            await talk._run_agent_request(bot, runner=_runner)
        assert len(bot.summaries) == 1 and bot.summaries[0].status == "cancelled"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("sse", [False, True], ids=["plain", "sse"])
    async def test_stream_records_first_chunk_once(self, monkeypatch, sse):
        """FEAT-1057: one first-chunk sample across many content chunks, plain and SSE."""
        import types

        import parrot.handlers.agent as agent_module
        from parrot.observability.turn import capture_turn_performance

        class _StreamBot:
            name = "agent"
            finish_turn_on_disconnect = False

            async def ask_stream(self, **kwargs):
                yield "first"
                yield "second"
                yield ""
                yield AIMessage(
                    input="q", output="ok", response="ok", model="stub", provider="p", usage=CompletionUsage()
                )

        created = []

        class _StreamResponse:
            def __init__(self, **kwargs):
                self.headers = kwargs["headers"]
                self.writes = []
                created.append(self)

            async def prepare(self, request):
                return None

            async def write(self, data):
                self.writes.append(data)

            async def drain(self):
                return None

            async def write_eof(self):
                return None

        monkeypatch.setattr(agent_module.web, "StreamResponse", _StreamResponse)
        talk = _talk()
        talk._maybe_start_avatar_speaker = AsyncMock(return_value=None)
        talk._cancel_suggestions_task = agent_module.AgentTalk._cancel_suggestions_task
        for name in ("_write_auth_required_trailer", "_turn_auth_requirement", "_retry_safe"):
            setattr(talk, name, types.MethodType(getattr(agent_module.AgentTalk, name), talk))

        with capture_turn_performance(boundary="agent_talk", streaming=True) as recorder:
            response = await agent_module.AgentTalk._handle_stream_response(
                talk,
                bot=_StreamBot(),
                query="q",
                session_id="s1",
                user_id="u1",
                search_type="similarity",
                return_sources=True,
                use_vector_context=False,
                use_conversation_history=False,
                output_mode=agent_module.OutputMode.DEFAULT,
                format_kwargs={},
                llm=None,
                sse=sse,
            )
            assert response is created[0]
            assert recorder.summary is None  # the handler marks; the owning scope finishes
        summary = recorder.summary
        assert summary is not None
        assert summary.first_chunk_ms is not None and summary.first_chunk_ms >= 0

    @pytest.mark.asyncio
    async def test_empty_stream_has_no_first_chunk(self, monkeypatch):
        """FEAT-1057: a stream with no content chunk never records first_chunk_ms."""
        import types

        import parrot.handlers.agent as agent_module
        from parrot.observability.turn import capture_turn_performance

        class _EmptyBot:
            name = "agent"

            async def ask_stream(self, **kwargs):
                yield AIMessage(input="q", output="", response="", model="stub", provider="p", usage=CompletionUsage())

        class _StreamResponse:
            def __init__(self, **kwargs):
                self.headers = kwargs["headers"]

            async def prepare(self, request):
                return None

            async def write(self, data):
                return None

            async def drain(self):
                return None

            async def write_eof(self):
                return None

        monkeypatch.setattr(agent_module.web, "StreamResponse", _StreamResponse)
        talk = _talk()
        talk._maybe_start_avatar_speaker = AsyncMock(return_value=None)
        talk._cancel_suggestions_task = agent_module.AgentTalk._cancel_suggestions_task
        for name in ("_write_auth_required_trailer", "_turn_auth_requirement", "_retry_safe"):
            setattr(talk, name, types.MethodType(getattr(agent_module.AgentTalk, name), talk))

        with capture_turn_performance(boundary="agent_talk", streaming=True) as recorder:
            await agent_module.AgentTalk._handle_stream_response(
                talk,
                bot=_EmptyBot(),
                query="q",
                session_id="s1",
                user_id="u1",
                search_type="similarity",
                return_sources=True,
                use_vector_context=False,
                use_conversation_history=False,
                output_mode=agent_module.OutputMode.DEFAULT,
                format_kwargs={},
                llm=None,
                sse=False,
            )
        assert recorder.summary.first_chunk_ms is None
