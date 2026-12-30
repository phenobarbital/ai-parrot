"""Unit tests for parrot.auth.pbac.setup_pbac().

Tests cover:
- Successful initialization with valid YAML policies.
- Graceful degradation when policy directory is missing.
- Graceful degradation when policy directory is empty.
- Graceful degradation when navigator-auth is unavailable.
"""

from __future__ import annotations

import pytest
import yaml
from pathlib import Path
from unittest.mock import MagicMock, patch

pytest_plugins = ["anyio"]


@pytest.fixture
def sample_policies_dir(tmp_path: Path) -> Path:
    """Create a temporary directory with a valid policy YAML file."""
    policy = {
        "version": "1.0",
        "defaults": {"effect": "deny"},
        "policies": [
            {
                "name": "test_allow_all_tools",
                "effect": "allow",
                "resources": ["tool:*"],
                "actions": ["tool:execute"],
                "subjects": {"groups": ["*"]},
                "priority": 10,
            }
        ],
    }
    (tmp_path / "test.yaml").write_text(yaml.dump(policy))
    return tmp_path


@pytest.fixture
def empty_policies_dir(tmp_path: Path) -> Path:
    """Create a temporary empty directory (no YAML files)."""
    return tmp_path


def test_setup_pbac_returns_none_when_dir_missing(tmp_path: Path):
    """Missing policy directory returns (None, None, None)."""
    from aiohttp import web
    from parrot.auth.pbac import setup_pbac

    app = web.Application()
    missing = str(tmp_path / "nonexistent_subdir")
    pdp, evaluator, guardian = setup_pbac(app, policy_dir=missing)

    assert pdp is None
    assert evaluator is None
    assert guardian is None


def test_setup_pbac_empty_dir_initializes_zero_policies(empty_policies_dir: Path):
    """Empty policy directory initializes PBAC with zero policies (deny-by-default)."""
    from aiohttp import web

    try:
        from navigator_auth.abac.pdp import PDP  # noqa: F401
    except ImportError:
        pytest.skip("navigator-auth not installed")

    from parrot.auth.pbac import setup_pbac

    app = web.Application()

    # PDP.setup() registers on_startup; we don't want to run the full startup
    with patch("navigator_auth.abac.pdp.PDP.setup") as mock_setup:
        mock_setup.return_value = None

        def _fake_setup(a):
            a["security"] = MagicMock()
            a["abac"] = MagicMock()

        mock_setup.side_effect = _fake_setup

        pdp, evaluator, guardian = setup_pbac(app, policy_dir=str(empty_policies_dir))

    assert pdp is not None
    assert evaluator is not None
    # Zero policies loaded from empty dir
    assert evaluator.get_stats()["policy_count"] == 0


def test_setup_pbac_with_policies_loads_and_registers(sample_policies_dir: Path):
    """Valid policies directory initializes PDP, evaluator and registers security."""
    from aiohttp import web

    try:
        from navigator_auth.abac.pdp import PDP  # noqa: F401
    except ImportError:
        pytest.skip("navigator-auth not installed")

    from parrot.auth.pbac import setup_pbac

    app = web.Application()

    with patch("navigator_auth.abac.pdp.PDP.setup") as mock_setup:

        def _fake_setup(a):
            a["security"] = MagicMock()
            a["abac"] = MagicMock()

        mock_setup.side_effect = _fake_setup

        pdp, evaluator, guardian = setup_pbac(app, policy_dir=str(sample_policies_dir))

    assert pdp is not None
    assert evaluator is not None
    assert guardian is not None
    assert evaluator.get_stats()["policy_count"] == 1


def test_setup_pbac_cache_ttl_applied(sample_policies_dir: Path):
    """PolicyEvaluator is created with the specified cache_ttl_seconds."""
    from aiohttp import web

    try:
        from navigator_auth.abac.pdp import PDP  # noqa: F401
    except ImportError:
        pytest.skip("navigator-auth not installed")

    from parrot.auth.pbac import setup_pbac

    app = web.Application()
    custom_ttl = 60

    with patch("navigator_auth.abac.pdp.PDP.setup") as mock_setup:

        def _fake_setup(a):
            a["security"] = MagicMock()
            a["abac"] = MagicMock()

        mock_setup.side_effect = _fake_setup

        _, evaluator, _ = setup_pbac(app, policy_dir=str(sample_policies_dir), cache_ttl=custom_ttl)

    assert evaluator is not None
    assert evaluator._cache_ttl == custom_ttl


def test_setup_pbac_navigator_auth_unavailable(tmp_path: Path):
    """If navigator-auth is not installed, returns (None, None, None) gracefully."""
    from aiohttp import web
    from parrot.auth import pbac as pbac_module

    app = web.Application()
    # A None entry in sys.modules makes `from navigator_auth.abac.pdp import PDP` raise ImportError.
    with patch.dict("sys.modules", {"navigator_auth.abac.pdp": None}):
        with patch.object(pbac_module, "PARROT_SAAS_MODE", False):
            result = pbac_module.setup_pbac(app, policy_dir=str(tmp_path))

    assert result == (None, None, None)


