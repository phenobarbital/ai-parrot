"""Gated FEAT-1015 live proof for Nova Converse and Bedrock Mantle.

These tests make **real, billable** calls to AWS Bedrock. They are marked
``real_llm`` and are skipped unless ``PARROT_TEST_REAL_LLM=1`` is set exactly
(``tests/conftest.py`` applies the marker-level skip; the module-level
``skipif`` below additionally rejects accidental values such as ``"0"``).

Scenarios (spec §4):

- L1 ``test_answer_at_max_iterations``: a tool that always asks to be called
  again must produce exactly 3 executed tool rounds, 5 model requests
  (``usage.extra_usage["rounds"] == 5``), a non-empty synthesis answer and the
  ``max_iterations_reached`` marker — on all four Nova text models.
- L2 ``test_failing_tool_is_bounded``: a tool that always raises must still be
  bounded at 3 executed rounds / 5 requests, with at least one recorded
  ``read_segments`` execution and a ``doc_id not found`` error on every
  recorded call (AC24).
- L3 ``test_key_auth_current_botocore``: an isolated explicit bearer key signs
  a request on botocore >= 1.40.61 (AC23).
- L4 ``test_prompt_cache_accepted``: two identical cache-enabled requests
  yield positive cache read/write token counters.
- L5 ``test_mantle_answer_at_max_iterations``: Bedrock Mantle returns a
  non-empty marked synthesis after three tool rounds.

Availability skips are fail-closed: only the structured code/status plus
model-message allowlist of spec §4 may skip a model. Malformed requests,
authentication failures, DNS errors, timeouts and unknown error shapes FAIL.
"""

from __future__ import annotations

import asyncio
import os
from importlib.metadata import version
from typing import Any, Dict, List, Optional, Tuple

import pytest

from parrot.clients.amazon.bedrock import BedrockConverseClient
from parrot.clients.amazon.nova.mantle import BedrockMantleClient
from parrot.models.basic import ToolCall
from parrot.tools.decorators import tool

pytestmark = [
    pytest.mark.real_llm,
    pytest.mark.asyncio,
    pytest.mark.skipif(os.environ.get("PARROT_TEST_REAL_LLM") != "1", reason="Requires PARROT_TEST_REAL_LLM=1"),
]

NOVA_MODELS = ("nova-pro", "nova-lite", "nova-micro", "nova-2-lite")
MANTLE_MODEL = "openai.gpt-oss-120b"

#: Wall-clock deadline for every single model call (spec §4).
CALL_TIMEOUT_SECONDS = 120

#: botocore gained ``Session.get_auth_token(signing_name=...)`` at 1.40.61;
#: below that the static token provider is never called with keywords and L3
#: proves nothing (spec §7).
_MIN_BOTOCORE_BEARER: Tuple[int, ...] = (1, 40, 61)

#: Message evidence required next to the structured code/status (spec §4).
_ACCESS_DENIED_MESSAGES = ("access denied", "not authorized", "don't have access")
_NOT_FOUND_MESSAGES = ("not found", "does not exist")


def _botocore_version_tuple() -> Tuple[int, ...]:
    """Return the installed botocore version as a numeric tuple.

    Returns:
        Numeric version components (e.g. ``(1, 40, 61)``); an empty tuple
        when botocore is not installed or its version cannot be parsed.
    """
    try:
        parts: List[int] = []
        for piece in version("botocore").split("."):
            digits = ""
            for char in piece:
                if not char.isdigit():
                    break
                digits += char
            if digits == "":
                break
            parts.append(int(digits))
        return tuple(parts)
    except Exception:  # noqa: BLE001 - botocore missing or an unparseable version
        return ()


