"""FEAT-1089 — the audio WebSocket gives the stock validator the connection's request."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

from parrot.core.ws_auth import TokenValidator
from parrot_formdesigner.api.audio_ws import AudioFormWSHandler


async def test_stock_validator_receives_the_request(monkeypatch) -> None:
    validate = AsyncMock(return_value="user")
    monkeypatch.setattr(TokenValidator, "validate", validate)
    handler = MagicMock()
    handler._token_validator = TokenValidator()
    request = MagicMock()

    assert await AudioFormWSHandler._validate_token(handler, "token", request) == "user"
    validate.assert_awaited_once_with("token", request=request)


async def test_injected_validator_keeps_its_one_argument_contract() -> None:
    class _Validator:
        async def validate(self, token: str) -> str:
            return f"user-of-{token}"

    handler = MagicMock()
    handler._token_validator = _Validator()

    assert await AudioFormWSHandler._validate_token(handler, "abc", MagicMock()) == "user-of-abc"
