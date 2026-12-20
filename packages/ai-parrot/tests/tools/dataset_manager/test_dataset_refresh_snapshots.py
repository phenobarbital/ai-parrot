"""Operation pin and PandasAgent adoption regressions for FEAT-1027."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime, timezone
from typing import Any

import pandas as pd
import pytest

import inspect

from parrot.bots.agent import BasicAgent
from parrot.bots.base import BaseBot
from parrot.bots.data import PandasAgent, _agent_refresh_operation
from parrot.tools.dataset_manager.tool import _refresh_snapshot_holder
from parrot.clients.base import AbstractClient
from parrot.models import AIMessage, CompletionUsage
from parrot.tools.dataset_manager import DatasetEntry, DatasetManager
from parrot.tools.pythonpandas import PythonPandasTool
from parrot.tools.dataset_manager.refresh import (
    DatasetRefreshConfig,
    DatasetRefreshError,
    DatasetRefreshService,
)


@pytest.fixture(autouse=True)
def _writable_static_dir(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep PandasAgent report directories inside the test's own temporary tree."""
    monkeypatch.setattr("parrot.bots.data.STATIC_DIR", tmp_path)
    monkeypatch.setattr("parrot.tools.abstract.STATIC_DIR", tmp_path)


class _Pool:
    """Minimal binary Redis connection-pool shape accepted by the service."""

    connection_kwargs: dict[str, Any] = {}


class _Redis:
    """Constructor-only Redis double; service I/O is replaced by deterministic methods."""

    connection_pool = _Pool()


class _Snapshot:
    """Private snapshot shape consumed by DatasetEntry getters."""

    def __init__(self, version: str, frame: pd.DataFrame) -> None:
        """Store one immutable version and its derived metadata."""
        self.identity = "orders"
        self.version = version
        self.frame = frame
        self.column_types = DatasetManager.categorize_columns(frame)
        self.last_success_at = datetime(2026, 12, 15, tzinfo=timezone.utc)


class _Binding:
    """Private binding shape attached to a refresh-managed entry."""

    def __init__(self, service: DatasetRefreshService) -> None:
        """Attach the service and a fixed trusted refresh recipe."""
        self.service = service
        self.identity = "orders"
        self.config = DatasetRefreshConfig.model_validate({"recipe": {"scope_id": "test", "source_revision": "1"}})


class _Harness:
    """Deterministic process-snapshot harness without Redis or CPU workers."""

    def __init__(self) -> None:
        """Build one bound manager and replace external service operations."""
        self.service = DatasetRefreshService(_Redis(), namespace="snapshot-tests")  # type: ignore[arg-type]
        self.manager = DatasetManager(generate_guide=False)
        self.manager.add_dataframe("orders", self.frame(1))
        self.entry: DatasetEntry = self.manager._datasets["orders"]
        self.binding = _Binding(self.service)
        self.entry._refresh_binding = self.binding
        self.adopt_calls = 0
        self.refresh_calls = 0
        self.next_snapshot: _Snapshot | None = None
        self.publish("generation:1", self.frame(1))

        async def adopt(manager: DatasetManager) -> list[str]:
            """Record one operation-boundary adoption."""
            self.adopt_calls += 1
            return []

        async def refresh(manager: DatasetManager, name: str) -> Any:
            """Install the queued complete snapshot as an explicit refresh."""
            self.refresh_calls += 1
            assert manager is self.manager
            assert name == "orders"
            assert self.next_snapshot is not None
            self.service._snapshots[self.binding.identity] = self.next_snapshot
            return await binding_status(self.binding)

        async def binding_status(binding: _Binding) -> Any:
            """Describe the newest process snapshot as the remote status."""
            return self.service.local_snapshot_status(binding, self.service._snapshots.get(binding.identity))

        self.service.adopt = adopt  # type: ignore[method-assign]
        self.service.refresh = refresh  # type: ignore[method-assign]
        self.service.binding_status = binding_status  # type: ignore[method-assign]

    @staticmethod
    def frame(value: int) -> pd.DataFrame:
        """Build a one-row frame whose identity and value are both observable."""
        return pd.DataFrame({"order_id": [value], "region": ["EU"]})

    def publish(self, version: str, frame: pd.DataFrame) -> _Snapshot:
        """Replace the process snapshot as a background publication would."""
        snapshot = _Snapshot(version, frame)
        self.service._snapshots[self.binding.identity] = snapshot
        return snapshot

    def queue_refresh(self, version: str, value: int) -> _Snapshot:
        """Set the complete snapshot installed by the next explicit refresh."""
        self.next_snapshot = _Snapshot(version, self.frame(value))
        return self.next_snapshot


