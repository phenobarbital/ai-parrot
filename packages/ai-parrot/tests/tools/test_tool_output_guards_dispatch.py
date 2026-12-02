"""FEAT-932 (TASK-5856) — per-dispatch TOOL_OUTPUT guards on shared tool instances.

``ToolManager`` used to stamp its redaction flag and TOOL_OUTPUT pipeline onto
the tool *instance* before each dispatch, and ``AbstractTool.execute()`` read
them back after awaiting the tool body. Tool instances are shared across
managers (``ToolManager.clone()``), so a concurrent dispatch through another
manager could replace the stamp mid-call, and the redaction stamp never went
back down. ``clone()`` also dropped both settings.

These tests pin the per-dispatch contract: each dispatch applies its own
manager's guards, nothing is written onto the instance, clones carry the bot's
guards, and a direct ``tool.execute()`` keeps the registration-stamped
defaults. New public names are imported inside the test that needs them, so
the rest of the module still collects against the pre-FEAT-932 code.
"""

from __future__ import annotations

import asyncio
from typing import Any, ClassVar

import pytest

from parrot.bots.guardrails.base import (
    Guardrail,
    GuardrailAction,
    GuardrailContext,
    GuardrailResult,
    GuardrailStage,
)
from parrot.bots.guardrails.pipeline import GuardrailPipeline
from parrot.tools.abstract import AbstractTool, ToolResult
from parrot.tools.manager import ToolManager

# The default SecretsGuardrail scrubs this literal (see test_guardrails_output.py).
SECRET = "API_KEY=sk-1234abcdefghij"
SECRET_VALUE = "sk-1234abcdefghij"


class _TagGuardrail(Guardrail):
    """TOOL_OUTPUT guardrail that appends its owner's tag to string content."""

    stages: ClassVar[set] = {GuardrailStage.TOOL_OUTPUT}
    priority = 50
    on_error = "fail_closed"

    def __init__(self, tag: str) -> None:
        self.name = f"tag_{tag}"
        self.tag = tag

    async def check(self, content: str, ctx: GuardrailContext) -> GuardrailResult:
        return GuardrailResult(action=GuardrailAction.TRANSFORM, content=f"{content}|{self.tag}")


def _pipeline(tag: str) -> GuardrailPipeline:
    pipeline = GuardrailPipeline()
    pipeline.add(_TagGuardrail(tag))
    return pipeline


def _tool_manager() -> ToolManager:
    return ToolManager(include_search_tool=False)


