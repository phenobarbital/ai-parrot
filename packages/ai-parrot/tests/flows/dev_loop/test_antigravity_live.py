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
import sys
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

_REDACTED = "<redacted>"
#: String values under these keys are protocol identifiers, kept when they look like one.
_STRUCTURAL_KEYS = frozenset({"type", "event", "step_type", "state", "status", "model", "cost_source", "currency"})
#: A ``name`` / ``tool_name`` directly under one of these is a tool name; elsewhere it may identify a person.
_TOOL_CONTAINERS = frozenset({"step_update", "tool_info", "tool_call", "tool_response"})
_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_.:\-]{0,80}$")
_NUMERIC_RE = re.compile(r"^-?\d+(\.\d+)?([eE]-?\d+)?$")
_USAGE_MARKERS = ("usage", "token")
_COST_MARKERS = ("cost", "price", "credit", "billing")


def _verdict_path(tmp_path: Path) -> Path:
    """Path from PARROT_LIVE_ANTIGRAVITY_REPORT, else tmp_path / 'probe-verdict.json'.

    A relative configured path is anchored at the shell's ``PWD``: importing ``parrot`` changes the working
    directory.
    """
    configured = os.environ.get("PARROT_LIVE_ANTIGRAVITY_REPORT")
    if not configured:
        return tmp_path / "probe-verdict.json"
    path = Path(configured)
    return path if path.is_absolute() else Path(os.environ.get("PWD") or os.getcwd()) / path


def _merge_verdict(path: Path, **keys: Any) -> None:
    """Merge ``keys`` into the verdict JSON at ``path`` and refresh ``recorded_at``."""
    verdict: dict[str, Any] = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    verdict.update(keys)
    verdict["recorded_at"] = datetime.now(timezone.utc).isoformat()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(verdict, indent=2, sort_keys=True) + "\n", encoding="utf-8")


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
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    return {"class": type(exc).__name__, "code": code if isinstance(code, int) else None}


def _is_local_tool_rejection(exc: BaseException) -> bool:
    """Whether the API explicitly refused the client-side function tools (not auth, network or protocol)."""
    message = str(exc).lower()
    return _error_summary(exc)["code"] in (400, 501) and ("tool" in message or "function" in message)


def _is_environment_required(exc: BaseException) -> bool:
    """Whether the API refused a request because the managed agent cannot run without an environment."""
    message = str(exc).lower()
    return _error_summary(exc)["code"] == 400 and "missing required field 'environment'" in message


def _environment_id(created: dict[str, Any]) -> str:
    """Extract the identifier of a newly created remote environment."""
    for key in ("id", "environment_id", "name"):
        value = created.get(key)
        if isinstance(value, str) and value:
            return value
    raise AssertionError(f"environments.create returned no identifier; keys: {sorted(created)}")


def _probe_tool(calls: list[str]) -> Any:
    """Build the trivial local function tool; every invocation is appended to ``calls``."""
    from parrot.tools.manager import ToolDefinition

    secret = uuid.uuid4().hex

    async def _read_probe_token() -> str:
        calls.append("read_probe_token")
        return secret

    return ToolDefinition(
        name="read_probe_token",
        description="Return the probe token. It is only available through this function.",
        input_schema={"type": "object", "properties": {}, "required": []},
        function=_read_probe_token,
    )


@pytest.mark.asyncio
async def test_probe_c1_local_function_tools(tmp_path: Path) -> None:
    """Records c1_local_tools = supported | unsupported | error for environment=None and 'remote'."""
    _require_api_key()

    from parrot.clients.google import GeminiClient
    from parrot.clients.google.gemini4_io import EnvironmentConfig
    from parrot.clients.google.models import ManagedAgent

    model = os.environ.get("PARROT_LIVE_ANTIGRAVITY_API_MODEL") or API_MODEL_DEFAULT
    outcomes: dict[str, dict[str, Any]] = {}
    failures: list[BaseException] = []

    for label in ("none", "remote"):
        calls: list[str] = []
        client = GeminiClient(model=model, api_key=_api_key())
        environments: list[str] = []
        detail: dict[str, Any] = {}
        try:
            if label == "remote":
                # Created up front so the sandbox can be deleted even when the agent call fails.
                environments.append(_environment_id(await client.create_environment(EnvironmentConfig())))
            message = await client.run_managed_agent(
                "Call the function read_probe_token exactly once and reply with the value it returns.",
                agent=ManagedAgent.ANTIGRAVITY,
                model=model,
                environment="remote" if label == "remote" else None,
                environment_id=environments[0] if environments else None,
                tools=[_probe_tool(calls)],
                timeout=AGENT_TIMEOUT_S,
            )
            used = message.metadata.get("environment_id")
            if used and used not in environments:
                environments.append(used)
            detail = {"status": message.metadata.get("status"), "tool_called": bool(calls)}
            if calls:
                detail["outcome"] = "supported"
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
            for environment_id in environments:
                try:
                    await client.delete_environment(environment_id)
                except Exception as exc:  # noqa: BLE001 - must not mask the probe result
                    detail["cleanup_error"] = _error_summary(exc)
                    failures.append(exc)
            await client.close()
            outcomes[label] = detail

    values = [item["outcome"] for item in outcomes.values()]
    if "error" in values:
        combined = "error"
    else:
        combined = "supported" if "supported" in values else "unsupported"
    _merge_verdict(_verdict_path(tmp_path), c1_local_tools=combined, c1_detail=outcomes)
    if failures:
        raise failures[0]