class TestRefreshSnapshotScopes:
    """Independent operations stay pinned while a child task refreshes one."""

    @pytest.mark.asyncio
    async def test_child_refresh_advances_only_its_holder(self) -> None:
        """Child publication changes the parent operation but not another active one."""
        harness = _Harness()
        harness.manager._refresh_seen_versions["orders"] = "generation:1"
        first_ready = asyncio.Event()
        second_ready = asyncio.Event()
        refreshed = asyncio.Event()
        release = asyncio.Event()
        harness.queue_refresh("generation:2", 2)

        async def refreshing_operation() -> tuple[pd.DataFrame, pd.DataFrame, str]:
            """Refresh from a child task and observe the shared mutable holder."""
            async with harness.manager.refresh_snapshot_scope():
                before = harness.entry._df
                first_ready.set()
                await second_ready.wait()
                result = await asyncio.create_task(harness.manager.fetch_dataset("orders", force_refresh=True))
                after = harness.entry._df
                refreshed.set()
                await release.wait()
                assert before is not None and after is not None
                return before, after, result["refresh"]["version"]

        async def stable_operation() -> tuple[pd.DataFrame, pd.DataFrame, str]:
            """Keep the independently captured holder on its original frame."""
            await first_ready.wait()
            async with harness.manager.refresh_snapshot_scope():
                before = harness.entry._df
                second_ready.set()
                await refreshed.wait()
                after = harness.entry._df
                metadata = await harness.manager.get_metadata("orders")
                release.set()
                assert before is not None and after is not None
                return before, after, metadata["refresh"]["latest_version"]

        refreshed_result, stable_result = await asyncio.gather(refreshing_operation(), stable_operation())

        first_before, first_after, served_version = refreshed_result
        second_before, second_after, latest_version = stable_result
        assert first_before is second_before
        assert first_after is harness.next_snapshot.frame
        assert first_after is not first_before
        assert second_after is second_before
        assert served_version == "generation:2"
        assert latest_version == "generation:2"
        assert harness.refresh_calls == 1

    @pytest.mark.asyncio
    async def test_nested_scope_reuses_pin_and_unscoped_reads_adopt(self) -> None:
        """Nested calls share one holder, while a later one-call read sees the newest snapshot."""
        harness = _Harness()
        first = harness.entry._df

        async with harness.manager.refresh_snapshot_scope():
            assert harness.entry._df is first
            harness.publish("generation:2", harness.frame(2))
            async with harness.manager.refresh_snapshot_scope():
                assert harness.entry._df is first
            assert harness.adopt_calls == 1
            # Public status access reports the pinned local version, not the newest publication.
            pinned = harness.entry._refresh_local_status()
            assert pinned is not None
            assert pinned.version == "generation:1"
            assert pinned.last_success_at == datetime(2026, 12, 15, tzinfo=timezone.utc)
            # The public read-only iterator exposes the binding without private state.
            bound = list(harness.manager.iter_bound_entries())
            assert [name for name, _entry, _binding in bound] == ["orders"]
            assert bound[0][1] is harness.entry
            assert bound[0][2] is harness.binding
            # A remote failure preserves the local fallback with the error overlaid.
            original_remote = harness.service.binding_status

            async def failing_remote(binding: _Binding) -> Any:
                """Simulate a shared-store failure for one status read."""
                raise DatasetRefreshError("refresh_unavailable", "dataset refresh store is unavailable")

            harness.service.binding_status = failing_remote  # type: ignore[method-assign]
            degraded = await harness.manager._refresh_status(harness.entry)
            harness.service.binding_status = original_remote  # type: ignore[method-assign]
            assert degraded is not None
            assert degraded.version == "generation:1"
            assert degraded.activity == "error"
            assert degraded.error_code == "refresh_unavailable"

        metadata = await harness.manager.get_metadata("orders", include_samples=True)

        assert metadata["sample_rows"] == [{"order_id": 2, "region": "EU"}]
        assert metadata["refresh"]["version"] == "generation:2"
        assert harness.adopt_calls == 2

    @pytest.mark.asyncio
    async def test_overlapping_scopes_keep_their_own_pinned_status(self) -> None:
        """Two overlapping operations each report the local version they pinned."""
        harness = _Harness()
        first_ready = asyncio.Event()
        release = asyncio.Event()
        observed: list[str | None] = []

        async def older_operation() -> None:
            """Pin generation:1 and observe it while a newer version is published."""
            async with harness.manager.refresh_snapshot_scope():
                first_ready.set()
                await release.wait()
                status = harness.entry._refresh_local_status()
                observed.append(None if status is None else status.version)

        async def newer_operation() -> None:
            """Adopt generation:2 in its own scope and observe it."""
            await first_ready.wait()
            harness.publish("generation:2", harness.frame(2))
            async with harness.manager.refresh_snapshot_scope():
                status = harness.entry._refresh_local_status()
                observed.append(None if status is None else status.version)
                release.set()

        await asyncio.gather(older_operation(), newer_operation())

        assert observed == ["generation:2", "generation:1"]

    @pytest.mark.asyncio
    async def test_error_and_cancellation_release_the_pin(self) -> None:
        """Every exceptional exit resets the ContextVar before the next operation."""
        harness = _Harness()
        first = harness.entry._df

        with pytest.raises(RuntimeError, match="scope failed"):
            async with harness.manager.refresh_snapshot_scope():
                assert harness.entry._df is first
                raise RuntimeError("scope failed")

        second = harness.publish("generation:2", harness.frame(2))
        entered = asyncio.Event()

        async def canceled_operation() -> None:
            """Hold a pin until cancellation exercises context-manager cleanup."""
            async with harness.manager.refresh_snapshot_scope():
                assert harness.entry._df is second.frame
                entered.set()
                await asyncio.Event().wait()

        task = asyncio.create_task(canceled_operation())
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        third = harness.publish("generation:3", harness.frame(3))
        async with harness.manager.refresh_snapshot_scope():
            assert harness.entry._df is third.frame

    @pytest.mark.asyncio
    async def test_new_version_invalidates_and_sync_failure_escapes(self) -> None:
        """Adoption clears dependent caches, preserves user frames and reports synchronization failure."""
        harness = _Harness()
        harness.manager._refresh_seen_versions["orders"] = "generation:1"
        harness.manager.add_dataframe("analysis", pd.DataFrame({"value": [99]}))
        analysis = harness.manager._datasets["analysis"]._df
        harness.manager._filter_values_cache["region"] = ["EU"]
        invalidated: list[str] = []
        original_evict = harness.manager._evict_composites_of

        def record_evict(name: str) -> None:
            """Record and perform the existing transitive composite invalidation."""
            invalidated.append(name)
            original_evict(name)

        harness.manager._evict_composites_of = record_evict  # type: ignore[method-assign]
        refreshed = harness.queue_refresh("generation:2", 2)
        async with harness.manager.refresh_snapshot_scope():
            result = await harness.manager.fetch_dataset("orders", force_refresh=True)
            assert harness.entry._df is refreshed.frame

        assert result["refresh"]["version"] == "generation:2"
        assert invalidated == ["orders"]
        assert harness.manager._filter_values_cache == {}
        assert harness.manager._datasets["analysis"]._df is analysis

        harness.queue_refresh("generation:3", 3)

        def fail_invalidation(name: str) -> None:
            """Inject a derived-state failure that must escape the fetch call."""
            raise ValueError(f"cannot invalidate {name}")

        harness.manager._evict_composites_of = fail_invalidation  # type: ignore[method-assign]
        async with harness.manager.refresh_snapshot_scope():
            pinned = harness.entry._df
            with pytest.raises(ValueError, match="cannot invalidate orders"):
                await harness.manager.fetch_dataset("orders", force_refresh=True)
            assert harness.entry._df is pinned

        harness.manager._evict_composites_of = original_evict  # type: ignore[method-assign]
        async with harness.manager.refresh_snapshot_scope():
            assert harness.entry._df is harness.next_snapshot.frame
            harness.queue_refresh("generation:4", 4)

            def fail_sync() -> None:
                """Inject a consumer synchronization failure after invalidation."""
                raise RuntimeError("repl unavailable")

            harness.manager.set_on_change(fail_sync)
            pinned = harness.entry._df
            with pytest.raises(RuntimeError, match="could not synchronize"):
                await harness.manager.fetch_dataset("orders", force_refresh=True)
            assert harness.entry._df is pinned

    def test_snapshot_scope_is_never_an_llm_tool(self) -> None:
        """Neither ordinary nor admin exposure restores the operation context manager."""
        for manager in (
            DatasetManager(generate_guide=False),
            DatasetManager(generate_guide=False, expose_admin_tools=True),
        ):
            assert "dataset_refresh_snapshot_scope" not in {tool.name for tool in manager.get_tools()}