def _structured_error(exc: Exception) -> Tuple[Optional[str], Optional[int], str]:
    """Extract the provider's structured error code/status and message.

    Reads only structured fields — never ``str(exc)``, which may embed the
    request URL or payload (spec §4). Converse (botocore ``ClientError``)
    carries ``response["Error"]["Code"]`` / ``["Message"]``; Mantle (OpenAI
    SDK) carries ``status_code`` plus a provider message on ``body`` /
    ``response``.

    Args:
        exc: The raised provider exception.

    Returns:
        ``(code, status, message)`` — each ``None``/empty when the exception
        does not carry that structured field.
    """
    code: Optional[str] = None
    status: Optional[int] = None
    message = ""
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        error = response.get("Error")
        if isinstance(error, dict):
            raw_code = error.get("Code")
            if isinstance(raw_code, str):
                code = raw_code
            raw_message = error.get("Message")
            if isinstance(raw_message, str):
                message = raw_message
    raw_status = getattr(exc, "status_code", None)
    if isinstance(raw_status, int) and not isinstance(raw_status, bool):
        status = raw_status
    if not message:
        body = getattr(exc, "body", None)
        if isinstance(body, dict):
            raw_message = body.get("message")
            if isinstance(raw_message, str):
                message = raw_message
    if not message:
        sdk_response = getattr(exc, "response", None)
        if sdk_response is not None and not isinstance(sdk_response, dict):
            # OpenAI SDK exception: the httpx response carries the JSON body.
            try:
                payload = sdk_response.json()
            except Exception:  # noqa: BLE001 - unreadable body fails closed
                payload = None
            if isinstance(payload, dict):
                error = payload.get("error")
                if isinstance(error, dict):
                    raw_message = error.get("message")
                    if isinstance(raw_message, str):
                        message = raw_message
                elif isinstance(payload.get("message"), str):
                    message = payload["message"]
    return code, status, message


def _is_model_unavailable(exc: Exception) -> bool:
    """Return True only for the structured provider code/status and message allowlist in §4.

    Converse: ``AccessDeniedException`` requires "model" plus one of
    "access denied" / "not authorized" / "don't have access";
    ``ResourceNotFoundException`` requires "model" plus "not found" or
    "does not exist". Mantle: status 403/404 with the same message evidence.
    Every other error — every ``ValidationException``, a generic 403/404,
    bad credentials, DNS, timeout, malformed or unknown shape — returns
    False (fails the scenario, never skips it). Missing structured fields
    fail closed.

    Args:
        exc: The raised provider exception.

    Returns:
        ``True`` only for an allowlisted model-availability error.
    """
    code, status, message = _structured_error(exc)
    lowered = message.lower()
    if "model" not in lowered:
        return False
    if code == "AccessDeniedException" or status == 403:
        return any(marker in lowered for marker in _ACCESS_DENIED_MESSAGES)
    if code == "ResourceNotFoundException" or status == 404:
        return any(marker in lowered for marker in _NOT_FOUND_MESSAGES)
    return False


def _make_key_auth_client(monkeypatch: pytest.MonkeyPatch, *, api_key: str, region: str) -> BedrockConverseClient:
    """Isolate AWS_CREDENTIALS with monkeypatch and construct a client with explicit bearer key and region.

    No profile or static-key arguments are passed and the profile map is
    emptied, so only the explicit key can resolve. Does not open the SDK
    client.

    Args:
        monkeypatch: Pytest monkeypatch fixture (restores the profile map).
        api_key: Explicit Bedrock API key (bearer token).
        region: AWS region for the Bedrock Runtime endpoint.

    Returns:
        An unopened :class:`BedrockConverseClient`.
    """
    monkeypatch.setattr("parrot.clients.amazon.bedrock.AWS_CREDENTIALS", {})
    return BedrockConverseClient(aws_bearer_token=api_key, region=region)


def _assert_failing_tool_evidence(tool_calls: List[ToolCall]) -> None:
    """Assert a non-empty list of read_segments calls, each with a doc_id-not-found error.

    A direct answer without a tool execution fails this assertion, as does a
    call to another tool, a successful call, or a call whose recorded error
    is unrelated (AC24).

    Args:
        tool_calls: Every :class:`ToolCall` recorded by the ``ask()`` call.

    Raises:
        AssertionError: When the evidence is empty, mis-named, successful or
            carries an unrelated error.
    """
    assert tool_calls, "L2 requires at least one recorded read_segments execution; a direct answer is not evidence"
    for call in tool_calls:
        assert call.name == "read_segments", f"unexpected tool executed: {call.name!r}"
        assert call.error, f"read_segments call {call.id!r} recorded no error"
        assert (
            "doc_id not found" in call.error
        ), f"read_segments call {call.id!r} recorded an unrelated error: {call.error!r}"


def _conf_get(name: str) -> Optional[str]:
    """Read a setting the way the framework does (navconfig, then os.environ).

    Args:
        name: Configuration variable name.

    Returns:
        The configured value, or ``None`` when unset.
    """
    try:
        from navconfig import config

        value = config.get(name)
        if value:
            return value
    except Exception:  # noqa: BLE001 - navconfig unavailable; fall back to the environment
        pass
    return os.environ.get(name)


