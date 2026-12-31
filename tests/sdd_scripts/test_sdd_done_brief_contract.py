"""/sdd-done opens PRs (main included), never merges main; brief lane present — FEAT-698 / TASK-4435."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_DOC = _ROOT / ".claude/commands/sdd-done.md"
_TWIN = _ROOT / ".agents/skills/sdd-done/SKILL.md"
_AGY = _ROOT / ".agent/workflows/sdd-done.md"
_CLAUDE_AGENT_LOOP_LINE = "1. Launch it: `Agent(subagent_type=<agent>, prompt=<prompt>)`."
_AGY_AGENT_LOOP_LINE = "1. Launch it: ask the `<agent>` subagent to run `<prompt>`."
_CLAUDE_BACKGROUND_NOTE = "(`run_in_background: true`),"
_AGY_BACKGROUND_NOTE = "(as a background command),"


def _split_frontmatter(text: str) -> tuple[str, str]:
    """Return the frontmatter (both ``---`` lines included) and the body with leading newlines stripped."""
    assert text.startswith("---\n")
    end = text.index("\n---\n", 4) + len("\n---\n")
    return text[:end], text[end:].lstrip("\n")


def _doc() -> str:
    return _DOC.read_text(encoding="utf-8")


def test_old_never_open_pr_rule_gone() -> None:
    doc = _doc()
    assert "NEVER opens a PR against `main`" not in doc
    assert "NEVER merges into it" in doc


def test_pr_created_with_base_branch_variable() -> None:
    doc = _doc()
    assert 'gh pr create \\\n  --base "$BASE_BRANCH" \\\n  --head "$BRANCH"' in doc
    assert '--head "feat-<FEAT-ID>-<slug>"' not in doc
    assert "fail closed" in doc


def test_merge_into_main_refused_before_push() -> None:
    doc = _doc()
    refusal = doc.index('"$BASE_BRANCH" == "$HOTFIX_BASE" && "$MERGE_FLAG" == "--merge"')
    assert doc.index("### 8.") < refusal < doc.index('git -C <worktree-path> push origin "$BRANCH"')
    assert refusal < doc.index("### 9.")


def test_brief_lane_present_and_never_checks_out_main() -> None:
    doc = _doc()
    assert "### 2b. Brief Lane (FEAT-698)" in doc
    lane = doc[doc.index("### 2b.") : doc.index("### 3. Locate the Worktree")]
    assert "never runs `git checkout`" in lane
    assert "sdd/briefs/<slug>.index.json" in lane
    assert not re.search(r"^\s*git checkout", lane, re.M)


def test_ledger_close_only_after_confirmed_merge() -> None:
    doc = _doc()
    close = doc[doc.index("**Brief ledger close") : doc.index("**Feature flow with `--merge`")]
    assert "only once integration is observed" in close
    assert "Opening a PR closes nothing" in close
    confirm = doc[doc.index("### 9.4.") : doc.index("### 9.5.")]
    assert "--action confirm" in confirm
    assert "wikitoolkit ledger close" not in doc


def test_twin_no_longer_prints_manual_main_pr() -> None:
    twin = _TWIN.read_text(encoding="utf-8")
    assert "print a manual `gh pr create --base main`" not in twin
    assert "refuse automatic merge or PR creation" not in twin
    assert "never merge into it" in twin
    assert "brief" in twin


def test_fix_group_brief_closes_with_claim_actor() -> None:
    """AC12/AC22: a brief plans before any push, closes after integration and releases only through the guard."""
    doc = _doc()
    lane = doc[doc.index("### 2b.") : doc.index("### 3. Locate the Worktree")]
    for token in ("ledger_issues", "claim_actor", "resolve-issues --action plan", "--dry-run", "Before any push"):
        assert token in lane, token
    assert "ledger unclaim" not in lane
    assert doc.index("--action prepare") < doc.index('git -C <worktree-path> push origin "$BRANCH"')
    assert doc.index("--action prepare") < doc.index("--action confirm")
    assert "--action release-claim" in doc
    assert "Never add `--reviewed-orphan` automatically" in doc
    assert "--actor agent:sdd-brief" not in doc
    twin = _TWIN.read_text(encoding="utf-8")
    for token in ("claim_actor", "--action plan", "--action prepare", "--action confirm"):
        assert token in twin, token


def test_agy_twin_is_claude_derivative() -> None:
    """FEAT-991 D1: the agy twin is the Claude command with agy frontmatter and two host adaptations."""
    claude_fm, claude_body = _split_frontmatter(_doc())
    description = next(line for line in claude_fm.splitlines() if line.startswith("description:"))
    assert claude_body.count(_CLAUDE_AGENT_LOOP_LINE) == 1
    assert claude_body.count(_CLAUDE_BACKGROUND_NOTE) == 1
    body = claude_body.replace(_CLAUDE_AGENT_LOOP_LINE, _AGY_AGENT_LOOP_LINE)
    expected = f"---\n{description}\n---\n\n" + body.replace(_CLAUDE_BACKGROUND_NOTE, _AGY_BACKGROUND_NOTE)
    agy = _AGY.read_text(encoding="utf-8")
    assert agy == expected
    agy_fm, _ = _split_frontmatter(agy)
    assert agy.startswith("---\ndescription:")
    assert "model:" not in agy_fm
    assert "Agent(subagent_type" not in agy
    assert "run_in_background" not in agy


def test_agy_twin_has_brief_lane_and_fix_group_close() -> None:
    """FEAT-991 AC2: agy /sdd-done finishes a delegated brief and closes its issues like the Claude twin."""
    agy = _AGY.read_text(encoding="utf-8")
    for token in (
        "### 2b. Brief Lane (FEAT-698)",
        "ledger_issues",
        "claim_actor",
        "resolve-issues",
        "**Brief ledger close",
        '"$BASE_BRANCH" == "$HOTFIX_BASE" && "$MERGE_FLAG" == "--merge"',
    ):
        assert token in agy, token
    assert "--resolve-jira" not in agy


_ASSETS = _ROOT / "packages/ai-parrot/src/parrot/sdd/_assets"
_HOST_SURFACES = (
    ".claude/commands/sdd-done.md",
    ".agent/workflows/sdd-done.md",
    ".agents/skills/sdd-done/SKILL.md",
    "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md",
    "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md",
    "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md",
)
_WORKER_SURFACES = (
    ".claude/agents/sdd-worker.md",
    ".agent/agents/sdd-worker/agent.md",
    ".agents/agents/sdd-worker/agent.md",
    ".codex/agents/sdd-worker.toml",
    "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md",
    "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md",
    "packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml",
)


@pytest.mark.parametrize("rel", _WORKER_SURFACES)
def test_worker_records_sandbox_deferred_checks(rel: str) -> None:
    """FEAT-1076 AC1: the handoff names test, command and prerequisite; real failures stay failures."""
    text = (_ROOT / rel).read_text(encoding="utf-8")
    for token in (
        "record the test ID (or bounded suite if collection failed)",
        "the project validation command and the specific unavailable prerequisite",
        "Mark it pending host verification",
        "Preserve ordinary test failures, including unexplained import or collection errors",
        "keep credential values out of the evidence",
    ):
        assert token in text, token


@pytest.mark.parametrize("rel", _HOST_SURFACES)
def test_host_reconciles_deferred_checks(rel: str) -> None:
    """FEAT-1076 AC2/AC3: skipped, mixed and unresolved cases; configured, fallback and brief lanes."""
    text = (_ROOT / rel).read_text(encoding="utf-8")
    for token in (
        "against the feature worktree, including its import paths",
        "Verify commands and selectors against project-owned test configuration",
        "a skip, deselection, cached worker result or zero collection does not establish host execution",
        "Run the outstanding IDs or bounded suite on the host",
        "environment error with a rerun command",
        "including when another test lacked configuration",
        "stays pending and blocks verification",
        "Preserve the nonzero configured-command merge blocker",
        "When it is null, the FEAT-699 steps below run unchanged",
    ):
        assert token in text, token
    assert re.search(r"apply the host reconciliation and environment-error rules", text, re.I)


@pytest.mark.parametrize(
    "path",
    [
        _ROOT / "sdd/WORKFLOW.md",
        _ROOT / "sdd/CONVENTIONS.md",
        _ROOT / "docs/sdd/WORKFLOW.md",
        _ASSETS / "sdd/WORKFLOW.md",
        _ASSETS / "sdd/CONVENTIONS.md",
    ],
    ids=lambda path: path.relative_to(_ROOT).as_posix(),
)
def test_guides_explain_local_config_and_host_prerequisites(path: Path) -> None:
    """FEAT-1076 AC4: shipped guidance explains that a fresh checkout lacks ignored local config."""
    text = " ".join(path.read_text(encoding="utf-8").split())
    assert "does not automatically inherit ignored local config" in text
    assert "host prerequisites" in text


_ORCHESTRATOR_WORKERS = (
    ".claude/agents/sdd-worker.md",
    ".agents/agents/sdd-worker/agent.md",
)
_PENDING_WORKERS = (
    ".claude/agents/sdd-worker.md",
    ".agent/agents/sdd-worker/agent.md",
    ".agents/agents/sdd-worker/agent.md",
    ".codex/agents/sdd-worker.toml",
)
_CODERS = (
    ".claude/agents/sdd-coder.md",
    ".agents/agents/sdd-coder/agent.md",
)
_STARTS = (".claude/commands/sdd-start.md", ".agent/workflows/sdd-start.md", ".agents/skills/sdd-start/SKILL.md")
_GATED_DONE = (
    ".claude/commands/sdd-done.md",
    ".agent/workflows/sdd-done.md",
    ".agents/skills/sdd-done/SKILL.md",
)


def _read(rel: str) -> str:
    return (_ROOT / rel).read_text(encoding="utf-8")


@pytest.mark.parametrize("rel", _ORCHESTRATOR_WORKERS)
def test_orchestrator_loop_handles_deferred_checks(rel: str) -> None:
    """FEAT-1076: the rule is in the engine lane, not only in the fallback loop."""
    text = _read(rel)
    section = text[text.index("## Orchestrator Loop") : text.index("\n## Fallback: Sequential Loop")]
    for token in ('completion_facts["host_deferred"]', "stamped `partial`", "engine `validation_failed`"):
        assert token in section, token


@pytest.mark.parametrize("rel", _PENDING_WORKERS)
def test_worker_closes_pending_checks_as_partial(rel: str) -> None:
    assert "close the task with `partial`, not `verified`" in _read(rel)


@pytest.mark.parametrize("rel", _CODERS)
def test_coder_reports_deferred_checks(rel: str) -> None:
    text = _read(rel)
    assert "is deferred, not fixed" in text
    assert "pending host verification" in text


@pytest.mark.parametrize("rel", _STARTS)
def test_direct_start_records_deferred_checks(rel: str) -> None:
    assert "closed with `partial`, not `verified`" in _read(rel)


@pytest.mark.parametrize("rel", _GATED_DONE)
def test_outstanding_check_blocks_closeout(rel: str) -> None:
    text = _read(rel)
    for token in (
        "**Outstanding or failed required checks.**",
        "stop before closing",
        "`host_deferred` row",
        "from the feature worktree root instead",
        "`--merge` is refused",
    ):
        assert token in text, token
    assert "This step never blocks closeout and never changes an exit code" not in text


@pytest.mark.parametrize("path", [_DOC, _AGY], ids=["claude", "agy"])
def test_brief_lane_reads_the_document_the_index_names(path: Path) -> None:
    """FEAT-1092 AC10: a plan-lane run has ``<slug>.plan.md``, so the lane follows the index ``spec``."""
    doc = path.read_text(encoding="utf-8")
    lane = doc[doc.index("### 2b.") : doc.index("### 3. Locate the Worktree")]
    assert "the document the index header names in `spec`" in lane
    assert "<slug>.plan.md" in lane
