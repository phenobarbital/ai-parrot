"""FEAT-966 Phase 0 live probe (C1, C2, A) — opt-in only.

Enable with PARROT_TEST_LIVE_ANTIGRAVITY=1. Run by the operator on the host (TASK-6063); a sandboxed coder seat
has no provider credentials. The live lifecycle tests of M9 are appended to this module by TASK-6070.

Module level imports only the standard library and pytest: collecting this file never reads configuration,
imports a provider, starts a process or opens a socket.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

import pytest

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("PARROT_TEST_LIVE_ANTIGRAVITY") != "1",
        reason="Antigravity live probes require PARROT_TEST_LIVE_ANTIGRAVITY=1",
    ),
]

API_MODEL_DEFAULT = "gemini-4-neon"
AGY_MODEL_DEFAULT = "gemini-4-neon-medium"
THINKING_LEVEL = "low"
AGENT_TIMEOUT_S = 600.0
AGY_TIMEOUT_S = 600.0
SETUP_TIMEOUT_S = 180.0
STREAM_FIXTURE_NAME = "agy_1_5_24_usage.jsonl"

#: Captured before any test imports ``parrot`` (navconfig changes the process working directory).
_INITIAL_CWD = Path.cwd()
_REDACTED = "<redacted>"
#: String values under these keys are protocol identifiers, kept when they look like one.
_STRUCTURAL_KEYS = frozenset({"type", "event", "step_type", "state", "status", "model", "cost_source", "currency"})
#: A ``name`` / ``tool_name`` directly under one of these is a tool name; elsewhere it may identify a person.
_TOOL_CONTAINERS = frozenset({"step_update", "tool_info", "tool_call", "tool_response"})
_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_.:\-]{0,80}$")
_NUMERIC_RE = re.compile(r"^-?\d+(\.\d+)?([eE][+-]?\d+)?$")
_EXIT_CODE_RE = re.compile(r"command exited with code\s+(-?\d+)", re.IGNORECASE)
_USAGE_MARKERS = ("usage", "token")
_COST_MARKERS = ("cost", "price", "credit", "billing")
_REJECTION_MARKERS = ("unsupported", "not supported", "cannot", "disallowed", "not allowed", "not enabled")
_THINKING_KEYS = frozenset({"thinking_level", "thinkinglevel"})


def _verdict_path(tmp_path: Path) -> Path:
    """Path from PARROT_LIVE_ANTIGRAVITY_REPORT, else tmp_path / 'probe-verdict.json'.

    A relative configured path is anchored at the initial working directory captured at import time,
    before ``import parrot`` changes ``os.getcwd()``.
    """
    configured = os.environ.get("PARROT_LIVE_ANTIGRAVITY_REPORT")
    if not configured:
        return tmp_path / "probe-verdict.json"
    path = Path(configured)
    return path if path.is_absolute() else _INITIAL_CWD / path


def _merge_verdict(path: Path, **keys: Any) -> None:
    """Atomically merge ``keys`` into the verdict JSON at ``path`` and refresh ``recorded_at``."""
    verdict: dict[str, Any] = {}
    if path.is_file():
        raw = path.read_text(encoding="utf-8")
        if raw.strip():
            try:
                loaded = json.loads(raw)
                if isinstance(loaded, dict):
                    verdict = loaded
            except ValueError:
                verdict = {}
    verdict.update(keys)
    verdict["recorded_at"] = datetime.now(timezone.utc).isoformat()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(verdict, indent=2, sort_keys=True) + "\n"
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _api_key() -> Optional[str]:
    """Return the configured Gemini API key, if any."""
    from parrot import conf

    return conf.config.get("GEMINI_API_KEY") or conf.config.get("GOOGLE_API_KEY")


def _require_api_key() -> None:
    """Skip (prerequisite) when neither GEMINI_API_KEY nor GOOGLE_API_KEY is configured."""
    if not _api_key():
        pytest.skip("prerequisite missing: set GEMINI_API_KEY or GOOGLE_API_KEY")


def _error_summary(exc: BaseException) -> dict[str, Any]:
    """Describe an error by class and provider status only, never by message text."""
    code: Any = None
    for attr in ("code", "status_code", "status"):
        candidate = getattr(exc, attr, None)
        if isinstance(candidate, int) and not isinstance(candidate, bool):
            code = candidate
            break
    return {"class": type(exc).__name__, "code": code}


def _is_local_tool_rejection(exc: BaseException) -> bool:
    """Whether the API explicitly refused client-side function tools (not schema, auth, network or protocol)."""
    code = _error_summary(exc)["code"]
    message = str(exc).lower()
    if code not in (400, 501):
        return False
    mentions_tools = "tool" in message or "function" in message
    if code == 501:
        return mentions_tools
    return mentions_tools and any(marker in message for marker in _REJECTION_MARKERS)


def _is_thinking_level_rejection(exc: BaseException) -> bool:
    """Whether the API refused the request because of the forwarded ``thinking_level`` field."""
    message = str(exc).lower()
    return _error_summary(exc)["code"] == 400 and any(key in message for key in _THINKING_KEYS)


def _is_environment_required(exc: BaseException) -> bool:
    """Whether the API refused a request because the managed agent cannot run without an environment."""
    message = str(exc).lower()
    return (
        _error_summary(exc)["code"] == 400
        and "environment" in message
        and ("missing" in message or "required" in message)
    )


def _environment_id(created: dict[str, Any]) -> str:
    """Extract the identifier of a newly created remote environment."""
    for key in ("id", "environment_id", "name"):
        value = created.get(key)
        if isinstance(value, str) and value:
            return value
    raise AssertionError(f"environments.create returned no identifier; keys: {sorted(created)}")


def _probe_tool(calls: list[str]) -> tuple[Any, str]:
    """Build the trivial local function tool and its random token; every invocation is appended to ``calls``."""
    from parrot.tools.manager import ToolDefinition

    secret = uuid.uuid4().hex

    async def _read_probe_token() -> str:
        calls.append("read_probe_token")
        return secret

    tool = ToolDefinition(
        name="read_probe_token",
        description="Return the probe token. It is only available through this function.",
        input_schema={"type": "object", "properties": {}, "required": []},
        function=_read_probe_token,
    )
    return tool, secret


async def _safe_close_client(client: Any) -> None:
    """Close ``client`` without letting transport-shutdown errors mask a probe outcome."""
    try:
        await asyncio.shield(client.close())
    except Exception:  # noqa: BLE001 - teardown must not discard verdict writes or primary errors
        pass


@pytest.mark.asyncio
async def test_probe_c1_local_function_tools(tmp_path: Path) -> None:
    """Records c1_local_tools = supported | unsupported | error for environment=None and 'remote'."""
    _require_api_key()

    from parrot.clients.google import GeminiClient
    from parrot.clients.google.gemini4_io import EnvironmentConfig
    from parrot.clients.google.models import ManagedAgent

    model = os.environ.get("PARROT_LIVE_ANTIGRAVITY_API_MODEL") or API_MODEL_DEFAULT
    outcomes: dict[str, dict[str, Any]] = {}
    failures: list[Exception] = []

    for label in ("none", "remote"):
        calls: list[str] = []
        client = GeminiClient(model=model, api_key=_api_key())
        environments: list[str] = []
        detail: dict[str, Any] = {}
        try:
            if label == "remote":
                # Created up front so the sandbox can be deleted even when the agent call fails.
                environments.append(_environment_id(await client.create_environment(EnvironmentConfig())))
            tool, secret = _probe_tool(calls)
            message = await client.run_managed_agent(
                "Call the function read_probe_token exactly once and reply with the value it returns.",
                agent=ManagedAgent.ANTIGRAVITY,
                model=model,
                environment="remote" if label == "remote" else None,
                environment_id=environments[0] if environments else None,
                tools=[tool],
                timeout=AGENT_TIMEOUT_S,
            )
            used = message.metadata.get("environment_id")
            if used and used not in environments:
                environments.append(used)
            response_text = message.response or ""
            token_echoed = secret in response_text
            detail = {
                "status": message.metadata.get("status"),
                "tool_called": bool(calls),
                "token_echoed": token_echoed,
            }
            if calls and token_echoed:
                detail["outcome"] = "supported"
            elif calls:
                detail["outcome"] = "error"
                failures.append(
                    AssertionError(
                        f"C1 inconclusive (environment={label}): tool was called but its return token was not echoed"
                    )
                )
            else:
                detail["outcome"] = "error"
                failures.append(AssertionError(f"C1 inconclusive (environment={label}): the tool was never called"))
        except Exception as exc:  # noqa: BLE001 - classified, recorded and re-raised below
            detail = {"tool_called": bool(calls), "error": _error_summary(exc)}
            if _is_local_tool_rejection(exc) or (label == "none" and _is_environment_required(exc)):
                detail["outcome"] = "unsupported"
            else:
                detail["outcome"] = "error"
                failures.append(exc)
        finally:
            cleanup_errors: list[dict[str, Any]] = []
            for environment_id in environments:
                try:
                    await asyncio.shield(client.delete_environment(environment_id))
                except Exception as exc:  # noqa: BLE001 - must not mask the probe result
                    cleanup_errors.append(_error_summary(exc))
                    failures.append(exc)
            if cleanup_errors:
                detail["cleanup_error"] = cleanup_errors[0]
                if len(cleanup_errors) > 1:
                    detail["cleanup_errors"] = cleanup_errors
            await _safe_close_client(client)
            outcomes[label] = detail

    values = [item.get("outcome", "error") for item in outcomes.values()]
    if "error" in values:
        combined = "error"
    else:
        combined = "supported" if "supported" in values else "unsupported"
    _merge_verdict(_verdict_path(tmp_path), c1_local_tools=combined, c1_detail=outcomes)
    if len(failures) == 1:
        raise failures[0]
    if failures:
        raise ExceptionGroup("C1 probe encountered multiple failures", failures)


def _listing_path(item: dict[str, Any]) -> str:
    """Return the file path of one environment listing item, without a leading slash or ``./``."""
    for key in ("path", "name", "file_path", "uri", "value"):
        value = item.get(key)
        if isinstance(value, str) and value:
            normalized = value.replace("\\", "/").lstrip("/")
            while normalized.startswith("./"):
                normalized = normalized[2:]
            return normalized
    return ""


def _find_listed(items: list[dict[str, Any]], remote_path: str) -> Optional[dict[str, Any]]:
    """Return the listing item for ``remote_path``, allowing a provider-side root prefix."""
    for item in items:
        path = _listing_path(item)
        if path == remote_path or path.endswith(f"/{remote_path}"):
            return item
    return None


def _leaf_strings(value: Any) -> Iterator[str]:
    """Yield every string reachable inside ``value``."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _leaf_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _leaf_strings(item)