class _GateClient(AbstractClient):
    """Offline LLM client whose ``ask`` runs a test-supplied coroutine, so tests control overlap."""

    client_type = "refresh-gate"
    supported_models = ["stub"]

    def __init__(self, on_ask: Callable[[], Awaitable[None]]) -> None:
        """Store the coroutine factory run for every provider request."""
        super().__init__(model="stub")
        self.on_ask = on_ask

    async def get_client(self) -> "_GateClient":
        """Return this in-memory client."""
        return self

    async def _ensure_client(self, *args: Any, **kwargs: Any) -> "_GateClient":
        """Avoid building a provider SDK client."""
        return self

    async def ask(self, prompt: str, **kwargs: Any) -> AIMessage:
        """Run the scripted behaviour and return a canned message."""
        await self.on_ask()
        return AIMessage(
            input=prompt,
            output="ok",
            response="ok",
            model="stub",
            provider="refresh-gate",
            usage=CompletionUsage(),
        )

    async def ask_stream(self, prompt: str, **kwargs: Any) -> AsyncIterator[str]:
        """Satisfy the abstract streaming contract."""
        yield "ok"

    async def invoke(self, prompt: str, **kwargs: Any) -> Any:
        """Satisfy the abstract contract."""
        raise NotImplementedError

    async def resume(self, session_id: str, user_input: str, state: dict[str, Any]) -> Any:
        """Satisfy the abstract contract."""
        raise NotImplementedError