class _EchoTool(AbstractTool):
    """Returns the string it was constructed with."""

    name = "echo_tool"
    description = "Returns a fixed string."

    def __init__(self, result: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._result = result

    async def _execute(self, **kwargs: Any) -> str:
        return self._result


class _GatedEchoTool(AbstractTool):
    """Blocks inside ``_execute`` until ``gate`` is set, so two dispatches overlap."""

    name = "gated_echo"
    description = "Returns 'payload' once the gate opens."

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.gate = asyncio.Event()
        self.both_entered = asyncio.Event()
        self._entered = 0

    async def _execute(self, **kwargs: Any) -> str:
        self._entered += 1
        if self._entered >= 2:
            self.both_entered.set()
        await self.gate.wait()
        return "payload"


class _VoiceTool(AbstractTool):
    """Returns only ``voice_text``, for the complete-result guard path."""

    name = "voice_tool"
    description = "Returns voice text."

    def __init__(self, voice_text: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._voice_text = voice_text

    async def _execute(self, **kwargs: Any) -> ToolResult:
        return ToolResult(success=True, status="success", result=None, voice_text=self._voice_text)


class _ProbeTool(AbstractTool):
    """Records the guards bound for the running call; optionally raises."""

    name = "probe_tool"
    description = "Records the current TOOL_OUTPUT guards."

    def __init__(self, raise_error: bool = False, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.raise_error = raise_error
        self.seen: list[Any] = []

    async def _execute(self, **kwargs: Any) -> str:
        from parrot.tools.abstract import current_tool_output_guards

        self.seen.append(current_tool_output_guards())
        if self.raise_error:
            raise RuntimeError("probe failure")
        return "probed"


@pytest.mark.asyncio
async def test_dispatch_does_not_stamp_shared_instance() -> None:
    base = _tool_manager()
    base._tool_output_pipeline = _pipeline("A")
    tool = _EchoTool("hello")
    base.add_tool(tool)  # registration stamps the base pipeline (direct-call default)
    registered_pipeline = tool._tool_output_pipeline
    assert registered_pipeline is base._tool_output_pipeline

    other = base.clone()  # shares the SAME instance by reference
    other._tool_output_pipeline = _pipeline("B")
    other.enable_redaction = True

    result = await other.execute_tool(tool.name, {})

    assert result == "hello|B"
    assert tool._tool_output_pipeline is registered_pipeline
    assert tool.enable_redaction is False


@pytest.mark.asyncio
async def test_concurrent_dispatch_uses_each_managers_pipeline() -> None:
    manager_a = _tool_manager()
    manager_a._tool_output_pipeline = _pipeline("A")
    tool = _GatedEchoTool()
    manager_a.add_tool(tool)
    manager_b = manager_a.clone()
    manager_b._tool_output_pipeline = _pipeline("B")

    task_a = asyncio.create_task(manager_a.execute_tool(tool.name, {}))
    task_b = asyncio.create_task(manager_b.execute_tool(tool.name, {}))
    # Both calls are inside the tool body before either finishes.
    await asyncio.wait_for(tool.both_entered.wait(), timeout=2)
    tool.gate.set()
    result_a, result_b = await asyncio.wait_for(asyncio.gather(task_a, task_b), timeout=2)

    assert result_a == "payload|A"
    assert result_b == "payload|B"


@pytest.mark.asyncio
async def test_redaction_flag_does_not_leak_across_managers() -> None:
    base = _tool_manager()
    tool = _EchoTool(SECRET)
    base.add_tool(tool)  # base does not redact: no stamp
    redacting = base.clone()
    redacting.enable_redaction = True

    redacted = await redacting.execute_tool(tool.name, {})
    plain = await base.execute_tool(tool.name, {})

    assert SECRET_VALUE not in str(redacted)
    assert plain == SECRET
    assert tool.enable_redaction is False


@pytest.mark.asyncio
async def test_clone_carries_tool_output_guards() -> None:
    base = _tool_manager()
    bot_pipeline = _pipeline("bot")
    base._tool_output_pipeline = bot_pipeline
    base.enable_redaction = True
    tool = _EchoTool("hello")
    base.add_tool(tool)

    clone = base.clone()

    assert clone._tool_output_pipeline is bot_pipeline
    assert clone.enable_redaction is True
    assert await clone.execute_tool(tool.name, {}) == "hello|bot"


@pytest.mark.asyncio
async def test_full_result_mode_uses_dispatching_managers_guards() -> None:
    base = _tool_manager()
    base._tool_output_pipeline = _pipeline("A")
    tool = _VoiceTool(voice_text="speak")
    base.register_tool(tool)
    other = base.clone()
    other._tool_output_pipeline = _pipeline("B")

    result = await other.execute_tool(tool.name, {}, return_tool_result=True)

    assert result.voice_text == "speak|B"
    assert tool._tool_output_pipeline is base._tool_output_pipeline


@pytest.mark.asyncio
async def test_direct_execute_uses_instance_defaults() -> None:
    manager = _tool_manager()
    manager._tool_output_pipeline = _pipeline("registered")
    tool = _EchoTool("hello")
    manager.add_tool(tool)

    result = await tool.execute()

    assert result.result == "hello|registered"


@pytest.mark.asyncio
async def test_guards_scope_is_reset_after_dispatch() -> None:
    from parrot.tools.abstract import ToolOutputGuards, current_tool_output_guards

    manager = _tool_manager()
    manager.enable_redaction = True
    manager._tool_output_pipeline = _pipeline("scope")
    ok_tool = _ProbeTool()
    failing_tool = _ProbeTool(raise_error=True)
    failing_tool.name = "probe_failing"
    manager.add_tool(ok_tool)
    manager.add_tool(failing_tool)

    await manager.execute_tool(ok_tool.name, {})
    assert ok_tool.seen == [ToolOutputGuards(True, manager._tool_output_pipeline)]
    assert current_tool_output_guards() is None

    try:
        await manager.execute_tool(failing_tool.name, {})
    except Exception:  # noqa: BLE001 — default mode may raise for an error result; the scope must still reset
        pass
    assert failing_tool.seen == [ToolOutputGuards(True, manager._tool_output_pipeline)]
    assert current_tool_output_guards() is None


@pytest.mark.asyncio
async def test_python_repl_redacts_per_dispatching_manager(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The REPL's own redaction follows the dispatching manager, not the registration stamp.

    A custom TOOL_OUTPUT pipeline without ``SecretsGuardrail`` replaces the
    fallback scrubbing in ``execute()``, so the REPL's ``_redact_execution_output``
    is the only redaction on this path.
    """
    import contextlib
    import importlib

    from parrot.tools.pythonrepl import PythonREPLTool

    abstract_module = importlib.import_module("parrot.tools.abstract")
    monkeypatch.setattr(abstract_module, "STATIC_DIR", tmp_path)
    monkeypatch.setenv("STATIC_DIR", str(tmp_path))
    tool = PythonREPLTool(report_dir=str(tmp_path))

    class _FakeHandle:
        async def execute(self, query: str, debug: bool = False) -> str:
            return SECRET

    @contextlib.asynccontextmanager
    async def _fake_session():
        yield _FakeHandle()

    monkeypatch.setattr(tool, "_worker_session", _fake_session)

    base = _tool_manager()
    base.add_tool(tool)  # base does not redact: the instance keeps enable_redaction=False
    redacting = base.clone()
    redacting.enable_redaction = True
    redacting._tool_output_pipeline = _pipeline("custom")

    redacted = await redacting.execute_tool(tool.name, {"code": "x = 1"})
    plain = await base.execute_tool(tool.name, {"code": "x = 1"})

    assert SECRET_VALUE not in str(redacted)
    assert str(redacted).endswith("|custom")
    assert plain == SECRET
    assert tool.enable_redaction is False
