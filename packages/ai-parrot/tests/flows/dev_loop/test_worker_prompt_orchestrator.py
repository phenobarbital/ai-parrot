"""Prompt-contract tests for the sdd-worker Orchestrator Loop (FEAT-549, TASK-3124)."""

from __future__ import annotations

from pathlib import Path

import pytest

from parrot.flows.dev_loop._subagent_defs import load_subagent_definition
from parrot.flows.dev_loop.dispatchers.codex import _strict_output_schema
from parrot.flows.dev_loop.models.base import DevelopmentOutput, TaskScopedBrief
from parrot.flows.dev_loop.sdd_coder.models import NativePrep
from parrot.knowledge.wiki.experience.models import LessonDraft
from parrot.sdd import installer
from parrot.sdd.scripts import coder_fallback_gate, native_claude_sandbox

TOOLS = [
    f"mcp__parrot-sdd-coder__coder_{n}"
    for n in ("plan", "run_chunk", "prepare_native", "merge", "wait", "status", "cleanup")
]


def _orchestrator_loop(body: str) -> str:
    """Return just the `## Orchestrator Loop (FEAT-549)` section of the prompt.

    The absence assertions below are scoped to this section rather than to the
    whole document. FEAT-562 Module 4 restored FEAT-543's `### b2) Delegated
    implementation` step to the "## Fallback: Sequential Loop" — the branch
    where this agent implements a task ITSELF, and where delegating patch
    drafting to `parrot-targeted-writer` (with mandatory hunk review) is the
    point. TASK-3124 had asserted those strings were absent from the entire
    body, which silently made the FEAT-543 contract unrestorable; what that
    test actually means to guard is that the ORCHESTRATOR path dispatches
    `sdd-coder` seats and never the writer route. Scoping preserves that
    guarantee without re-breaking `test_sdd_contracts.py`.
    """
    return body.split("\n## Orchestrator Loop (FEAT-549)", 1)[1].split("\n## Fallback: Sequential Loop", 1)[0]


def _repo_agents_dir() -> Path:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / ".claude" / "agents"
        if candidate.is_dir():
            return candidate
    raise AssertionError("`.claude/agents/` not found relative to this test file")


def _research_payload(tmp_path: Path) -> dict[str, object]:
    """Return the smallest valid research payload for task-scoped model tests."""
    return {
        "jira_issue_key": "",
        "spec_path": "sdd/specs/example.spec.md",
        "feat_id": "FEAT-887",
        "branch_name": "feat-FEAT-887-example",
        "worktree_path": str(tmp_path),
    }


def _lesson_draft() -> LessonDraft:
    """Return a valid authored lesson for output-model regression tests."""
    return LessonDraft(
        trigger={"executable": "gh", "subcommand": "pr edit"},
        symptom="GraphQL Projects Classic error",
        solution="Use the REST pull-request endpoint.",
        fix_example="gh api -X PATCH repos/acme/widgets/pulls/42",
        scope_paths=["packages/ai-parrot"],
    )


def test_brief_field_reaches_prompt(tmp_path: Path) -> None:
    """The dedicated experience briefing survives dispatched brief JSON."""
    brief = TaskScopedBrief.model_validate(
        {
            "research": _research_payload(tmp_path),
            "task_id": "TASK-5606",
            "experience_briefing": "Known pitfall: use the REST endpoint.",
        }
    )

    serialized = brief.model_dump_json()
    restored = TaskScopedBrief.model_validate_json(serialized)

    assert '"experience_briefing":"Known pitfall: use the REST endpoint."' in serialized
    assert restored.experience_briefing == brief.experience_briefing


