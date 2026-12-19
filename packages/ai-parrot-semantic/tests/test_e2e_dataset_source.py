"""End-to-end: DatasetManager.add_semantic over the real DuckDB fixture (FEAT-880 M5)."""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from parrot.auth import PermissionContext, UserSession
from parrot.auth.context import _pctx_var
from parrot.auth.exceptions import AuthorizationRequired
from parrot.datacatalog.caller import current_caller, request_caller
from parrot.datacatalog.catalog import DataCatalog
from parrot.datacatalog.models import CatalogEntry, CatalogGrant
from parrot.datacatalog.store import InMemoryCatalogStore
from parrot.interfaces.tools import ToolInterface
from parrot.semantic import SemanticLayerToolkit
from parrot.semantic.context import bind_semantic_context
from parrot.semantic.governance import pbac
from parrot.semantic.governance.pipeline import subject_digest
from parrot.semantic.models import SemanticQuery
from parrot.tools.dataset_manager import DatasetManager
from parrot.tools.dataset_manager.agent_file import load_agent_datasets_file
from parrot.tools.dataset_manager.catalog_snapshots import DatasetCachePolicy
from parrot.tools.dataset_manager.config import SemanticRequirement

from ._models import duckdb_warehouse, models_dir  # noqa: F401

_Q = {"metrics": ["revenue"], "dimensions": ["region"]}


class _EvaluatorGuard:
    """Deterministic PBAC evaluator used while exercising the real DuckDB source."""

    def __init__(self, *, deny: bool = False) -> None:
        """Create a guard that records manifest and post-compile authorization."""
        self._evaluator = object()
        self.deny = deny
        self.calls: list[object] = []

    async def authorize_source(self, ctx: PermissionContext, resources: object) -> None:
        """Authorize the supplied resources or deterministically deny them."""
        self.calls.append(resources)
        if self.deny:
            raise AuthorizationRequired("semantic_query", "denied")


def _context(user_id: str, program: str, roles: frozenset[str] = frozenset({"analyst"})) -> PermissionContext:
    """Build subjects with identical role and tenant claims but distinct programs."""
    return PermissionContext(
        session=UserSession(
            user_id=user_id,
            tenant_id="tenant-a",
            roles=roles,
            metadata={"programs": [program]},
        )
    )


