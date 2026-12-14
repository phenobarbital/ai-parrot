"""Contract and service regression tests for FEAT-1027."""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from parrot.tools.dataset_manager.refresh import (
    DatasetRefreshConfig,
    DatasetRefreshError,
    DatasetRefreshPolicy,
    DatasetRefreshRecipe,
    DatasetRefreshStatus,
    REFRESH_ERROR_CODES,
    RESERVED_CONDITION_KEYS,
)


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