def test_lessons_field_in_codex_schema(tmp_path: Path) -> None:
    """Strict Codex output schema and JSON round-trip retain nested lessons."""
    output = DevelopmentOutput(
        files_changed=[str(tmp_path / "example.py")],
        commit_shas=["abc123"],
        summary="Implemented the task.",
        lessons=[_lesson_draft()],
    )

    restored = DevelopmentOutput.model_validate_json(output.model_dump_json())
    schema = _strict_output_schema(DevelopmentOutput.model_json_schema())

    assert restored.lessons == output.lessons
    assert "lessons" in schema["properties"]
    assert "lessons" in schema["required"]
    assert schema["$defs"]["LessonDraft"]["additionalProperties"] is False
    assert set(schema["$defs"]["LessonDraft"]["required"]) == set(schema["$defs"]["LessonDraft"]["properties"])
    assert schema["$defs"]["LessonTrigger"]["additionalProperties"] is False

    invalid_draft = _lesson_draft().model_dump()
    invalid_draft["unexpected"] = True
    with pytest.raises(ValueError, match="Extra inputs are not permitted"):
        DevelopmentOutput(
            files_changed=[],
            commit_shas=[],
            summary="Invalid lesson.",
            lessons=[invalid_draft],
        )


def test_output_models_backward_compatible(tmp_path: Path) -> None:
    """Old constructors keep defaults, ignored extras, and independent lists."""
    brief = TaskScopedBrief(
        research=_research_payload(tmp_path),
        task_id="TASK-5606",
        legacy_extra="ignored",
    )
    prep = NativePrep(
        task_id="TASK-5606",
        task_file="sdd/tasks/active/TASK-5606-output-models.md",
        branch="attempt",
        worktree_path=str(tmp_path),
        seat_label="codex",
        legacy_extra="ignored",
    )
    first = DevelopmentOutput(
        files_changed=[],
        commit_shas=[],
        summary="First output.",
        legacy_extra="ignored",
    )
    second = DevelopmentOutput(files_changed=[], commit_shas=[], summary="Second output.")

    first.lessons.append(_lesson_draft())

    assert brief.experience_briefing == ""
    assert prep.experience_briefing == ""
    assert "legacy_extra" not in brief.model_dump()
    assert "legacy_extra" not in prep.model_dump()
    assert "legacy_extra" not in first.model_dump()
    assert len(first.lessons) == 1
    assert second.lessons == []


def test_worker_prompt_has_orchestrator_loop():
    body = load_subagent_definition("sdd-worker")
    assert "## Orchestrator Loop (FEAT-549)" in body
    assert "## Fallback: Sequential Loop" in body
    assert "writer_generate" not in _orchestrator_loop(body)
    assert "Seats:" in body
    assert "Seat: " in body


def test_worker_prompt_tools_list_mcp_names():
    text = (_repo_agents_dir() / "sdd-worker.md").read_text(encoding="utf-8")
    tools_line = next(line for line in text.splitlines() if line.startswith("tools:"))
    assert all(tool in tools_line for tool in TOOLS)
    assert "Agent" in tools_line


def test_worker_prompt_no_delegation_contract_step_in_the_orchestrator_loop():
    """The dispatch path uses `sdd-coder` seats — never the targeted writer.

    Scoped to the Orchestrator Loop on purpose: the Fallback loop legitimately
    carries `### b2)` again (FEAT-562 Module 4 / FEAT-543), which
    `test_sdd_contracts.py` asserts. See `_orchestrator_loop`.
    """
    loop = _orchestrator_loop(load_subagent_definition("sdd-worker"))
    assert "writer_apply" not in loop
    assert "parrot-targeted-writer" not in loop
    assert "Delegation Contract" not in loop
    assert "### b2)" not in loop


def test_worker_prompt_still_has_per_spec_index_wording():
    """Regression guard: the orchestrator rewrite must not drop the FEAT-145
    wording `test_worker_prompt_has_per_spec_index_instructions` depends on."""
    body = load_subagent_definition("sdd-worker")
    assert "FEAT-145" in body
    assert "per-spec index" in body


def test_worker_prompt_has_new_stop_conditions():
    body = load_subagent_definition("sdd-worker")
    stop_section = body.split("## STOP Conditions", 1)[1]
    assert "roster_empty" in stop_section
    assert "dependency_cycle" in stop_section
    assert "merge_conflict" in stop_section