def _prepare(models_dir: Path, warehouse: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Bind the fixture connection and widen the analyst usage grant."""
    monkeypatch.setattr(pbac.importlib.util, "find_spec", lambda _: object())
    monkeypatch.setenv("PARROT_SEMANTIC_CONN_SEMANTIC_TEST_DATABASE", str(warehouse))
    policy_path = models_dir / "orders.policy.yaml"
    policy_path.write_text(
        policy_path.read_text(encoding="utf-8").replace("usage: [sales.orders.region]", 'usage: "*"'),
        encoding="utf-8",
    )


def _toolkit(
    models_dir: Path,
    warehouse: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    guard: _EvaluatorGuard | None = None,
) -> SemanticLayerToolkit:
    """Configure a toolkit whose executor resolves to the real fixture database."""
    _prepare(models_dir, warehouse, monkeypatch)
    return SemanticLayerToolkit(models_dir=models_dir, dialect="duckdb", dataplane_guard=guard or _EvaluatorGuard())


def _manager(toolkit: SemanticLayerToolkit, **kwargs) -> DatasetManager:
    """Register the ``orders`` model as the ``sales`` dataset."""
    dm = DatasetManager(generate_guide=False)
    dm.add_semantic("sales", model="orders", toolkit=toolkit, **kwargs)
    return dm


@pytest.mark.asyncio
async def test_e2e_semantic_dataset_fetch(models_dir: Path, duckdb_warehouse: Path, monkeypatch) -> None:
    """add_semantic -> fetch_dataset with a dynamic query returns governed rows as a DataFrame."""
    dm = _manager(_toolkit(models_dir, duckdb_warehouse, monkeypatch))
    async with bind_semantic_context(_context("first", "eu")):
        response = await dm.fetch_dataset("sales", conditions=_Q)
        frame = dm._datasets["sales"]._df
    assert response.get("error") is None, response
    assert frame is not None
    assert frame.to_dict("records") == [{"region": "eu", "revenue": 12.5}]
    assert response["semantic"]["model"] == "orders"
    assert response["semantic"]["truncated"] is False


@pytest.mark.asyncio
async def test_add_semantic_from_models_dir(models_dir: Path, duckdb_warehouse: Path, monkeypatch) -> None:
    """models_dir + dialect builds the toolkit with the manager's own dataplane guard."""
    _prepare(models_dir, duckdb_warehouse, monkeypatch)
    guard = _EvaluatorGuard()
    dm = DatasetManager(generate_guide=False, dataplane_guard=guard)
    message = dm.add_semantic("sales", model="orders", models_dir=str(models_dir), dialect="duckdb")
    assert "sales" in message
    entry = dm._datasets["sales"]
    assert entry.source.toolkit._dialect == "duckdb"
    assert entry.description and entry.source.describe().startswith(entry.description)
    async with bind_semantic_context(_context("first", "eu")):
        response = await dm.fetch_dataset("sales", conditions=_Q)
    assert response.get("error") is None, response
    assert guard.calls, "the manager's dataplane guard must reach the built toolkit"


@pytest.mark.asyncio
async def test_e2e_semantic_dataset_rls_per_subject(models_dir: Path, duckdb_warehouse: Path, monkeypatch) -> None:
    """Two subjects on one entry: each reads only its own frame, never the other's."""
    dm = _manager(_toolkit(models_dir, duckdb_warehouse, monkeypatch))
    entry = dm._datasets["sales"]
    first, second = _context("first", "eu"), _context("second", "us")

    async with bind_semantic_context(first):
        await dm.fetch_dataset("sales", conditions=_Q)
        assert entry.loaded
    async with bind_semantic_context(second):
        assert not entry.loaded
        assert entry._df is None
        await dm.fetch_dataset("sales", conditions=_Q)
        assert entry._df.to_dict("records") == [{"region": "us", "revenue": 25.0}]
    async with bind_semantic_context(first):
        assert entry._df.to_dict("records") == [{"region": "eu", "revenue": 12.5}]
    async with bind_semantic_context(second):
        assert entry._df.to_dict("records") == [{"region": "us", "revenue": 25.0}]
    # No subject → nothing is visible.
    assert entry._df is None
    assert set(entry._frame_slots) == {subject_digest(first), subject_digest(second)}


@pytest.mark.asyncio
async def test_e2e_semantic_dataset_masking(models_dir: Path, duckdb_warehouse: Path, monkeypatch) -> None:
    """A masked column arrives masked for a non-exempt role and raw for the exempt one."""
    _prepare(models_dir, duckdb_warehouse, monkeypatch)
    policy_path = models_dir / "orders.policy.yaml"
    policy_path.write_text(
        policy_path.read_text(encoding="utf-8")
        + "masks:\n  sales.orders.region: {strategy: 'null', projection_roles: [admin], usage_roles: [analyst, admin]}\n",
        encoding="utf-8",
    )
    toolkit = SemanticLayerToolkit(models_dir=models_dir, dialect="duckdb", dataplane_guard=_EvaluatorGuard())
    dm = _manager(toolkit)
    async with bind_semantic_context(_context("analyst", "eu")):
        await dm.fetch_dataset("sales", conditions=_Q)
        masked = dm._datasets["sales"]._df
    async with bind_semantic_context(_context("admin", "eu", roles=frozenset({"admin"}))):
        await dm.fetch_dataset("sales", conditions=_Q)
        raw = dm._datasets["sales"]._df
    assert masked is not None and len(masked) == 1
    assert masked["region"].isna().all()
    assert raw is not None and raw["region"].tolist() == ["eu"]


@pytest.mark.asyncio
async def test_e2e_semantic_dataset_truncation(models_dir: Path, duckdb_warehouse: Path, monkeypatch) -> None:
    """A result capped at 100 rows reports truncation in attrs, response and a visible warning."""
    duckdb = pytest.importorskip("duckdb")
    connection = duckdb.connect(str(duckdb_warehouse))
    try:
        connection.execute(
            "INSERT INTO sales.orders SELECT 100 + i, 10, 'tenant-a', 'eu', "
            "TIMESTAMP '2000-01-01' + INTERVAL (i) MONTH, 1.0 FROM range(150) AS t(i)"
        )
    finally:
        connection.close()
    _prepare(models_dir, duckdb_warehouse, monkeypatch)
    policy_path = models_dir / "orders.policy.yaml"
    policy_path.write_text(
        policy_path.read_text(encoding="utf-8").replace(
            "limits: {default: 1000, max: 10000}", "limits: {default: 100, max: 100}"
        ),
        encoding="utf-8",
    )
    toolkit = SemanticLayerToolkit(models_dir=models_dir, dialect="duckdb", dataplane_guard=_EvaluatorGuard())
    dm = _manager(toolkit)
    query = {"metrics": ["revenue"], "time_dimensions": [{"name": "order_date", "grain": "month"}]}
    async with bind_semantic_context(_context("first", "eu")):
        response = await dm.fetch_dataset("sales", conditions=query)
        frame = dm._datasets["sales"]._df
    assert response.get("error") is None, response
    assert len(frame) == 100
    attrs = frame.attrs["semantic"]
    assert attrs["truncated"] is True and attrs["row_count"] == 100
    assert response["semantic"]["truncated"] is True
    assert response["semantic"]["audit_id"] == attrs["audit_id"]
    assert response["inline_complete"] is True
    assert response["complete"] is False
    assert any("TRUNCATED" in warning for warning in response["warnings"])


@pytest.mark.asyncio
async def test_e2e_semantic_dataset_audited(models_dir: Path, duckdb_warehouse: Path, monkeypatch) -> None:
    """Each fetch writes exactly one audit entry, matching the response audit id."""
    toolkit = _toolkit(models_dir, duckdb_warehouse, monkeypatch)
    dm = _manager(toolkit)
    before = len(toolkit._ledger.entries)
    async with bind_semantic_context(_context("first", "eu")):
        first = await dm.fetch_dataset("sales", conditions=_Q)
        assert len(toolkit._ledger.entries) == before + 1
        second = await dm.fetch_dataset("sales", conditions=_Q)
    assert len(toolkit._ledger.entries) == before + 2
    audited = [entry.entry_id for entry in toolkit._ledger.entries][-2:]
    assert audited == [first["semantic"]["audit_id"], second["semantic"]["audit_id"]]


@pytest.mark.asyncio
async def test_e2e_semantic_dataset_bridged_identity(models_dir: Path, duckdb_warehouse: Path, monkeypatch) -> None:
    """The tool path bridges ``_permission_context``; without one the fetch fails closed."""
    dm = _manager(_toolkit(models_dir, duckdb_warehouse, monkeypatch))
    # DatasetManager registers its tools under the "dataset_" prefix.
    tool = dm.get_tool("dataset_fetch_dataset")
    assert tool is not None

    result = await tool.execute(name="sales", conditions=_Q, _permission_context=_context("first", "eu"))
    payload = result.result
    assert payload.get("error") is None, payload
    assert payload["semantic"]["model"] == "orders"
    assert _pctx_var.get(None) is None
    token = _pctx_var.set(_context("first", "eu"))
    try:
        assert dm._datasets["sales"]._df.to_dict("records") == [{"region": "eu", "revenue": 12.5}]
    finally:
        _pctx_var.reset(token)

    denied = await tool.execute(name="sales", conditions=_Q)
    # The error payload (status/success/result/error) is lifted into the ToolResult itself.
    assert denied.success is False
    assert "permission context is required" in str(denied.error)


def test_add_semantic_argument_validation(models_dir: Path, duckdb_warehouse: Path, monkeypatch) -> None:
    """Exactly one of toolkit or models_dir+dialect is accepted."""
    toolkit = _toolkit(models_dir, duckdb_warehouse, monkeypatch)
    dm = DatasetManager(generate_guide=False)
    with pytest.raises(ValueError):
        dm.add_semantic("sales", model="orders")
    with pytest.raises(ValueError):
        dm.add_semantic("sales", model="orders", models_dir=models_dir)
    with pytest.raises(ValueError):
        dm.add_semantic("sales", model="orders", dialect="duckdb")
    with pytest.raises(ValueError):
        dm.add_semantic("sales", model="orders", toolkit=toolkit, models_dir=models_dir, dialect="duckdb")
    assert "sales" not in dm._datasets


def test_add_semantic_missing_distribution(monkeypatch: pytest.MonkeyPatch) -> None:
    """A missing ai-parrot-semantic distribution raises an ImportError naming it."""
    monkeypatch.setitem(sys.modules, "parrot.semantic.dataset_source", None)
    dm = DatasetManager(generate_guide=False)
    with pytest.raises(ImportError, match="ai-parrot-semantic"):
        dm.add_semantic("sales", model="orders", models_dir="/nowhere", dialect="duckdb")


class _SubjectGuard(_EvaluatorGuard):
    """Guard whose grant can be withdrawn from individual subjects while the test runs."""

    def __init__(self) -> None:
        super().__init__()
        self.revoked: set[str] = set()

    async def authorize_source(self, ctx: PermissionContext, resources: object) -> None:
        if ctx.user_id in self.revoked:
            raise AuthorizationRequired("semantic_query", "denied")
        await super().authorize_source(ctx, resources)


@contextlib.asynccontextmanager
async def _acting_as(context: PermissionContext):
    """Bind one subject on both the core and the semantic context, as a request does."""
    token = _pctx_var.set(context)
    try:
        # request_caller also discards a caller another test module left bound.
        with request_caller(context):
            async with bind_semantic_context(context):
                yield
    finally:
        _pctx_var.reset(token)


async def _declared_catalog(
    toolkit: SemanticLayerToolkit, *, table_extra: dict | None = None, slug_dependency: bool = False
) -> tuple[InMemoryCatalogStore, str]:
    """Publish the ``orders`` model in a catalog; return the store and the publication id."""
    store = InMemoryCatalogStore()
    ids: dict[str, str] = {}
    for index, table in enumerate(toolkit._models["orders"].schema.tables):
        payload = {"kind": "table", "name": f"t{index}", "table": table, "driver": "duckdb"}
        if slug_dependency and table == "sales.orders":
            payload = {"kind": "query_slug", "name": f"t{index}", "slug": "curated_orders"}
        entry = {"name": f"t{index}", "category": "c", "connection_env": "SEMANTIC_E2E_DSN", "payload": payload}
        ids[table] = (await store.save(CatalogEntry(**{**entry, **(table_extra or {})}))).entry_id
    publication = {"kind": "semantic_model", "model": "orders", "tables": ids}
    return store, (await store.save(CatalogEntry(name="sales", category="c", payload=publication))).entry_id


def _declarations(form: str, directory: Path) -> list:
    """Return the ``alias`` requirement as it arrives from datasets.yaml or from inline configuration."""
    if form == "inline":
        raw = [SemanticRequirement(kind="semantic", name="alias", catalog_ref="sales")]
    else:
        directory.mkdir(exist_ok=True)
        (directory / "datasets.yaml").write_text(
            "datasources:\n  - {kind: semantic, name: alias, catalog_ref: sales}\n", encoding="utf-8"
        )
        raw = load_agent_datasets_file(directory).datasources
    semantic, physical = ToolInterface._partition_semantic_datasources(list(raw))
    assert not physical
    return [requirement for _location, requirement in semantic]


def _agent_manager(store: InMemoryCatalogStore, toolkit: SemanticLayerToolkit, requirements: list) -> DatasetManager:
    """Build the shared agent manager: declarations are reserved there, never bound."""
    manager = DatasetManager(generate_guide=False, data_catalog=DataCatalog(store))
    manager.set_semantic_toolkit(toolkit, connections={toolkit._models["orders"].policy.connection: "SEMANTIC_E2E_DSN"})
    manager._reserve_semantic_datasets(requirements)
    return manager


def _capture_driver(toolkit: SemanticLayerToolkit, monkeypatch: pytest.MonkeyPatch) -> tuple[list[str], dict]:
    """Record the SQL reaching the driver; ``hold`` lets a test stop one call mid-flight."""
    calls: list[str] = []
    hold: dict = {}
    real_get_source = toolkit._executor.toolkit.get_source

    def get_source(driver: str):
        source = real_get_source(driver)
        if getattr(source, "_captured", False):
            return source
        source._captured = True
        real_query = source.query

        async def query(credentials, sql, *args, **kwargs):
            calls.append(sql)
            result = await real_query(credentials, sql, *args, **kwargs)
            if "release" in hold:
                hold["started"].set()
                await hold["release"].wait()
            return result

        source.query = query
        return source

    monkeypatch.setattr(toolkit._executor.toolkit, "get_source", get_source)
    return calls, hold


async def _rows(manager: DatasetManager) -> list[dict]:
    """Read the bound frame inside a validated operation, the only place it is readable."""
    async with manager._semantic_operation():
        return manager._datasets["alias"]._df.to_dict("records")


@pytest.mark.asyncio
async def test_semantic_catalog_access(
    models_dir: Path, duckdb_warehouse: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Exercise declaration through materialization, including a denied dependency and slug isolation."""
    user_objects = pytest.importorskip("parrot.handlers.user_objects")
    scope_module = pytest.importorskip("parrot.handlers.scope")
    from parrot.bots.data import PandasAgent

    masked_dir = tmp_path / "masked"
    shutil.copytree(models_dir, masked_dir)
    toolkit = _toolkit(models_dir, duckdb_warehouse, monkeypatch)
    monkeypatch.setenv("SEMANTIC_E2E_DSN", str(duckdb_warehouse))
    calls, _hold = _capture_driver(toolkit, monkeypatch)
    store, _publication = await _declared_catalog(toolkit)
    subjects = {"eu": (_context("first", "eu"), 12.5), "us": (_context("second", "us"), 25.0)}

    async def open_session(manager: DatasetManager, context: PermissionContext, mode: str) -> DatasetManager:
        if mode == "direct":
            return await PandasAgent._build_direct_mirror(None, manager)
        agent = SimpleNamespace(name="agent", _dataset_manager=manager)
        scope = scope_module.RequestScope(tenant="tenant-a", groups=frozenset(), user_id=context.user_id)
        return await user_objects.UserObjectsHandler()._configure_catalog_dataset_manager(
            {}, agent, "agent", None, manager.data_catalog, scope=scope, permission_context=context
        )

    for form, mode, snapshots in itertools.product(("file", "inline"), ("direct", "server"), (False, True)):
        case = f"{form}/{mode}/snapshots={snapshots}"
        shared = _agent_manager(store, toolkit, _declarations(form, tmp_path / "assets"))
        shared.dataset_cache_policy = DatasetCachePolicy(enabled=snapshots)
        for program, (context, revenue) in subjects.items():
            async with _acting_as(context):
                session = await open_session(shared, context, mode)
                before = len(calls)
                response = await session.fetch_dataset("alias", conditions=_Q)
                assert response.get("error") is None, (case, response)
                assert await _rows(session) == [{"region": program, "revenue": revenue}], case
                # The audit records exactly the statement the driver received, with the forced predicate.
                audited = toolkit._ledger.entries[-1]
                assert audited.entry_id == response["semantic"]["audit_id"], case
                assert calls[before:] == [audited.governed_sql], case
                other = "us" if program == "eu" else "eu"
                assert f"'{program}'" in calls[-1] and f"'{other}'" not in calls[-1], case
                assert session._datasets["alias"]._df is None, "rows stay unreadable outside an operation"
        assert not shared._semantic_bindings and "alias" not in shared._datasets, case

    first, second = subjects["eu"][0], subjects["us"][0]
    shared = _agent_manager(store, toolkit, _declarations("inline", tmp_path / "assets"))

    # A member the role is not granted (the join to customers) reaches no driver.
    async with _acting_as(first):
        session = await open_session(shared, first, "direct")
        before = len(calls)
        denied = await session.fetch_dataset("alias", conditions={"metrics": ["revenue"], "dimensions": ["email"]})
        assert denied.get("error_code") and len(calls) == before, denied
        assert "dim.customers" not in str(denied)
        # A bound result never leaves a handle behind.
        source = session._semantic_bindings["alias"]
        result = await toolkit._run_governed(
            SemanticQuery(model="orders", **_Q), execute=True, binding=source._binding
        )
        assert result.result_id is None
    async with _acting_as(second):
        session = await open_session(shared, second, "direct")
        assert (await session.fetch_dataset("alias", conditions=_Q)).get("error") is None

    # Truncation is reported: a subject who may read both regions, limited to one row.
    both = PermissionContext(
        session=UserSession(
            user_id="both", tenant_id="tenant-a", roles=frozenset({"analyst"}), metadata={"programs": ["eu", "us"]}
        )
    )
    # Two programs mean two tenants: without a grant pinning one, the alias is not bound.
    async with _acting_as(both):
        session = await open_session(shared, both, "direct")
        assert not session._semantic_bindings and "alias" not in session._datasets
    pinned = _agent_manager(store, toolkit, _declarations("inline", tmp_path / "assets"))
    pinned.data_catalog = DataCatalog(store, grant=CatalogGrant(tenant="eu"))
    async with _acting_as(both):
        session = await open_session(pinned, both, "direct")
        limited = await session.fetch_dataset("alias", conditions={**_Q, "limit": 1})
        assert limited["semantic"]["truncated"] is True, limited
        assert len(await _rows(session)) == 1

    # A shared (tenant-keyed) table cannot be aggregated safely: denied before any driver call.
    shared_store, _ = await _declared_catalog(toolkit, table_extra={"tenant_key": "tenant_id"})
    guarded = _agent_manager(shared_store, toolkit, _declarations("inline", tmp_path / "assets"))
    async with _acting_as(first):
        session = await open_session(guarded, first, "direct")
        assert "alias" in session._semantic_bindings
        before = len(calls)
        unsafe = await session.fetch_dataset("alias", conditions=_Q)
        assert unsafe.get("error_code") == "dataset_unavailable" and len(calls) == before, unsafe
        assert "tenant_id" not in str(unsafe) and "sales.orders" not in str(unsafe)

    # A curated slug cannot stand in for a physical dependency: the alias is not even listed.
    slug_store, _ = await _declared_catalog(toolkit, slug_dependency=True)
    slugged = _agent_manager(slug_store, toolkit, _declarations("inline", tmp_path / "assets"))
    async with _acting_as(first):
        before = len(calls)
        session = await open_session(slugged, first, "direct")
        assert not session._semantic_bindings and "alias" not in session._datasets
        assert len(calls) == before

    # Masks apply to the declared path too.
    policy_path = masked_dir / "orders.policy.yaml"
    policy_path.write_text(
        policy_path.read_text(encoding="utf-8").replace("usage: [sales.orders.region]", 'usage: "*"')
        + "masks:\n  sales.orders.region: {strategy: 'null', projection_roles: [admin], usage_roles: [analyst, admin]}\n",
        encoding="utf-8",
    )
    masked = SemanticLayerToolkit(models_dir=masked_dir, dialect="duckdb", dataplane_guard=_EvaluatorGuard())
    masked_store, _ = await _declared_catalog(masked)
    hidden = _agent_manager(masked_store, masked, _declarations("inline", tmp_path / "assets"))
    async with _acting_as(first):
        session = await open_session(hidden, first, "direct")
        assert (await session.fetch_dataset("alias", conditions=_Q)).get("error") is None
        assert [row["region"] for row in await _rows(session)] == [None]


@pytest.mark.asyncio
async def test_semantic_catalog_revocation(
    models_dir: Path, duckdb_warehouse: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Race revocation against fetch and worker reads. Assert no stale output or cross-subject eviction."""
    from parrot.bots.data import PandasAgent
    from parrot.tools.pythonpandas import PythonPandasTool

    # Built before _toolkit patches importlib, each with its own private worker.
    repls = {"first": PythonPandasTool(), "second": PythonPandasTool()}
    guard = _SubjectGuard()
    toolkit = _toolkit(models_dir, duckdb_warehouse, monkeypatch, guard=guard)
    monkeypatch.setenv("SEMANTIC_E2E_DSN", str(duckdb_warehouse))
    _calls, hold = _capture_driver(toolkit, monkeypatch)
    store, publication = await _declared_catalog(toolkit)
    shared = _agent_manager(store, toolkit, _declarations("inline", tmp_path / "assets"))
    contexts = {"first": _context("first", "eu"), "second": _context("second", "us")}
    values = {"first": "12.500", "second": "25.000"}
    sessions: dict[str, DatasetManager] = {}

    async def run(user: str, code: str) -> str:
        async with _acting_as(contexts[user]):
            return str(await repls[user]._execute(code))

    for user, context in contexts.items():
        async with _acting_as(context):
            sessions[user] = await PandasAgent._build_direct_mirror(None, shared)
            repls[user]._dataset_manager = sessions[user]
            assert (await sessions[user].fetch_dataset("alias", conditions=_Q)).get("error") is None
        assert values[user] in await run(user, "copy = alias.copy()\nprint(copy.to_dict('records'))")

    # Withdraw one subject's grant: its alias and its worker copy disappear, the other is untouched.
    guard.revoked.add("first")
    for name in ("copy", "alias"):
        assert values["first"] not in await run("first", f"print({name}.to_dict('records'))")
        assert values["second"] in await run("second", f"print({name}.to_dict('records'))")
    guard.revoked.clear()
    async with _acting_as(contexts["first"]):
        await sessions["first"]._bind_semantic_datasets(current_caller())
        assert (await sessions["first"].fetch_dataset("alias", conditions=_Q)).get("error") is None

    # A failing worker reset discards the output and drops the unusable worker.
    repl, manager = repls["second"], sessions["second"]
    manager._semantic_worker_dirty = True
    with monkeypatch.context() as patch:

        def broken() -> None:
            raise RuntimeError("reset failed")

        patch.setattr(repl, "reset_environment", broken)
        output = await run("second", "print(1234567)")
    assert "semantic worker reset failed" in output and "1234567" not in output
    assert repl._worker_pool is None

    # Revoke the publication while a result is pending at the driver.
    hold["started"], hold["release"] = asyncio.Event(), asyncio.Event()

    async def fetch_first() -> dict:
        async with _acting_as(contexts["first"]):
            return await sessions["first"].fetch_dataset("alias", conditions=_Q)

    pending = asyncio.create_task(fetch_first())
    await asyncio.wait_for(hold["started"].wait(), timeout=30)
    await store.delete(publication)
    hold.pop("release").set()
    delayed = await pending
    assert delayed.get("error_code") == "dataset_unavailable", delayed
    assert values["first"] not in str(delayed)
    for user in contexts:
        for name in ("copy", "alias"):
            assert values[user] not in await run(user, f"print({name}.to_dict('records'))")


@pytest.mark.asyncio
@pytest.mark.parametrize("removal", ["evict", "remove", "toolkit"])
async def test_semantic_catalog_rows_leave_worker_after_removal(
    removal: str, models_dir: Path, duckdb_warehouse: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Rows copied into the worker disappear however the alias was released before revocation."""
    from parrot.bots.data import PandasAgent
    from parrot.tools.pythonpandas import PythonPandasTool

    repl = PythonPandasTool()
    toolkit = _toolkit(models_dir, duckdb_warehouse, monkeypatch)
    monkeypatch.setenv("SEMANTIC_E2E_DSN", str(duckdb_warehouse))
    store, publication = await _declared_catalog(toolkit)
    shared = _agent_manager(store, toolkit, _declarations("inline", tmp_path / "assets"))
    context = _context("first", "eu")
    async with _acting_as(context):
        session = await PandasAgent._build_direct_mirror(None, shared)
        repl._dataset_manager = session
        assert (await session.fetch_dataset("alias", conditions=_Q)).get("error") is None
        assert "12.500" in str(await repl._execute("print(alias.to_dict('records'))"))
        if removal == "evict":
            await session.evict_dataset("alias")
        elif removal == "remove":
            await session.remove_dataset("alias")
        else:
            connections = {toolkit._models["orders"].policy.connection: "SEMANTIC_E2E_DSN"}
            session.set_semantic_toolkit(_toolkit(models_dir, duckdb_warehouse, monkeypatch), connections=connections)
        await store.delete(publication)
        await session._bind_semantic_datasets(current_caller())
        assert "12.500" not in str(await repl._execute("print(alias.to_dict('records'))"))
        assert "alias" not in await session.list_available()


@pytest.mark.asyncio
async def test_semantic_catalog_slower_fetch_never_overwrites_newer(
    models_dir: Path, duckdb_warehouse: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A fetch that finishes after a later one is refused and leaves the newer rows in place."""
    from parrot.bots.data import PandasAgent

    toolkit = _toolkit(models_dir, duckdb_warehouse, monkeypatch)
    monkeypatch.setenv("SEMANTIC_E2E_DSN", str(duckdb_warehouse))
    _calls, hold = _capture_driver(toolkit, monkeypatch)
    store, _publication = await _declared_catalog(toolkit)
    shared = _agent_manager(store, toolkit, _declarations("inline", tmp_path / "assets"))
    async with _acting_as(_context("first", "eu")):
        session = await PandasAgent._build_direct_mirror(None, shared)
        hold["started"], hold["release"] = asyncio.Event(), asyncio.Event()
        older = asyncio.create_task(session.fetch_dataset("alias", conditions={"metrics": ["revenue"]}))
        await asyncio.wait_for(hold["started"].wait(), timeout=30)
        release = hold.pop("release")
        assert (await session.fetch_dataset("alias", conditions=_Q)).get("error") is None
        release.set()
        assert (await older).get("error_code") == "dataset_unavailable"
        assert await _rows(session) == [{"region": "eu", "revenue": 12.5}]


@pytest.mark.asyncio
async def test_semantic_catalog_connection_value_change_drops_rows(
    models_dir: Path, duckdb_warehouse: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Rows loaded from one target stop being readable once the variable points somewhere else."""
    from parrot.bots.data import PandasAgent

    toolkit = _toolkit(models_dir, duckdb_warehouse, monkeypatch)
    monkeypatch.setenv("SEMANTIC_E2E_DSN", str(duckdb_warehouse))
    store, _publication = await _declared_catalog(toolkit)
    shared = _agent_manager(store, toolkit, _declarations("inline", tmp_path / "assets"))
    async with _acting_as(_context("first", "eu")):
        session = await PandasAgent._build_direct_mirror(None, shared)
        assert (await session.fetch_dataset("alias", conditions=_Q)).get("error") is None
        assert await _rows(session)
        monkeypatch.setenv("SEMANTIC_E2E_DSN", str(tmp_path / "other.duckdb"))
        async with session._semantic_operation():
            assert session._datasets["alias"]._df is None


@pytest.mark.asyncio
async def test_semantic_catalog_denied_alias_is_dropped_and_repl_stays_usable(
    models_dir: Path, duckdb_warehouse: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """After a policy revocation the alias is not listed and unrelated code still runs."""
    from parrot.bots.data import PandasAgent
    from parrot.tools.pythonpandas import PythonPandasTool

    repl = PythonPandasTool()
    guard = _SubjectGuard()
    toolkit = _toolkit(models_dir, duckdb_warehouse, monkeypatch, guard=guard)
    monkeypatch.setenv("SEMANTIC_E2E_DSN", str(duckdb_warehouse))
    store, _publication = await _declared_catalog(toolkit)
    shared = _agent_manager(store, toolkit, _declarations("inline", tmp_path / "assets"))
    async with _acting_as(_context("first", "eu")):
        session = await PandasAgent._build_direct_mirror(None, shared)
        repl._dataset_manager = session
        assert (await session.fetch_dataset("alias", conditions=_Q)).get("error") is None
        assert "12.500" in str(await repl._execute("print(alias.to_dict('records'))"))
        guard.revoked.add("first")
        await repl._execute("print(1)")  # the call that observes the revocation
        assert "alias" not in await session.list_available()
        assert "4242" in str(await repl._execute("print(4200 + 42)"))


@pytest.mark.asyncio
async def test_semantic_worker_calls_are_serialised(monkeypatch: pytest.MonkeyPatch) -> None:
    """Concurrent REPL calls on one tool never run inside the shared worker at the same time."""
    from parrot.tools.pythonpandas import PythonPandasTool

    repl = PythonPandasTool()
    repl._dataset_manager = DatasetManager()
    running: list[int] = [0, 0]  # current, peak

    async def fake(self, code: str, debug: bool = False, **kwargs) -> str:
        running[0] += 1
        running[1] = max(running)
        await asyncio.sleep(0.02)
        running[0] -= 1
        return code

    monkeypatch.setattr(PythonPandasTool.__mro__[1], "_execute", fake)
    assert await asyncio.gather(repl._execute_semantic("a", False), repl._execute_semantic("b", False)) == ["a", "b"]
    assert running[1] == 1


@pytest.mark.asyncio
async def test_direct_call_without_semantic_requirements_keeps_the_agent_manager() -> None:
    """A catalog agent with no requirements and no snapshots gets no per-call mirror."""
    from parrot.bots.data import PandasAgent

    built: list[DatasetManager] = []

    async def build(own: DatasetManager) -> DatasetManager:
        built.append(own)
        raise AssertionError("no mirror expected")

    agent = SimpleNamespace(
        _agent_dataset_manager=DatasetManager(),
        _effective_cache_policy=lambda: None,
        _bound_session_dataset_manager=lambda: None,
        _own_data_catalog=object,
        _build_direct_mirror=build,
    )
    async with PandasAgent._catalog_snapshot_operation(agent):
        pass
    assert not built


def test_semantic_requirement_rejects_timezone_default() -> None:
    """``timezone`` is not a query field, so it is refused at configuration instead of disabling the alias."""
    from parrot.tools.dataset_manager.config import SemanticRequirement

    with pytest.raises(ValueError, match="timezone"):
        SemanticRequirement(
            kind="semantic", name="alias", catalog_ref="ref", default_query={"metrics": ["x"], "timezone": "UTC"}
        )


@pytest.mark.asyncio
async def test_semantic_drop_during_worker_reset_stays_dirty(monkeypatch: pytest.MonkeyPatch) -> None:
    """A drop that lands while the worker is being reset is not cleared by that reset."""
    from parrot.tools.pythonpandas import PythonPandasTool

    repl, manager = PythonPandasTool(), DatasetManager()
    repl._dataset_manager = manager
    manager._semantic_worker_dirty = True

    async def reset_with_drop() -> bool:
        manager._semantic_worker_dirty = True  # a dataset tool drops an alias mid-reset
        return True

    async def fake(self, code: str, debug: bool = False, **kwargs) -> str:
        return code

    monkeypatch.setattr(repl, "_reset_semantic_worker", reset_with_drop)
    monkeypatch.setattr(PythonPandasTool.__mro__[1], "_execute", fake)
    await repl._execute_semantic("a", False)
    assert manager._semantic_worker_dirty


@pytest.mark.asyncio
async def test_semantic_catalog_evicted_rows_leave_worker_on_retarget(
    models_dir: Path, duckdb_warehouse: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Evicted rows still held by the worker disappear once the connection value changes."""
    from parrot.bots.data import PandasAgent
    from parrot.tools.pythonpandas import PythonPandasTool

    repl = PythonPandasTool()
    toolkit = _toolkit(models_dir, duckdb_warehouse, monkeypatch)
    monkeypatch.setenv("SEMANTIC_E2E_DSN", str(duckdb_warehouse))
    store, _publication = await _declared_catalog(toolkit)
    shared = _agent_manager(store, toolkit, _declarations("inline", tmp_path / "assets"))
    async with _acting_as(_context("first", "eu")):
        session = await PandasAgent._build_direct_mirror(None, shared)
        repl._dataset_manager = session
        assert (await session.fetch_dataset("alias", conditions=_Q)).get("error") is None
        assert "12.500" in str(await repl._execute("print(alias.to_dict('records'))"))
        await session.evict_dataset("alias")
        monkeypatch.setenv("SEMANTIC_E2E_DSN", str(tmp_path / "other.duckdb"))
        await repl._execute("print(1)")  # the call that observes the change
        assert "12.500" not in str(await repl._execute("print(alias.to_dict('records'))"))


@pytest.mark.asyncio
async def test_semantic_catalog_rejected_fetch_keeps_the_one_in_flight(
    models_dir: Path, duckdb_warehouse: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An invalid query does not supersede a valid fetch that is waiting on the driver."""
    from parrot.bots.data import PandasAgent

    toolkit = _toolkit(models_dir, duckdb_warehouse, monkeypatch)
    monkeypatch.setenv("SEMANTIC_E2E_DSN", str(duckdb_warehouse))
    _calls, hold = _capture_driver(toolkit, monkeypatch)
    store, _publication = await _declared_catalog(toolkit)
    shared = _agent_manager(store, toolkit, _declarations("inline", tmp_path / "assets"))
    async with _acting_as(_context("first", "eu")):
        session = await PandasAgent._build_direct_mirror(None, shared)
        hold["started"], hold["release"] = asyncio.Event(), asyncio.Event()
        valid = asyncio.create_task(session.fetch_dataset("alias", conditions=_Q))
        await asyncio.wait_for(hold["started"].wait(), timeout=30)
        rejected = await session.fetch_dataset("alias", conditions={"model": "x"})
        assert rejected.get("error_code") == "invalid_semantic_query"
        hold.pop("release").set()
        assert (await valid).get("error") is None


@pytest.mark.asyncio
async def test_semantic_drop_during_reset_after_execution_stays_dirty(monkeypatch: pytest.MonkeyPatch) -> None:
    """The reset that follows a discarded output does not clear a drop that lands while it runs."""
    from parrot.tools.pythonpandas import PythonPandasTool

    repl, manager = PythonPandasTool(), DatasetManager()
    repl._dataset_manager = manager

    async def reset_with_drop() -> bool:
        manager._semantic_worker_dirty = True  # a dataset tool drops an alias mid-reset
        return True

    async def fake(self, code: str, debug: bool = False, **kwargs) -> str:
        manager._semantic_worker_dirty = True  # revoked while the code runs
        return code

    monkeypatch.setattr(repl, "_reset_semantic_worker", reset_with_drop)
    monkeypatch.setattr(PythonPandasTool.__mro__[1], "_execute", fake)
    result = await repl._execute_semantic("a", False)
    assert result["status"] == "error"
    assert manager._semantic_worker_dirty


@pytest.mark.asyncio
async def test_semantic_catalog_rows_leave_worker_when_subject_attributes_change(
    models_dir: Path, duckdb_warehouse: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The same user under another program cannot read the rows left by the previous one."""
    from parrot.bots.data import PandasAgent
    from parrot.tools.pythonpandas import PythonPandasTool

    repl = PythonPandasTool()
    toolkit = _toolkit(models_dir, duckdb_warehouse, monkeypatch)
    monkeypatch.setenv("SEMANTIC_E2E_DSN", str(duckdb_warehouse))
    store, _publication = await _declared_catalog(toolkit)
    shared = _agent_manager(store, toolkit, _declarations("inline", tmp_path / "assets"))
    async with _acting_as(_context("first", "eu")):
        session = await PandasAgent._build_direct_mirror(None, shared)
        repl._dataset_manager = session
        assert (await session.fetch_dataset("alias", conditions=_Q)).get("error") is None
        assert "12.500" in str(await repl._execute("print(alias.to_dict('records'))"))
    async with _acting_as(_context("first", "us")):
        await repl._execute("print(1)")  # the call that observes the change
        assert "12.500" not in str(await repl._execute("print(alias.to_dict('records'))"))
