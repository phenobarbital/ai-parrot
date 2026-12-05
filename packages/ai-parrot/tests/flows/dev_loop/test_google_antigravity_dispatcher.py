"""FEAT-966 M6/M7: the google_antigravity seat (extended by TASK-6066 and TASK-6067)."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.flows.dev_loop import DevelopmentOutput
from parrot.flows.dev_loop.dispatchers._shared import DispatchExecutionError
from parrot.flows.dev_loop.dispatchers.antigravity_remote import RemoteFidelityError
from parrot.flows.dev_loop.dispatchers.google_antigravity import GoogleAntigravityDispatcher
from parrot.flows.dev_loop.models.google_antigravity import GoogleAntigravityDispatchProfile


def test_profile_defaults() -> None:
    profile = GoogleAntigravityDispatchProfile()
    assert profile.bridge_mode == "local_tools" and profile.thinking_level is None
    assert profile.llm == "google_antigravity:gemini-4-carbon"


async def test_list_environment_files_strict(monkeypatch: pytest.MonkeyPatch) -> None:
    """Page cap reached -> raises with strict=True, returns with the default."""
    pytest.importorskip("parrot.clients.google")
    from parrot.clients.google import gemini4_agents
    from parrot.clients.google.gemini4 import GeminiClient

    client = GeminiClient(api_key="test-key")
    sdk = MagicMock()
    sdk.aio.environments.files.list = AsyncMock(
        side_effect=[
            {"files": [{"path": "strict-1"}], "next_page_token": "strict-p2"},
            {"files": [{"path": "strict-2"}], "next_page_token": "strict-p3"},
            {"files": [{"path": "default-1"}], "next_page_token": "default-p2"},
            {"files": [{"path": "default-2"}], "next_page_token": "default-p3"},
        ]
    )
    client.get_client = AsyncMock(return_value=sdk)
    monkeypatch.setattr(gemini4_agents, "_MAX_FILE_PAGES", 2)

    with pytest.raises(RuntimeError, match="listing exceeded 2 pages; listing incomplete"):
        await client.list_environment_files("env", strict=True)

    assert await client.list_environment_files("env") == [{"path": "default-1"}, {"path": "default-2"}]


@pytest.mark.parametrize(
    ("pages", "reason"),
    [
        ([{"files": [], "next_page_token": "same"}, {"files": [], "next_page_token": "same"}], "repeated"),
        ([{"unexpected": True}], "no file list"),
    ],
)
async def test_list_environment_files_strict_rejects_incomplete(pages: list, reason: str) -> None:
    """A repeated page token or a response without a file list raises under strict=True."""
    pytest.importorskip("parrot.clients.google")
    from parrot.clients.google.gemini4 import GeminiClient

    client = GeminiClient(api_key="test-key")
    sdk = MagicMock()
    sdk.aio.environments.files.list = AsyncMock(side_effect=pages)
    client.get_client = AsyncMock(return_value=sdk)

    with pytest.raises(RuntimeError, match=reason):
        await client.list_environment_files("env", strict=True)


class FakeGeminiEnvironments:
    """Managed-agent environment stand-in that exposes a mutable remote file tree."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = dict(files)
        self.deleted: list[str] = []
        self.downloaded: list[str] = []
        self.fail_listing = False
        self.fail_agent = False
        self.fail_cleanup = False
        self.remote_updates: dict[str, bytes] = {}
        self.message = SimpleNamespace(
            content='{"files_changed": ["src/target.py"], "commit_shas": ["abc"], "summary": "done"}'
        )

    async def create_environment(self, config: object) -> dict[str, str]:
        return {"id": "env-1"}

    async def upload_environment_file(self, environment_id: str, remote_path: str, file: Path) -> None:
        self.files[remote_path] = file.read_bytes()

    async def run_managed_agent(self, *args: object, **kwargs: object) -> object:
        if self.fail_agent:
            raise RuntimeError("agent failed")
        self.files.update(self.remote_updates)
        return self.message

    async def list_environment_files(self, environment_id: str, *, strict: bool) -> list[dict[str, object]]:
        if self.fail_listing:
            raise RuntimeError("listing incomplete")
        return [{"path": path, "type": "file"} for path in self.files]

    async def download_environment_file(self, environment_id: str, remote_path: str) -> bytes:
        self.downloaded.append(remote_path)
        return self.files[remote_path]

    async def delete_environment(self, environment_id: str) -> None:
        self.deleted.append(environment_id)
        if self.fail_cleanup:
            raise RuntimeError("cleanup failed")