def _bedrock_api_key() -> Optional[str]:
    """Return the configured Bedrock API key (bearer token), or ``None``."""
    return _conf_get("AWS_BEARER_TOKEN_BEDROCK") or _conf_get("AWS_NOVA_API_KEY")


def _configured_region() -> str:
    """Return the region the clients resolve by configuration (spec verified us-east-2)."""
    return (
        _conf_get("BEDROCK_AWS_REGION") or _conf_get("AWS_NOVA_REGION") or _conf_get("AWS_REGION_NAME") or "us-east-1"
    )


def _skip_unavailable(exc: Exception, *, model: str, region: str) -> None:
    """Skip only an allowlisted availability error; re-raise everything else.

    The skip reason records the model, region, provider code/status and
    provider message only — never credential data (spec §4).

    Args:
        exc: The raised provider exception.
        model: Model under test.
        region: Region the client targeted.

    Raises:
        The original exception when it is not allowlisted.
    """
    if _is_model_unavailable(exc):
        code, status, message = _structured_error(exc)
        pytest.skip(f"{model} unavailable in {region}: code={code!r} status={status!r} message={message[:200]!r}")
    raise exc


@tool
async def next_clue(step: int) -> str:
    """Return a clue and require the next step.

    Args:
        step: Current clue step.

    Returns:
        A clue instructing the model to call this tool again.
    """
    return f"Clue {step}; call next_clue again with step {step + 1}."


@tool
async def read_segments(doc_id: str) -> str:
    """Read segments for the requested document.

    Args:
        doc_id: Document identifier.

    Raises:
        ValueError: Always — the live document does not exist.
    """
    raise ValueError("doc_id not found")


def _executed_tool_rounds(client: BedrockConverseClient) -> List[Any]:
    """Collect ``ClientRoundEvent`` objects emitted by one client.

    Subscribing directly on the client's own registry is reliable here
    because the live scenario awaits the whole ``ask()`` before asserting
    (``_emit_round_event`` checks subscribers before emitting).

    Args:
        client: The client whose events are captured.

    Returns:
        A list that accumulates one event per executed tool round.
    """
    from parrot.core.events.lifecycle.events import ClientRoundEvent

    captured: List[Any] = []

    async def _record(event: Any) -> None:
        captured.append(event)

    client.events.subscribe(ClientRoundEvent, _record)
    return captured