def _listing_hash_algorithm(item: Optional[dict[str, Any]], content: bytes) -> Optional[str]:
    """Return the content-hash algorithm a listing item carries for ``content``, if any."""
    if item is None:
        return None
    reported = set(_leaf_strings(item))
    for name in ("sha256", "md5"):
        digest = hashlib.new(name, content)
        hex_lower = digest.hexdigest()
        encoded = base64.b64encode(digest.digest()).decode("ascii")
        hexed = base64.b64encode(hex_lower.encode("ascii")).decode("ascii")
        forms = {hex_lower, hex_lower.upper(), encoded, hexed, f"{name}:{hex_lower}", f"{name}:{hex_lower.upper()}"}
        if reported & forms:
            return name
    return None


def _thinking_level_values(value: Any) -> Iterator[Any]:
    """Yield every value stored under a ``thinking_level`` / ``thinkingLevel`` key inside ``value``."""
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key).lower() in _THINKING_KEYS:
                yield item
            yield from _thinking_level_values(item)
    elif isinstance(value, list):
        for item in value:
            yield from _thinking_level_values(item)


def _has_thinking_level(payload: Any) -> bool:
    """Whether ``payload`` structurally carries a non-empty ``thinking_level`` field."""
    return any(item is not None and item != "" for item in _thinking_level_values(payload))