@pytest.fixture
def dispatcher() -> GoogleAntigravityDispatcher:
    return GoogleAntigravityDispatcher(max_concurrent=1, redis_url="redis://localhost:6379/0", stream_ttl_seconds=60)


@pytest.fixture
def sync_inputs(tmp_path: Path) -> tuple[Path, list[str], list[str]]:
    target = tmp_path / "src" / "target.py"
    target.parent.mkdir(parents=True)
    target.write_text("before\n", encoding="utf-8")
    task = tmp_path / "sdd" / "tasks" / "active" / "TASK-1.md"
    task.parent.mkdir(parents=True)
    task.write_text("contract\n", encoding="utf-8")
    spec = tmp_path / "sdd" / "specs" / "x.md"
    spec.parent.mkdir(parents=True)
    spec.write_text("spec\n", encoding="utf-8")
    return tmp_path, ["src/target.py"], ["sdd/tasks/active/TASK-1.md", "sdd/specs/x.md"]


@pytest.mark.asyncio
async def test_remote_sync_incomplete_listing_blocks(
    dispatcher: GoogleAntigravityDispatcher, sync_inputs: tuple[Path, list[str], list[str]]
) -> None:
    cwd, writable, read_only = sync_inputs
    client = FakeGeminiEnvironments({})
    client.fail_listing = True

    with pytest.raises(RemoteFidelityError, match="incomplete_listing"):
        await dispatcher._run_remote_sync(
            client,
            prompt="work",
            system_instruction="system",
            profile=GoogleAntigravityDispatchProfile(),
            cwd=str(cwd),
            writable=writable,
            read_only=read_only,
        )

    assert client.downloaded == []
    assert (cwd / "src" / "target.py").read_text(encoding="utf-8") == "before\n"
    assert client.deleted == ["env-1"]


@pytest.mark.asyncio
async def test_remote_sync_cleanup_on_failure(
    dispatcher: GoogleAntigravityDispatcher, sync_inputs: tuple[Path, list[str], list[str]]
) -> None:
    cwd, writable, read_only = sync_inputs
    client = FakeGeminiEnvironments({})
    client.fail_agent = True
    client.fail_cleanup = True

    with pytest.raises(RuntimeError, match="agent failed"):
        await dispatcher._run_remote_sync(
            client,
            prompt="work",
            system_instruction="system",
            profile=GoogleAntigravityDispatchProfile(),
            cwd=str(cwd),
            writable=writable,
            read_only=read_only,
        )

    assert client.deleted == ["env-1"]


@pytest.mark.asyncio
async def test_remote_sync_applies_only_declared(
    dispatcher: GoogleAntigravityDispatcher, sync_inputs: tuple[Path, list[str], list[str]]
) -> None:
    cwd, writable, read_only = sync_inputs
    client = FakeGeminiEnvironments({})
    client.remote_updates["project/sdd/tasks/active/TASK-1.md"] = b"changed\n"

    with pytest.raises(RemoteFidelityError, match="protected_path"):
        await dispatcher._run_remote_sync(
            client,
            prompt="work",
            system_instruction="system",
            profile=GoogleAntigravityDispatchProfile(),
            cwd=str(cwd),
            writable=writable,
            read_only=read_only,
        )

    assert (cwd / "sdd" / "tasks" / "active" / "TASK-1.md").read_text(encoding="utf-8") == "contract\n"


def test_no_duplicate_usage_event(dispatcher: GoogleAntigravityDispatcher) -> None:
    """The dispatcher delegates usage emission to GeminiClient's lifecycle."""
    assert "_safe_emit_after_call" not in GoogleAntigravityDispatcher._dispatch_loop.__code__.co_names


