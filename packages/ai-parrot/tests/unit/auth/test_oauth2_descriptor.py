from pathlib import Path

import pytest

from parrot.auth.oauth2.descriptor import (
    OAuth2ProviderDescriptor,
    PostExchangeHookRegistry,
    StandardOAuth2Manager,
    load_provider_descriptors,
)

BASE = {
    "provider_id": "dummy",
    "display_name": "Dummy",
    "authorization_url": "https://idp/authorize",
    "token_url": "https://idp/token",
    "default_scopes": ["read"],
}


class _ExchangeResponse:
    """Minimal async response double for the token exchange."""

    status = 200

    async def __aenter__(self) -> "_ExchangeResponse":
        """Enter the response context."""
        return self

    async def __aexit__(self, exc_type: object, exc: BaseException | None, traceback: object) -> None:
        """Exit the response context."""

    async def json(self) -> dict[str, str]:
        """Return a minimal token response."""
        return {"access_token": "access-token"}


class _ExchangeSession:
    """Capture token endpoint form submissions without network I/O."""

    closed = False

    def __init__(self) -> None:
        self.posts: list[tuple[str, dict[str, str]]] = []

    def post(self, url: str, *, data: dict[str, str]) -> _ExchangeResponse:
        """Record a token form and return an async response context."""
        self.posts.append((url, dict(data)))
        return _ExchangeResponse()


def _exchange_manager(
    session: _ExchangeSession,
    *,
    extra_authorize_params: dict[str, str] | None = None,
    client_type: str = "confidential",
) -> StandardOAuth2Manager:
    """Build a manager with a local HTTP session double."""
    descriptor = OAuth2ProviderDescriptor.model_validate(
        {
            **BASE,
            "extra_authorize_params": extra_authorize_params or {},
            "client_type": client_type,
        }
    )
    return StandardOAuth2Manager(
        descriptor,
        client_id="client-id",
        client_secret="client-secret" if client_type == "confidential" else None,
        redirect_uri="https://client.example/callback",
        redis_client=object(),
        http_session=session,
    )


def test_descriptor_validation_and_secrets_from_conf():
    assert load_provider_descriptors([BASE])[0].provider_id == "dummy"
    with pytest.raises(ValueError, match="dummy"):
        load_provider_descriptors([{**BASE, "pkce": "sometimes"}])
    for secret_key in ("client_id", "client_secret", "redirect_uri"):
        with pytest.raises(ValueError) as exc_info:
            load_provider_descriptors([{**BASE, secret_key: "secret-value"}])
        assert "secret-value" not in str(exc_info.value)
    with pytest.raises(ValueError):
        load_provider_descriptors([BASE, BASE])


def test_post_exchange_hook_registry_is_typed():
    reg = PostExchangeHookRegistry()
    with pytest.raises(KeyError):
        reg.get("parrot.auth.jira_oauth:hook")

    async def hook(manager, payload, token_set):
        return token_set

    reg.register("noop", hook)
    assert reg.get("noop") is hook


def test_load_provider_descriptors_accepts_yaml_path_and_provider_mapping(tmp_path: Path):
    descriptor_file = tmp_path / "providers.yaml"
    descriptor_file.write_text(
        "providers:\n  - provider_id: yaml\n    display_name: YAML\n    authorization_url: https://idp/authorize\n    token_url: https://idp/token\n    default_scopes: [read]\n",
        encoding="utf-8",
    )

    descriptors = load_provider_descriptors(descriptor_file)

    assert descriptors == [
        OAuth2ProviderDescriptor(
            provider_id="yaml",
            display_name="YAML",
            authorization_url="https://idp/authorize",
            token_url="https://idp/token",
            default_scopes=["read"],
        )
    ]


def test_registry_rejects_invalid_registration():
    reg = PostExchangeHookRegistry()
    with pytest.raises(TypeError):
        reg.register("invalid", object())
    with pytest.raises(ValueError):
        reg.register("  ", lambda: None)


@pytest.mark.asyncio
@pytest.mark.parametrize("client_type", ["confidential", "public"])
async def test_exchange_preserves_resource_without_forwarding_authorize_extras(client_type: str) -> None:
    """Send only the descriptor resource alongside the standard exchange form."""
    session = _ExchangeSession()
    resource = "https://resource.example/mcp?scope=read"
    manager = _exchange_manager(
        session,
        client_type=client_type,
        extra_authorize_params={"resource": resource, "audience": "not-authorized-for-token"},
    )

    await manager._exchange_code("authorization-code", "pkce-verifier")

    expected = {
        "grant_type": "authorization_code",
        "code": "authorization-code",
        "redirect_uri": "https://client.example/callback",
        "client_id": "client-id",
        "code_verifier": "pkce-verifier",
        "resource": resource,
    }
    if client_type == "confidential":
        expected["client_secret"] = "client-secret"
    assert session.posts == [(BASE["token_url"], expected)]


@pytest.mark.asyncio
async def test_exchange_without_resource_keeps_the_existing_form() -> None:
    """Do not add a resource or any authorization-only extras when absent."""
    session = _ExchangeSession()
    manager = _exchange_manager(session, extra_authorize_params={"audience": "authorization-only"})

    await manager._exchange_code("authorization-code", "pkce-verifier")

    assert session.posts == [
        (
            BASE["token_url"],
            {
                "grant_type": "authorization_code",
                "code": "authorization-code",
                "redirect_uri": "https://client.example/callback",
                "client_id": "client-id",
                "client_secret": "client-secret",
                "code_verifier": "pkce-verifier",
            },
        )
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "resource",
    ["", "/relative", "https://resource.example/mcp#fragment", "https://resource.example/mcp#"],
)
async def test_exchange_rejects_invalid_resource_before_opening_http(
    resource: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject empty, relative, and fragment-bearing resources before session access."""
    manager = _exchange_manager(_ExchangeSession(), extra_authorize_params={"resource": resource})

    async def fail_get_session() -> object:
        raise AssertionError("invalid resource must be rejected before opening HTTP")

    monkeypatch.setattr(manager, "_get_session", fail_get_session)
    with pytest.raises(ValueError, match="resource"):
        await manager._exchange_code("authorization-code", "pkce-verifier")