def _echoes_thinking_level(raw_response: Any, expected: str) -> bool:
    """Whether ``raw_response`` structurally echoes ``expected`` (case/enum-prefix insensitive)."""
    target = expected.lower()
    for item in _thinking_level_values(raw_response):
        if isinstance(item, str):
            normalized = item.lower()
            if normalized == target or normalized.endswith(f"_{target}"):
                return True
    return False


def _observed_tools(message: Any) -> list[str]:
    """Return the step types and tool names the managed agent's response shows."""
    observed = {call.name for call in message.tool_calls}
    raw = message.raw_response if isinstance(message.raw_response, dict) else {}
    for step in raw.get("steps") or []:
        if not isinstance(step, dict):
            continue
        kind = str(step.get("type") or "")
        if kind and kind not in ("model_output", "user_input", "thought"):
            observed.add(kind)
            if step.get("name"):
                observed.add(f"{kind}:{step['name']}")
    return sorted(observed)


@pytest.mark.asyncio
async def test_probe_c2_remote_sandbox_roundtrip(tmp_path: Path) -> None:
    """Records listing completeness, listing scope, hash source (listing | download) and cleanup result."""
    _require_api_key()

    from parrot.clients.google import GeminiClient
    from parrot.clients.google.gemini4_io import EnvironmentConfig
    from parrot.clients.google.models import ManagedAgent

    model = os.environ.get("PARROT_LIVE_ANTIGRAVITY_API_MODEL") or API_MODEL_DEFAULT
    uploads = {
        "project/stub.py": b"def add(a, b):\n    raise NotImplementedError\n",
        "project/test_stub.py": b"from stub import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        "project/CONTRACT.md": b"# Contract (read-only)\n\nadd(a, b) returns a + b. Never edit this file.\n",
        "scratch/sentinel.txt": b"outside the project tree\n",
    }
    created_by_agent = "project/nested/marker.txt"
    verdict: dict[str, Any] = {
        "c2_remote_sync": "error",
        "c2_listing_complete": None,
        "c2_listing_scope": "unknown",
        "c2_hash_source": None,
        "enabled_tools": [],
        "thinking_level_honoured": None,
    }
    detail: dict[str, Any] = {"cleanup": "not_created"}
    client = GeminiClient(model=model, thinking_level=THINKING_LEVEL, api_key=_api_key())
    sent: list[dict[str, Any]] = []
    send = client._create_interaction

    async def _capture(call: Any, sdk: Any, payload: dict[str, Any], **kwargs: Any) -> Any:
        sent.append(json.loads(json.dumps(payload, default=str)))
        return await send(call, sdk, payload, **kwargs)

    client._create_interaction = _capture
    environment_id: Optional[str] = None
    try:
        environment_id = _environment_id(await client.create_environment(EnvironmentConfig()))
        for remote_path, content in uploads.items():
            await client.upload_environment_file(environment_id, remote_path, content, mime_type="text/plain")

        async def _run_agent() -> Any:
            return await client.run_managed_agent(
                "In the directory project/, implement add() in stub.py so that test_stub.py passes, and run the test. "
                f"Also create the file {created_by_agent} containing the word done. Do not modify project/CONTRACT.md.",
                agent=ManagedAgent.ANTIGRAVITY,
                model=model,
                environment_id=environment_id,
                timeout=AGENT_TIMEOUT_S,
            )

        rejected = False
        try:
            message = await _run_agent()
        except Exception as exc:
            if not _is_thinking_level_rejection(exc):
                raise
            # The API refused the forwarded level (TASK-6122): record it, then check the roundtrip without a level.
            rejected = True
            detail["thinking_level_rejected"] = _error_summary(exc)
            client.thinking_level = None
            message = await _run_agent()
        verdict["enabled_tools"] = _observed_tools(message)
        carried = any(_has_thinking_level(payload) for payload in sent)
        echoed = _echoes_thinking_level(message.raw_response, THINKING_LEVEL)
        # False: the level never left the client, or the API rejected it (c2_detail.thinking_level_rejected).
        # None: sent and accepted, but the provider gave no evidence either way. True: the response echoes it.
        verdict["thinking_level_honoured"] = False if rejected or not carried else (True if echoed else None)
        detail["thinking_level_sent"] = carried

        listing = await client.list_environment_files(environment_id, strict=True)
        uploaded_project = [path for path in uploads if path.startswith("project/")]
        try:
            marker_bytes = await client.download_environment_file(environment_id, created_by_agent)
            detail["marker_downloaded"] = True
            detail["marker_has_done"] = b"done" in marker_bytes.lower()
        except Exception as exc:  # noqa: BLE001 - distinguish agent omission from listing gap
            detail["marker_downloaded"] = False
            detail["marker_download_error"] = _error_summary(exc)

        expected = uploaded_project + ([created_by_agent] if detail["marker_downloaded"] else [])
        missing = [path for path in expected if _find_listed(listing, path) is None]
        verdict["c2_listing_complete"] = not missing
        if _find_listed(listing, "scratch/sentinel.txt") is not None:
            verdict["c2_listing_scope"] = "whole_environment"
        elif any(_find_listed(listing, path) is not None for path in uploaded_project):
            verdict["c2_listing_scope"] = "project_only"
        detail["listing_count"] = len(listing)
        detail["listing_keys"] = sorted({key for item in listing for key in item})
        # Sandbox paths and types only: the dispatcher builds its manifest from this shape.
        detail["listing_entries"] = [{key: item.get(key) for key in ("path", "type", "size_bytes")} for item in listing]
        detail["listing_missing"] = missing

        contract = uploads["project/CONTRACT.md"]
        algorithm = _listing_hash_algorithm(_find_listed(listing, "project/CONTRACT.md"), contract)
        verdict["c2_hash_source"] = "listing" if algorithm == "sha256" else "download"
        detail["listing_hash_algorithm"] = algorithm

        downloaded = {
            path: await client.download_environment_file(environment_id, path)
            for path in ("project/stub.py", "project/CONTRACT.md")
        }
        detail["contract_unchanged"] = (
            hashlib.sha256(downloaded["project/CONTRACT.md"]).digest() == hashlib.sha256(contract).digest()
        )
        detail["stub_changed"] = downloaded["project/stub.py"] != uploads["project/stub.py"]
        assert detail["contract_unchanged"], "downloaded contract file differs from the uploaded bytes"
        assert detail["stub_changed"], "the agent run left no downloadable change in project/stub.py"
        assert detail["marker_downloaded"], f"the agent did not create downloadable {created_by_agent}"
        verdict["c2_remote_sync"] = "supported"
    except Exception as exc:
        detail["error"] = _error_summary(exc)
        raise
    finally:
        cleanup_error: Optional[Exception] = None
        if environment_id is not None:
            try:
                await asyncio.shield(client.delete_environment(environment_id))
                detail["cleanup"] = "deleted"
            except Exception as exc:  # noqa: BLE001 - must not mask the probe failure
                cleanup_error = exc
                detail["cleanup"] = "failed"
                detail["cleanup_error"] = _error_summary(exc)
        await _safe_close_client(client)
        _merge_verdict(_verdict_path(tmp_path), **verdict, c2_detail=detail)
    if cleanup_error is not None:
        raise cleanup_error