def test_antigravity_cost_fields() -> None:
    estimated = SimpleNamespace(usage=SimpleNamespace(prompt_tokens=5, completion_tokens=7, estimated_cost=0.25))
    absent = SimpleNamespace(usage=None)
    partial = SimpleNamespace(usage=SimpleNamespace(prompt_tokens=5, completion_tokens=None, estimated_cost=0.25))

    assert GoogleAntigravityDispatcher._cost_fields(estimated) == (0.25, "pricing_table_estimate", "model_tokens_only")
    assert GoogleAntigravityDispatcher._cost_fields(absent) == (None, "unavailable", "unknown")
    assert GoogleAntigravityDispatcher._cost_fields(partial) == (0.25, "pricing_table_estimate", "partial")


def test_provider_import_is_lazy() -> None:
    code = (
        "import sys; import parrot.flows.dev_loop.dispatchers; "
        "assert 'parrot.clients.google' not in sys.modules; assert 'google.genai' not in sys.modules"
    )
    completed = subprocess.run([sys.executable, "-c", code], check=False, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr


def test_invalid_thinking_level_fails_dispatch(dispatcher: GoogleAntigravityDispatcher) -> None:
    dispatcher._client_factory = MagicMock(side_effect=ValueError("bad thinking level"))

    with pytest.raises(DispatchExecutionError, match="Invalid Google Antigravity"):
        dispatcher._create_gemini_client("google_antigravity:gemini-4-carbon", thinking_level="invalid")


@pytest.mark.asyncio
async def test_local_tools_delegate_to_run_tool(dispatcher: GoogleAntigravityDispatcher, tmp_path: Path) -> None:
    """Adapter calls reach _run_tool with the dispatch cwd."""
    fake = FakeGeminiEnvironments({})
    calls: list[tuple[str, dict[str, object], str]] = []

    seen: dict[str, object] = {}

    async def run_managed_agent(*args: object, **kwargs: object) -> object:
        seen.update(kwargs)
        adapter = next(tool for tool in kwargs["tools"] if tool.name == "read_file")
        await adapter.function(path="src/a.py")
        return fake.message

    async def run_tool(*, tool_name: str, tool_args: dict[str, object], cwd: str, profile: object) -> dict[str, bool]:
        calls.append((tool_name, tool_args, cwd))
        return {"ok": True}

    fake.run_managed_agent = run_managed_agent
    dispatcher._run_tool = run_tool

    message = await dispatcher._run_local_tools(
        fake,
        prompt="work",
        profile=GoogleAntigravityDispatchProfile(),
        cwd=str(tmp_path),
        output_model=DevelopmentOutput,
    )

    assert message is fake.message
    assert calls == [("read_file", {"path": "src/a.py"}, str(tmp_path))]
    assert (seen["environment_id"], fake.deleted) == ("env-1", ["env-1"])
    assert seen["max_iterations"] == GoogleAntigravityDispatchProfile().max_turns


async def test_local_tools_deletes_environment_and_keeps_system_prompt_on_failure(
    dispatcher: GoogleAntigravityDispatcher, tmp_path: Path
) -> None:
    """The sandbox the API requires is removed when the agent run fails, and the system prompt reaches it."""
    fake = FakeGeminiEnvironments({})
    fake.run_managed_agent = AsyncMock(side_effect=RuntimeError("agent failed"))

    with pytest.raises(RuntimeError, match="agent failed"):
        await dispatcher._run_local_tools(
            fake,
            prompt="work",
            system_instruction="rules",
            profile=GoogleAntigravityDispatchProfile(),
            cwd=str(tmp_path),
            output_model=DevelopmentOutput,
        )

    assert fake.run_managed_agent.await_args.kwargs["system_instruction"] == "rules"
    assert fake.deleted == ["env-1"]


async def test_remote_manifest_never_aliases_outside_files(dispatcher: GoogleAntigravityDispatcher) -> None:
    """Directories and files outside project/ and scratch/ are neither downloaded nor keyed as project files."""
    fake = AsyncMock()
    fake.download_environment_file = AsyncMock(return_value=b"x")
    listing = [
        {"path": "project", "type": "directory"},
        {"path": "/project/src/target.py", "type": "file"},
        {"path": "./scratch/notes.txt", "type": "file"},
        {"path": "src/target.py", "type": "file"},
    ]

    manifest, _ = await dispatcher._remote_manifest(fake, "env-1", listing, GoogleAntigravityDispatchProfile())

    assert sorted(manifest.entries) == ["scratch/notes.txt", "src/target.py"]
    assert [call.args[1] for call in fake.download_environment_file.await_args_list] == [
        "project/src/target.py",
        "scratch/notes.txt",
    ]


async def test_remote_manifest_checks_listed_size_before_download(dispatcher: GoogleAntigravityDispatcher) -> None:
    """An over-limit listing is refused without downloading anything."""
    fake = AsyncMock()
    profile = GoogleAntigravityDispatchProfile()
    listing = [{"path": "project/big.bin", "type": "file", "size_bytes": str(profile.max_remote_bytes + 1)}]

    with pytest.raises(RemoteFidelityError, match="limit_exceeded"):
        await dispatcher._remote_manifest(fake, "env-1", listing, profile)

    fake.download_environment_file.assert_not_awaited()


async def test_cancelled_dispatch_reports_failed_and_sends_model(
    dispatcher: GoogleAntigravityDispatcher, sync_inputs: tuple[Path, list[str], list[str]]
) -> None:
    """Cancellation lands as a failed attempt, and the seat's model reaches the managed agent."""
    cwd, _, read_only = sync_inputs
    fake = FakeGeminiEnvironments({})
    fake.run_managed_agent = AsyncMock(side_effect=asyncio.CancelledError())
    dispatcher._create_client = lambda profile, run_id=None: fake
    dispatcher._resolve_model = lambda profile, client: "gemini-4-neon"
    dispatcher._initial_messages = lambda *args, **kwargs: []
    seen: list = []
    dispatcher._emit_attempt_telemetry = seen.append
    profile = GoogleAntigravityDispatchProfile(
        llm="google_antigravity:gemini-4-neon",
        bridge_mode="remote_sync",
    )
    brief = SimpleNamespace(task_file=read_only[0], research=SimpleNamespace(spec_path=read_only[1]))

    with pytest.raises(asyncio.CancelledError):
        await dispatcher._dispatch_loop(
            brief=brief,
            profile=profile,
            output_model=DevelopmentOutput,
            run_id="r",
            node_id="n",
            stream_key="s",
            cwd=str(cwd),
        )

    assert (seen[0].terminal, seen[0].error_class) == ("failed", "CancelledError")
    assert fake.run_managed_agent.await_args.kwargs["model"] == "gemini-4-neon"
    assert fake.deleted == ["env-1"]


@pytest.mark.asyncio
async def test_usage_survives_a_failure_after_the_model_was_billed(
    dispatcher: GoogleAntigravityDispatcher, sync_inputs: tuple[Path, list[str], list[str]]
) -> None:
    """A fidelity rejection after the model call still reports the tokens and cost already billed."""
    cwd, _, read_only = sync_inputs
    fake = FakeGeminiEnvironments({})
    fake.remote_updates[f"project/{read_only[0]}"] = b"changed\n"
    fake.message = SimpleNamespace(
        content="{}", usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=500, estimated_cost=0.25)
    )
    dispatcher._create_client = lambda profile, run_id=None: fake
    dispatcher._resolve_model = lambda profile, client: "gemini-4-neon"
    dispatcher._initial_messages = lambda *args, **kwargs: []
    seen: list = []
    dispatcher._emit_attempt_telemetry = seen.append
    brief = SimpleNamespace(task_file=read_only[0], research=SimpleNamespace(spec_path=read_only[1]))

    with pytest.raises(RemoteFidelityError):
        await dispatcher._dispatch_loop(
            brief=brief,
            profile=GoogleAntigravityDispatchProfile(bridge_mode="remote_sync"),
            output_model=DevelopmentOutput,
            run_id="r",
            node_id="n",
            stream_key="s",
            cwd=str(cwd),
        )

    assert (seen[0].provider_input_tokens, seen[0].provider_output_tokens) == (1000, 500)
    assert (seen[0].total_cost_usd, seen[0].cost_source) == (0.25, "pricing_table_estimate")


def test_all_zero_usage_is_unknown(dispatcher: GoogleAntigravityDispatcher) -> None:
    """Counters the client filled with zeros are not reported as a $0.00 estimate."""
    unreported = SimpleNamespace(usage=SimpleNamespace(prompt_tokens=0, completion_tokens=0, estimated_cost=0.0))

    assert dispatcher._cost_fields(unreported) == (None, "unavailable", "unknown")
    assert dispatcher._reported_usage(unreported) is None
