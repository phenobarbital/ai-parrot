"""Contract and candidate-preparation regression tests for FEAT-1027."""

import asyncio
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
from typing import Any
from uuid import UUID, uuid4

import pandas as pd
import pytest
from pydantic import ValidationError
import redis.asyncio as aioredis

import parrot.tools.dataset_manager.refresh as refresh_module
from parrot.tools.dataset_manager.refresh import (
    _CandidateInput,
    _PreparedCandidate,
    _prepare_candidate,
    DatasetRefreshConfig,
    DatasetRefreshError,
    DatasetRefreshPolicy,
    DatasetRefreshRecipe,
    DatasetRefreshStatus,
    REFRESH_ERROR_CODES,
    RESERVED_CONDITION_KEYS,
)
from parrot.tools.dataset_manager.sources.query_slug import QuerySlugSource
from parrot.tools.dataset_manager.tool import DatasetEntry, DatasetManager


class TestRefreshContracts:
    """Boundary cases for the Python-only registration contract."""

    def test_defaults(self) -> None:
        """Preserve the documented manual defaults."""
        policy = DatasetRefreshPolicy()
        assert policy.mode == "manual"
        assert policy.interval_seconds is None
        assert policy.timeout_seconds == 60
        assert policy.max_stale_seconds == 900
        assert policy.on_error == "keep_last_good"

    @pytest.mark.parametrize(
        "overrides",
        [
            {"mode": "interval", "interval_seconds": 30, "timeout_seconds": 1, "max_stale_seconds": 31},
            {"mode": "interval", "interval_seconds": 300, "timeout_seconds": 300, "max_stale_seconds": 600},
            {"mode": "manual", "timeout_seconds": 1, "max_stale_seconds": 1},
            {"mode": "manual", "timeout_seconds": 300},
        ],
    )
    def test_valid_edge_values(self, overrides: dict) -> None:
        """Accept the documented inclusive bounds exactly."""
        policy = DatasetRefreshPolicy(**overrides)
        for key, expected in overrides.items():
            assert getattr(policy, key) == expected

    @pytest.mark.parametrize(
        "overrides",
        [
            # Interval mode requires an interval.
            {"mode": "interval"},
            # Interval below the 30-second minimum.
            {"mode": "interval", "interval_seconds": 29, "max_stale_seconds": 900},
            # Interval below the timeout.
            {"mode": "interval", "interval_seconds": 30, "timeout_seconds": 31, "max_stale_seconds": 900},
            # Timeout outside the inclusive 1-300 bound.
            {"timeout_seconds": 0},
            {"timeout_seconds": 301},
            # Max stale must be positive.
            {"max_stale_seconds": 0},
            {"max_stale_seconds": -1},
            # Max stale below interval plus timeout in interval mode.
            {"mode": "interval", "interval_seconds": 30, "timeout_seconds": 60, "max_stale_seconds": 89},
            # Manual mode forbids an interval.
            {"mode": "manual", "interval_seconds": 30},
            {"interval_seconds": 60},
        ],
    )
    def test_invalid_policies(self, overrides: dict) -> None:
        """Reject incompatible manual/interval fields and out-of-range values."""
        with pytest.raises(ValidationError):
            DatasetRefreshPolicy(**overrides)

    @pytest.mark.parametrize(
        "field",
        ["interval_seconds", "timeout_seconds", "max_stale_seconds"],
    )
    def test_boolean_numeric_settings_rejected(self, field: str) -> None:
        """Booleans cannot become numeric limits, even when numerically valid."""
        overrides = {"mode": "interval", "interval_seconds": 60, "max_stale_seconds": 900, field: True}
        with pytest.raises(ValidationError):
            DatasetRefreshPolicy(**overrides)

    def test_extra_policy_fields_rejected(self) -> None:
        """The policy forbids undeclared fields."""
        with pytest.raises(ValidationError):
            DatasetRefreshPolicy(cron="*/5 * * * *")

    def test_recipe_requires_nonempty_identities(self) -> None:
        """Accept a minimal trusted recipe and keep its defaults."""
        recipe = DatasetRefreshRecipe(scope_id="app-tenant", source_revision="rev-1")
        assert recipe.sql is None
        assert recipe.conditions == {}

    @pytest.mark.parametrize("value", ["", "   ", "\t\n"])
    @pytest.mark.parametrize("field", ["scope_id", "source_revision"])
    def test_recipe_rejects_blank_identities(self, field: str, value: str) -> None:
        """Reject empty and whitespace-only scope/revision identities."""
        with pytest.raises(ValidationError):
            DatasetRefreshRecipe(
                **{field: value, **({"source_revision": "r"} if field == "scope_id" else {"scope_id": "s"})}
            )

    @pytest.mark.parametrize("reserved", sorted(RESERVED_CONDITION_KEYS))
    def test_recipe_rejects_reserved_condition_keys(self, reserved: str) -> None:
        """Reject reserved execution/credential keys in conditions."""
        with pytest.raises(ValidationError):
            DatasetRefreshRecipe(scope_id="s", source_revision="r", conditions={reserved: "x"})

    def test_recipe_rejects_non_json_conditions(self) -> None:
        """Conditions must be JSON values, not arbitrary Python objects."""
        with pytest.raises(ValidationError):
            DatasetRefreshRecipe(scope_id="s", source_revision="r", conditions={"bad": object()})

    def test_recipe_accepts_json_conditions(self) -> None:
        """Accept nested JSON condition values."""
        conditions = {"region": ["us", "eu"], "limit": 10, "active": True, "note": None, "nested": {"a": 1.5}}
        recipe = DatasetRefreshRecipe(scope_id="s", source_revision="r", conditions=conditions)
        assert recipe.conditions == conditions

    def test_recipe_extra_fields_rejected(self) -> None:
        """The recipe forbids undeclared fields such as embedded credentials."""
        with pytest.raises(ValidationError):
            DatasetRefreshRecipe(scope_id="s", source_revision="r", password="secret")

    def test_config_defaults_to_manual_policy(self) -> None:
        """A registration without a policy uses the documented manual default."""
        config = DatasetRefreshConfig(recipe=DatasetRefreshRecipe(scope_id="s", source_revision="r"))
        assert config.policy == DatasetRefreshPolicy()

    def test_config_extra_fields_rejected(self) -> None:
        """The config forbids undeclared fields."""
        with pytest.raises(ValidationError):
            DatasetRefreshConfig(
                recipe=DatasetRefreshRecipe(scope_id="s", source_revision="r"),
                schedule="hourly",
            )

    def test_status_serialization_is_safe(self) -> None:
        """Status dumps contain neither recipe SQL/conditions nor binding objects."""
        recipe = DatasetRefreshRecipe(
            scope_id="s",
            source_revision="r",
            sql="SELECT secret FROM t",
            conditions={"token": "abc"},
        )
        status = DatasetRefreshStatus(
            policy=DatasetRefreshPolicy(),
            version="g1:7",
            latest_version="g1:8",
            last_attempt_at=datetime(2026, 12, 14, tzinfo=timezone.utc),
            age_seconds=12.5,
            freshness="stale",
            activity="error",
            error_code="refresh_timeout",
            last_error="attempt timed out",
        )
        dumped = status.model_dump()
        assert set(dumped) == {
            "policy",
            "version",
            "latest_version",
            "last_attempt_at",
            "last_success_at",
            "next_attempt_at",
            "age_seconds",
            "freshness",
            "activity",
            "error_code",
            "last_error",
        }
        assert "recipe" not in dumped
        assert "sql" not in dumped
        assert "conditions" not in dumped
        assert recipe.sql not in repr(dumped)
        assert "abc" not in repr(dumped)
        assert dumped["policy"] == DatasetRefreshPolicy().model_dump()
        assert dumped["freshness"] == "stale"
        assert dumped["activity"] == "error"
        assert dumped["error_code"] == "refresh_timeout"

    def test_status_defaults(self) -> None:
        """A fresh status is unloaded and idle with no version or error."""
        status = DatasetRefreshStatus(policy=DatasetRefreshPolicy())
        assert status.version is None
        assert status.latest_version is None
        assert status.freshness == "unloaded"
        assert status.activity == "idle"
        assert status.error_code is None
        assert status.last_error is None

    def test_status_extra_fields_rejected(self) -> None:
        """The status forbids undeclared fields."""
        with pytest.raises(ValidationError):
            DatasetRefreshStatus(policy=DatasetRefreshPolicy(), binding=object())

    def test_error_carries_stable_code_and_sanitized_text(self) -> None:
        """The typed error exposes its code and message without source details."""
        error = DatasetRefreshError("refresh_timeout", "refresh attempt exceeded 60 seconds")
        assert isinstance(error, RuntimeError)
        assert error.code == "refresh_timeout"
        assert error.code in REFRESH_ERROR_CODES
        assert str(error) == "refresh attempt exceeded 60 seconds"
        with pytest.raises(DatasetRefreshError):
            raise error

    def test_stable_codes_recorded(self) -> None:
        """Record every §2 stable code without a new public enum."""
        assert REFRESH_ERROR_CODES == frozenset(
            {
                "refresh_not_configured",
                "refresh_unsupported_source",
                "refresh_scope_required",
                "refresh_recipe_mismatch",
                "refresh_config_conflict",
                "refresh_unavailable",
                "refresh_timeout",
                "refresh_fetch_failed",
                "refresh_invalid_result",
                "refresh_schema_changed",
                "refresh_transform_failed",
                "refresh_unserializable",
                "refresh_in_progress",
                "refresh_superseded",
            }
        )