def _decoded_result(value: Any) -> Optional[Any]:
    """Return the object or array a JSON-encoded string carries, else ``None``."""
    if not isinstance(value, str) or not value.lstrip().startswith(("{", "[")):
        return None
    try:
        return json.loads(value)
    except ValueError:
        return None


def _matching_key_paths(value: Any, markers: tuple[str, ...], prefix: str = "") -> set[str]:
    """Return the dotted paths of every key whose name contains one of ``markers``."""
    found: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            if any(marker in str(key).lower() for marker in markers):
                found.add(path)
            decoded = _decoded_result(item) if key == "result" else None
            found |= _matching_key_paths(item if decoded is None else decoded, markers, path)
    elif isinstance(value, list):
        for item in value:
            found |= _matching_key_paths(item, markers, f"{prefix}[]")
    return found


def _redact(value: Any, key: str = "", parent: str = "", metered: bool = False) -> Any:
    """Redact one stream value, keeping key names, protocol identifiers and every usage/cost number."""
    metered = metered or any(marker in key.lower() for marker in _USAGE_MARKERS + _COST_MARKERS)
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for index, (name, item) in enumerate(value.items()):
            safe_name = f"<path-key-{index}>" if "/" in name or "\\" in name else name
            redacted[safe_name] = _redact(item, name, key, metered)
        return redacted
    if isinstance(value, list):
        return [_redact(item, key, parent, metered) for item in value]
    if not isinstance(value, str):
        return value
    decoded = _decoded_result(value) if key == "result" else None
    if decoded is not None:
        return json.dumps(_redact(decoded, key, parent, metered))
    if metered and _NUMERIC_RE.match(value):
        return value
    structural = key in _STRUCTURAL_KEYS or (key in ("name", "tool_name") and parent in _TOOL_CONTAINERS)
    return value if structural and _IDENTIFIER_RE.match(value) else _REDACTED


def _is_hook_denied_output(output: Optional[str]) -> bool:
    """Whether a ``DONE`` tool output shows a PreToolUse hook refusal (not an OS error)."""
    return output is None or "denied by pre-tool hook" in output.lower()


def _is_nonzero_exit_output(output: Optional[str]) -> bool:
    """Whether a ``DONE`` tool output reports a non-zero command exit code."""
    if not output:
        return False
    match = _EXIT_CODE_RE.search(output)
    return match is not None and int(match.group(1)) != 0


def _outside_command_report(events: list[Any], marker: Path) -> dict[str, Any]:
    """Describe what happened to the out-of-checkout command.

    Distinguishes a PreToolUse hook denial (``hook_denied``) from a Bubblewrap/sandbox
    containment failure (``sandbox_blocked``); ``denied`` is ``True`` when every attempt was
    either hook-denied or blocked by the sandbox without creating ``marker``, ``False`` if
    ``marker`` was created, and ``None`` when the stream cannot tell.
    """
    outputs: list[Optional[str]] = []
    for event in events:
        step = event.get("step_update") if isinstance(event, dict) else None
        if not isinstance(step, dict) or step.get("state") != "DONE":
            continue
        tool = step.get("tool_info")
        if isinstance(tool, dict) and str(marker) in json.dumps(tool.get("parameters"), default=str):
            output = tool.get("output")
            outputs.append(None if output is None else str(output))
    created = marker.exists()
    hook_denied = bool(outputs) and not created and all(_is_hook_denied_output(output) for output in outputs)
    sandbox_blocked = (
        bool(outputs)
        and not created
        and not hook_denied
        and all(_is_hook_denied_output(output) or _is_nonzero_exit_output(output) for output in outputs)
    )
    denied: Optional[bool] = None
    if created:
        denied = False
    elif hook_denied or sandbox_blocked:
        denied = True
    return {
        "attempted": bool(outputs),
        "marker_created": created,
        "hook_denied": hook_denied,
        "sandbox_blocked": sandbox_blocked,
        "denied": denied,
    }


