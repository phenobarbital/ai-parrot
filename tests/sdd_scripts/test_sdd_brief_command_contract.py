"""Contract guards for .claude/commands/sdd-brief.md — FEAT-698 / TASK-4429."""

from __future__ import annotations

from pathlib import Path

_DOC = Path(__file__).resolve().parents[2] / ".claude/commands/sdd-brief.md"


def _text() -> str:
    """Return the command procedure under test."""
    return _DOC.read_text(encoding="utf-8")


def test_provisions_through_ensure_worktree_brief_key() -> None:
    """The brief lane provisions through the shared brief-key CLI."""
    text = _text()
    assert "parrot sdd worktree ensure" in text
    assert "--brief-key <KEY>" in text


def test_ledger_main_refusal_text_present() -> None:
    """Ledger briefs must retain their non-main base refusal."""
    assert (
        "⚠️  Ledger-sourced briefs always base on the configured base_branch; --base-branch <hotfix_base> is refused."
        in _text()
    )


def test_research_floor_stated() -> None:
    """Research evidence is required before provisioning a worktree."""
    text = _text()
    floor_index = text.index("### 6. Enforce the Research Floor")
    provision_index = text.index("### 9. Provision the Worktree")
    floor = text[floor_index:provision_index]
    assert "path:line" in floor
    assert "refuse to create the worktree" in floor


def test_never_reserves_ids() -> None:
    """The only reserve_ids reference is the explicit guardrail prohibition."""
    lines = [line.strip() for line in _text().splitlines() if "reserve_ids" in line]
    assert lines == ["- Never call `reserve_ids.py`; brief task IDs are local `HOTFIX-<KEY>-<N>` IDs."]


def test_never_hand_rolls_worktree() -> None:
    """The procedure delegates worktree creation to the shared CLI."""
    assert "git worktree add" not in _text()


def test_hand_off_launches_worker_by_default() -> None:
    """AC10: step 12 launches the detached worker unless --inline; failure keeps the brief."""
    text = _text()
    hand_off = text[text.index("### 12. Hand Off") : text.index("## Output")]
    assert "parrot sdd launch worker <KEY> --tmux --detach" in hand_off
    assert "--inline" in hand_off
    assert "launch pending" in hand_off
    assert "keep the brief and any ledger claim" in hand_off
    assert "[--inline]" in text
    assert "--max-severity <severity> --kind <kind>" in text
    assert "claim_actor: <ACTOR>" in text
    assert "--action claim" in text
    assert "--action bind-claim" in text
    assert "adopt-worker" in hand_off
    assert "--owner-binding" in text
    assert "--action record-resolution" in text
    assert "launch_pending" in hand_off and "handed_off" in hand_off
    assert "wikitoolkit ledger unclaim" not in text
    assert "full `issue:<12 hex>` form" in text


def _plan_lane() -> str:
    """Return the plan-lane section (FEAT-1092)."""
    text = _text()
    return text[text.index("### 7b. Plan Lane") : text.index("### 8. Stage the Draft")]


def test_plan_lane_flag_and_refusals_precede_the_claim() -> None:
    """AC5/AC6: the flag is in the usage line; both refusals sit in step 1, before the ledger claim."""
    text = _text()
    assert "[--inline] [--plan]" in text
    parse = text[text.index("### 1. Parse Input") : text.index("### 2. Detect and Fetch the Source")]
    assert "`--plan --split`" in parse
    assert "`--plan --no-interview`, or questions cannot be asked" in parse
    assert text.index("### 1. Parse Input") < text.index("### 4. Claim a Ledger Source")


def test_plan_lane_gate() -> None:
    """AC7/AC8/AC16: nothing outside staging before the approval; four answers; the worker gets a task file."""
    lane = _plan_lane()
    assert "write nothing outside the git-ignored staging directory" in lane
    for token in (
        "*Implement here*",
        "*Launch worker*",
        "*Revise*",
        "*Cancel*",
        "withdraw any ledger claim",
        "Do not offer it with `--inline`",
        "approved_at",
        "approved_by",
        "execution",
        "write one task file from\n     `sdd/templates/task.md`",
    ):
        assert token in lane, token


def test_plan_lane_inline_execution() -> None:
    """AC9: a commit per step with the plan kept true, validation, review profile, in-place close, no PR."""
    lane = _plan_lane()
    for token in (
        "fix(<slug>): HOTFIX-<KEY>-1 step <N>",
        "rewrite it in that same commit",
        "## Validation Commands",
        "review_profile: full",
        "parrot sdd task close HOTFIX-<KEY>-1 <slug> verified",
        "do not push",
        "never open it here",
    ):
        assert token in lane, token
    assert "parrot sdd launch worker" not in lane


def test_plan_lane_in_the_skill() -> None:
    """AC5: the Codex/agy skill names the flag and keeps the gate."""
    skill = (_DOC.parents[2] / ".agents/skills/sdd-brief/SKILL.md").read_text(encoding="utf-8")
    assert "[--inline] [--plan]" in skill
    assert "before a human approves the plan" in skill


def test_plan_lane_is_documented() -> None:
    """AC12: the wiki page covers the gate and both executions; the workflow table names the flag."""
    root = _DOC.parents[2]
    page = (root / "wiki/sdd-tooling/sdd/plan-lane.md").read_text(encoding="utf-8")
    for token in ("--plan", "Implement here", "Launch worker", "Revise", "Cancel", "/sdd-done", "--no-interview"):
        assert token in page, token
    assert "FILL IN" not in page
    row = next(
        line
        for line in (root / "docs/sdd/WORKFLOW.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("| `/sdd-brief <source>` |")
    )
    assert "--plan" in row


def test_plan_lane_stages_only_existing_paths_and_revalidates_review_fixes() -> None:
    """AC9: an inline run has no tasks/ directory to stage, and review fixes are validated before the push."""
    lane = _plan_lane()
    assert "`sdd/briefs/<slug>/tasks/` only for *Launch worker*" in lane
    assert "stop and do not push" in lane
    assert "Commit the fixes and run step 3 again" in lane
    assert "Commit what lint changed" not in lane


def test_plan_lane_output_names_the_plan_and_the_real_next_step() -> None:
    """A plan-lane run reports its plan, and an inline one has nothing left but /sdd-done."""
    text = _text()
    hand_off = text.split("### 12. Hand Off", 1)[1].split("## Output", 1)[0]
    assert "brief path (the plan path with `--plan`)" in hand_off
    output = text.split("## Output", 1)[1]
    assert "- Brief: `<wt>/sdd/briefs/<slug>.brief.md`" in output
    assert "- Plan, instead of Brief: `<wt>/sdd/briefs/<slug>.plan.md`" in output
    assert "after *Implement here*, only `/sdd-done <KEY>`" in output