class TestRefreshCandidates:
    """Validate complete candidate preparation independently of Redis."""

    @staticmethod
    def prepare(
        frame: pd.DataFrame,
        *,
        previous_frame: pd.DataFrame | None = None,
        previous_families: dict[str, str] | None = None,
        computed_columns: list[dict[str, Any]] | None = None,
    ) -> _PreparedCandidate:
        """Build and prepare a private worker candidate for a test case."""
        return _prepare_candidate(
            _CandidateInput(
                frame=frame,
                previous_frame=previous_frame,
                previous_families=previous_families or {},
                computed_columns=computed_columns or [],
            )
        )

    def test_nullable_type_families(self) -> None:
        """First NULL values must not be mistaken for incompatible schemas."""
        previous = pd.DataFrame(
            {
                "integer": pd.Series([1, 2], dtype="int64"),
                "boolean": pd.Series([True, False], dtype="bool"),
                "pending_object": pd.Series([None, None], dtype="object"),
                "pending_float": pd.Series([None, None], dtype="float64"),
                "pending_time": pd.Series([None, None], dtype="datetime64[ns]"),
            }
        )
        current = pd.DataFrame(
            {
                "integer": pd.Series([None, 1], dtype="object"),
                "boolean": pd.Series([None, True], dtype="object"),
                "pending_object": ["ready", None],
                "pending_float": [1.5, None],
                "pending_time": pd.to_datetime(["2026-01-01", None]),
            }
        )

        prepared = self.prepare(
            current,
            previous_frame=previous,
            previous_families={
                "integer": "number",
                "boolean": "boolean",
                "pending_object": "unknown",
                "pending_float": "unknown",
                "pending_time": "unknown",
            },
        )

        assert prepared.families == {
            "integer": "number",
            "boolean": "boolean",
            "pending_object": "string",
            "pending_float": "number",
            "pending_time": "datetime-naive",
        }
        assert current.loc[0, "integer"] is None
        assert previous["pending_object"].isna().all()

    def test_all_null_does_not_reset_resolved_family(self) -> None:
        """A resolved family survives an all-NULL candidate version."""
        previous = pd.DataFrame({"value": [1, 2]})
        candidate = pd.DataFrame({"value": pd.Series([None, None], dtype="object")})

        prepared = self.prepare(candidate, previous_frame=previous, previous_families={"value": "number"})

        assert prepared.families == {"value": "number"}

    @pytest.mark.parametrize(
        ("previous", "current"),
        [
            (
                pd.DataFrame({"when": pd.Series([datetime(2026, 1, 1)], dtype="object")}),
                pd.DataFrame({"when": pd.to_datetime(["2026-01-02"])}),
            ),
            (
                pd.DataFrame({"when": [datetime(2026, 1, 1, tzinfo=timezone.utc)]}),
                pd.DataFrame({"when": pd.to_datetime(["2026-01-02"], utc=True)}),
            ),
        ],
    )
    def test_object_and_native_datetimes_share_family(self, previous: pd.DataFrame, current: pd.DataFrame) -> None:
        """Object/native dtype changes do not reject equivalent datetime families."""
        family = "datetime-aware" if current["when"].dt.tz is not None else "datetime-naive"
        prepared = self.prepare(current, previous_frame=previous, previous_families={"when": family})
        assert prepared.families == {"when": family}

    @pytest.mark.parametrize(
        ("previous", "families", "current"),
        [
            (pd.DataFrame({"a": [1], "b": [2]}), {"a": "number", "b": "number"}, pd.DataFrame({"b": [2], "a": [1]})),
            (pd.DataFrame({"a": [1]}), {"a": "number"}, pd.DataFrame({"a": [1], "b": [2]})),
            (pd.DataFrame({"a": [1]}), {"a": "number"}, pd.DataFrame({"renamed": [1]})),
            (pd.DataFrame({"a": [1]}), {"a": "number"}, pd.DataFrame({"a": ["one"]})),
            (
                pd.DataFrame({"a": [datetime(2026, 1, 1)]}),
                {"a": "datetime-naive"},
                pd.DataFrame({"a": [datetime(2026, 1, 1, tzinfo=timezone.utc)]}),
            ),
        ],
    )
    def test_schema_drift_rejected(
        self,
        previous: pd.DataFrame,
        families: dict[str, str],
        current: pd.DataFrame,
    ) -> None:
        """Column identity, order, family and timezone awareness are stable."""
        previous_copy = previous.copy(deep=True)
        current_copy = current.copy(deep=True)

        with pytest.raises(DatasetRefreshError, match="dataset .* changed") as error:
            self.prepare(current, previous_frame=previous, previous_families=families)

        assert error.value.code == "refresh_schema_changed"
        pd.testing.assert_frame_equal(previous, previous_copy)
        pd.testing.assert_frame_equal(current, current_copy)

    def test_empty_first_schema_and_source_becomes_empty(self) -> None:
        """An empty first result establishes no schema; later empties retain it."""
        first = self.prepare(pd.DataFrame())
        first_frame = pd.read_parquet(BytesIO(first.payload))
        assert first.columns == []
        assert first.families == {}
        assert first_frame.empty

        established = pd.DataFrame(
            {
                "count": [1, 2],
                "active": [True, False],
            },
            index=pd.Index([10, 20], name="row_id"),
        )
        second = self.prepare(established, previous_frame=first_frame)
        second_frame = pd.read_parquet(BytesIO(second.payload))
        emptied = self.prepare(
            pd.DataFrame(),
            previous_frame=second_frame,
            previous_families=second.families,
        )
        emptied_frame = pd.read_parquet(BytesIO(emptied.payload))

        assert emptied.columns == ["count", "active"]
        assert emptied_frame.empty
        assert emptied_frame.index.name == "row_id"
        assert emptied.dtypes == second.dtypes

    def test_supported_computed_columns_are_strict_and_isolated(self) -> None:
        """Intact built-ins run in order on a copy without mutating input."""
        frame = pd.DataFrame({"left": [2, 4], "right": [3, 5], "label": ["a", "b"]})
        original = frame.copy(deep=True)
        prepared = self.prepare(
            frame,
            computed_columns=[
                {
                    "name": "total",
                    "func": "math_operation",
                    "columns": ["left", "right"],
                    "kwargs": {"operation": "add"},
                },
                {
                    "name": "display",
                    "func": "concatenate",
                    "columns": ["label", "total"],
                    "kwargs": {"sep": ":"},
                },
            ],
        )
        read_back = pd.read_parquet(BytesIO(prepared.payload))

        assert read_back["total"].tolist() == [5, 9]
        assert read_back["display"].tolist() == ["a:5", "b:9"]
        pd.testing.assert_frame_equal(frame, original)

    @pytest.mark.parametrize(
        "definition",
        [
            {"name": "bad", "func": "missing", "columns": ["left"]},
            {
                "name": "bad",
                "func": "math_operation",
                "columns": ["left"],
                "kwargs": {"operation": "add"},
            },
        ],
    )
    def test_missing_or_raising_computed_function_fails_without_mutation(self, definition: dict[str, Any]) -> None:
        """Missing and raising transformations never return partial candidates."""
        frame = pd.DataFrame({"left": [1], "right": [2]})
        original = frame.copy(deep=True)

        with pytest.raises(DatasetRefreshError) as error:
            self.prepare(
                frame,
                computed_columns=[
                    {
                        "name": "total",
                        "func": "math_operation",
                        "columns": ["left", "right"],
                    },
                    definition,
                ],
            )

        assert error.value.code == "refresh_transform_failed"
        pd.testing.assert_frame_equal(frame, original)

    def test_overwritten_builtin_is_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A registry override cannot impersonate an eligible built-in."""
        frame = pd.DataFrame({"left": [1], "right": [2]})
        monkeypatch.setattr(refresh_module, "get_computed_function", lambda _name: lambda value: value)

        with pytest.raises(DatasetRefreshError) as error:
            self.prepare(
                frame,
                computed_columns=[{"name": "bad", "func": "math_operation", "columns": ["left", "right"]}],
            )

        assert error.value.code == "refresh_transform_failed"

    def test_serialization_round_trip(self) -> None:
        """Published metadata belongs to the lossless read-back frame."""
        frame = pd.DataFrame(
            {
                "uuid": [UUID(int=1), UUID(int=2)],
                "decimal": [Decimal("1.25"), Decimal("2.50")],
                "date": [date(2026, 1, 1), date(2026, 1, 2)],
                "aware": pd.to_datetime(["2026-01-01", "2026-01-02"], utc=True),
                "seconds": pd.Series(
                    ["2026-01-01", "2026-01-02"],
                    index=["first", "second"],
                    dtype="datetime64[s]",
                ),
                "nullable_integer": pd.Series([1, None], index=["first", "second"], dtype="object"),
            },
            index=pd.Index(["first", "second"], name="record"),
        )

        prepared = self.prepare(frame)
        read_back = pd.read_parquet(BytesIO(prepared.payload))

        assert read_back.index.equals(frame.index)
        assert read_back["uuid"].tolist() == frame["uuid"].tolist()
        assert read_back["decimal"].tolist() == frame["decimal"].tolist()
        assert read_back["date"].tolist() == frame["date"].tolist()
        assert prepared.dtypes == {column: str(dtype) for column, dtype in read_back.dtypes.items()}
        assert prepared.column_types["aware"] == "datetime"
        assert prepared.families["nullable_integer"] == "number"

    @pytest.mark.parametrize(
        "values",
        [
            [{"a": 1}, {"a": 2}],
            [{"a": 1}, {"b": 2}],
            [[1, 2], [3, 4]],
            [(1, 2), (3, 4)],
            [{1, 2}, {3, 4}],
            [pd.array([1, 2]), pd.array([3, 4])],
            [1, "two"],
            [2**60 + 1, None],
        ],
    )
    def test_unserializable_values_are_rejected_without_mutation(self, values: list[Any]) -> None:
        """Containers, mixed scalars and lossy precision fail before publication."""
        frame = pd.DataFrame({"value": pd.Series(values, dtype="object")})
        original = frame.copy(deep=True)

        with pytest.raises(DatasetRefreshError) as error:
            self.prepare(frame)

        assert error.value.code == "refresh_unserializable"
        pd.testing.assert_frame_equal(frame, original)


class _Pool:
    """Minimal binary-client metadata for service validation tests."""

    connection_kwargs = {"decode_responses": False}


class _UnavailableRedis:
    """Redis-shaped client whose control operations fail deterministically."""

    connection_pool = _Pool()

    async def eval(self, *args: Any) -> Any:
        """Simulate a store outage."""
        raise ConnectionError("test backend unavailable")


def _recipe_config(
    *,
    scope_id: str = "app:tenant",
    source_revision: str = "revision-1",
    sql: str | None = None,
    conditions: dict[str, Any] | None = None,
    policy: DatasetRefreshPolicy | None = None,
) -> DatasetRefreshConfig:
    """Build a concise trusted config for service tests."""
    return DatasetRefreshConfig(
        recipe=DatasetRefreshRecipe(
            scope_id=scope_id,
            source_revision=source_revision,
            sql=sql,
            conditions=conditions or {},
        ),
        policy=policy or DatasetRefreshPolicy(),
    )


def _sql_manager(name: str = "orders") -> DatasetManager:
    """Create an exact unloaded SQLQuerySource registration."""
    manager = DatasetManager(generate_guide=False)
    manager.add_sql_source(
        name,
        "SELECT order_id FROM public.orders WHERE region = {region}",
        "pg",
        dsn="postgresql://test.invalid/db",
    )
    return manager


def _stored_control(policy: DatasetRefreshPolicy | None = None) -> dict[str, str]:
    """Return a complete registration result for mocked store joins."""
    selected = policy or DatasetRefreshPolicy()
    return {
        "descriptor_hash": "descriptor",
        "generation": "generation-1",
        "config_revision": "4",
        "sequence": "0",
        "policy": selected.model_dump_json(),
        "mode": selected.mode,
        "interval_seconds": str(selected.interval_seconds or 0),
        "due_at": "",
        "last_attempt_at": "",
        "last_success_at": "",
        "activity": "idle",
        "error_code": "",
        "last_error": "",
        "current_version": "",
        "snapshot_meta": "",
        "retired": "0",
    }


async def _open_real_redis() -> aioredis.Redis:
    """Open the isolated real backend, reporting environmental absence explicitly."""
    url = os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:6379/15")
    client = aioredis.Redis.from_url(
        url,
        decode_responses=False,
        socket_connect_timeout=1,
        socket_timeout=1,
    )
    try:
        await client.ping()
    except Exception as exc:
        await client.aclose()
        pytest.skip(f"real Redis unavailable at {url}: ENVIRONMENTAL SKIP, not passing evidence ({type(exc).__name__})")
    return client


async def _bind_real_service(
    client: aioredis.Redis,
    *,
    policy: DatasetRefreshPolicy | None = None,
) -> tuple[refresh_module.DatasetRefreshService, DatasetManager, str]:
    """Bind a test-owned SQL identity against a real Redis backend."""
    service = refresh_module.DatasetRefreshService(client, namespace=f"test-{uuid4().hex}")
    manager = _sql_manager()
    await service.bind(
        manager,
        "orders",
        _recipe_config(conditions={"region": "EU"}, policy=policy),
    )
    identity = manager._datasets["orders"]._refresh_binding.identity
    return service, manager, identity


async def _delete_identity(
    client: aioredis.Redis, service: refresh_module.DatasetRefreshService, identity: str
) -> None:
    """Delete only the three test-owned keys for one opaque identity."""
    await client.delete(*service._keys(identity))


class TestRefreshBindings:
    """Eligibility and persistent policy ownership."""

    def test_constructor_rejects_text_redis_and_invalid_limits(self) -> None:
        """The service borrows binary Redis and creates no work in its constructor."""
        text_client = _UnavailableRedis()
        text_client.connection_pool = type("TextPool", (), {"connection_kwargs": {"decode_responses": True}})()
        with pytest.raises(ValueError, match="binary Redis"):
            refresh_module.DatasetRefreshService(text_client, namespace="app")
        with pytest.raises(ValueError, match="namespace"):
            refresh_module.DatasetRefreshService(_UnavailableRedis(), namespace=" ")
        with pytest.raises(ValueError, match="max_concurrency"):
            refresh_module.DatasetRefreshService(_UnavailableRedis(), namespace="app", max_concurrency=0)

    @pytest.mark.asyncio
    async def test_failed_bind_leaves_entry_unchanged(self) -> None:
        """Validation/store errors must not attach partial bindings."""
        service = refresh_module.DatasetRefreshService(_UnavailableRedis(), namespace="app")
        manager = _sql_manager()
        entry = manager._datasets["orders"]

        with pytest.raises(DatasetRefreshError) as missing:
            await service.bind(manager, "orders", _recipe_config(conditions={}))
        assert missing.value.code == "refresh_config_conflict"
        assert not hasattr(entry, "_refresh_binding")

        valid = _recipe_config(conditions={"region": "EU"})
        with pytest.raises(DatasetRefreshError) as unavailable:
            await service.bind(manager, "orders", valid)
        assert unavailable.value.code == "refresh_unavailable"
        assert not hasattr(entry, "_refresh_binding")
        assert service._bindings == {}

        unsupported = DatasetManager(generate_guide=False)
        unsupported._datasets["memory"] = DatasetEntry(name="memory", df=pd.DataFrame({"value": [1]}))
        with pytest.raises(DatasetRefreshError) as rejected:
            await service.bind(unsupported, "memory", _recipe_config())
        assert rejected.value.code == "refresh_unsupported_source"
        assert not hasattr(unsupported._datasets["memory"], "_refresh_binding")

    @pytest.mark.asyncio
    async def test_bind_joins_policy_override_and_replaces_local_owner(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A durable override wins on join and a rebuilt owner replaces the old one."""
        service = refresh_module.DatasetRefreshService(_UnavailableRedis(), namespace="app")
        stored_policy = DatasetRefreshPolicy(max_stale_seconds=120)

        async def register(*args: Any, **kwargs: Any) -> dict[str, str]:
            return _stored_control(stored_policy)

        monkeypatch.setattr(service, "_register", register)
        requested = DatasetRefreshPolicy(
            mode="interval",
            interval_seconds=60,
            timeout_seconds=30,
            max_stale_seconds=120,
        )
        first = _sql_manager()
        second = _sql_manager()
        config = _recipe_config(conditions={"region": "EU"}, policy=requested)

        await service.bind(first, "orders", config)
        identity = first._datasets["orders"]._refresh_binding.identity
        assert first._datasets["orders"]._refresh_binding.config.policy == stored_policy

        await service.bind(second, "orders", config)
        assert second._datasets["orders"]._refresh_binding.identity == identity
        with pytest.raises(DatasetRefreshError) as old_owner:
            await service.set_policy(first, "orders", DatasetRefreshPolicy())
        assert old_owner.value.code == "refresh_config_conflict"

    def test_identity_separates_scope_revision_and_hides_material(self) -> None:
        """Every trusted scope/revision change yields an opaque key identity."""
        service = refresh_module.DatasetRefreshService(_UnavailableRedis(), namespace="catalog-agent")
        manager = _sql_manager()
        entry = manager._datasets["orders"]
        base, _ = service._descriptor(
            manager,
            entry,
            "orders",
            _recipe_config(conditions={"region": "EU"}),
        )
        other_scope, _ = service._descriptor(
            manager,
            entry,
            "orders",
            _recipe_config(scope_id="other", conditions={"region": "EU"}),
        )
        other_revision, _ = service._descriptor(
            manager,
            entry,
            "orders",
            _recipe_config(source_revision="revision-2", conditions={"region": "EU"}),
        )
        assert len({base, other_scope, other_revision}) == 3
        assert len(base) == 64
        assert "SELECT" not in repr(service._keys(base))
        assert "region" not in repr(service._keys(base))
        assert "postgresql" not in repr(service._keys(base))

    @pytest.mark.parametrize("flag", ["_principal", "_definition", "catalog_confined", "require_filterable"])
    def test_query_principal_definition_and_catalog_flags_are_rejected(self, flag: str) -> None:
        """Request-bound QuerySlug state cannot produce a shared snapshot."""
        manager = DatasetManager(generate_guide=False)
        source = QuerySlugSource("orders")
        setattr(source, flag, object() if flag.startswith("_") else True)
        manager._datasets["orders"] = DatasetEntry(name="orders", source=source, protected=True)
        service = refresh_module.DatasetRefreshService(_UnavailableRedis(), namespace="app")
        with pytest.raises(DatasetRefreshError) as rejected:
            service._descriptor(manager, manager._datasets["orders"], "orders", _recipe_config())
        assert rejected.value.code == "refresh_unsupported_source"

    def test_conflicting_query_filters_are_rejected(self) -> None:
        """A permanent filter may not silently override the fixed refresh recipe."""
        manager = DatasetManager(generate_guide=False)
        manager.add_query("orders", "orders", permanent_filter={"region": "US"})
        service = refresh_module.DatasetRefreshService(_UnavailableRedis(), namespace="app")
        with pytest.raises(DatasetRefreshError) as rejected:
            service._descriptor(
                manager,
                manager._datasets["orders"],
                "orders",
                _recipe_config(conditions={"region": "EU"}),
            )
        assert rejected.value.code == "refresh_config_conflict"

    @pytest.mark.asyncio
    async def test_unbind_store_failure_preserves_local_binding(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Durable retirement must succeed before local ownership is detached."""
        service = refresh_module.DatasetRefreshService(_UnavailableRedis(), namespace="app")

        async def register(*args: Any, **kwargs: Any) -> dict[str, str]:
            return _stored_control()

        monkeypatch.setattr(service, "_register", register)
        manager = _sql_manager()
        await service.bind(manager, "orders", _recipe_config(conditions={"region": "EU"}))
        binding = manager._datasets["orders"]._refresh_binding
        with pytest.raises(DatasetRefreshError) as unavailable:
            await service.unbind(manager, "orders")
        assert unavailable.value.code == "refresh_unavailable"
        assert manager._datasets["orders"]._refresh_binding is binding
        assert service._bindings[binding.identity] is binding


class TestRefreshFencing:
    """Atomic primitives against test-owned keys on isolated real Redis."""

    @pytest.mark.asyncio
    async def test_expired_owner_cannot_publish_or_release(self) -> None:
        """A stale token must not publish or remove its successor's lease."""
        client = await _open_real_redis()
        service: refresh_module.DatasetRefreshService | None = None
        identity = ""
        try:
            service, _manager, identity = await _bind_real_service(client)
            stale = await service._claim(identity)
            assert stale is not None
            _control, lease, _payload = service._keys(identity)
            await client.delete(lease)
            successor = await service._claim(identity)
            assert successor is not None

            with pytest.raises(DatasetRefreshError) as superseded:
                await service._publish(stale, b"stale", {"rows": 1})
            assert superseded.value.code == "refresh_superseded"
            assert await service._release(stale) is False
            assert await client.get(lease) == successor.token.encode()
            assert await service._publish(successor, b"current", {"rows": 1}) == f"{successor.generation}:1"
        finally:
            if service is not None and identity:
                await _delete_identity(client, service, identity)
            await client.aclose()

    @pytest.mark.asyncio
    async def test_policy_revision_and_sequence_fence_publication(self) -> None:
        """Policy and sequence changes independently invalidate older work."""
        client = await _open_real_redis()
        service: refresh_module.DatasetRefreshService | None = None
        identity = ""
        try:
            service, manager, identity = await _bind_real_service(client)
            policy_stale = await service._claim(identity)
            assert policy_stale is not None
            await service.set_policy(manager, "orders", DatasetRefreshPolicy(max_stale_seconds=120))
            with pytest.raises(DatasetRefreshError) as policy_error:
                await service._publish(policy_stale, b"stale", {})
            assert policy_error.value.code == "refresh_superseded"

            sequence_stale = await service._claim(identity)
            assert sequence_stale is not None
            control, _lease, _payload = service._keys(identity)
            await client.hincrby(control, "sequence", 1)
            with pytest.raises(DatasetRefreshError) as sequence_error:
                await service._publish(sequence_stale, b"stale", {})
            assert sequence_error.value.code == "refresh_superseded"
            assert await service._release(sequence_stale) is True
        finally:
            if service is not None and identity:
                await _delete_identity(client, service, identity)
            await client.aclose()

    @pytest.mark.asyncio
    async def test_retired_generation_cannot_publish_and_rebinds_new_generation(self) -> None:
        """Explicit retirement fences work and explicit recreation changes generation."""
        client = await _open_real_redis()
        service: refresh_module.DatasetRefreshService | None = None
        identity = ""
        try:
            service, manager, identity = await _bind_real_service(client)
            stale = await service._claim(identity)
            assert stale is not None
            old_generation = stale.generation
            await service.unbind(manager, "orders")
            with pytest.raises(DatasetRefreshError) as retired:
                await service._publish(stale, b"stale", {})
            assert retired.value.code == "refresh_superseded"

            await service.bind(manager, "orders", _recipe_config(conditions={"region": "EU"}))
            rebound = manager._datasets["orders"]._refresh_binding
            assert rebound.generation != old_generation
        finally:
            if service is not None and identity:
                await _delete_identity(client, service, identity)
            await client.aclose()


# ---------------------------------------------------------------------------
# Execution and adoption doubles
# ---------------------------------------------------------------------------


def _decoded(value: Any) -> str:
    """Decode a Redis-shaped scalar without failing on binary payloads."""
    return value.decode(errors="replace") if isinstance(value, bytes) else str(value)


class _FakeStore:
    """In-memory Redis double that mirrors the semantics of the service's Lua scripts.

    It proves the service's own control flow deterministically; Lua atomicity itself is covered by the
    real-Redis ``TestRefreshFencing`` tests, which are an explicit environmental skip when no backend exists.
    """

    connection_pool = _Pool()

    def __init__(self) -> None:
        self.controls: dict[str, dict[str, str]] = {}
        self.leases: dict[str, str] = {}
        self.payloads: dict[str, bytes] = {}
        self.down = False
        self.closed = False

    async def aclose(self) -> None:
        """Record that the borrowed connection was (wrongly) closed."""
        self.closed = True

    def pipeline(self, transaction: bool = False) -> "_FakePipeline":
        """Return a queueing pipeline."""
        return _FakePipeline(self)

    async def hgetall(self, key: Any) -> dict[bytes, bytes]:
        """Return one control hash."""
        if self.down:
            raise ConnectionError("store down")
        return {k.encode(): v.encode() for k, v in self.controls.get(_decoded(key), {}).items()}

    @staticmethod
    def _flat(control: dict[str, str]) -> list[bytes]:
        return [part for key, value in control.items() for part in (key.encode(), value.encode())]

    async def eval(self, script: str, nkeys: int, *args: Any) -> Any:
        """Execute one scripted operation."""
        if self.down:
            raise ConnectionError("store down")
        keys = [_decoded(arg) for arg in args[:nkeys]]
        argv = list(args[nkeys:])
        text = [_decoded(arg) for arg in argv]
        control = self.controls.get(keys[0])
        live = control is not None and control.get("retired") != "1"
        lease = keys[1] if len(keys) > 1 else ""
        module = refresh_module

        if script is module._REGISTER_SCRIPT:
            if control is None or control.get("retired") == "1":
                self.payloads.pop(keys[2], None)
                self.controls[keys[0]] = control = {
                    "descriptor_hash": text[0],
                    "generation": text[1],
                    "config_revision": "1",
                    "sequence": "0",
                    "policy": text[2],
                    "mode": text[3],
                    "interval_seconds": text[4],
                    "due_at": text[5],
                    "last_attempt_at": "",
                    "last_success_at": "",
                    "attempt_token": "",
                    "activity": "idle",
                    "error_code": "",
                    "last_error": "",
                    "current_version": "",
                    "snapshot_meta": "",
                    "retired": "0",
                }
            elif control["descriptor_hash"] != text[0]:
                return [b"__conflict__"]
            return self._flat(control)
        if script is module._CONTROL_SCRIPT:
            return self._flat(control or {})
        if script is module._READ_SCRIPT:
            if control is None:
                return [b"missing"]
            fields = self._flat(control)
            version = control.get("current_version", "")
            if version and version != text[0] and keys[1] in self.payloads:
                fields += [b"__payload__", self.payloads[keys[1]]]
            return fields
        if script is module._CLAIM_SCRIPT:
            if not live:
                return [b"missing"]
            if control["generation"] != text[0]:
                return [b"superseded"]
            due = control["due_at"]
            if text[4] == "1" and (control["mode"] != "interval" or due == "" or float(due) > float(text[2])):
                return [b"not_due"]
            if lease in self.leases:
                return [b"busy"]
            self.leases[lease] = text[1]
            if control["mode"] == "interval":
                control["due_at"] = str(float(text[2]) + float(control["interval_seconds"]))
            control.update(
                last_attempt_at=text[2], attempt_token=text[1], activity="running", error_code="", last_error=""
            )
            return [
                b"claimed",
                control["generation"].encode(),
                control["config_revision"].encode(),
                control["sequence"].encode(),
                control["policy"].encode(),
            ]
        if script is module._PUBLISH_SCRIPT:
            if not live:
                return [b"missing"]
            if self.leases.get(lease) != text[0]:
                return [b"lost"]
            if (
                control["generation"] != text[1]
                or control["config_revision"] != text[2]
                or control["sequence"] != text[3]
                or control["attempt_token"] != text[0]
            ):
                return [b"superseded"]
            sequence = int(text[3]) + 1
            version = f"{text[1]}:{sequence}"
            self.payloads[keys[2]] = bytes(argv[4])
            control.update(
                sequence=str(sequence),
                current_version=version,
                snapshot_meta=text[5],
                last_success_at=text[6],
                attempt_token="",
                activity="idle",
                error_code="",
                last_error="",
            )
            del self.leases[lease]
            return [b"published", version.encode()]
        if script in (module._RELEASE_SCRIPT, module._FAIL_SCRIPT):
            if self.leases.get(lease) != text[0] or not live:
                return 0
            if (
                control["generation"] != text[1]
                or control["config_revision"] != text[2]
                or control["attempt_token"] != text[0]
            ):
                return 0
            del self.leases[lease]
            if script is module._FAIL_SCRIPT:
                control.update(attempt_token="", activity="error", error_code=text[3], last_error=text[4])
            elif control["activity"] == "running":
                control.update(activity="idle", attempt_token="")
            return 1
        if script is module._SET_POLICY_SCRIPT:
            if not live:
                return [b"__missing__"]
            if control["generation"] != text[0]:
                return [b"__superseded__"]
            token = control["attempt_token"]
            if token and self.leases.get(lease) == token:
                del self.leases[lease]
            control.update(
                config_revision=str(int(control["config_revision"]) + 1),
                policy=text[1],
                mode=text[2],
                interval_seconds=text[3],
                due_at=text[4],
                attempt_token="",
                activity="idle",
            )
            return self._flat(control)
        if script is module._RETIRE_SCRIPT:
            if not live or control["generation"] != text[0]:
                return 0
            token = control["attempt_token"]
            if token and self.leases.get(lease) == token:
                del self.leases[lease]
            control.update(
                config_revision=str(int(control["config_revision"]) + 1),
                retired="1",
                attempt_token="",
                activity="idle",
                due_at="",
                current_version="",
                snapshot_meta="",
            )
            self.payloads.pop(keys[2], None)
            return 1
        raise AssertionError("unexpected script")


class _FakePipeline:
    """Queueing pipeline double, shaped like ``redis.asyncio`` (queue calls are synchronous)."""

    def __init__(self, store: _FakeStore) -> None:
        self.store = store
        self.operations: list[tuple[str, tuple[Any, ...]]] = []

    async def __aenter__(self) -> "_FakePipeline":
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False

    def eval(self, *args: Any) -> None:
        """Queue a script call."""
        self.operations.append(("eval", args))

    def hgetall(self, key: Any) -> None:
        """Queue a hash read."""
        self.operations.append(("hgetall", (key,)))

    async def execute(self, raise_on_error: bool = True) -> list[Any]:
        """Run every queued call, returning exceptions in place as redis-py does."""
        if self.store.down:
            raise ConnectionError("store down")
        results: list[Any] = []
        for kind, args in self.operations:
            try:
                results.append(await getattr(self.store, kind)(*args))
            except Exception as exc:  # noqa: BLE001 - mirrors raise_on_error=False
                results.append(exc)
        return results


class _Clock:
    """Injectable private clock for deterministic cadence and freshness."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        """Move time forward."""
        self.now += timedelta(seconds=seconds)


class _Fetcher:
    """Scripted source fetch with an optional barrier; the last result repeats."""

    def __init__(self, *results: Any, gate: asyncio.Event | None = None) -> None:
        self.results = list(results)
        self.gate = gate
        self.calls: list[dict[str, Any]] = []
        self.started = asyncio.Event()
        self.on_complete: Any = None

    async def fetch(self, **params: Any) -> pd.DataFrame:
        """Record the call, wait on the barrier, then return or raise the next result."""
        self.calls.append(params)
        self.started.set()
        if self.gate is not None:
            await self.gate.wait()
        result = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if self.on_complete is not None:
            self.on_complete()
        if isinstance(result, BaseException):
            raise result
        return result.copy() if isinstance(result, pd.DataFrame) else result


INTERVAL_POLICY = DatasetRefreshPolicy(mode="interval", interval_seconds=60, timeout_seconds=10, max_stale_seconds=200)


def _orders(rows: int = 2) -> pd.DataFrame:
    """A small typed frame with a non-default index."""
    return pd.DataFrame(
        {"order_id": list(range(1, rows + 1)), "region": ["EU"] * rows},
        index=pd.Index([f"row-{i}" for i in range(rows)]),
    )


def _slug_manager(name: str = "orders") -> DatasetManager:
    """An exact unloaded single-slug registration."""
    manager = DatasetManager(generate_guide=False)
    manager.add_query(name, "orders")
    return manager


def _make_service(
    store: _FakeStore,
    clock: _Clock | None = None,
    *,
    namespace: str = "ns",
    max_concurrency: int = 4,
) -> refresh_module.DatasetRefreshService:
    """Build a service whose CPU worker is an in-process thread, keeping tests fast and deterministic."""
    service = refresh_module.DatasetRefreshService(store, namespace=namespace, max_concurrency=max_concurrency)
    service._executor_factory = lambda: ThreadPoolExecutor(max_workers=1)
    if clock is not None:
        service._clock = clock
    return service


async def _bind(
    store: _FakeStore,
    fetcher: _Fetcher,
    *,
    policy: DatasetRefreshPolicy | None = None,
    clock: _Clock | None = None,
    namespace: str = "ns",
    max_concurrency: int = 4,
) -> tuple[refresh_module.DatasetRefreshService, DatasetManager]:
    """Bind a slug dataset whose source fetch is the scripted fetcher."""
    service = _make_service(store, clock, namespace=namespace, max_concurrency=max_concurrency)
    manager = _slug_manager()
    await service.bind(manager, "orders", _recipe_config(conditions={"region": "EU"}, policy=policy))
    manager._datasets["orders"].source.fetch = fetcher.fetch
    return service, manager


def _control(
    store: _FakeStore, service: refresh_module.DatasetRefreshService, manager: DatasetManager
) -> dict[str, str]:
    """The stored control hash of the manager's bound dataset."""
    binding = manager._datasets["orders"]._refresh_binding
    return store.controls[service._keys(binding.identity)[0]]


async def _drain(service: refresh_module.DatasetRefreshService) -> None:
    """Wait for every tracked attempt of a service."""
    await asyncio.gather(*list(service._tasks), return_exceptions=True)


async def _wait_for(condition: Any, seconds: float = 5.0) -> None:
    """Poll a plain condition without wall-clock assertions beyond a generous ceiling."""
    deadline = asyncio.get_running_loop().time() + seconds
    while not condition():
        assert asyncio.get_running_loop().time() < deadline, "condition was not reached"
        await asyncio.sleep(0.005)


class TestRefreshExecution:
    """Service execution, retention, capacity and non-blocking polling."""

    @pytest.mark.asyncio
    async def test_poll_returns_while_fetch_is_blocked(self) -> None:
        """A blocked fetch must not block or duplicate polling work."""
        store = _FakeStore()
        gate = asyncio.Event()
        fetcher = _Fetcher(_orders(), gate=gate)
        service, manager = await _bind(store, fetcher, policy=INTERVAL_POLICY)

        await asyncio.wait_for(service.run_due(), 5)
        await fetcher.started.wait()
        await asyncio.wait_for(service.run_due(), 5)

        assert len(fetcher.calls) == 1
        assert len(service._active) == 1
        gate.set()
        await _drain(service)
        assert _control(store, service, manager)["current_version"].endswith(":1")
        assert service._active == {}
        await service.close()

    @pytest.mark.asyncio
    async def test_run_due_respects_capacity_and_leaves_excess_due(self) -> None:
        """One slot starts one attempt; the other due identity waits for the next poll."""
        store = _FakeStore()
        gate = asyncio.Event()
        first = _Fetcher(_orders(), gate=gate)
        second = _Fetcher(_orders(), gate=gate)
        service = _make_service(store, max_concurrency=1)
        managers = []
        for fetcher, scope in ((first, "scope-a"), (second, "scope-b")):
            manager = _slug_manager()
            await service.bind(manager, "orders", _recipe_config(scope_id=scope, policy=INTERVAL_POLICY))
            manager._datasets["orders"].source.fetch = fetcher.fetch
            managers.append(manager)

        await service.run_due()
        await _wait_for(lambda: len(first.calls) + len(second.calls) == 1)
        await service.run_due()
        assert len(first.calls) + len(second.calls) == 1
        assert len(service._active) == 1
        gate.set()
        await _drain(service)
        await service.run_due()
        await _drain(service)
        assert len(first.calls) == 1 and len(second.calls) == 1
        await service.close()

    @pytest.mark.asyncio
    async def test_refresh_bypasses_cache_and_tracks_fetch_completion(self) -> None:
        """Every attempt forwards the cache bypass; last success is the fetch completion time."""
        store = _FakeStore()
        clock = _Clock()
        fetcher = _Fetcher(_orders())
        fetcher.on_complete = lambda: clock.advance(5)
        service, manager = await _bind(store, fetcher, policy=INTERVAL_POLICY, clock=clock)
        started = clock.now

        status = await service.refresh(manager, "orders")

        assert fetcher.calls == [{"force_refresh": True, "region": "EU"}]
        assert status.version is not None and status.version.endswith(":1")
        assert status.last_success_at == started + timedelta(seconds=5)
        assert status.last_attempt_at == started
        assert status.freshness == "fresh"
        assert status.activity == "idle"
        snapshot = service._snapshots[manager._datasets["orders"]._refresh_binding.identity]
        assert list(snapshot.frame.index) == ["row-0", "row-1"]
        assert snapshot.version == status.version
        await service.close()

    @pytest.mark.asyncio
    async def test_failure_retains_last_good_and_sanitizes(self) -> None:
        """A failed attempt leaves the version, rows and success time alone and leaks nothing."""
        store = _FakeStore()
        clock = _Clock()
        fetcher = _Fetcher(_orders(), RuntimeError("postgresql://user:hunter2@db/prod exploded"))
        service, manager = await _bind(store, fetcher, clock=clock)
        good = await service.refresh(manager, "orders")
        clock.advance(30)

        with pytest.raises(DatasetRefreshError) as failed:
            await service.refresh(manager, "orders")

        assert failed.value.code == "refresh_fetch_failed"
        assert "hunter2" not in str(failed.value)
        control = _control(store, service, manager)
        assert control["current_version"] == good.version
        assert control["activity"] == "error" and control["error_code"] == "refresh_fetch_failed"
        assert "hunter2" not in repr(control)
        assert failed.value.status.version == good.version  # type: ignore[attr-defined]
        assert failed.value.status.last_success_at == good.last_success_at  # type: ignore[attr-defined]
        assert failed.value.status.age_seconds == 30  # type: ignore[attr-defined]
        assert store.leases == {}
        await service.close()

    @pytest.mark.asyncio
    async def test_first_failure_has_no_rows(self) -> None:
        """Without a good version the failure carries its code and nothing is published."""
        store = _FakeStore()
        service, manager = await _bind(store, _Fetcher(RuntimeError("boom")))

        with pytest.raises(DatasetRefreshError) as failed:
            await service.refresh(manager, "orders")

        assert failed.value.code == "refresh_fetch_failed"
        assert failed.value.status.version is None  # type: ignore[attr-defined]
        assert failed.value.status.freshness == "unloaded"  # type: ignore[attr-defined]
        assert service._snapshots == {}
        await service.close()

    @pytest.mark.asyncio
    async def test_invalid_result_and_schema_change_are_rejected(self) -> None:
        """A non-frame result and a changed column set never publish."""
        store = _FakeStore()
        fetcher = _Fetcher(_orders(), "not a frame", _orders().rename(columns={"region": "area"}))
        service, manager = await _bind(store, fetcher)
        good = await service.refresh(manager, "orders")

        with pytest.raises(DatasetRefreshError) as invalid:
            await service.refresh(manager, "orders")
        assert invalid.value.code == "refresh_invalid_result"
        with pytest.raises(DatasetRefreshError) as changed:
            await service.refresh(manager, "orders")
        assert changed.value.code == "refresh_schema_changed"
        assert _control(store, service, manager)["current_version"] == good.version
        await service.close()

    @pytest.mark.asyncio
    async def test_timeout_fences_result_and_cpu_backlog_is_bounded(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A timed-out job keeps counting until the worker finishes, bounding the canceled backlog."""
        real_prepare = refresh_module._prepare_candidate
        release = threading.Event()
        entered = threading.Event()

        def blocking(candidate: _CandidateInput) -> _PreparedCandidate:
            entered.set()
            release.wait(10)
            return real_prepare(candidate)

        monkeypatch.setattr(refresh_module, "_prepare_candidate", blocking)
        store = _FakeStore()
        fetcher = _Fetcher(_orders())
        policy = DatasetRefreshPolicy(timeout_seconds=1)
        service, manager = await _bind(store, fetcher, policy=policy, max_concurrency=1)

        with pytest.raises(DatasetRefreshError) as timed_out:
            await service.refresh(manager, "orders")
        assert timed_out.value.code == "refresh_timeout"
        assert entered.is_set()
        assert service._cpu_pending == 1
        assert _control(store, service, manager)["current_version"] == ""
        assert _control(store, service, manager)["error_code"] == "refresh_timeout"

        calls_before = len(fetcher.calls)
        with pytest.raises(DatasetRefreshError) as full:
            await service.refresh(manager, "orders")
        assert full.value.code == "refresh_unavailable"
        assert len(fetcher.calls) == calls_before  # rejected before any source query

        release.set()
        await _wait_for(lambda: service._cpu_pending == 0)
        status = await service.refresh(manager, "orders")
        assert status.version is not None
        await service.close()

    @pytest.mark.asyncio
    async def test_slow_fetch_timeout(self) -> None:
        """A fetch that exceeds the policy timeout fails with refresh_timeout and publishes nothing."""
        store = _FakeStore()
        fetcher = _Fetcher(_orders(), gate=asyncio.Event())
        service, manager = await _bind(store, fetcher, policy=DatasetRefreshPolicy(timeout_seconds=1))

        with pytest.raises(DatasetRefreshError) as timed_out:
            await service.refresh(manager, "orders")

        assert timed_out.value.code == "refresh_timeout"
        assert store.leases == {}
        assert _control(store, service, manager)["sequence"] == "0"
        await service.close()

    @pytest.mark.asyncio
    async def test_cancellation_releases_lease_and_keeps_data(self) -> None:
        """Cancellation propagates after the owned lease is released; nothing is published."""
        store = _FakeStore()
        fetcher = _Fetcher(_orders(), gate=asyncio.Event())
        service, manager = await _bind(store, fetcher)
        task = asyncio.create_task(service.refresh(manager, "orders"))
        await fetcher.started.wait()
        assert len(store.leases) == 1

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await _drain(service)

        assert store.leases == {}
        control = _control(store, service, manager)
        assert control["sequence"] == "0" and control["activity"] == "idle"
        await service.close()

    @pytest.mark.asyncio
    async def test_empty_results_are_data_and_slug_not_found_is_failure(self) -> None:
        """Zero-column frames and DataNotFound publish empty rows; SlugNotFound stays a failure."""
        exceptions = pytest.importorskip("querysource.exceptions")
        store = _FakeStore()
        original = _orders().astype({"order_id": "int64"})
        fetcher = _Fetcher(
            original,
            pd.DataFrame(),
            exceptions.DataNotFound("no rows"),
            exceptions.SlugNotFound("missing slug"),
            _orders(3),
        )
        service, manager = await _bind(store, fetcher)
        identity = manager._datasets["orders"]._refresh_binding.identity

        await service.refresh(manager, "orders")
        for _ in range(2):
            status = await service.refresh(manager, "orders")
            snapshot = service._snapshots[identity]
            assert snapshot.version == status.version
            assert len(snapshot.frame) == 0
            assert list(snapshot.frame.columns) == ["order_id", "region"]
            assert snapshot.dtypes["order_id"] == "int64"
        before = service._snapshots[identity].version

        with pytest.raises(DatasetRefreshError) as missing:
            await service.refresh(manager, "orders")
        assert missing.value.code == "refresh_fetch_failed"
        assert service._snapshots[identity].version == before

        recovered = await service.refresh(manager, "orders")
        assert len(service._snapshots[identity].frame) == 3
        assert recovered.version != before
        await service.close()

    @pytest.mark.asyncio
    async def test_empty_first_version_accepts_any_first_schema(self) -> None:
        """An empty first publication establishes no schema; the first real result establishes it."""
        store = _FakeStore()
        service, manager = await _bind(store, _Fetcher(pd.DataFrame(), _orders()))
        identity = manager._datasets["orders"]._refresh_binding.identity

        await service.refresh(manager, "orders")
        assert len(service._snapshots[identity].frame.columns) == 0
        await service.refresh(manager, "orders")
        assert list(service._snapshots[identity].frame.columns) == ["order_id", "region"]
        await service.close()

    @pytest.mark.asyncio
    async def test_store_failure_prevents_fetch_and_polling_survives(self) -> None:
        """No coordination means no fetch; run_due never raises and status keeps the true age."""
        store = _FakeStore()
        clock = _Clock()
        fetcher = _Fetcher(_orders())
        service, manager = await _bind(store, fetcher, policy=INTERVAL_POLICY, clock=clock)
        await service.refresh(manager, "orders")
        fetches = len(fetcher.calls)
        clock.advance(120)
        store.down = True

        for _ in range(5):
            await service.run_due()
        with pytest.raises(DatasetRefreshError) as unavailable:
            await service.refresh(manager, "orders")

        assert unavailable.value.code == "refresh_unavailable"
        assert len(fetcher.calls) == fetches
        status = unavailable.value.status  # type: ignore[attr-defined]
        assert status.activity == "error" and status.error_code == "refresh_unavailable"
        assert status.age_seconds == 120 and status.freshness == "stale"
        assert service._tasks == set()

        store.down = False
        await service.run_due()
        await _drain(service)
        assert len(fetcher.calls) == fetches + 1  # exactly one overdue attempt after recovery
        recovered = await service._binding_status(manager._datasets["orders"]._refresh_binding)
        assert recovered.error_code is None and recovered.age_seconds == 0
        await service.close()

    @pytest.mark.asyncio
    async def test_cadence_and_freshness_with_injected_clock(self) -> None:
        """Attempt-start cadence, coalesced misses and exact fresh/stale/expired thresholds."""
        store = _FakeStore()
        clock = _Clock()
        fetcher = _Fetcher(_orders())
        service, manager = await _bind(store, fetcher, policy=INTERVAL_POLICY, clock=clock)
        binding = manager._datasets["orders"]._refresh_binding
        start = clock.now

        await service.run_due()  # first attempt of a new identity is due on registration
        await _drain(service)
        assert len(fetcher.calls) == 1
        assert _control(store, service, manager)["due_at"] == str((start + timedelta(seconds=60)).timestamp())
        await service.run_due()
        await _drain(service)
        assert len(fetcher.calls) == 1  # not due yet

        for age, expected in ((70, "fresh"), (71, "stale"), (200, "stale"), (201, "expired")):
            clock.now = start + timedelta(seconds=age)
            status = await service._binding_status(binding)
            assert (status.age_seconds, status.freshness) == (age, expected)

        await service.run_due()  # ten missed intervals coalesce into one attempt
        await _drain(service)
        assert len(fetcher.calls) == 2
        assert _control(store, service, manager)["due_at"] == str((clock.now + timedelta(seconds=60)).timestamp())
        await service.run_due()
        await _drain(service)
        assert len(fetcher.calls) == 2

        manual = _slug_manager()
        manual_service = _make_service(_FakeStore(), clock)
        await manual_service.bind(manual, "orders", _recipe_config(policy=DatasetRefreshPolicy(max_stale_seconds=100)))
        manual._datasets["orders"].source.fetch = _Fetcher(_orders()).fetch
        await manual_service.refresh(manual, "orders")
        manual_binding = manual._datasets["orders"]._refresh_binding
        clock.advance(100)
        assert (await manual_service._binding_status(manual_binding)).freshness == "fresh"
        clock.advance(1)
        assert (await manual_service._binding_status(manual_binding)).freshness == "expired"
        await manual_service.close()
        await service.close()

    @pytest.mark.asyncio
    async def test_manual_and_automatic_race_has_one_owner(self) -> None:
        """A forced request that loses to a running automatic attempt reports refresh_in_progress."""
        store = _FakeStore()
        gate = asyncio.Event()
        fetcher = _Fetcher(_orders(), gate=gate)
        service, manager = await _bind(store, fetcher, policy=INTERVAL_POLICY)
        await service.run_due()
        await fetcher.started.wait()

        with pytest.raises(DatasetRefreshError) as busy:
            await service.refresh(manager, "orders")

        assert busy.value.code == "refresh_in_progress"
        assert busy.value.status.activity == "running"  # type: ignore[attr-defined]
        gate.set()
        await _drain(service)
        assert len(fetcher.calls) == 1
        assert _control(store, service, manager)["sequence"] == "1"
        await service.close()

    @pytest.mark.asyncio
    async def test_two_services_share_one_lease(self) -> None:
        """Two workers race one identity: one fetch publishes and the other reports in-progress."""
        store = _FakeStore()
        gate = asyncio.Event()
        first_fetch = _Fetcher(_orders(), gate=gate)
        second_fetch = _Fetcher(_orders(), gate=gate)
        first, first_manager = await _bind(store, first_fetch)
        second, second_manager = await _bind(store, second_fetch)

        winner = asyncio.create_task(first.refresh(first_manager, "orders"))
        await first_fetch.started.wait()
        with pytest.raises(DatasetRefreshError) as busy:
            await second.refresh(second_manager, "orders")
        assert busy.value.code == "refresh_in_progress"
        gate.set()
        await winner

        assert second_fetch.calls == []
        assert await second.adopt(second_manager) == ["orders"]
        identity = second_manager._datasets["orders"]._refresh_binding.identity
        assert second._snapshots[identity].version == first._snapshots[identity].version
        await first.close()
        await second.close()

    @pytest.mark.asyncio
    async def test_replaced_entry_fences_publication(self) -> None:
        """Replacing the bound entry mid-fetch records a conflict and publishes nothing."""
        store = _FakeStore()
        gate = asyncio.Event()
        fetcher = _Fetcher(_orders(), gate=gate)
        service, manager = await _bind(store, fetcher)
        binding = manager._datasets["orders"]._refresh_binding
        task = asyncio.create_task(service.refresh(manager, "orders"))
        await fetcher.started.wait()

        manager._datasets["orders"] = DatasetEntry(name="orders", df=pd.DataFrame({"x": [1]}))
        gate.set()
        with pytest.raises(DatasetRefreshError) as conflict:
            await task

        assert conflict.value.code == "refresh_config_conflict"
        assert store.controls[service._keys(binding.identity)[0]]["sequence"] == "0"
        assert binding.identity not in service._bindings
        assert (await service._binding_status(binding)).error_code == "refresh_config_conflict"
        await service.run_due()  # a fenced binding is never polled again
        assert len(fetcher.calls) == 1
        await service.close()

    @pytest.mark.asyncio
    async def test_policy_change_fences_manual_attempt(self) -> None:
        """A policy revision during a manual attempt prevents that attempt's publication."""
        store = _FakeStore()
        gate = asyncio.Event()
        fetcher = _Fetcher(_orders(), gate=gate)
        service, manager = await _bind(store, fetcher)
        task = asyncio.create_task(service.refresh(manager, "orders"))
        await fetcher.started.wait()

        await service.set_policy(manager, "orders", DatasetRefreshPolicy(max_stale_seconds=120))
        gate.set()
        with pytest.raises(DatasetRefreshError) as fenced:
            await task

        assert fenced.value.code == "refresh_superseded"
        assert _control(store, service, manager)["sequence"] == "0"
        assert service._snapshots == {}
        await service.close()

    @pytest.mark.asyncio
    async def test_broken_pool_is_replaced_on_next_attempt(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A broken worker fails that attempt and the next one builds a fresh executor."""
        real_prepare = refresh_module._prepare_candidate

        def broken(candidate: _CandidateInput) -> _PreparedCandidate:
            raise BrokenProcessPool("worker died")

        monkeypatch.setattr(refresh_module, "_prepare_candidate", broken)
        store = _FakeStore()
        service, manager = await _bind(store, _Fetcher(_orders()))
        created: list[ThreadPoolExecutor] = []

        def factory() -> ThreadPoolExecutor:
            created.append(ThreadPoolExecutor(max_workers=1))
            return created[-1]

        service._executor_factory = factory
        with pytest.raises(DatasetRefreshError) as failed:
            await service.refresh(manager, "orders")
        assert failed.value.code == "refresh_unavailable"
        assert service._executor is None

        monkeypatch.setattr(refresh_module, "_prepare_candidate", real_prepare)
        status = await service.refresh(manager, "orders")
        assert status.version is not None and len(created) == 2
        await service.close()

    @pytest.mark.asyncio
    async def test_event_loop_progresses_during_prepare(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Candidate preparation blocks a worker, never the event loop."""
        real_prepare = refresh_module._prepare_candidate
        release = threading.Event()
        entered = threading.Event()

        def blocking(candidate: _CandidateInput) -> _PreparedCandidate:
            entered.set()
            release.wait(10)
            return real_prepare(candidate)

        monkeypatch.setattr(refresh_module, "_prepare_candidate", blocking)
        store = _FakeStore()
        service, manager = await _bind(store, _Fetcher(_orders()))
        task = asyncio.create_task(service.refresh(manager, "orders"))
        assert await asyncio.to_thread(entered.wait, 10)

        ticks = 0
        for _ in range(5):
            await asyncio.sleep(0)
            ticks += 1
        assert ticks == 5 and not task.done()

        release.set()
        assert (await task).version is not None
        await service.close()

    @pytest.mark.asyncio
    async def test_real_spawned_worker_and_error_codes_cross_process(self) -> None:
        """The default executor is a spawned process; typed errors survive the process boundary."""
        store = _FakeStore()
        fetcher = _Fetcher(_orders(), _orders().rename(columns={"region": "area"}))
        service, manager = await _bind(store, fetcher, policy=DatasetRefreshPolicy(timeout_seconds=120))
        service._executor_factory = refresh_module._spawn_executor

        status = await service.refresh(manager, "orders")
        assert status.version is not None
        assert service._executor is not None
        assert service._executor._mp_context.get_start_method() == "spawn"  # type: ignore[attr-defined]
        with pytest.raises(DatasetRefreshError) as changed:
            await service.refresh(manager, "orders")
        assert changed.value.code == "refresh_schema_changed"

        await service.close()
        assert service._executor is None

    @pytest.mark.asyncio
    async def test_close_drains_work_and_keeps_borrowed_redis_open(self) -> None:
        """Close cancels attempts, releases owned leases, is idempotent and never closes Redis."""
        store = _FakeStore()
        gate = asyncio.Event()
        fetcher = _Fetcher(_orders(), gate=gate)
        service, manager = await _bind(store, fetcher, policy=INTERVAL_POLICY)
        await service.run_due()
        await fetcher.started.wait()
        manual = asyncio.create_task(service.refresh(_slug_manager(), "orders"))
        with pytest.raises(DatasetRefreshError):
            await manual  # an unbound manager is rejected without disturbing the running attempt
        assert len(store.leases) == 1

        await asyncio.gather(service.close(), service.close())

        assert service._tasks == set() and service._active == {} and service._claims == {}
        assert store.leases == {}
        assert store.closed is False
        assert _control(store, service, manager)["sequence"] == "0"
        await service.run_due()  # no new claims after close
        assert len(fetcher.calls) == 1
        with pytest.raises(DatasetRefreshError) as closed:
            await service.refresh(manager, "orders")
        assert closed.value.code == "refresh_unavailable"
        await service.close()

    @pytest.mark.asyncio
    async def test_close_while_manual_refresh_is_waiting(self) -> None:
        """Closing during a manual refresh surfaces refresh_unavailable, not a stray cancellation."""
        store = _FakeStore()
        fetcher = _Fetcher(_orders(), gate=asyncio.Event())
        service, manager = await _bind(store, fetcher)
        waiting = asyncio.create_task(service.refresh(manager, "orders"))
        await fetcher.started.wait()

        await service.close()

        with pytest.raises(DatasetRefreshError) as closed:
            await waiting
        assert closed.value.code == "refresh_unavailable"
        assert store.leases == {}


class TestRefreshAdoption:
    """Published snapshot coherence and one decoded version per process."""

    @staticmethod
    async def _publish(store: _FakeStore, frame: pd.DataFrame, clock: _Clock | None = None) -> None:
        """Publish through an independent worker, as another process would."""
        worker, manager = await _bind(store, _Fetcher(frame), clock=clock, namespace="shared")
        await worker.refresh(manager, "orders")
        await worker.close()

    @pytest.mark.asyncio
    async def test_concurrent_adoption_shares_one_decode(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Concurrent adopters decode a version once and report it new once per manager."""
        store = _FakeStore()
        clock = _Clock()
        await self._publish(store, _orders(), clock)
        reader, first = await _bind(store, _Fetcher(_orders()), clock=clock, namespace="shared")
        second = DatasetManager(generate_guide=False)
        second._datasets["orders"] = first._datasets["orders"]  # a session catalog sharing the agent's entry
        decodes = 0
        real_decode = refresh_module._decode_snapshot

        def counting(payload: bytes) -> pd.DataFrame:
            nonlocal decodes
            decodes += 1
            return real_decode(payload)

        monkeypatch.setattr(refresh_module, "_decode_snapshot", counting)
        sequence_before = next(iter(store.controls.values()))["sequence"]

        results = await asyncio.gather(reader.adopt(first), reader.adopt(second), reader.adopt(first))

        assert decodes == 1
        assert results[0] == ["orders"] and results[1] == ["orders"]
        assert await reader.adopt(first) == [] and await reader.adopt(second) == []
        assert next(iter(store.controls.values()))["sequence"] == sequence_before  # reads never publish
        assert store.leases == {} and len(reader._snapshots) == 1
        await reader.close()

    @pytest.mark.asyncio
    async def test_snapshot_is_coherent_with_published_metadata(self) -> None:
        """Frame, index, dtypes, types, version and fetch time all belong to one publication."""
        store = _FakeStore()
        clock = _Clock()
        frame = _orders()
        frame["ratio"] = [0.5, None]
        await self._publish(store, frame, clock)
        reader, manager = await _bind(store, _Fetcher(frame), clock=clock, namespace="shared")

        assert await reader.adopt(manager) == ["orders"]

        binding = manager._datasets["orders"]._refresh_binding
        control = _control(store, reader, manager)
        snapshot = reader._snapshots[binding.identity]
        assert snapshot.version == control["current_version"]
        assert snapshot.last_success_at == clock.now
        assert list(snapshot.frame.columns) == ["order_id", "region", "ratio"]
        assert list(snapshot.frame.index) == ["row-0", "row-1"]
        assert snapshot.dtypes == {column: str(dtype) for column, dtype in snapshot.frame.dtypes.items()}
        assert snapshot.column_types["order_id"] == "integer" and snapshot.column_types["ratio"] == "float"
        assert snapshot.families["ratio"] == "number"
        await reader.close()

    @pytest.mark.asyncio
    async def test_newer_version_replaces_snapshot_without_mutating_old_frame(self) -> None:
        """A new version is adopted at the next call; a held frame reference is never mutated."""
        store = _FakeStore()
        await self._publish(store, _orders(2))
        reader, manager = await _bind(store, _Fetcher(_orders()), namespace="shared")
        await reader.adopt(manager)
        identity = manager._datasets["orders"]._refresh_binding.identity
        pinned = reader._snapshots[identity].frame
        first_version = reader._snapshots[identity].version

        await self._publish(store, _orders(4))
        assert await reader.adopt(manager) == ["orders"]

        assert reader._snapshots[identity].version != first_version
        assert len(reader._snapshots[identity].frame) == 4
        assert len(pinned) == 2
        await reader.close()

    @pytest.mark.asyncio
    async def test_store_error_keeps_local_snapshot_with_honest_status(self) -> None:
        """An outage never replaces local data or increments a version; status shows the true age."""
        store = _FakeStore()
        clock = _Clock()
        await self._publish(store, _orders(), clock)
        reader, manager = await _bind(store, _Fetcher(_orders()), clock=clock, namespace="shared")
        await reader.adopt(manager)
        binding = manager._datasets["orders"]._refresh_binding
        version = reader._snapshots[binding.identity].version
        sequence = _control(store, reader, manager)["sequence"]
        clock.advance(45)

        store.down = True
        assert await reader.adopt(manager) == []
        status = await reader._binding_status(binding)

        assert reader._snapshots[binding.identity].version == version
        assert status.version == version and status.age_seconds == 45
        assert status.activity == "error" and status.error_code == "refresh_unavailable"
        store.down = False
        assert _control(store, reader, manager)["sequence"] == sequence
        assert await reader.adopt(manager) == []
        assert (await reader._binding_status(binding)).error_code is None
        await reader.close()

    @pytest.mark.asyncio
    async def test_event_loop_progresses_during_decode(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Decoding a payload runs in a thread so the loop keeps turning."""
        store = _FakeStore()
        await self._publish(store, _orders())
        reader, manager = await _bind(store, _Fetcher(_orders()), namespace="shared")
        real_decode = refresh_module._decode_snapshot
        release = threading.Event()
        entered = threading.Event()

        def blocking(payload: bytes) -> pd.DataFrame:
            entered.set()
            release.wait(10)
            return real_decode(payload)

        monkeypatch.setattr(refresh_module, "_decode_snapshot", blocking)
        task = asyncio.create_task(reader.adopt(manager))
        assert await asyncio.to_thread(entered.wait, 10)
        for _ in range(5):
            await asyncio.sleep(0)
        assert not task.done()

        release.set()
        assert await task == ["orders"]
        await reader.close()


# ---------------------------------------------------------------------------
# Toolkit routing and protection of bound entries (TASK-6423)
# ---------------------------------------------------------------------------

LEGACY_FETCH_KEYS = {
    "status",
    "dataset",
    "python_variable",
    "python_alias",
    "usage_hint",
    "shape",
    "columns",
    "column_schema",
    "data",
    "complete",
}


async def _bind_table(
    store: _FakeStore, fetcher: _Fetcher
) -> tuple[refresh_module.DatasetRefreshService, DatasetManager]:
    """Bind an exact TableSource whose recipe fixes the SQL and whose fetch is scripted."""
    from parrot.tools.dataset_manager.sources.table import TableSource

    service = _make_service(store)
    manager = DatasetManager(generate_guide=False)
    source = TableSource(table="public.orders", driver="pg", dsn="postgresql://test.invalid/db")
    manager._datasets["orders"] = DatasetEntry(name="orders", source=source, protected=True)
    await service.bind(manager, "orders", _recipe_config(sql="SELECT order_id FROM public.orders"))
    source.fetch = fetcher.fetch
    return service, manager


def _session_of(owner: DatasetManager) -> DatasetManager:
    """A session catalog that holds the owner's entry itself, as the default chat catalog does."""
    session = DatasetManager(generate_guide=False)
    session._datasets["orders"] = owner._datasets["orders"]
    return session


class TestRefreshToolkit:
    """Bound toolkit compatibility without operation-level pinning."""

    @pytest.mark.asyncio
    async def test_first_fetch_then_unforced_read(self) -> None:
        """Only the first unforced call may fetch a source version; the entry stores no frame."""
        store = _FakeStore()
        fetcher = _Fetcher(_orders(3))
        service, manager = await _bind(store, fetcher)
        entry = manager._datasets["orders"]

        first = await manager.fetch_dataset("orders")
        second = await manager.fetch_dataset("orders")

        assert len(fetcher.calls) == 1
        assert first["status"] == "materialized" and LEGACY_FETCH_KEYS <= set(first)
        assert first["shape"] == {"rows": 3, "columns": 2}
        assert first["refresh"]["version"] == second["refresh"]["version"]
        assert first["refresh"]["freshness"] == "fresh"
        assert entry._frame is None and entry._frame_types is None
        assert entry._df is service._snapshots[entry._refresh_binding.identity].frame
        assert entry._column_types == service._snapshots[entry._refresh_binding.identity].column_types

        forced = await manager.fetch_dataset("orders", force_refresh=True)
        assert len(fetcher.calls) == 2
        assert forced["refresh"]["version"].endswith(":2")
        await service.close()

    @pytest.mark.asyncio
    async def test_table_route_skips_llm_sql_checks_and_legacy_cache(self) -> None:
        """A bound table needs no SQL, applies no SELECT * rule and never reads the legacy cache."""
        store = _FakeStore()
        fetcher = _Fetcher(_orders())
        service, manager = await _bind_table(store, fetcher)

        async def legacy_cache(*args: Any, **kwargs: Any) -> None:
            raise AssertionError("legacy cache must not be read")

        manager._get_cached_df = legacy_cache  # type: ignore[method-assign]
        result = await manager.fetch_dataset("orders")

        assert result["status"] == "materialized"
        assert fetcher.calls == [{"sql": "SELECT order_id FROM public.orders"}]
        matching = await manager.fetch_dataset("orders", sql="SELECT order_id FROM public.orders")
        assert matching["status"] == "materialized" and len(fetcher.calls) == 1
        await service.close()

    @pytest.mark.asyncio
    async def test_recipe_mismatch_fails_without_fetching(self) -> None:
        """Different SQL or conditions return the stable code and never reach the source."""
        store = _FakeStore()
        fetcher = _Fetcher(_orders())
        service, manager = await _bind(store, fetcher)

        wrong_sql = await manager.fetch_dataset("orders", sql="SELECT 1")
        wrong_conditions = await manager.fetch_dataset("orders", conditions={"region": "US"})
        forced = await manager.fetch_dataset("orders", force_refresh=True, conditions={"region": "US", "x": 1})

        for result in (wrong_sql, wrong_conditions, forced):
            assert result["status"] == "error" and result["error_code"] == "refresh_recipe_mismatch"
            assert "only the dataset name" in result["hint"] or "only the dataset name" in result["error"]
            assert "EU" not in repr(result)
            assert "data" not in result
        assert fetcher.calls == []

        with pytest.raises(DatasetRefreshError) as materialized:
            await manager.materialize("orders", region="US")
        assert materialized.value.code == "refresh_recipe_mismatch"
        assert fetcher.calls == []

        # Unknown extra keys are conditions too: they must never reach the source (e.g. a connection override).
        hostile = {"region": "EU", "dsn": "postgresql://evil.invalid/db"}
        with pytest.raises(DatasetRefreshError) as extra:
            await manager.materialize("orders", **hostile)
        assert extra.value.code == "refresh_recipe_mismatch"
        blocked = await manager.fetch_dataset("orders", conditions=hostile)
        assert blocked["error_code"] == "refresh_recipe_mismatch"
        assert fetcher.calls == []

        equal = await manager.fetch_dataset("orders", conditions={"region": "EU"})
        assert equal["status"] == "materialized" and len(fetcher.calls) == 1
        await service.close()

    @pytest.mark.asyncio
    async def test_concurrent_first_fetch_runs_one_attempt_and_failure_can_retry(self) -> None:
        """Two first fetches share one lease: one publishes, the other reports progress; a failure can be retried."""
        store = _FakeStore()
        gate = asyncio.Event()
        fetcher = _Fetcher(RuntimeError("down"), _orders(), gate=gate)
        service, manager = await _bind(store, fetcher)
        session = _session_of(manager)

        first = asyncio.create_task(manager.fetch_dataset("orders"))
        await fetcher.started.wait()
        second = await session.fetch_dataset("orders")
        assert second["error_code"] == "refresh_in_progress" and "data" not in second
        gate.set()
        failed = await first
        assert failed["error_code"] == "refresh_fetch_failed" and len(fetcher.calls) == 1

        retried = await session.fetch_dataset("orders")
        assert retried["status"] == "materialized" and len(fetcher.calls) == 2
        assert (await manager.fetch_dataset("orders"))["refresh"]["version"] == retried["refresh"]["version"]
        assert len(fetcher.calls) == 2
        await service.close()

    @pytest.mark.asyncio
    async def test_materialize_routes_through_the_service(self) -> None:
        """``materialize`` returns the snapshot frame and honours the unforced/forced contract."""
        store = _FakeStore()
        fetcher = _Fetcher(_orders(2), _orders(5))
        service, manager = await _bind(store, fetcher)

        first = await manager.materialize("orders")
        again = await manager.materialize("orders")
        forced = await manager.materialize("orders", force_refresh=True)

        assert len(first) == 2 and again is first and len(forced) == 5
        assert len(fetcher.calls) == 2
        assert manager._datasets["orders"]._frame is None
        await service.close()

    @pytest.mark.asyncio
    async def test_metadata_unloaded_and_loaded_report_the_same_version(self) -> None:
        """Metadata describes managed data, keeps legacy keys and reports the served version."""
        store = _FakeStore()
        service, manager = await _bind(store, _Fetcher(_orders()))

        unloaded = await manager.get_metadata("orders")
        assert unloaded["loaded"] is False
        assert unloaded["refresh"]["freshness"] == "unloaded" and unloaded["refresh"]["version"] is None
        assert "Do not pass SQL" in unloaded["message"]
        assert {"name", "alias", "loaded", "source_type", "source_description", "message"} <= set(unloaded)

        fetched = await manager.fetch_dataset("orders")
        loaded = await manager.get_metadata("orders")
        column = await manager.get_metadata("orders", column="region")

        assert {"dataframe", "alias", "description", "shape", "columns", "column_types", "is_active"} <= set(loaded)
        assert loaded["refresh"]["version"] == fetched["refresh"]["version"]
        assert loaded["column_types"] == manager._datasets["orders"]._column_types
        assert column["refresh"]["version"] == fetched["refresh"]["version"]
        info = manager._datasets["orders"].to_info()
        assert info.refresh is not None and info.refresh.version == fetched["refresh"]["version"]
        await service.close()

    @pytest.mark.asyncio
    async def test_metadata_applies_column_permission_filtering(self) -> None:
        """Refresh status never reintroduces columns a policy hides."""
        store = _FakeStore()
        service, manager = await _bind(store, _Fetcher(_orders()))
        await manager.fetch_dataset("orders")

        class _Guard:
            async def filter_columns(self, ctx: Any, name: str, columns: list[str]) -> list[str]:
                return [column for column in columns if column != "region"]

        manager._policy_guard = _Guard()  # type: ignore[assignment]
        manager._get_current_pctx = lambda: object()  # type: ignore[method-assign]
        metadata = await manager.get_metadata("orders", include_samples=True)
        fetched = await manager.fetch_dataset("orders")

        assert "region" not in metadata["columns"] and "region" not in metadata["column_types"]
        assert all("region" not in row for row in metadata["sample_rows"])
        assert "refresh" in metadata and "region" not in fetched["columns"] and "refresh" in fetched
        await service.close()

    @pytest.mark.asyncio
    async def test_failures_are_safe_and_never_mark_the_entry_unavailable(self) -> None:
        """A first failure returns no rows with its code; a later one keeps the last good rows readable."""
        store = _FakeStore()
        clock = _Clock()
        fetcher = _Fetcher(RuntimeError("postgresql://user:hunter2@db/prod exploded"))
        service, manager = await _bind(store, fetcher, clock=clock)
        entry = manager._datasets["orders"]

        failed = await manager.fetch_dataset("orders")

        assert failed["status"] == "error" and failed["error_code"] == "refresh_fetch_failed"
        assert "hunter2" not in repr(failed) and "data" not in failed
        assert failed["refresh"]["version"] is None and failed["refresh"]["activity"] == "error"
        assert entry.unavailable_reason is None and entry.to_info().available is True

        fetcher.results = [_orders(2), RuntimeError("boom")]
        good = await manager.fetch_dataset("orders")
        clock.advance(10)
        retained = await manager.fetch_dataset("orders", force_refresh=True)

        assert good["status"] == "materialized" and retained["error_code"] == "refresh_fetch_failed"
        assert retained["refresh"]["version"] == good["refresh"]["version"]
        assert retained["refresh"]["age_seconds"] == 10
        assert entry.unavailable_reason is None and entry._df is not None and len(entry._df) == 2
        metadata = await manager.get_metadata("orders")
        assert metadata["shape"] == {"rows": 2, "columns": 2}
        assert metadata["refresh"]["error_code"] == "refresh_fetch_failed"
        await service.close()

    @pytest.mark.asyncio
    async def test_in_progress_reports_last_known_status_without_rows(self) -> None:
        """A forced call that loses the lease reports ``refresh_in_progress`` and no new success."""
        store = _FakeStore()
        gate = asyncio.Event()
        fetcher = _Fetcher(_orders(), gate=gate)
        service, manager = await _bind(store, fetcher)
        running = asyncio.create_task(service.refresh(manager, "orders"))
        await fetcher.started.wait()

        busy = await manager.fetch_dataset("orders", force_refresh=True)

        assert busy["error_code"] == "refresh_in_progress" and "data" not in busy
        assert busy["refresh"]["activity"] == "running" and busy["refresh"]["version"] is None
        gate.set()
        await running
        assert len(fetcher.calls) == 1
        await service.close()

    @pytest.mark.asyncio
    async def test_expired_and_newer_versions_are_reported_honestly(self) -> None:
        """Old data stays readable with an explicit notice; an unadopted newer version is ``latest_version``."""
        store = _FakeStore()
        clock = _Clock()
        service, manager = await _bind(store, _Fetcher(_orders(2)), clock=clock)
        await manager.fetch_dataset("orders")
        clock.advance(2000)

        expired = await manager.fetch_dataset("orders")
        metadata = await manager.get_metadata("orders")

        assert expired["refresh"]["freshness"] == "expired" and expired["status"] == "materialized"
        assert any("expired" in warning for warning in expired["warnings"])
        assert "expired" in metadata["refresh_notice"]
        assert metadata["refresh"]["age_seconds"] == 2000

        binding = manager._datasets["orders"]._refresh_binding
        control = store.controls[service._keys(binding.identity)[0]]
        control["current_version"] = "newer:9"
        status = await manager._refresh_status(manager._datasets["orders"])
        assert status is not None and status.latest_version == "newer:9"
        assert status.version == service._snapshots[binding.identity].version
        await service.close()

    @pytest.mark.asyncio
    async def test_bound_setters_and_direct_materialize_fail_loudly(self) -> None:
        """No legacy write path may silently modify or copy the shared rows."""
        store = _FakeStore()
        fetcher = _Fetcher(_orders())
        service, manager = await _bind(store, fetcher)
        entry = manager._datasets["orders"]
        await manager.fetch_dataset("orders")
        rows = entry._df.copy()

        for write in (
            lambda: setattr(entry, "_df", pd.DataFrame({"x": [1]})),
            lambda: setattr(entry, "_column_types", {"x": "integer"}),
            lambda: setattr(entry, "df", pd.DataFrame({"x": [1]})),
        ):
            with pytest.raises(DatasetRefreshError) as rejected:
                write()
            assert rejected.value.code == "refresh_config_conflict"
        with pytest.raises(DatasetRefreshError):
            await entry.materialize(force=True)
        pd.testing.assert_frame_equal(entry._df, rows)
        assert entry._frame is None and len(fetcher.calls) == 1
        await service.close()

    @pytest.mark.asyncio
    async def test_computed_column_mutation_is_rejected(self) -> None:
        """The definition of a bound entry is fixed."""
        store = _FakeStore()
        service, manager = await _bind(store, _Fetcher(_orders()))
        await manager.fetch_dataset("orders")
        entry = manager._datasets["orders"]

        message = await manager.add_computed_column(
            "orders", "double", "math_operation", ["order_id", "order_id"], operation="add"
        )

        assert "refresh_config_conflict" in message
        assert entry._computed_columns == [] and "double" not in entry._df.columns
        await service.close()

    @pytest.mark.asyncio
    async def test_eviction_is_harmless_for_bound_entries(self) -> None:
        """Entry, manager, per-turn table and bulk eviction never drop a shared version."""
        store = _FakeStore()
        service, manager = await _bind_table(store, _Fetcher(_orders()))
        session = _session_of(manager)
        await manager.fetch_dataset("orders")
        entry = manager._datasets["orders"]
        rows = entry._df

        entry.evict()
        assert manager.evict_table_sources() == 0 and session.evict_table_sources() == 0
        assert "managed" in manager.evict("orders") and "managed" in await manager.evict_dataset("orders")
        manager.deactivate("orders")
        assert manager.evict_unactive() == "Evicted 0 inactive datasets from memory."
        assert manager.evict_all() == "Evicted 0 datasets from memory."

        assert entry._df is rows and session._datasets["orders"]._df is rows
        again = await session.fetch_dataset("orders")
        assert again["status"] == "materialized"
        await service.close()

    @pytest.mark.asyncio
    async def test_two_managers_share_one_snapshot_without_copying(self) -> None:
        """Sessions share the agent's entry; one session's fetch is seen by all, no frame is stored per session."""
        store = _FakeStore()
        fetcher = _Fetcher(_orders(4))
        service, manager = await _bind(store, fetcher)
        session = _session_of(manager)

        result = await session.fetch_dataset("orders")

        assert result["status"] == "materialized" and len(fetcher.calls) == 1
        assert manager._datasets["orders"]._df is session._datasets["orders"]._df
        assert (await manager.fetch_dataset("orders"))["refresh"]["version"] == result["refresh"]["version"]
        assert len(fetcher.calls) == 1
        assert manager._datasets["orders"]._frame is None
        await service.close()

    @pytest.mark.asyncio
    async def test_owner_remove_requires_unbind_but_session_remove_is_local(self) -> None:
        """The owner cannot drop a still-bound dataset synchronously; sessions only forget their reference."""
        store = _FakeStore()
        service, manager = await _bind(store, _Fetcher(_orders()))
        session = _session_of(manager)
        binding = manager._datasets["orders"]._refresh_binding

        assert session.remove("orders") == "Dataset 'orders' removed"
        assert "orders" not in session._datasets
        assert manager._datasets["orders"]._refresh_binding is binding

        with pytest.raises(DatasetRefreshError) as rejected:
            manager.remove("orders")
        assert rejected.value.code == "refresh_config_conflict"
        assert "await service.unbind(manager, name)" in str(rejected.value)
        assert "orders" in manager._datasets and service._bindings[binding.identity] is binding
        manager._datasets["orders"].protected = False  # the tool refuses protected entries before ``remove``
        assert (await manager.remove_dataset("orders")).startswith("Error:")

        await service.unbind(manager, "orders")
        assert manager.remove("orders") == "Dataset 'orders' removed"
        await service.close()

    @pytest.mark.asyncio
    async def test_lazy_loaders_use_the_snapshot_not_the_legacy_loader(self) -> None:
        """``get_active_dataframes_lazy`` never calls the query loader for a bound entry."""
        store = _FakeStore()
        service, manager = await _bind(store, _Fetcher(_orders()))
        calls: list[Any] = []

        async def loader(slugs: Any) -> dict[str, pd.DataFrame]:
            calls.append(slugs)
            return {"orders": pd.DataFrame({"legacy": [1]})}

        manager.set_query_loader(loader)
        assert await manager.get_active_dataframes_lazy() == {}
        await manager.fetch_dataset("orders")
        frames = await manager.get_active_dataframes_lazy()

        assert calls == [] and list(frames) == ["orders"]
        assert frames["orders"] is manager._datasets["orders"]._df
        assert manager.get_active_dataframes()["orders"] is frames["orders"]
        await service.close()

    @pytest.mark.asyncio
    async def test_guide_describes_bound_tables_as_managed_data(self) -> None:
        """The prompt guide never tells the LLM to write SQL for a bound table."""
        store = _FakeStore()
        service, manager = await _bind_table(store, _Fetcher(_orders()))

        unloaded = manager._generate_dataframe_guide()
        assert "Managed data" in unloaded and "Do NOT write SQL" in unloaded
        assert "SELECT col1" not in unloaded and "AGGREGATION REQUIRED" not in unloaded

        await manager.fetch_dataset("orders")
        loaded = manager._generate_dataframe_guide()
        assert "Managed data" in loaded and "Freshness" in loaded
        await service.close()

    @pytest.mark.asyncio
    async def test_unbound_entries_keep_legacy_behavior_without_a_service(self) -> None:
        """An unconfigured manager needs no service or Redis and returns no refresh state."""
        manager = DatasetManager(generate_guide=False)
        manager.add_dataframe("sales", pd.DataFrame({"amount": [1, 2, 3]}))
        entry = manager._datasets["sales"]

        fetched = await manager.fetch_dataset("sales")
        metadata = await manager.get_metadata("sales")

        assert fetched["status"] == "materialized" and "refresh" not in fetched
        assert "refresh" not in metadata and entry.to_info().refresh is None
        assert entry._frame is not None and entry._refresh_bound() is None
        entry.evict()
        assert entry._frame is None
        assert await manager.add_computed_column("sales", "x", "nope", ["amount"]) != ""
        assert manager.remove("sales") == "Dataset 'sales' removed"

    def test_lifecycle_methods_are_never_tools(self) -> None:
        """No refresh lifecycle or snapshot method is exposed, even with admin tools enabled."""
        forbidden = ("refresh", "bind", "unbind", "set_policy", "adopt", "snapshot", "run_due", "close")
        for manager in (
            DatasetManager(generate_guide=False),
            DatasetManager(generate_guide=False, expose_admin_tools=True),
        ):
            names = [tool.name for tool in manager.get_tools()]
            assert "dataset_fetch_dataset" in names or any(name.endswith("fetch_dataset") for name in names)
            assert not [name for name in names if any(word in name for word in forbidden)]