def _make_agent(harness: _Harness, on_ask: Callable[[], Awaitable[None]]) -> PandasAgent:
    """Build an in-process PandasAgent consuming the harness manager with a scripted client."""
    agent = PandasAgent(
        name="RefreshAgent",
        df=_Harness.frame(0),
        generate_eda=False,
        python_repl_execution_mode="inprocess",
    )
    agent._llm = _GateClient(on_ask)
    agent.attach_dm(harness.manager)
    harness.manager._refresh_seen_versions["orders"] = "generation:1"
    return agent


def _repl_value(agent: PandasAgent) -> int:
    """Return the order id the shared REPL currently serves for ``orders``."""
    tool = agent._get_python_pandas_tool()
    assert tool is not None
    return int(tool.dataframes["orders"]["order_id"].iloc[0])


async def _ask(agent: PandasAgent) -> AIMessage:
    """Run one bounded non-streaming ask without history or tools."""
    return await asyncio.wait_for(
        agent.ask("how many orders?", use_conversation_history=False, use_tools=False, return_structured=False),
        timeout=10,
    )


class TestRefreshAgentAsk:
    """Non-streaming consumer adoption and standalone overlap."""

    @pytest.mark.asyncio
    async def test_overlapping_standalone_calls_reuse_versions_without_waiting(self) -> None:
        """Both analyses run while idle-only adoption protects their shared REPL."""
        harness = _Harness()
        first_in = asyncio.Event()
        release_first = asyncio.Event()
        seen: list[int] = []
        calls = 0

        async def on_ask() -> None:
            """Block the first call; record what every call sees in the shared REPL."""
            nonlocal calls
            calls += 1
            index = calls
            seen.append(_repl_value(agent))
            if index == 1:
                first_in.set()
                await release_first.wait()

        agent = _make_agent(harness, on_ask)
        assert _repl_value(agent) == 1
        first = asyncio.create_task(_ask(agent))
        await asyncio.wait_for(first_in.wait(), timeout=5)
        assert agent._refresh_active_count() == 1

        harness.publish("generation:2", harness.frame(2))
        await _ask(agent)  # completes while the first is still running: nothing waits

        assert not first.done()
        assert seen == [1, 1]
        assert agent._refresh_active_count() == 1
        release_first.set()
        await first
        assert agent._refresh_active_count() == 0
        assert _repl_value(agent) == 1  # the REPL is still on the version the overlap reused

        await _ask(agent)  # the next idle call adopts the newest version
        assert seen[-1] == 2
        assert _repl_value(agent) == 2
        assert agent._refresh_active_count() == 0
        assert _agent_refresh_operation.get() is None

    @pytest.mark.asyncio
    async def test_inprocess_repl_gets_a_copy_of_the_shared_frame(self) -> None:
        """Mutating the REPL frame never reaches the refresh service's shared snapshot."""
        harness = _Harness()
        harness.publish("generation:2", harness.frame(2))
        shared = harness.service._snapshots["orders"].frame

        async def on_ask() -> None:
            """Mutate the frame the REPL serves."""
            frame = agent._get_python_pandas_tool().dataframes["orders"]
            assert frame is not shared
            frame.loc[0, "region"] = "MUTATED"

        agent = _make_agent(harness, on_ask)
        await _ask(agent)

        assert _repl_value(agent) == 2
        assert shared.loc[0, "region"] == "EU"
        assert harness.entry._df.loc[0, "region"] == "EU"
        metadata = agent.df_metadata["orders"]
        assert metadata["shape"] == {"rows": 1, "columns": 2}

    @pytest.mark.asyncio
    async def test_first_version_is_published_immediately_even_while_another_call_holds_rows(self) -> None:
        """A dataset without any version in the REPL becomes visible to an overlapping call at once."""
        harness = _Harness()
        harness.service._snapshots.pop("orders")
        first_in = asyncio.Event()
        release_first = asyncio.Event()
        names: list[list[str]] = []
        calls = 0

        async def on_ask() -> None:
            """Block the first call; record which datasets each call sees in the REPL."""
            nonlocal calls
            calls += 1
            tool = agent._get_python_pandas_tool()
            names.append(sorted(tool.dataframes))
            if calls == 1:
                first_in.set()
                await release_first.wait()

        agent = _make_agent(harness, on_ask)
        harness.manager._refresh_seen_versions.pop("orders", None)
        first = asyncio.create_task(_ask(agent))
        await asyncio.wait_for(first_in.wait(), timeout=5)

        harness.publish("generation:1", harness.frame(1))
        await _ask(agent)

        assert names[0] == []
        assert names[1] == ["orders"]
        release_first.set()
        await first
        assert agent._refresh_active_count() == 0

    @pytest.mark.asyncio
    async def test_child_manual_refresh_syncs_once_when_alone_and_defers_when_overlapped(self) -> None:
        """An explicit refresh in a child task updates the REPL only while no other call holds rows."""
        harness = _Harness()
        syncs: list[int] = []
        other_in = asyncio.Event()
        release_other = asyncio.Event()
        observed: list[int] = []
        mode = {"overlap": False}

        async def on_ask() -> None:
            """Refresh from a child task and observe the REPL afterwards."""
            if mode["overlap"] and not other_in.is_set():
                other_in.set()
                await release_other.wait()
                return
            await asyncio.create_task(harness.manager.fetch_dataset("orders", force_refresh=True))
            observed.append(_repl_value(agent))

        agent = _make_agent(harness, on_ask)
        original = agent._register_refresh_frames

        def counted(operation: Any, staged: dict[str, pd.DataFrame]) -> None:
            """Count intentional synchronizations."""
            syncs.append(len(staged))
            original(operation, staged)

        agent._register_refresh_frames = counted  # type: ignore[method-assign]

        harness.queue_refresh("generation:2", 2)
        await _ask(agent)
        assert observed == [2]
        assert len(syncs) == 1
        assert harness.refresh_calls == 1

        mode["overlap"] = True
        harness.queue_refresh("generation:3", 3)
        other = asyncio.create_task(_ask(agent))
        await asyncio.wait_for(other_in.wait(), timeout=5)
        mode["overlap"] = False
        await _ask(agent)  # refreshes while ``other`` holds rows
        assert observed[-1] == 2  # the REPL is retained on the version already served
        assert len(syncs) == 1
        assert agent.__dict__["_refresh_sync_pending"] is True
        release_other.set()
        await other
        assert agent._refresh_active_count() == 0

        await _ask(agent)  # idle: the published version is adopted
        assert _repl_value(agent) == 3

    @pytest.mark.asyncio
    async def test_sync_failure_is_reported_released_and_retried(self) -> None:
        """A failed REPL synchronization raises, leaks no bookkeeping and is retried by the next call."""
        harness = _Harness()

        async def on_ask() -> None:
            """Nothing to do: the failure happens before the LLM call."""

        agent = _make_agent(harness, on_ask)
        tool = agent._get_python_pandas_tool()
        real_register = tool.register_dataframes
        failures = {"left": 1}

        def flaky(dataframes: dict[str, pd.DataFrame], alias_map: dict[str, str] | None = None) -> None:
            """Fail once, then behave normally."""
            if failures["left"]:
                failures["left"] -= 1
                raise RuntimeError("repl unavailable")
            real_register(dataframes, alias_map=alias_map)

        tool.register_dataframes = flaky  # type: ignore[method-assign]
        harness.publish("generation:2", harness.frame(2))

        with pytest.raises(RuntimeError, match="repl unavailable"):
            await _ask(agent)
        assert agent._refresh_active_count() == 0
        assert _agent_refresh_operation.get() is None
        assert _repl_value(agent) == 1

        await _ask(agent)  # the retry succeeds and the REPL reports the new version
        assert _repl_value(agent) == 2
        assert agent._refresh_active_count() == 0

    @pytest.mark.asyncio
    async def test_cancellation_and_nested_operations_release_scoped_state(self) -> None:
        """Cancel mid-ask, then run nested and sequential operations in one task."""
        harness = _Harness()
        entered = asyncio.Event()

        async def on_ask() -> None:
            """Hold the call until cancelled."""
            entered.set()
            await asyncio.Event().wait()

        agent = _make_agent(harness, on_ask)
        task = asyncio.create_task(_ask(agent))
        await asyncio.wait_for(entered.wait(), timeout=5)
        assert agent._refresh_active_count() == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert agent._refresh_active_count() == 0

        async with agent._refresh_operation():
            outer = _agent_refresh_operation.get()
            assert outer is not None
            async with agent._refresh_operation():
                assert _agent_refresh_operation.get() is outer
                assert agent._refresh_active_count() == 1
            assert _agent_refresh_operation.get() is outer
            assert agent._refresh_active_count() == 1
        assert _agent_refresh_operation.get() is None
        assert agent._refresh_active_count() == 0
        async with agent._refresh_operation():
            assert agent._refresh_active_count() == 1
        assert agent._refresh_active_count() == 0

    @pytest.mark.asyncio
    async def test_session_scope_updates_only_its_own_repl_and_is_not_counted(self) -> None:
        """A session manager's REPL is request-local; the shared REPL and counter are untouched."""
        shared = _Harness()
        session = _Harness()
        session.publish("generation:2", session.frame(2))
        seen: list[int] = []

        async def on_ask() -> None:
            """Record what the request-local REPL serves."""
            seen.append(int(session_tool.dataframes["orders"]["order_id"].iloc[0]))
            assert agent._refresh_active_count() == 0

        agent = _make_agent(shared, on_ask)
        session.manager.set_on_change(agent._sync_dataframes_from_dm)
        session_tool = PythonPandasTool(
            dataframes=None,
            execution_mode="inprocess",
            report_dir=agent._get_python_pandas_tool().output_dir,
        )

        with agent.session_dataset_manager_scope(session.manager), agent.session_data_tool_scope(session_tool):
            await _ask(agent)

        assert seen == [2]
        assert session_tool.dataframes["orders"] is not session.service._snapshots["orders"].frame
        assert _repl_value(agent) == 1  # the shared REPL still serves the agent's own manager
        assert agent._refresh_active_count() == 0