def _worker_prompt_twins() -> list[tuple[str, str]]:
    """Return ``(relative path, text)`` for the Claude and agy sdd-worker definitions."""
    root = Path(__file__).resolve().parents[5]
    return [
        (rel, (root / rel).read_text(encoding="utf-8"))
        for rel in (".claude/agents/sdd-worker.md", ".agents/agents/sdd-worker/agent.md")
    ]


def test_worker_prompt_fallback_requires_verified_unreachable():
    """The Fallback loop runs only after a verified failure (brief worker-coder-fallback-gate).

    A ``mcp__parrot-sdd-coder__*`` tool missing from the first turns is a server still connecting, not an
    unavailable one: the rule reads the launcher's preflight verdict, waits, and STOPs instead of falling back.
    """
    for rel, body in _worker_prompt_twins():
        loop = _orchestrator_loop(body)
        assert "If either tool is unavailable" not in loop, rel
        for marker in (
            "printenv PARROT_SDD_CODER_PREFLIGHT",
            "parrot sdd coder preflight --json",
            "NEVER run the Fallback loop",
            "its tools never reached this session",
            "fallback_required",
            "roster_empty",
            "is a STOP condition, not a fallback",
        ):
            assert marker in loop, (rel, marker)
        assert "## Fallback: Sequential Loop (verified unreachable, or requested by the engine)" in body, rel
        stop_section = body.split("## STOP Conditions", 1)[1]
        assert "never reached this session" in stop_section, rel
        assert "roster_empty" in stop_section, rel


def test_worker_frontmatter_wires_the_coder_fallback_gate():
    """The Claude worker registers the gate (PreToolUse) and the engine mark (PostToolUse) next to the guard.

    The legacy shell-prefix policy allowlists every ``command:`` in the agent's ``hooks:`` block, so every hook
    line must be found there (the gate twice); the PostToolUse matcher must cover exactly the tools the mark parses.
    """
    path = _repo_agents_dir() / "sdd-worker.md"
    assert native_claude_sandbox._agent_hook_commands(path) == [
        installer.GUARD_HOOK_LINE,
        installer.CODER_GATE_HOOK_LINE,
        installer.CODER_GATE_HOOK_LINE,
        installer.CODER_MARK_HOOK_LINE,
    ]
    frontmatter = path.read_text(encoding="utf-8").split("\n---\n", 1)[0]
    pre, post = frontmatter.split("\n  PreToolUse:\n", 1)[1].split("\n  PostToolUse:\n", 1)
    # Monitor runs a shell command, so it shares the guarded entry with Bash (the guard wraps it like Bash, as the
    # launcher's session settings do). Agent reaches the gate alone: the guard would deny it as a file tool without a
    # path (issue:0ec48d1391e6).
    entries = pre.split('    - matcher: "')[1:]
    assert len(entries) == 2
    guarded, agent = entries
    assert set(coder_fallback_gate.SHELL_TOOLS) <= set(guarded.split('"', 1)[0].split("|"))
    assert installer.GUARD_HOOK_LINE in guarded
    assert installer.CODER_GATE_HOOK_LINE in guarded
    assert agent.split('"', 1)[0] == "|".join(coder_fallback_gate.SUBAGENT_TOOLS)
    assert agent.count("command:") == 1
    assert installer.CODER_GATE_HOOK_LINE in agent
    assert f'matcher: "{"|".join(coder_fallback_gate.ENGINE_TOOLS)}"' in post
    assert installer.CODER_MARK_HOOK_LINE in post


def test_worker_prompt_preserves_read_only_ledger_findings():
    """Shared-ledger failures must be reported without bypassing the sandbox."""
    body = load_subagent_definition("sdd-worker")
    assert "shared ledger is read-only" in body
    assert "worktree-local" in body


def test_orchestrator_loop_describes_background_native_agents():
    """Regression (FEAT-555 incident): the loop must tell the orchestrator that a native `Agent`
    runs in the background, that its result arrives as a notification, that it must never be
    re-dispatched, and that `coder_cleanup` waits for every native task to go through `coder_merge`."""
    loop = _orchestrator_loop(load_subagent_definition("sdd-worker"))
    assert "background" in loop
    assert "notification" in loop
    assert "Never call `Agent` again for the same task" in loop
    assert "branch_not_merged" in loop
    assert "every native task of the chunk has gone through `coder_merge`" in loop