def test_setup_pbac_is_idempotent_per_app(sample_policies_dir: Path):
    """A second call on the same app reuses the registered PDP (no second setup)."""
    from aiohttp import web

    try:
        from navigator_auth.abac.middleware import abac_middleware
    except ImportError:
        pytest.skip("navigator-auth not installed")

    from parrot.auth.pbac import setup_pbac

    app = web.Application()
    first = setup_pbac(app, policy_dir=str(sample_policies_dir))
    startup_hooks = len(app.on_startup)
    second = setup_pbac(app, policy_dir=str(sample_policies_dir))

    assert first[0] is not None
    assert first[0].evaluator is first[1]
    assert second[0] is first[0]
    assert second[1] is first[1]
    assert second[0].evaluator is first[1]
    assert second[2] is first[2]
    assert len(app.on_startup) == startup_hooks
    assert list(app.middlewares).count(abac_middleware) == 1


@pytest.mark.asyncio
async def test_real_handler_policy_diagnostics_and_decisions():
    """Diagnostics do not grant permissions on either identity URI."""
    from aiohttp import web
    from aiohttp.test_utils import make_mocked_request
    from navigator_auth import AuthHandler
    from navigator_auth.abac.context import EvalContext
    from navigator_auth.abac.policies.abstract import PolicyEffect
    from navigator_auth.abac.policies.resources import ResourceType
    from navigator_auth.decorators import policy_allows
    from navigator_auth.handlers.clients import ClientManager
    from navigator_auth.handlers.mfa import setup_mfa_routes
    from parrot.auth.pbac import setup_pbac

    app = web.Application()
    AuthHandler(app_name="auth", enable_authdb=False).setup(app)
    ClientManager.configure(app, "/api/v1/clients")
    if "mfa_admin_access" not in app.get("abac_required_policies", {}):
        setup_mfa_routes(app, app.router)
    policy_dir = Path(__file__).resolve().parents[4] / "policies"
    pdp, evaluator, _ = setup_pbac(app, policy_dir=str(policy_dir))
    assert pdp is not None
    missing = pdp.missing_required_policies(app)
    assert "user_identities_admin_access" not in missing
    assert {"api_keys_admin_access", "clients_admin_access", "mfa_admin_access"} <= missing.keys()

    for role in ("superuser", "user"):
        identity = {"username": role, "groups": [role]}
        request = make_mocked_request("GET", "/")
        ctx = EvalContext(request, identity, identity, None)
        for uri in ("/api/v1/user_identity", "/api/v1/user_identity/123", "/api/v1/user/identities/123"):
            for action in ("identity:read", "identity:revoke", "identity:delete"):
                result = evaluator.check_access(ctx, ResourceType.URI, uri, action)
                expected = (
                    PolicyEffect.ALLOW if role == "superuser" and uri == "/api/v1/user_identity" else PolicyEffect.DENY
                )
                assert result.effect == expected
        for policy, uri, action in (
            ("api_keys_admin_access", "/api/v1/api_keys/123", "apikey:revoke"),
            ("clients_admin_access", "/api/v1/clients/123", "client:update"),
            ("mfa_admin_access", "/auth/mfa/123", "mfa:disenroll"),
        ):
            request = make_mocked_request("DELETE", uri, app=app)
            allowed, _, _ = await policy_allows(policy, request, action=action, resource=uri)
            assert not allowed


@pytest.mark.asyncio
async def test_real_auth_and_pbac_startup_preserves_evaluator():
    """Real aiohttp startup preserves the evaluator and middleware identity."""
    from aiohttp import web
    from aiohttp.test_utils import make_mocked_request
    from navigator_auth import AuthHandler
    from navigator_auth.abac.context import EvalContext
    from navigator_auth.abac.middleware import abac_middleware
    from navigator_auth.abac.policies.abstract import PolicyEffect
    from navigator_auth.abac.policies.resources import ResourceType
    from parrot.auth.pbac import setup_pbac

    app = web.Application()
    AuthHandler(app_name="auth", enable_authdb=False).setup(app)
    policy_dir = Path(__file__).resolve().parents[4] / "policies"
    pdp, evaluator, guardian = setup_pbac(app, policy_dir=str(policy_dir))
    assert pdp is not None
    identity = {"username": "admin", "groups": ["superuser"]}
    ctx = EvalContext(make_mocked_request("GET", "/"), identity, identity, None)

    def decision():
        return evaluator.check_access(ctx, ResourceType.URI, "/api/v1/user_identity", "identity:read").effect

    assert decision() == PolicyEffect.ALLOW
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        assert pdp.evaluator is evaluator
        assert app["policy_evaluator"] is evaluator
        assert setup_pbac(app, policy_dir=str(policy_dir)) == (pdp, evaluator, guardian)
        assert list(app.middlewares).count(abac_middleware) == 1
        assert decision() == PolicyEffect.ALLOW
    finally:
        await runner.cleanup()
