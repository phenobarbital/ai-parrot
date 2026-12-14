"""Contract and candidate-preparation regression tests for FEAT-1027."""

import os
from datetime import date, datetime, timezone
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