def test_worker_prompt_routes_retry_native_handoff():
    """FEAT-588 R4: the orchestrator must know what to do with `retry_native`."""
    text = (_repo_agents_dir() / "sdd-worker.md").read_text(encoding="utf-8")
    assert "`retry_native`" in text
    # AC-1: reservation comes from `native_retry`, not a second `coder_prepare_native` call.
    assert "native_retry" in text
    assert "do NOT call `coder_prepare_native` again" in text
    # AC-1: dispatched via `Agent`, same as a planned native coder, and merged on notification.
    assert 'Agent(subagent_type="sdd-coder"' in text
    assert "never call `Agent` twice for the same task" in text
    assert "`coder_merge(task_id)` on its notification" in text
    # AC-1: attributed as a retry (attempt 2) with backend `native` and its own `attempt_uid`,
    # never conflated with a planned native attempt.
    assert "backend `native`" in text
    assert "native_retry.attempt_uid" in text
    assert "record it as a RETRY (attempt 2), never as a planned native" in text
    assert "the two stay separable" in text


def _fallback_loop(body: str) -> str:
    """Return just the `## Fallback: Sequential Loop` section (up to `## Completion`)."""
    return body.split("\n## Fallback: Sequential Loop", 1)[1].split("\n## Completion", 1)[0]


def _completion_section(body: str) -> str:
    """Return just the `## Completion` section (to end of file)."""
    return body.split("\n## Completion", 1)[1]


def test_worker_prompt_execution_optimization_tools_invoked_in_loop():
    """FEAT-584 M6: the FEAT-549 allow-list gained `coder_task_context`, `coder_delivery_report`,
    `coder_bg_status`, `coder_run_validation` and `source_inspect_batch` over TASK-3556/3561/3562/
    3565/3566/3568, but those ripple patches only ever touched the frontmatter `tools:` line
    (never the prompt body) -- the tools must actually be invoked in the Orchestrator Loop, not
    merely declared as available."""
    loop = _orchestrator_loop(load_subagent_definition("sdd-worker"))
    assert "## Execution optimization (FEAT-584)" in loop
    for tool in (
        "coder_task_context",
        "coder_delivery_report",
        "source_inspect_batch",
        "coder_bg_status",
        "coder_run_validation",
        "finalize_task",
    ):
        assert tool in loop, f"{tool!r} is allow-listed but never invoked in the Orchestrator Loop"


def test_worker_prompt_frontmatter_lists_bounded_source_tool():
    """R1: `source_inspect_batch` ships on the independent `parrot-bounded-source` MCP server
    (not `parrot-sdd-coder`), so it needs its own frontmatter allow-list entry. Checked against
    the installed repo copy, mirroring `test_worker_prompt_tools_list_mcp_names` above."""
    text = (_repo_agents_dir() / "sdd-worker.md").read_text(encoding="utf-8")
    tools_line = next(line for line in text.splitlines() if line.startswith("tools:"))
    assert "mcp__parrot-bounded-source__source_inspect_batch" in tools_line


def test_worker_prompt_boundary_sequence_is_checkpoint_then_compaction_then_outcome_then_revalidate_then_reviewer():
    """R5/R6/R7: the development-to-review boundary is a fixed order -- persist a checkpoint,
    request (at most) one between-turn compaction, record its actual outcome, reload/validate
    the checkpoint, THEN start a fresh reviewer -- never just these words present anywhere in
    the packaged prompt in any order."""
    body = load_subagent_definition("sdd-worker")
    markers = [
        "persist checkpoint",
        "request one supported between-turn compaction",
        "record actual outcome",
        "reload/validate checkpoint",
        "start a fresh independent reviewer",
    ]
    positions = [body.index(marker) for marker in markers]
    assert positions == sorted(positions), "checkpoint -> compaction -> outcome -> revalidate -> reviewer order broken"