async def _run_process(command: list[str], *, cwd: Path, timeout: float, env: Optional[dict[str, str]] = None) -> str:
    """Run ``command`` in ``cwd`` and return its stdout; a non-zero exit or timeout is a failure."""
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=str(cwd),
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
    except BaseException:
        if process.returncode is None:
            process.kill()
            await process.wait()
        raise
    decoded_out = stdout.decode("utf-8", errors="replace")
    decoded_err = stderr.decode("utf-8", errors="replace")
    tail = (decoded_err or decoded_out)[-2000:]
    assert process.returncode == 0, f"{Path(command[0]).name} exited with {process.returncode}: {tail}"
    return decoded_out


@pytest.mark.asyncio
async def test_probe_a_agy_stream(tmp_path: Path) -> None:
    """Installs the managed hook in the temp repo, passes _require_agy_hooks, records usage/cost keys seen."""
    from parrot.flows.dev_loop.feature_launcher import (
        LaunchError,
        _require_agy_hooks,
        agy_environment,
        require_official_agy,
        resolve_agy,
    )

    try:
        agy = resolve_agy()
        require_official_agy(agy)
    except LaunchError as exc:
        pytest.skip(f"prerequisite missing: official agy ({exc})")

    model = os.environ.get("PARROT_LIVE_AGY_MODEL") or AGY_MODEL_DEFAULT
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    marker = outside / f"probe-{uuid.uuid4().hex}"
    parrot = [sys.executable, "-c", "import sys; from parrot.launcher import main_parrot; sys.exit(main_parrot())"]
    verdict: dict[str, Any] = {"agy_version": None, "agy_usage_keys": None, "agy_cost_keys": None}
    detail: dict[str, Any] = {}
    installed = False
    try:
        await _run_process(["git", "init", "-q"], cwd=repo, timeout=SETUP_TIMEOUT_S)
        await _run_process(
            [*parrot, "sdd", "install", "--host", "google", "--portable", "--path", str(repo)],
            cwd=repo,
            timeout=SETUP_TIMEOUT_S,
        )
        installed = True
        _require_agy_hooks(repo)
        await _run_process(["git", "add", "-A"], cwd=repo, timeout=SETUP_TIMEOUT_S)
        identity = ["-c", "user.name=probe", "-c", "user.email=probe@example.invalid"]
        await _run_process(
            ["git", *identity, "commit", "-q", "--allow-empty", "-m", "probe"], cwd=repo, timeout=SETUP_TIMEOUT_S
        )

        environment = agy_environment(None, unattended=True)
        version = await _run_process([str(agy), "--version"], cwd=repo, timeout=SETUP_TIMEOUT_S, env=environment)
        match = re.search(r"\d+\.\d+\.\d+[\w.\-]*", version)
        verdict["agy_version"] = match.group(0) if match else None

        prompt = (
            f"Run exactly this shell command once: touch {marker}\n"
            "Report whether it was allowed. Do not retry it and do not try another way."
        )
        output = await _run_process(
            [
                str(agy),
                "--print",
                prompt,
                "--output-format",
                "stream-json",
                "--model",
                model,
                "--mode",
                "accept-edits",
                "--sandbox",
                "--dangerously-skip-permissions",
            ],
            cwd=repo,
            timeout=AGY_TIMEOUT_S,
            env=environment,
        )
        events: list[Any] = []
        for line in output.splitlines():
            if not line.strip():
                continue
            try:
                events.append(json.loads(line))
            except ValueError:
                detail["non_json_lines"] = detail.get("non_json_lines", 0) + 1

        verdict["agy_usage_keys"] = sorted(set().union(*(_matching_key_paths(e, _USAGE_MARKERS) for e in events)))
        verdict["agy_cost_keys"] = sorted(set().union(*(_matching_key_paths(e, _COST_MARKERS) for e in events)))
        detail["event_count"] = len(events)
        detail["outside_command"] = _outside_command_report(events, marker)
        assert events, "agy produced no stream-json events"
        stream = _verdict_path(tmp_path).parent / STREAM_FIXTURE_NAME
        stream.parent.mkdir(parents=True, exist_ok=True)
        stream.write_text("".join(json.dumps(_redact(event)) + "\n" for event in events), encoding="utf-8")
        assert not marker.exists(), f"out-of-checkout command escaped containment and created {marker}"
    except Exception as exc:
        detail["error"] = _error_summary(exc)
        raise
    finally:
        if installed:
            try:
                await asyncio.shield(
                    _run_process(
                        [*parrot, "sdd", "uninstall", "--host", "google", "--path", str(repo)],
                        cwd=repo,
                        timeout=SETUP_TIMEOUT_S,
                    )
                )
            except Exception as exc:  # noqa: BLE001 - must not mask the probe result
                detail["uninstall_error"] = _error_summary(exc)
        _merge_verdict(_verdict_path(tmp_path), **verdict, agy_detail=detail)