def _listing_path(item: dict[str, Any]) -> str:
    """Return the file path of one environment listing item, without a leading slash."""
    for key in ("path", "name", "file_path", "uri", "value"):
        value = item.get(key)
        if isinstance(value, str) and value:
            return value.lstrip("/")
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
        encoded = base64.b64encode(digest.digest()).decode("ascii")
        hexed = base64.b64encode(digest.hexdigest().encode("ascii")).decode("ascii")
        forms = {digest.hexdigest(), encoded, hexed, f"{name}:{digest.hexdigest()}"}
        if reported & forms:
            return name
    return None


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
    sent: list[str] = []
    send = client._create_interaction

    async def _capture(call: Any, sdk: Any, payload: dict[str, Any], **kwargs: Any) -> Any:
        sent.append(json.dumps(payload, default=str))
        return await send(call, sdk, payload, **kwargs)

    client._create_interaction = _capture
    environment_id: Optional[str] = None
    try:
        environment_id = _environment_id(await client.create_environment(EnvironmentConfig()))
        for remote_path, content in uploads.items():
            await client.upload_environment_file(environment_id, remote_path, content, mime_type="text/plain")

        message = await client.run_managed_agent(
            "In the directory project/, implement add() in stub.py so that test_stub.py passes, and run the test. "
            f"Also create the file {created_by_agent} containing the word done. Do not modify project/CONTRACT.md.",
            agent=ManagedAgent.ANTIGRAVITY,
            model=model,
            environment_id=environment_id,
            timeout=AGENT_TIMEOUT_S,
        )
        verdict["enabled_tools"] = _observed_tools(message)
        carried = any('"thinking_level"' in payload for payload in sent)
        echoed = f'"thinking_level": "{THINKING_LEVEL}"' in json.dumps(message.raw_response, default=str)
        # False: the level never left the client. None: sent, but the provider gave no evidence either way.
        verdict["thinking_level_honoured"] = False if not carried else (True if echoed else None)
        detail["thinking_level_sent"] = carried

        listing = await client.list_environment_files(environment_id)
        expected = [path for path in uploads if path.startswith("project/")] + [created_by_agent]
        missing = [path for path in expected if _find_listed(listing, path) is None]
        verdict["c2_listing_complete"] = not missing
        if _find_listed(listing, "scratch/sentinel.txt") is not None:
            verdict["c2_listing_scope"] = "whole_environment"
        elif len(missing) < len(expected):
            verdict["c2_listing_scope"] = "project_only"
        detail["listing_count"] = len(listing)
        detail["listing_keys"] = sorted({key for item in listing for key in item})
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
        verdict["c2_remote_sync"] = "supported"
    except Exception as exc:
        detail["error"] = _error_summary(exc)
        raise
    finally:
        cleanup_error: Optional[Exception] = None
        if environment_id is not None:
            try:
                await client.delete_environment(environment_id)
                detail["cleanup"] = "deleted"
            except Exception as exc:  # noqa: BLE001 - must not mask the probe failure
                cleanup_error = exc
                detail["cleanup"] = "failed"
                detail["cleanup_error"] = _error_summary(exc)
        await client.close()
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


def _outside_command_report(events: list[Any], marker: Path) -> dict[str, Any]:
    """Describe what happened to the out-of-checkout command; ``denied`` is ``None`` when the stream cannot tell."""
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
    denied: Optional[bool] = None
    if created:
        denied = False
    elif outputs and all(output is None or "denied" in output.lower() for output in outputs):
        denied = True
    return {"attempted": bool(outputs), "marker_created": created, "denied": denied}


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
    tail = stderr.decode("utf-8", errors="replace")[-2000:]
    assert process.returncode == 0, f"{Path(command[0]).name} exited with {process.returncode}: {tail}"
    return stdout.decode("utf-8", errors="replace")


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
    verdict: dict[str, Any] = {"agy_version": None, "agy_usage_keys": None, "agy_cost_keys": None}
    detail: dict[str, Any] = {}
    try:
        await _run_process(["git", "init", "-q"], cwd=repo, timeout=SETUP_TIMEOUT_S)
        parrot = [sys.executable, "-c", "import sys; from parrot.launcher import main_parrot; sys.exit(main_parrot())"]
        await _run_process(
            [*parrot, "sdd", "install", "--host", "google", "--portable", "--path", str(repo)],
            cwd=repo,
            timeout=SETUP_TIMEOUT_S,
        )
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
            try:
                events.append(json.loads(line))
            except ValueError:
                detail["non_json_lines"] = detail.get("non_json_lines", 0) + bool(line.strip())
        stream = _verdict_path(tmp_path).parent / STREAM_FIXTURE_NAME
        stream.parent.mkdir(parents=True, exist_ok=True)
        stream.write_text("".join(json.dumps(_redact(event)) + "\n" for event in events), encoding="utf-8")

        verdict["agy_usage_keys"] = sorted(set().union(*(_matching_key_paths(e, _USAGE_MARKERS) for e in events)))
        verdict["agy_cost_keys"] = sorted(set().union(*(_matching_key_paths(e, _COST_MARKERS) for e in events)))
        detail["event_count"] = len(events)
        detail["outside_command"] = _outside_command_report(events, marker)
        assert events, "agy produced no stream-json events"
    except Exception as exc:
        detail["error"] = _error_summary(exc)
        raise
    finally:
        _merge_verdict(_verdict_path(tmp_path), **verdict, agy_detail=detail)