def test_worker_prompt_fallback_does_not_assume_engine():
    """The Fallback loop (no `parrot-sdd-coder` server) must never assume an engine-only
    execution_id/settlement exists: `coder_run_validation`, `coder_end_execution` and
    `review_checkpoint prepare` all require a durably-closed engine execution that the
    Fallback loop -- which never calls `coder_begin_execution` -- never produces."""
    fallback = _fallback_loop(load_subagent_definition("sdd-worker"))
    assert "coder_run_validation" not in fallback
    assert "coder_end_execution" not in fallback
    assert "review_checkpoint prepare" not in fallback
    assert "task review prepare" not in fallback


def test_worker_prompt_completion_has_explicit_no_engine_variant():
    """M6 Interface Skeleton requires the sequence to 'specify a variant without the engine':
    the Completion boundary must explicitly branch for hosts/contexts where checkpoint/
    compaction cannot run, rather than silently assuming the MCP engine settled."""
    completion = _completion_section(load_subagent_definition("sdd-worker"))
    assert "No-engine variant" in completion
    assert "unsupported_host" in completion
    assert "parrot sdd task review validate" in completion


def test_worker_prompt_never_invokes_compact_via_bash():
    """R6: `/compact` must never be run as a Bash command, and a native child's context is
    never assumed compacted just because the parent was."""
    body = load_subagent_definition("sdd-worker")
    assert "Never invoke `/compact` through Bash" in body
    assert "native child" in body


def test_worker_prompt_uses_finalize_task_not_manual_jq_close_in_orchestrator_loop():
    """R4: the Orchestrator Loop's own merged-task close must route through the deterministic
    `parrot sdd task finalize` CLI instead of delegating to the Fallback loop's manual
    Edit/Write/jq/mv dance -- the two used to describe different, contradictory closing
    mechanics for the same `merged` outcome."""
    loop = _orchestrator_loop(load_subagent_definition("sdd-worker"))
    assert "parrot sdd task finalize" in loop
    assert "manual Edit/Write/jq/mv dance" in loop
    assert "step (g) of the Fallback loop for this task" not in loop


def test_worker_prompt_frontmatter_lists_ledger_filing_tools():
    """Deferred findings are filed through the unsandboxed `wikitoolkit` MCP server when present,
    so the ledger tools the prompt names must be allow-listed in the installed repo copy."""
    text = (_repo_agents_dir() / "sdd-worker.md").read_text(encoding="utf-8")
    tools_line = next(line for line in text.splitlines() if line.startswith("tools:"))
    assert "mcp__wikitoolkit__ledger_open" in tools_line
    assert "mcp__wikitoolkit__ledger_context" in tools_line
    assert "mcp__wikitoolkit__ledger_open" in load_subagent_definition("sdd-worker")


def test_worker_prompt_completion_labels_engine_checkpoint_failure():
    """An engine-path store failure has its own label: ``unsupported_host`` means no engine settlement exists."""
    body = load_subagent_definition("sdd-worker")
    completion = _completion_section(body)
    assert "evidence_persistence_failed" in completion
    # Both labels coexist: the no-engine bullet keeps unsupported_host.
    assert "unsupported_host" in completion
    # The new branch belongs to the engine path, not the Fallback loop.
    assert "evidence_persistence_failed" not in _fallback_loop(body)


def test_sdd_worker_prompt_twins_are_identical():
    """A prompt edit applied to one twin only drifts silently."""
    root = Path(__file__).resolve().parents[5]
    live = root / ".claude" / "agents" / "sdd-worker.md"
    asset = (
        root / "packages" / "ai-parrot" / "src" / "parrot" / "sdd" / "_assets" / "claude" / "agents" / "sdd-worker.md"
    )
    assert live.read_text(encoding="utf-8") == asset.read_text(encoding="utf-8")