@pytest.mark.parametrize("model", NOVA_MODELS)
async def test_answer_at_max_iterations(model: str) -> None:
    """L1: exactly three tool rounds, five requests, nonempty synthesis and marker."""
    client = BedrockConverseClient()
    round_events = _executed_tool_rounds(client)
    try:
        try:
            result = await asyncio.wait_for(
                client.ask(
                    "Call next_clue with step 1 and keep following its instructions.",
                    model=model,
                    max_tokens=1024,
                    tools=[next_clue],
                    use_tools=True,
                    max_iterations=3,
                ),
                timeout=CALL_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            _skip_unavailable(exc, model=model, region=client._region)
    finally:
        await client.close()

    assert isinstance(result.output, str) and result.output.strip(), f"{model}: empty synthesis answer"
    assert result.metadata.get("max_iterations_reached") is True, f"{model}: missing max_iterations_reached marker"
    assert len(round_events) == 3, f"{model}: expected exactly 3 executed tool rounds, got {len(round_events)}"
    assert (
        result.usage is not None and result.usage.extra_usage.get("rounds") == 5
    ), f"{model}: expected 5 model requests, got {getattr(result.usage, 'extra_usage', {})!r}"


@pytest.mark.parametrize("model", NOVA_MODELS)
async def test_failing_tool_is_bounded(model: str) -> None:
    """L2: require actual failing-tool evidence within three rounds/five requests."""
    client = BedrockConverseClient()
    round_events = _executed_tool_rounds(client)
    try:
        try:
            result = await asyncio.wait_for(
                client.ask(
                    "Read the segments of document 'q03' with the read_segments tool and answer from them.",
                    model=model,
                    max_tokens=1024,
                    tools=[read_segments],
                    use_tools=True,
                    max_iterations=3,
                ),
                timeout=CALL_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            _skip_unavailable(exc, model=model, region=client._region)
    finally:
        await client.close()

    assert isinstance(result.output, str) and result.output.strip(), f"{model}: empty synthesis answer"
    assert len(round_events) <= 3, f"{model}: expected at most 3 executed tool rounds, got {len(round_events)}"
    rounds = result.usage.extra_usage.get("rounds") if result.usage is not None else None
    assert rounds is not None and rounds <= 5, f"{model}: expected at most 5 model requests, got {rounds!r}"
    _assert_failing_tool_evidence(result.tool_calls)


async def test_key_auth_current_botocore(monkeypatch: pytest.MonkeyPatch) -> None:
    """L3: prove the isolated key signs a request on current botocore."""
    if _botocore_version_tuple() < _MIN_BOTOCORE_BEARER:
        pytest.skip(f"botocore {version('botocore')} < 1.40.61 — keyword token loading is not exercised")
    api_key = _bedrock_api_key()
    if not api_key:
        pytest.skip("no Bedrock API key configured (AWS_BEARER_TOKEN_BEDROCK or AWS_NOVA_API_KEY)")
    region = _configured_region()
    client = _make_key_auth_client(monkeypatch, api_key=api_key, region=region)
    try:
        assert client._aws_access_key is None
        assert client._aws_secret_key is None
        assert client._aws_session_token is None
        assert client._aws_bearer_token == api_key
        await client._ensure_client()
        # AC23: the bearer signature is asserted BEFORE any inference request;
        # a SigV4 selection fails the test rather than counting as key auth.
        assert (
            client.client.meta.config.signature_version == "bearer"
        ), f"expected bearer signing, got {client.client.meta.config.signature_version!r}"
        try:
            result = await asyncio.wait_for(
                client.ask("Reply with exactly one word: PONG", model="nova-lite", max_tokens=256),
                timeout=CALL_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            _skip_unavailable(exc, model="nova-lite", region=region)
    finally:
        await client.close()

    assert isinstance(result.output, str) and result.output.strip(), "nova-lite: empty key-auth answer"


@pytest.mark.parametrize("model", NOVA_MODELS)
async def test_prompt_cache_accepted(model: str) -> None:
    """L4: two identical cache-enabled requests yield positive cache tokens."""
    client = BedrockConverseClient()
    try:
        await client._ensure_client()
        if not client._sdk_accepts_cache_point():
            pytest.skip(f"installed botocore {version('botocore')} has no cachePoint system block")
        # Nova's cache minimum is 1024 tokens; ~600 words of repeated text
        # clears it on every Nova text model.
        system_prompt = (
            "You are a meticulous document analyst. Answer only from the reference material. "
            + "Reference material: the quick brown fox jumps over the lazy dog. " * 120
        )
        usages = []
        try:
            for _ in range(2):
                result = await asyncio.wait_for(
                    client.ask(
                        "Reply with exactly one word: PONG",
                        model=model,
                        max_tokens=256,
                        system_prompt=system_prompt,
                        prompt_cache=True,
                    ),
                    timeout=CALL_TIMEOUT_SECONDS,
                )
                usages.append(result.usage)
        except Exception as exc:
            _skip_unavailable(exc, model=model, region=client._region)
    finally:
        await client.close()

    cache_read = sum((u.extra_usage.get("cacheReadInputTokens") or 0) for u in usages if u is not None)
    cache_write = sum((u.extra_usage.get("cacheWriteInputTokens") or 0) for u in usages if u is not None)
    assert cache_read > 0 or cache_write > 0, (
        f"{model}: no cache tokens across two identical cache-enabled calls "
        f"(read={cache_read}, write={cache_write})"
    )


async def test_mantle_answer_at_max_iterations() -> None:
    """L5: Mantle returns nonempty marked synthesis after three tool rounds."""
    client = BedrockMantleClient()
    try:
        try:
            result = await asyncio.wait_for(
                client.ask(
                    "Call next_clue with step 1 and keep following its instructions.",
                    model=MANTLE_MODEL,
                    max_tokens=1024,
                    tools=[next_clue],
                    use_tools=True,
                    max_iterations=3,
                ),
                timeout=CALL_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            _skip_unavailable(exc, model=MANTLE_MODEL, region=_configured_region())
    finally:
        await client.close()

    assert isinstance(result.output, str) and result.output.strip(), f"{MANTLE_MODEL}: empty synthesis answer"
    assert (
        result.metadata.get("max_iterations_reached") is True
    ), f"{MANTLE_MODEL}: missing max_iterations_reached marker"
