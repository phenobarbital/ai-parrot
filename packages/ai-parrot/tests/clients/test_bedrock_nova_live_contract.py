"""Offline checks for FEAT-1015 live-test evidence; never invoke AWS inference.

These tests exercise the private helpers of
``test_bedrock_nova_live_e2e.py`` without AWS access and without inheriting
that module's ``real_llm``/``skipif`` marks (imported functions do not carry
the source module's ``pytestmark``). They prove the availability classifier
is fail-closed (AC22), that L3's bearer construction is isolated from
profiles and ambient SigV4 credentials (AC23), and that L2's failing-tool
evidence cannot be satisfied by an empty, successful or unrelated record
(AC24).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, List

import pytest

from parrot.models.basic import ToolCall

try:  # pytest's sibling-module import convention (rootdir on sys.path)
    from test_bedrock_nova_live_e2e import (
        _assert_failing_tool_evidence,
        _is_model_unavailable,
        _make_key_auth_client,
    )
except ModuleNotFoundError:  # importlib mode: load the sibling file explicitly
    import importlib.util
    from pathlib import Path

    _spec = importlib.util.spec_from_file_location(
        "test_bedrock_nova_live_e2e",
        Path(__file__).with_name("test_bedrock_nova_live_e2e.py"),
    )
    _module = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_module)
    _assert_failing_tool_evidence = _module._assert_failing_tool_evidence
    _is_model_unavailable = _module._is_model_unavailable
    _make_key_auth_client = _module._make_key_auth_client


def _converse_error(code: Any = None, message: Any = None) -> SimpleNamespace:
    """Build a botocore-shaped Converse error double.

    Args:
        code: Value for ``response["Error"]["Code"]`` (any type).
        message: Value for ``response["Error"]["Message"]`` (any type).

    Returns:
        A ``SimpleNamespace`` with a botocore ``ClientError``-shaped
        ``response`` mapping.
    """
    return SimpleNamespace(response={"Error": {"Code": code, "Message": message}})


def _mantle_error(status: Any = None, message: Any = None) -> SimpleNamespace:
    """Build an OpenAI-SDK-shaped Mantle error double.

    Args:
        status: Value for ``status_code`` (any type).
        message: Provider message carried on ``body["message"]`` (any type).

    Returns:
        A ``SimpleNamespace`` with ``status_code`` and a ``body`` mapping.
    """
    return SimpleNamespace(status_code=status, body={"message": message})


def test_live_unavailability_classifier() -> None:
    """Only allowlisted structured provider errors may skip a model."""
    # ── Positive cases: both wires, every allowlisted combination. ──
    assert _is_model_unavailable(_converse_error("AccessDeniedException", "Model access denied")) is True
    assert _is_model_unavailable(_converse_error("AccessDeniedException", "model is not authorized")) is True
    assert _is_model_unavailable(_converse_error("AccessDeniedException", "You don't have access to the model")) is True
    assert _is_model_unavailable(_converse_error("ResourceNotFoundException", "model not found")) is True
    assert _is_model_unavailable(_converse_error("ResourceNotFoundException", "Model does not exist")) is True
    # Case-insensitive comparison.
    assert _is_model_unavailable(_converse_error("AccessDeniedException", "MODEL ACCESS DENIED")) is True
    assert _is_model_unavailable(_mantle_error(403, "model access denied")) is True
    assert _is_model_unavailable(_mantle_error(403, "not authorized for this model")) is True
    assert _is_model_unavailable(_mantle_error(404, "model not found")) is True
    assert _is_model_unavailable(_mantle_error(404, "the model does not exist")) is True

    # ── Negative cases: everything else fails closed. ──
    # Every ValidationException — malformed tool history or promptCaching —
    # is a request bug, never an availability skip.
    assert _is_model_unavailable(_converse_error("ValidationException", "model not found")) is False
    assert (
        _is_model_unavailable(
            _converse_error("ValidationException", "The toolConfig field must be defined when using toolUse")
        )
        is False
    )
    assert (
        _is_model_unavailable(_converse_error("ValidationException", "promptCaching is not supported for this model"))
        is False
    )
    # Allowlisted code/status without the model-specific message evidence.
    assert _is_model_unavailable(_converse_error("AccessDeniedException", "access denied")) is False
    assert _is_model_unavailable(_converse_error("ResourceNotFoundException", "not found")) is False
    assert _is_model_unavailable(_mantle_error(403, "access denied")) is False
    assert _is_model_unavailable(_mantle_error(404, "not found")) is False
    # An unrelated resource, not the model.
    assert _is_model_unavailable(_converse_error("AccessDeniedException", "bucket access denied")) is False
    assert _is_model_unavailable(_converse_error("ResourceNotFoundException", "bucket not found")) is False
    # Bad credentials / authentication failures are not availability.
    assert (
        _is_model_unavailable(
            _converse_error("UnrecognizedClientException", "The security token included in the request is invalid")
        )
        is False
    )
    assert (
        _is_model_unavailable(
            _converse_error("InvalidSignatureException", "The request signature we calculated does not match")
        )
        is False
    )
    assert _is_model_unavailable(_converse_error("ExpiredTokenException", "The security token has expired")) is False
    assert _is_model_unavailable(_mantle_error(401, "model access denied")) is False
    # Generic status codes without the allowlisted message evidence.
    assert _is_model_unavailable(_mantle_error(403, "forbidden")) is False
    assert _is_model_unavailable(_mantle_error(404, "resource missing")) is False
    assert _is_model_unavailable(_mantle_error(500, "model access denied")) is False
    # DNS / connection / timeout shapes carry no structured provider error.
    assert _is_model_unavailable(SimpleNamespace(response=None)) is False
    assert _is_model_unavailable(SimpleNamespace()) is False
    assert _is_model_unavailable(TimeoutError("model access denied")) is False
    assert _is_model_unavailable(ConnectionError("could not be resolved: model not found")) is False
    # Malformed / unknown shapes: missing structured fields fail closed.
    assert _is_model_unavailable(_converse_error(None, "model access denied")) is False
    assert _is_model_unavailable(_converse_error("AccessDeniedException", None)) is False
    assert _is_model_unavailable(SimpleNamespace(response={"Error": {}})) is False
    assert _is_model_unavailable(SimpleNamespace(response="not-a-dict")) is False
    assert _is_model_unavailable(_mantle_error("403", "model access denied")) is False
    assert _is_model_unavailable(_mantle_error(403, None)) is False
    assert _is_model_unavailable(RuntimeError("model access denied")) is False


@pytest.mark.asyncio
async def test_live_key_auth_isolated_from_profiles(monkeypatch: pytest.MonkeyPatch) -> None:
    """Explicit bearer remains selected over profiles and ambient SigV4 credentials."""
    # Seed a profile key pair and ambient SigV4 variables: the explicit
    # bearer key must still be the only resolved credential.
    monkeypatch.setattr(
        "parrot.clients.amazon.bedrock.AWS_CREDENTIALS",
        {"bedrock": {"aws_key": "AKIA-PROFILE", "aws_secret": "profile-secret"}},
    )
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIA-AMBIENT")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "ambient-secret")

    client = _make_key_auth_client(monkeypatch, api_key="ABSK-DUMMY-KEY", region="us-east-2")
    try:
        # _make_key_auth_client empties the profile map itself, so neither
        # the seeded profile nor the ambient variables may resolve.
        assert client._aws_access_key is None
        assert client._aws_secret_key is None
        assert client._aws_session_token is None
        assert client._aws_bearer_token == "ABSK-DUMMY-KEY"
        # Open the SDK client locally — construction must not dispatch
        # inference — and assert the bearer auth scheme was pinned.
        sdk_client = await client.get_client()
        assert sdk_client.meta.config.signature_version == "bearer"
    finally:
        await client.close()


def test_live_failure_evidence_requires_execution() -> None:
    """Empty, unrelated or successful tool evidence cannot pass L2."""
    # An empty list — a direct answer without any tool execution — fails.
    with pytest.raises(AssertionError):
        _assert_failing_tool_evidence([])
    # A call to another tool fails.
    with pytest.raises(AssertionError):
        _assert_failing_tool_evidence([ToolCall(id="tu_1", name="next_clue", arguments={}, error="doc_id not found")])
    # A successful read_segments call fails.
    with pytest.raises(AssertionError):
        _assert_failing_tool_evidence(
            [ToolCall(id="tu_2", name="read_segments", arguments={"doc_id": "q03"}, result="segment text")]
        )
    # A read_segments call with an unrelated error fails.
    with pytest.raises(AssertionError):
        _assert_failing_tool_evidence(
            [ToolCall(id="tu_3", name="read_segments", arguments={"doc_id": "q03"}, error="connection reset")]
        )
    # A mixed list — one valid call plus one unrelated error — fails: every
    # recorded call must carry the expected error.
    with pytest.raises(AssertionError):
        _assert_failing_tool_evidence(
            [
                ToolCall(id="tu_4", name="read_segments", arguments={"doc_id": "q03"}, error="doc_id not found"),
                ToolCall(id="tu_5", name="read_segments", arguments={"doc_id": "q03"}, error="timeout"),
            ]
        )
    # Valid recorded evidence passes: one or more read_segments calls, each
    # with a doc_id-not-found error.
    valid: List[ToolCall] = [
        ToolCall(id="tu_6", name="read_segments", arguments={"doc_id": "q03"}, error="doc_id not found"),
        ToolCall(id="tu_7", name="read_segments", arguments={"doc_id": "q03"}, error="doc_id not found"),
    ]
    _assert_failing_tool_evidence(valid)