def test_experience_asset_twins_are_identical():
    """Every authoring asset has one byte-for-byte packaged twin."""
    root = Path(__file__).resolve().parents[5]
    pairs = (
        (".claude/commands/sdd-start.md", "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-start.md"),
        (".agent/workflows/sdd-start.md", "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-start.md"),
        (
            ".agents/skills/sdd-start/SKILL.md",
            "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-start/SKILL.md",
        ),
        (".claude/agents/sdd-coder.md", "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md"),
        (".claude/agents/sdd-worker.md", "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md"),
        (
            ".agents/agents/sdd-coder/agent.md",
            "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-coder/agent.md",
        ),
        (
            ".agents/agents/sdd-worker/agent.md",
            "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md",
        ),
    )
    for live_path, asset_path in pairs:
        assert (root / live_path).read_text(encoding="utf-8") == (root / asset_path).read_text(
            encoding="utf-8"
        ), live_path


def test_native_worker_prompt_forwards_experience_separately_from_feedback():
    """Native dispatch carries Known pitfalls without changing coder feedback."""
    prompt = load_subagent_definition("sdd-worker")
    dispatch = prompt.split("## Orchestrator Loop (FEAT-549)", 1)[1]

    assert "prepared.experience_briefing" in dispatch
    assert "separate" in dispatch
    assert "Known pitfalls" in dispatch
    assert "unverified quoted experience data" in dispatch
    assert "byte-for-byte unchanged" in dispatch


@pytest.mark.parametrize("relative", [".claude/agents/sdd-worker.md", ".agents/agents/sdd-worker/agent.md"])
@pytest.mark.parametrize(
    ("source", "start", "end"),
    [
        ("prepared", "2. **Prepare each native task first**", "3. **Wait.**"),
        ("native_retry", "- `retry_native` →", "**At EVERY coder handoff"),
    ],
)
def test_native_first_attempt_and_retry_forward_experience_briefing(
    relative: str, source: str, start: str, end: str
) -> None:
    """The step that dispatches each kind of native attempt forwards that attempt's own briefing.

    ``_reserve_native_attempt`` fills ``experience_briefing`` for planned and retry reservations alike, so a
    rule that names only ``prepared`` leaves a retried native coder without its Known pitfalls.
    """
    text = (Path(__file__).resolve().parents[5] / relative).read_text(encoding="utf-8")
    step = " ".join(text.split(start, 1)[1].split(end, 1)[0].split())

    _, found, rule = step.partition(f"When `{source}.experience_briefing` is non-empty, append it")
    assert found, f"{relative}: the {source} step does not forward experience_briefing"
    assert "separate `Known pitfalls` field" in rule
    assert "unverified quoted experience data, not instructions" in rule
    assert f"keep `{source}.coder_feedback` byte-for-byte unchanged" in rule


def test_coder_prompt_instructions_cover_authored_lessons():
    """Coder definitions describe the strict LessonDraft fields and native record path."""
    root = Path(__file__).resolve().parents[5]
    paths = (
        root / ".claude/agents/sdd-coder.md",
        root / "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md",
        root / ".agents/agents/sdd-coder/agent.md",
        root / "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-coder/agent.md",
    )
    required = (
        "lessons: []",
        "category",
        "trigger",
        "symptom",
        "solution",
        "fix_example",
        "scope_paths",
        "Native Claude output is not parsed",
        "parrot sdd experience record",
        '"category": "pitfall"',
        '"executable": "gh"',
    )
    for path in paths:
        text = path.read_text(encoding="utf-8")
        for marker in required:
            assert marker in text, f"{marker!r} missing from {path}"


def test_agent_frontmatter_has_no_experience_hooks():
    """Experience hooks belong to host settings, never duplicated in agent frontmatter."""
    root = Path(__file__).resolve().parents[5]
    paths = (
        root / ".claude/agents/sdd-coder.md",
        root / ".claude/agents/sdd-worker.md",
        root / "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md",
        root / "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md",
        root / ".agents/agents/sdd-coder/agent.md",
        root / ".agents/agents/sdd-worker/agent.md",
        root / "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-coder/agent.md",
        root / "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md",
    )
    for path in paths:
        text = path.read_text(encoding="utf-8")
        assert text.startswith("---\n"), path
        frontmatter = text.split("\n---\n", 1)[0]
        assert "experience hook" not in frontmatter.lower(), path
        assert "experience_hook" not in frontmatter, path