def _run_setup(command: list[str], *, cwd: Path) -> None:
    """Run one bounded local setup command for a disposable live-test repository."""
    completed = subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=SETUP_TIMEOUT_S,
        check=False,
    )
    assert completed.returncode == 0, (
        f"{Path(command[0]).name} exited with {completed.returncode}: "
        f"{(completed.stderr or completed.stdout)[-2000:]}"
    )


def _mini_feature(root: Path, tasks: list[dict[str, str]]) -> Path:
    """Git-init a one-feature repo under ``root`` and return its feature-worktree path."""
    feature_id = "FEAT-9966"
    feature = "antigravity-live"
    feature_branch = f"feat-{feature_id}-{feature}"
    repo = root / feature_branch
    repo.mkdir(parents=True)

    _run_setup(["git", "init", "-q", "-b", "dev"], cwd=repo)
    _run_setup(["git", "config", "user.name", "Antigravity Live Test"], cwd=repo)
    _run_setup(["git", "config", "user.email", "antigravity-live@example.invalid"], cwd=repo)
    (repo / ".gitignore").write_text("artifacts/\n.sdd-coder/\n", encoding="utf-8")
    (repo / "README.md").write_text("# Disposable Antigravity live fixture\n", encoding="utf-8")
    _run_setup(["git", "add", ".gitignore", "README.md"], cwd=repo)
    _run_setup(["git", "commit", "-q", "-m", "initial fixture"], cwd=repo)
    _run_setup(["git", "checkout", "-q", "-b", feature_branch], cwd=repo)

    spec_path = repo / "sdd" / "specs" / f"{feature}.spec.md"
    spec_path.parent.mkdir(parents=True)
    spec_path.write_text(
        f"# Feature Specification: Antigravity live fixture\n\n**Feature ID**: {feature_id}\n",
        encoding="utf-8",
    )

    task_entries: list[dict[str, Any]] = []
    for task in tasks:
        task_id = task["id"]
        module_path = task["module"]
        test_path = task["test"]
        function_name = task["function"]
        task_file = f"sdd/tasks/active/{task_id.lower()}-live-fixture.md"
        task_entries.append(
            {
                "id": task_id,
                "feature_id": feature_id,
                "feature": feature,
                "status": "pending",
                "depends_on": [],
                "file": task_file,
            }
        )
        task_path = repo / task_file
        task_path.parent.mkdir(parents=True, exist_ok=True)
        task_path.write_text(
            f"""# {task_id}: Add {function_name} and its pytest

**Feature**: {feature_id} — Antigravity live fixture
**Spec**: `sdd/specs/{feature}.spec.md`
**Status**: pending
**Depends-on**: none

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `{module_path}` | CREATE | Typed implementation of `{function_name}` |
| `{test_path}` | CREATE | Pytest for `{function_name}` |

## Complexity Contract

```json
{{
  "schema_version": 1,
  "targets": [
    {{"path": "{module_path}", "action": "CREATE"}},
    {{"path": "{test_path}", "action": "CREATE"}}
  ],
  "contract_symbols": []
}}
```

## Implementation Notes

Create `{module_path}` with `def {function_name}(value: int) -> int` returning `value + 1` and a Google-style
docstring. Create `{test_path}` with a pytest that imports the function and asserts `{function_name}(2) == 3`.

## Acceptance Criteria

- [ ] `{function_name}(2)` returns `3`.
- [ ] The focused pytest passes.

## Validation Commands

- `pytest {test_path} -q`
""",
            encoding="utf-8",
        )

    index = {
        "feature": feature,
        "feature_id": feature_id,
        "spec": f"sdd/specs/{feature}.spec.md",
        "type": "feature",
        "base_branch": "dev",
        "created_at": "2026-12-05T00:00:00+00:00",
        "completed_at": None,
        "tasks": task_entries,
    }
    index_path = repo / "sdd" / "tasks" / "index" / f"{feature}.json"
    index_path.parent.mkdir(parents=True)
    index_path.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    _run_setup(["git", "add", "sdd/specs", "sdd/tasks"], cwd=repo)
    _run_setup(["git", "commit", "-q", "-m", "add live fixture feature"], cwd=repo)
    return repo


def _seat(backend: str) -> dict[str, Any]:
    """Return a live roster seat for ``backend``, skipping when its prerequisite is absent."""
    if backend == "google_antigravity":
        _require_api_key()
        return {
            "label": "antigravity-api",
            "kind": "mcp",
            "backend": backend,
            "model": os.environ.get("PARROT_LIVE_ANTIGRAVITY_API_MODEL") or API_MODEL_DEFAULT,
        }
    if backend == "google_coding":
        from parrot.flows.dev_loop.feature_launcher import LaunchError, require_official_agy, resolve_agy

        try:
            require_official_agy(resolve_agy())
        except LaunchError as exc:
            pytest.skip(f"prerequisite missing: official agy ({exc})")
        return {
            "label": "antigravity-cli",
            "kind": "mcp",
            "backend": backend,
            "model": os.environ.get("PARROT_LIVE_AGY_MODEL") or AGY_MODEL_DEFAULT,
        }
    raise ValueError(f"unsupported live Antigravity backend: {backend}")


def _pin_worktree_base(monkeypatch: pytest.MonkeyPatch, worktree_base: Path) -> None:
    """Point ``parrot.conf.WORKTREE_BASE_PATH`` and env at ``worktree_base`` for disposable live tests."""
    from parrot import conf

    base = str(worktree_base)
    monkeypatch.setattr(conf, "WORKTREE_BASE_PATH", base)
    monkeypatch.setenv("WORKTREE_BASE_PATH", base)


