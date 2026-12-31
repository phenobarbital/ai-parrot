"""Coder prompt builders carry project conventions scoped to the task files."""

from __future__ import annotations

from pathlib import Path

import pytest

from parrot.flows.conventions import CONVENTIONS_PREAMBLE
from parrot.flows.dev_loop.dispatchers.codex import CodexCodeDispatcher
from parrot.flows.dev_loop.dispatchers.google_antigravity import GoogleAntigravityDispatcher
from parrot.flows.dev_loop.dispatchers.google_coding import GoogleCodingDispatcher
from parrot.flows.dev_loop.dispatchers.llm import LLMCodeDispatcher
from parrot.flows.dev_loop.models import DevelopmentOutput, LLMCodeDispatchProfile, ResearchOutput, TaskScopedBrief
from parrot.flows.dev_loop.models.codex import CodexCodeDispatchProfile
from parrot.flows.dev_loop.models.google_antigravity import GoogleAntigravityDispatchProfile
from parrot.flows.dev_loop.models.google_coding import GoogleCodingDispatchProfile


def _brief() -> TaskScopedBrief:
    research = ResearchOutput(
        jira_issue_key="OPS-1",
        spec_path="sdd/specs/x.spec.md",
        feat_id="FEAT-553",
        branch_name="feat-553-x",
        worktree_path="/tmp/wt",
        log_excerpts=[],
    )
    return TaskScopedBrief(research=research, task_id="TASK-3179")


def test_codex_prompt_carries_the_conventions(tmp_path):
    d = CodexCodeDispatcher(redis_url="redis://localhost/0", max_concurrent=1, stream_ttl_seconds=60)
    prompt = d._build_codex_prompt(
        CodexCodeDispatchProfile(subagent="sdd-coder"), _brief(), DevelopmentOutput, cwd=str(tmp_path)
    )
    assert CONVENTIONS_PREAMBLE in prompt
    # codex._build_prompt's output starts with "Input brief:" (verified against the current
    # source; the task blueprint's "TASK BRIEF" anchor only matches google_coding._build_prompt).
    assert prompt.index("Subagent instructions:") < prompt.index(CONVENTIONS_PREAMBLE) < prompt.index("Input brief:")


def test_agy_prompt_carries_the_conventions(tmp_path):
    d = GoogleCodingDispatcher(redis_url="redis://localhost/0", max_concurrent=1, stream_ttl_seconds=60)
    prompt = d._build_agy_prompt(
        GoogleCodingDispatchProfile(subagent="sdd-coder"), _brief(), DevelopmentOutput, cwd=str(tmp_path)
    )
    assert CONVENTIONS_PREAMBLE in prompt
    assert prompt.index("Subagent instructions:") < prompt.index(CONVENTIONS_PREAMBLE) < prompt.index("TASK BRIEF")


@pytest.mark.parametrize(
    ("dispatcher_type", "profile", "method_name"),
    [
        pytest.param(
            CodexCodeDispatcher,
            CodexCodeDispatchProfile(subagent="sdd-coder"),
            "_build_codex_prompt",
            id="codex",
        ),
        pytest.param(
            GoogleCodingDispatcher,
            GoogleCodingDispatchProfile(subagent="sdd-coder"),
            "_build_agy_prompt",
            id="google_coding",
        ),
        pytest.param(LLMCodeDispatcher, LLMCodeDispatchProfile(subagent="sdd-coder"), "_initial_messages", id="llm"),
        pytest.param(
            GoogleAntigravityDispatcher,
            GoogleAntigravityDispatchProfile(subagent="sdd-coder", bridge_mode="remote_sync"),
            "_initial_messages",
            id="google_antigravity",
        ),
    ],
)
def test_codex_prompt_scopes_conventions_by_task_files(
    tmp_path: Path,
    dispatcher_type: type[CodexCodeDispatcher | GoogleCodingDispatcher | LLMCodeDispatcher],
    profile: CodexCodeDispatchProfile | GoogleCodingDispatchProfile | LLMCodeDispatchProfile,
    method_name: str,
) -> None:
    """Scope each builder to a Svelte task and retain all rules if the task file disappears."""
    rules_dir = tmp_path / ".agent" / "rules"
    rules_dir.mkdir(parents=True)
    (rules_dir / "codebase-conventions.md").write_text(
        "## General\nGeneral rules for this workspace\n"
        '<!-- standing:section applies_to="**/*.pyx,**/*.pxd" -->\n'
        "## Cython\nCython rules for this workspace\n"
        '<!-- standing:section applies_to="**/*.svelte" -->\n'
        "## Svelte\nSvelte rules for this workspace\n",
        encoding="utf-8",
    )
    task_file = tmp_path / "TASK.md"
    task_file.write_text(
        "## Files to Create / Modify\n\n"
        "| File | Action |\n"
        "| --- | --- |\n"
        "| `src/App.svelte` | MODIFY |\n",
        encoding="utf-8",
    )
    brief = _brief().model_copy(update={"task_file": task_file.name})
    dispatcher = dispatcher_type(redis_url="redis://localhost/0", max_concurrent=1, stream_ttl_seconds=60)
    build_prompt = getattr(dispatcher, method_name)

    def prompt_text() -> str:
        """Return the conventions-bearing text for a string or message prompt."""
        prompt = build_prompt(profile, brief, DevelopmentOutput, cwd=str(tmp_path))
        return prompt if isinstance(prompt, str) else prompt[0]["content"]

    scoped = prompt_text()
    assert "General rules for this workspace" in scoped
    assert "Svelte rules for this workspace" in scoped
    assert "Cython rules for this workspace" not in scoped
    assert "<!-- standing:section" not in scoped

    task_file.unlink()
    fallback = prompt_text()
    assert "General rules for this workspace" in fallback
    assert "Svelte rules for this workspace" in fallback
    assert "Cython rules for this workspace" in fallback
    assert "<!-- standing:section" not in fallback