class _StreamProbe:
    """Records what each step of a scripted inherited stream observes."""

    def __init__(self, harness: _Harness, agent: PandasAgent) -> None:
        """Bind the probe to one harness/agent pair."""
        self.harness = harness
        self.agent = agent
        self.steps: list[dict[str, Any]] = []
        self.gates: list[Callable[[], Awaitable[None]]] = []
        self.closed = False
        self.operations: list[Any] = []

    def observe(self) -> dict[str, Any]:
        """Capture the pinned version, REPL value and bound operation seen by the running step."""
        holder = _refresh_snapshot_holder.get()
        pinned = [snapshot.version for snapshot in holder.snapshots.values()] if holder is not None else []
        operation = _agent_refresh_operation.get()
        self.operations.append(operation)
        record = {"pinned": pinned, "repl": _repl_value(self.agent), "operation": operation is not None}
        self.steps.append(record)
        return record

    async def inner(self, agent: PandasAgent, question: str, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        """Stand-in for the inherited stream: adopts like the real one, then yields scripted steps."""
        try:
            await agent._prepare_stream_request(
                question,
                llm=agent._llm,
                rendered_history=[],
                output_mode=None,
                use_tools=False,
                structured_output=None,
            )
            for index, gate in enumerate(self.gates):
                self.observe()
                await gate()
                yield f"step-{index}"
        finally:
            self.closed = True


@pytest.fixture
def stream_env(monkeypatch: pytest.MonkeyPatch) -> tuple[_Harness, PandasAgent, _StreamProbe]:
    """Build an agent whose inherited stream is the scripted probe."""
    harness = _Harness()

    async def on_ask() -> None:
        """The scripted stream never reaches the provider."""

    agent = _make_agent(harness, on_ask)
    probe = _StreamProbe(harness, agent)
    monkeypatch.setattr(BaseBot, "ask_stream", lambda self, *a, **kw: probe.inner(self, *a, **kw))
    return harness, agent, probe


async def _noop() -> None:
    """Gate that never blocks."""


def _assert_idle(agent: PandasAgent) -> None:
    """The caller's context and the agent bookkeeping hold nothing from a stream."""
    assert _agent_refresh_operation.get() is None
    assert _refresh_snapshot_holder.get() is None
    assert agent._refresh_active_count() == 0


class TestRefreshAgentStream:
    """Pin lifetime and context hygiene across async-generator boundaries."""

    @pytest.mark.asyncio
    async def test_signature_is_inherited(self) -> None:
        """The override keeps the inherited, introspectable signature."""
        assert inspect.signature(PandasAgent.ask_stream) == inspect.signature(BasicAgent.ask_stream)
        assert inspect.isasyncgenfunction(PandasAgent.ask_stream)

    @pytest.mark.asyncio
    async def test_context_is_reset_between_stream_yields(
        self, stream_env: tuple[_Harness, PandasAgent, _StreamProbe]
    ) -> None:
        """Steps run from distinct tasks keep the v1 pin; the consumer never inherits the stream's ContextVars."""
        harness, agent, probe = stream_env
        probe.gates = [_noop, _noop, _noop]
        stream = agent.ask_stream("q")

        async def step() -> Any:
            """Advance the stream one step inside the running task."""
            item = await stream.__anext__()
            _assert_no_leak_in_task()
            return item

        def _assert_no_leak_in_task() -> None:
            """The task that resumed the stream sees none of its snapshot ContextVars."""
            assert _agent_refresh_operation.get() is None
            assert _refresh_snapshot_holder.get() is None

        assert await asyncio.create_task(step()) == "step-0"
        _assert_idle_context = (_agent_refresh_operation.get(), _refresh_snapshot_holder.get())
        assert _assert_idle_context == (None, None)
        assert agent._refresh_active_count() == 1

        harness.publish("generation:2", harness.frame(2))
        assert await asyncio.create_task(step()) == "step-1"
        assert probe.steps[1]["pinned"] == ["generation:1"]  # v2 was published; the stream stays on v1
        assert probe.steps[1]["operation"] is True
        assert probe.operations[0] is probe.operations[1]

        await asyncio.create_task(stream.aclose())  # closed from a third task
        assert probe.closed
        _assert_idle(agent)
        assert _repl_value(agent) == 1

        async with agent._refresh_operation():  # the next idle operation adopts the newest version
            pass
        assert _repl_value(agent) == 2

    @pytest.mark.asyncio
    async def test_exhaustion_error_and_early_close_release_everything(
        self, stream_env: tuple[_Harness, PandasAgent, _StreamProbe]
    ) -> None:
        """Every exit path returns the agent to idle, sequentially in one task."""
        harness, agent, probe = stream_env

        probe.gates = [_noop, _noop]
        assert [item async for item in agent.ask_stream("q")] == ["step-0", "step-1"]
        _assert_idle(agent)

        async def boom() -> None:
            """Fail inside the second step."""
            raise RuntimeError("stream failed")

        probe.gates = [_noop, boom]
        with pytest.raises(RuntimeError, match="stream failed"):
            async for _ in agent.ask_stream("q"):
                pass
        _assert_idle(agent)

        probe.gates = [_noop, _noop, _noop]
        probe.closed = False
        stream = agent.ask_stream("q")
        async for _ in stream:
            break
        assert agent._refresh_active_count() == 1
        await stream.aclose()
        assert probe.closed
        _assert_idle(agent)

        never_started = agent.ask_stream("q")
        await never_started.aclose()
        _assert_idle(agent)

    @pytest.mark.asyncio
    async def test_cancellation_releases_and_a_later_stream_runs(
        self, stream_env: tuple[_Harness, PandasAgent, _StreamProbe]
    ) -> None:
        """Cancelling a blocked step releases the operation; a retry afterwards works."""
        harness, agent, probe = stream_env
        blocked = asyncio.Event()

        async def hold() -> None:
            """Block the step until cancelled."""
            blocked.set()
            await asyncio.Event().wait()

        probe.gates = [hold]
        stream = agent.ask_stream("q")

        async def consume() -> Any:
            """Drive the stream from its own task."""
            return await stream.__anext__()

        task = asyncio.create_task(consume())
        await asyncio.wait_for(blocked.wait(), timeout=5)
        assert agent._refresh_active_count() == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        _assert_idle(agent)

        probe.gates = [_noop]
        assert [item async for item in agent.ask_stream("q")] == ["step-0"]
        _assert_idle(agent)

    @pytest.mark.asyncio
    async def test_slow_stream_delays_adoption_without_blocking_new_calls(
        self, stream_env: tuple[_Harness, PandasAgent, _StreamProbe]
    ) -> None:
        """An open stream keeps the REPL on its version; other asks run and the next idle one adopts."""
        harness, agent, probe = stream_env
        release = asyncio.Event()

        async def slow() -> None:
            """Hold the stream open until released."""
            await release.wait()

        probe.gates = [slow]
        stream = agent.ask_stream("q")
        pending = asyncio.create_task(stream.__anext__())
        while not probe.steps:
            await asyncio.sleep(0)
        assert agent._refresh_active_count() == 1

        harness.publish("generation:2", harness.frame(2))
        async with agent._refresh_operation():  # a new call is not blocked by the slow stream
            assert agent._refresh_active_count() == 2
        assert _repl_value(agent) == 1
        assert not pending.done()

        release.set()
        assert await pending == "step-0"
        await stream.aclose()
        _assert_idle(agent)
        async with agent._refresh_operation():
            pass
        assert _repl_value(agent) == 2

    @pytest.mark.asyncio
    async def test_adoption_failure_is_reported_and_retried(
        self, stream_env: tuple[_Harness, PandasAgent, _StreamProbe]
    ) -> None:
        """A failed adoption surfaces from the stream, leaks nothing, and the next stream retries."""
        harness, agent, probe = stream_env
        probe.gates = [_noop]
        tool = agent._get_python_pandas_tool()
        real_register = tool.register_dataframes
        failures = {"left": 1}

        def flaky(dataframes: dict[str, pd.DataFrame], alias_map: dict[str, str] | None = None) -> None:
            """Fail once, then behave normally."""
            if failures["left"]:
                failures["left"] -= 1
                raise RuntimeError("repl unavailable")
            real_register(dataframes, alias_map=alias_map)

        tool.register_dataframes = flaky  # type: ignore[method-assign]
        harness.publish("generation:2", harness.frame(2))

        with pytest.raises(RuntimeError, match="repl unavailable"):
            async for _ in agent.ask_stream("q"):
                pass
        _assert_idle(agent)
        assert _repl_value(agent) == 1

        assert [item async for item in agent.ask_stream("q")] == ["step-0"]
        assert probe.steps[-1]["repl"] == 2
        _assert_idle(agent)

    @pytest.mark.asyncio
    async def test_nested_ask_inside_a_step_and_sequential_streams(
        self, stream_env: tuple[_Harness, PandasAgent, _StreamProbe]
    ) -> None:
        """A stream step that asks reuses the stream's operation; sequential streams do not interfere."""
        harness, agent, probe = stream_env
        inner_ops: list[Any] = []

        async def nested() -> None:
            """Open a nested operation inside the running step."""
            outer = _agent_refresh_operation.get()
            async with agent._refresh_operation():
                inner_ops.append(_agent_refresh_operation.get() is outer)
                assert agent._refresh_active_count() == 1

        probe.gates = [nested]
        assert [item async for item in agent.ask_stream("q")] == ["step-0"]
        assert inner_ops == [True]
        _assert_idle(agent)

        probe.gates = [_noop]
        first = [item async for item in agent.ask_stream("q")]
        second = [item async for item in agent.ask_stream("q")]
        assert first == second == ["step-0"]
        _assert_idle(agent)

    @pytest.mark.asyncio
    async def test_real_inherited_stream_keeps_events_and_adopts(self) -> None:
        """The unmocked inherited stream still yields its events and ends with the agent idle."""
        harness = _Harness()
        seen: list[int] = []

        async def on_ask() -> None:
            """Unused: streaming goes through the client's ask_stream."""

        agent = _make_agent(harness, on_ask)
        harness.publish("generation:2", harness.frame(2))

        async def client_stream(prompt: str, **kwargs: Any) -> AsyncIterator[str]:
            """Record the REPL version visible while the real stream runs."""
            seen.append(_repl_value(agent))
            yield "ok"

        agent._llm.ask_stream = client_stream  # type: ignore[method-assign]
        events = [
            event
            async for event in agent.ask_stream(
                "how many orders?", use_conversation_history=False, use_tools=False, persist_turn=False
            )
        ]
        assert "ok" in events
        assert isinstance(events[-1], AIMessage)
        assert seen == [2]  # adopted before routing and prompt construction
        _assert_idle(agent)