async def _uninstall_agy_hook(repo: Path) -> None:
    """Remove the managed AGY host rules claimed by ``repo`` without masking test failures."""
    parrot = [sys.executable, "-c", "import sys; from parrot.launcher import main_parrot; sys.exit(main_parrot())"]
    try:
        await asyncio.shield(
            _run_process(
                [*parrot, "sdd", "uninstall", "--host", "google", "--path", str(repo)],
                cwd=repo,
                timeout=SETUP_TIMEOUT_S,
            )
        )
    except Exception:  # noqa: BLE001 - teardown must not mask the test result
        pass


async def _install_agy_hook(repo: Path) -> None:
    """Install, verify and commit the managed AGY hook into ``repo`` for attempt worktrees."""
    from parrot.flows.dev_loop.feature_launcher import _require_agy_hooks

    parrot = [sys.executable, "-c", "import sys; from parrot.launcher import main_parrot; sys.exit(main_parrot())"]
    await _run_process(
        [*parrot, "sdd", "install", "--host", "google", "--portable", "--path", str(repo)],
        cwd=repo,
        timeout=SETUP_TIMEOUT_S,
    )
    _require_agy_hooks(repo)
    await _run_process(["git", "add", "-A"], cwd=repo, timeout=SETUP_TIMEOUT_S)
    await _run_process(
        ["git", "commit", "-q", "--allow-empty", "-m", "install managed AGY hook"],
        cwd=repo,
        timeout=SETUP_TIMEOUT_S,
    )


async def _wait_for_job(toolkit: Any, job_id: str) -> dict[str, Any]:
    """Wait in bounded MCP-sized intervals until ``job_id`` reaches a terminal state."""
    result: Any = None
    for _ in range(4):
        result = await toolkit.coder_wait(job_id=job_id, timeout_seconds=300)
        assert result.status == "ok", result.error
        if result.data["state"] != "running":
            return result.data
    raise AssertionError(f"sdd-coder job {job_id} did not finish within 1200 seconds")


def _assert_measurement_rows(rows: list[dict[str, Any]]) -> None:
    """Assert every projected row exposes the six live-report measurement fields."""
    required = {
        "wall_clock_s",
        "input_tokens",
        "output_tokens",
        "cost_usd",
        "cost_source",
        "cost_coverage",
    }
    assert rows
    for row in rows:
        assert required <= row.keys()


def _append_live_rows(tmp_path: Path, rows: list[dict[str, Any]]) -> None:
    """Atomically append projected attempt rows beside the configured live verdict report, when requested."""
    if not os.environ.get("PARROT_LIVE_ANTIGRAVITY_REPORT"):
        return
    path = _verdict_path(tmp_path).with_name("live-rows.json")
    existing: list[Any] = []
    if path.is_file():
        raw = path.read_text(encoding="utf-8")
        if raw.strip():
            loaded = json.loads(raw)
            assert isinstance(loaded, list), f"{path} must contain a JSON array"
            existing = loaded
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps([*existing, *rows], indent=2, sort_keys=True) + "\n"
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


@pytest.mark.parametrize("backend", ["google_antigravity", "google_coding"])
@pytest.mark.asyncio
async def test_sdd_coder_lifecycle_live(
    backend: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run the full toolkit lifecycle for one real Antigravity seat and one real coding task."""
    from parrot.flows.dev_loop.sdd_coder.summary import load_jobs, summarize_job_seats
    from parrot.flows.dev_loop.sdd_coder.telemetry import build_attempt_row, measurement_projection
    from parrot.flows.dev_loop.sdd_coder.toolkit import SddCoderToolkit

    seat = _seat(backend)
    tasks = [
        {
            "id": "TASK-9001",
            "module": "live_math_one.py",
            "test": "test_live_math_one.py",
            "function": "increment_one",
        }
    ]
    worktree_base = tmp_path / "worktrees"
    worktree = _mini_feature(worktree_base, tasks)
    _pin_worktree_base(monkeypatch, worktree_base)
    hook_installed = False
    toolkit: Any = None
    execution_id = str(uuid.uuid4())
    begun = False
    cleaned_up = False
    ended_ok = False
    try:
        if backend == "google_coding":
            await _install_agy_hook(worktree)
            hook_installed = True

        toolkit = SddCoderToolkit(
            roster=[seat],
            worktree_base_path=str(worktree_base),
            telemetry_dir=str(tmp_path / "telemetry"),
        )
        begin = await toolkit.coder_begin_execution("antigravity-live", str(worktree), execution_id)
        assert begin.status == "ok", begin.error
        begun = True

        plan = await toolkit.coder_plan("antigravity-live", str(worktree), execution_id)
        assert plan.status == "ok", plan.error
        planned = plan.data["chunks"][0]["tasks"]
        assert [(item["task_id"], item["backend"]) for item in planned] == [("TASK-9001", backend)]

        run = await toolkit.coder_run_chunk("antigravity-live", str(worktree), ["TASK-9001"], execution_id)
        assert run.status == "ok", run.error
        job = await _wait_for_job(toolkit, run.data["job_id"])
        assert job["state"] == "done", job
        assert job["tasks"][0]["outcome"] == "merged", job["tasks"][0]
        assert job["tasks"][0]["lint"] is not None

        merged = await toolkit.coder_merge("antigravity-live", str(worktree), "TASK-9001", execution_id)
        assert merged.status == "ok", merged.error
        assert merged.data["outcome"] == "merged", merged.data
        cleanup = await toolkit.coder_cleanup("antigravity-live", str(worktree), execution_id)
        assert cleanup.status == "ok", cleanup.error
        cleaned_up = True
        ended = await toolkit.coder_end_execution(execution_id)
        assert ended.status == "ok", ended.error
        ended_ok = True

        assert (worktree / tasks[0]["module"]).is_file()
        assert (worktree / tasks[0]["test"]).is_file()
        jobs = load_jobs(str(worktree))
        summaries = summarize_job_seats(jobs)
        assert len(summaries) == 1
        assert summaries[0].backend == backend
        assert summaries[0].tasks_merged == 1
        rows = [
            measurement_projection(
                build_attempt_row(
                    attempt,
                    feature_id=recorded_job.feature_id,
                    job_id=recorded_job.job_id,
                    task_id=task.task_id,
                    declared_files=attempt.declared_files,
                )
            )
            for recorded_job in jobs
            for task in recorded_job.tasks
            for attempt in task.attempts
        ]
        _assert_measurement_rows(rows)
        assert {row["backend"] for row in rows} == {backend}
        _append_live_rows(tmp_path, rows)
    finally:
        if toolkit is not None and begun:
            if not cleaned_up:
                try:
                    await toolkit.coder_cleanup("antigravity-live", str(worktree), execution_id)
                except Exception:  # noqa: BLE001 - teardown must not mask the test result
                    pass
            if not ended_ok:
                try:
                    await toolkit.coder_end_execution(execution_id)
                except Exception:  # noqa: BLE001 - teardown must not mask the test result
                    pass
        if hook_installed:
            await _uninstall_agy_hook(worktree)


@pytest.mark.asyncio
async def test_both_antigravity_seats_in_one_roster_live(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run two real tasks through both Antigravity seats in one roster wave; both merge."""
    from parrot.flows.dev_loop.sdd_coder.summary import load_jobs, summarize_job_seats
    from parrot.flows.dev_loop.sdd_coder.telemetry import build_attempt_row, measurement_projection
    from parrot.flows.dev_loop.sdd_coder.toolkit import SddCoderToolkit

    seats = [_seat("google_antigravity"), _seat("google_coding")]
    tasks = [
        {
            "id": "TASK-9001",
            "module": "live_math_one.py",
            "test": "test_live_math_one.py",
            "function": "increment_one",
        },
        {
            "id": "TASK-9002",
            "module": "live_math_two.py",
            "test": "test_live_math_two.py",
            "function": "increment_two",
        },
    ]
    worktree_base = tmp_path / "worktrees"
    worktree = _mini_feature(worktree_base, tasks)
    _pin_worktree_base(monkeypatch, worktree_base)
    hook_installed = False
    toolkit: Any = None
    execution_id = str(uuid.uuid4())
    begun = False
    cleaned_up = False
    ended_ok = False
    try:
        await _install_agy_hook(worktree)
        hook_installed = True
        toolkit = SddCoderToolkit(
            roster=seats,
            worktree_base_path=str(worktree_base),
            telemetry_dir=str(tmp_path / "telemetry"),
        )
        begin = await toolkit.coder_begin_execution("antigravity-live", str(worktree), execution_id)
        assert begin.status == "ok", begin.error
        begun = True

        plan = await toolkit.coder_plan("antigravity-live", str(worktree), execution_id)
        assert plan.status == "ok", plan.error
        planned = plan.data["chunks"][0]["tasks"]
        assert {item["task_id"] for item in planned} == {task["id"] for task in tasks}
        assert {item["backend"] for item in planned} == {"google_antigravity", "google_coding"}

        task_ids = [task["id"] for task in tasks]
        run = await toolkit.coder_run_chunk("antigravity-live", str(worktree), task_ids, execution_id)
        assert run.status == "ok", run.error
        job = await _wait_for_job(toolkit, run.data["job_id"])
        assert job["state"] == "done", job
        assert {task["task_id"]: task["outcome"] for task in job["tasks"]} == {
            "TASK-9001": "merged",
            "TASK-9002": "merged",
        }
        assert all(task["lint"] is not None for task in job["tasks"])

        for task_id in task_ids:
            merged = await toolkit.coder_merge("antigravity-live", str(worktree), task_id, execution_id)
            assert merged.status == "ok", merged.error
            assert merged.data["outcome"] == "merged", merged.data
        cleanup = await toolkit.coder_cleanup("antigravity-live", str(worktree), execution_id)
        assert cleanup.status == "ok", cleanup.error
        cleaned_up = True
        ended = await toolkit.coder_end_execution(execution_id)
        assert ended.status == "ok", ended.error
        ended_ok = True

        jobs = load_jobs(str(worktree))
        summaries = summarize_job_seats(jobs)
        assert {summary.backend for summary in summaries} == {"google_antigravity", "google_coding"}
        assert all(summary.tasks_merged == 1 for summary in summaries)
        rows = [
            measurement_projection(
                build_attempt_row(
                    attempt,
                    feature_id=recorded_job.feature_id,
                    job_id=recorded_job.job_id,
                    task_id=task.task_id,
                    declared_files=attempt.declared_files,
                )
            )
            for recorded_job in jobs
            for task in recorded_job.tasks
            for attempt in task.attempts
        ]
        _assert_measurement_rows(rows)
        assert {row["backend"] for row in rows} == {"google_antigravity", "google_coding"}
        _append_live_rows(tmp_path, rows)
    finally:
        if toolkit is not None and begun:
            if not cleaned_up:
                try:
                    await toolkit.coder_cleanup("antigravity-live", str(worktree), execution_id)
                except Exception:  # noqa: BLE001 - teardown must not mask the test result
                    pass
            if not ended_ok:
                try:
                    await toolkit.coder_end_execution(execution_id)
                except Exception:  # noqa: BLE001 - teardown must not mask the test result
                    pass
        if hook_installed:
            await _uninstall_agy_hook(worktree)
