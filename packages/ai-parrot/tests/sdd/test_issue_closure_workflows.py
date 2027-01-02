"""FEAT-1031 regression coverage using temporary state only."""

from __future__ import annotations

import asyncio
import json
import os
import re
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from parrot.knowledge.wiki.ledger.resolution_models import ClaimBinding
from parrot.sdd.scripts.close_resolved_issues import _ACTIONS, main
from parrot.sdd.scripts.worktree_signing import SIGNING_DEFERRED_KEY

from .test_issue_closure import _ACTOR, _Case, _case, _git, _resolve_excluded_too, _validation, _write

REPO_ROOT = Path(__file__).resolve().parents[4]
ASSETS = REPO_ROOT / "packages/ai-parrot/src/parrot/sdd/_assets"

#: Every workflow document that records, prepares, confirms or releases, by lane.
LANES: dict[str, tuple[str, ...]] = {
    lane: (f".claude/commands/sdd-{lane}.md", f".agent/workflows/sdd-{lane}.md", f".agents/skills/sdd-{lane}/SKILL.md")
    for lane in ("done", "fix", "brief")
}
WORKERS = (".claude/agents/sdd-worker.md", ".codex/agents/sdd-worker.toml")
LANE_TOKENS: dict[str, tuple[str, ...]] = {
    "done": (
        "--action plan",
        "--action record-resolution",
        "--action prepare",
        "--action confirm",
        "--action retry",
        "unowned_claims",
        "no_eligible_issues",
    ),
    "fix": (
        "--action claim",
        "--action bind-claim",
        "--action record-resolution",
        "--action prepare",
        "--action confirm",
        "--action release-claim",
        "--owner-binding",
        "handoff_pending",
        "tmux ls",
        "claimed_unbound",
    ),
    "brief": (
        "--action claim",
        "--action bind-claim",
        "--action record-resolution",
        "--action release-claim",
        "--owner-binding",
        "claimed_unbound",
    ),
}
#: Gates that existed before FEAT-1031 and must survive it.
DONE_GATES = ("ledger blockers", "ledger outbox prepare", "ledger outbox integrate", "push-protection", "--merge")
#: Automatic closes and blanket releases that must not come back.
UNSAFE = (
    r"wikitoolkit ledger close\s+[<$\"]",
    r"wikitoolkit ledger unclaim\s+[<$\"]",
    r"--action release-claim[^\n`]*--reviewed-orphan",
)


def _asset(source: str) -> Path:
    """Map a repository workflow file to its packaged counterpart."""
    top, rest = source.split("/", 1)
    return ASSETS / top.lstrip(".") / rest


def _cli(capsys: pytest.CaptureFixture[str], action: str, **options: object) -> tuple[int, dict]:
    """Run one public closure action in process and decode its report."""
    argv = ["--action", action]
    for name, value in options.items():
        flag = f"--{name.replace('_', '-')}"
        argv += [flag] if value is True else [flag, str(value)]
    capsys.readouterr()
    code = main(argv)
    out = capsys.readouterr().out
    return code, json.loads(out[out.index("{") :])


def _status(case: _Case, issue: str) -> str:
    """Read the effective lifecycle status of one fixture issue."""
    return asyncio.run(case.service.issue_expectation(issue)).status


def _new_claim(case: _Case, title: str, *, claim: bool = True) -> str:
    """Open a synthetic issue and optionally leave it unbound for recovery tests."""

    async def run() -> str:
        issue = await case.service.open_issue(title, "body", discovered_from="spec:FEAT-0", actor=_ACTOR)
        if claim:
            assert await case.service.claim(issue, _ACTOR)
        return issue

    return asyncio.run(run())


def _claim(capsys: pytest.CaptureFixture[str], case: _Case, issue: str, key: str, path: Path) -> Path:
    """Claim the issue through the host CLI and keep its binding file for withdrawal."""
    code, report = _cli(
        capsys,
        "claim",
        root=case.repo,
        issue=issue,
        actor=_ACTOR,
        execution_key=key,
        supervisor_pid=os.getpid(),
        binding_file=path,
    )
    assert code == 0, report
    return path


def _binding(case: _Case, issue: str, key: str, path: Path, *, pid: int | None = None, phase: str = "running") -> Path:
    """Write the revision-bound binding a host would write for a live process (this one by default)."""
    expected = asyncio.run(case.service.issue_expectation(issue))
    pid = pid or os.getpid()
    stat = Path(f"/proc/{pid}/stat").read_text(encoding="ascii")
    payload = {
        "issue_id": issue,
        "expectation": expected.model_dump(mode="json"),
        "execution_key": key,
        "phase": phase,
        "host_id": socket.gethostname(),
        "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip(),
        "pid": pid,
        "process_start": stat[stat.rfind(")") + 2 :].split()[19],
        "tmux_session": None,
        "tmux_pane": None,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _validation_file(tmp_path: Path, case: _Case, name: str = "validation.json") -> Path:
    """Persist the case's current validation outside the worktree, as a validation input file."""
    path = tmp_path / name
    path.write_text(case.validation.model_dump_json(by_alias=True), encoding="utf-8")
    return path


def _index(case: _Case) -> dict:
    """Read the case's index."""
    return json.loads(case.index_path.read_text(encoding="utf-8"))


def _prepare(capsys: pytest.CaptureFixture[str], tmp_path: Path, case: _Case, **extra: object) -> tuple[int, dict]:
    """Run ``prepare`` through the CLI against the case's current validation."""
    return _cli(
        capsys,
        "prepare",
        worktree=case.worktree,
        index=case.index_path,
        base="origin/dev",
        validation_file=_validation_file(tmp_path, case),
        **extra,
    )


@pytest.fixture
def other_session() -> Iterator[int]:
    """A live process that is not an ancestor of this one, standing in for another agent session."""
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    try:
        yield process.pid
    finally:
        process.kill()
        process.wait(timeout=30)


class TestClosureWorkflowContract:
    """Exercise the acceptance boundaries owned by this task."""

    def test_host_and_asset_parity(self) -> None:
        """every workflow and packaged counterpart uses the same closure and ownership semantics"""
        for lane, sources in LANES.items():
            for source in sources:
                text = (REPO_ROOT / source).read_text(encoding="utf-8")
                assert _asset(source).read_text(encoding="utf-8") == text, f"packaged copy diverged: {source}"
                for token in LANE_TOKENS[lane]:
                    assert token in text, (source, token)
                unknown = set(re.findall(r"--action ([a-z][a-z-]*)", text)) - set(_ACTIONS)
                assert not unknown, (source, unknown)
                for pattern in UNSAFE:
                    assert not re.search(pattern, text), (source, pattern)
                if lane == "done":
                    for gate in DONE_GATES:
                        assert gate in text, (source, gate)
        for source in WORKERS:
            text = (REPO_ROOT / source).read_text(encoding="utf-8")
            assert _asset(source).read_text(encoding="utf-8") == text, f"packaged copy diverged: {source}"
            assert "record-resolution" in text, source
            for pattern in UNSAFE:
                assert not re.search(pattern, text), (source, pattern)

    @pytest.mark.parametrize("lane", ["feature", "brief", "inline"])
    def test_feature_brief_inline_sequence(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], lane: str
    ) -> None:
        """all three lanes stay claimed before merge and close exactly once after confirmed integration"""
        case = asyncio.run(_case(tmp_path, monkeypatch, inline=lane == "inline", bound_to=None, claimed=False))
        index = _index(case)
        assertion = index["issue_resolutions"].pop(case.issue)
        if lane == "brief":
            index.update({"type": "brief", "feature_id": "BRIEF-KEY-1"})
            case.index_path.unlink()
            case.index_path = case.worktree / "sdd/briefs/fix.index.json"
        if lane == "inline":
            case.index_path.unlink()  # an inline run starts with no index; the host creates the ignored header
            assert not case.index_path.exists()
        _write(case.worktree, str(case.index_path.relative_to(case.worktree)), json.dumps(index))
        key = index["feature_id"]
        _claim(capsys, case, case.issue, key, tmp_path / "binding.json")

        resolution = _write(tmp_path, "resolution.json", json.dumps({"issue_id": case.issue, **assertion}))
        code, report = _cli(
            capsys, "record-resolution", worktree=case.worktree, index=case.index_path, resolution_file=resolution
        )
        assert code == 0, report
        code, report = _prepare(capsys, tmp_path, case)
        assert code == 0, report
        operation = report["operation_id"]
        assert case.excluded in report["issue_results"]

        code, report = _cli(capsys, "confirm", root=case.repo, operation=operation)
        assert (code, report["phase"]) == (4, "pending_merge"), report
        assert case.close_events() == [] and _status(case, case.issue) == "claimed"

        _git(case.repo, "worktree", "remove", "--force", str(case.worktree))
        integration = case.merge("ancestry")
        case.publish()
        code, report = _cli(capsys, "retry", root=case.repo)
        assert code == 0, report
        assert [row["integration_sha"] for row in report["receipts"]] == [integration]
        assert len(case.close_events()) == 1
        assert _cli(capsys, "confirm", root=case.repo, operation=operation)[0] == 0
        assert len(case.close_events()) == 1
        assert _status(case, case.excluded) == "open"

    @pytest.mark.parametrize("ownership", ["all", "some", "none"])
    def test_prepare_rerun_returns_the_existing_receipt(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], ownership: str
    ) -> None:
        """A dry run cannot predict ownership, and repeating prepare preserves the phase reached by confirm."""
        case = asyncio.run(_case(tmp_path, monkeypatch, bound_to=None if ownership == "none" else "FEAT-900"))
        eligible = {case.issue}
        if ownership == "some":
            asyncio.run(_resolve_excluded_too(case))
            eligible.add(case.excluded)
        code, preview = _prepare(capsys, tmp_path, case, dry_run=True)
        assert code == 0
        assert {row["issue_id"] for row in preview["plan"]["candidates"] if row["eligible"]} == eligible
        code, prepared = _prepare(capsys, tmp_path, case)
        assert (code, prepared["phase"]) == (0 if ownership == "all" else 3, "prepared")
        if ownership != "all":
            excluded = case.excluded if ownership == "some" else case.issue
            assert prepared["unowned_claims"] == {excluded: "claim_owner_unverified"}
        operation = prepared["operation_id"]
        code, confirmed = _cli(capsys, "confirm", root=case.repo, operation=operation)
        if ownership == "none":
            assert (code, confirmed["phase"]) == (3, "blocked")
            assert confirmed["error_code"] == "no_eligible_issues"
        else:
            assert (code, confirmed["phase"]) == (4, "pending_merge")
        code, rerun = _prepare(capsys, tmp_path, case)
        assert code == (4 if ownership == "all" else 3)
        assert rerun["phase"] == confirmed["phase"]
        assert rerun.get("unowned_claims") == prepared.get("unowned_claims")
        assert rerun["operation_id"] == operation
        assert _status(case, case.issue) == "claimed" and not case.close_events()

    def test_signed_head_before_prepare(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Only refreshed proof for the final signed range may authorize closure."""
        case = asyncio.run(_case(tmp_path, monkeypatch, bound_to=None, claimed=False))
        _claim(capsys, case, case.issue, "FEAT-900", tmp_path / "binding.json")

        _git(case.worktree, "config", SIGNING_DEFERRED_KEY, "true")
        code, report = _prepare(capsys, tmp_path, case)
        assert code == 2 and "deferred signing" in report["error"], report
        _git(case.worktree, "config", "--unset", SIGNING_DEFERRED_KEY)

        # Signing rewrites the commit: same tree, different SHA.
        _git(case.worktree, "commit", "--amend", "-m", "implement and test fix (signed)")
        signed = _git(case.worktree, "rev-parse", "HEAD")
        assert signed != case.head
        assert _git(case.worktree, "rev-parse", f"{signed}^{{tree}}") == _git(
            case.worktree, "rev-parse", f"{case.head}^{{tree}}"
        )
        code, report = _prepare(capsys, tmp_path, case)  # validation and assertion still name the old SHA
        assert code != 0, report
        case.validation = _validation(case.worktree, signed)
        code, report = _prepare(capsys, tmp_path, case)  # the assertion alone is still pre-signing
        assert code != 0 and "implementing SHAs" in report["error"], report

        assertion = _index(case)["issue_resolutions"][case.issue]
        assertion["commit_shas"] = [signed]
        resolution = _write(tmp_path, "resolution.json", json.dumps({"issue_id": case.issue, **assertion}))
        assert (
            _cli(
                capsys, "record-resolution", worktree=case.worktree, index=case.index_path, resolution_file=resolution
            )[0]
            == 0
        )
        code, report = _prepare(capsys, tmp_path, case)
        assert code == 0, report
        operation = report["operation_id"]

        # A commit after preparation is drift: the prepared proof does not cover it.
        _write(case.worktree, "fix.py", "VALUE = 2\n")
        _git(case.worktree, "commit", "-am", "drift after prepare")
        code, report = _prepare(capsys, tmp_path, case)
        assert code != 0, report

        # The retry stays pinned to the prepared head, whatever the worktree did since.
        _git(case.repo, "merge", "--ff-only", signed)
        case.publish()
        code, report = _cli(capsys, "retry", root=case.repo, operation=operation)
        assert code == 0, report
        assert report["receipts"][0]["integration_sha"] == signed
        assert len(case.close_events()) == 1

    def test_plan_cancel(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        other_session: int,
    ) -> None:
        """The verified supervisor can cancel without weakening abandoned-claim recovery."""
        case = asyncio.run(_case(tmp_path, monkeypatch, bound_to=None, claimed=False))

        def release(issue: str, revision: str, **extra: object) -> tuple[int, dict]:
            return _cli(
                capsys,
                "release-claim",
                root=case.repo,
                issue=issue,
                expected_revision=revision,
                reason="cancelled",
                **extra,
            )

        def revision_of(issue: str) -> str:
            return asyncio.run(case.service.issue_expectation(issue)).lifecycle_event_id

        # A binding copied from another live session neither cancels nor recovers its claim.
        foreign = _new_claim(case, "other session")
        copied = _binding(case, foreign, "BRIEF-KEY-1", tmp_path / "foreign.json", pid=other_session)
        foreign_binding = ClaimBinding.model_validate_json(copied.read_bytes(), strict=True)
        asyncio.run(case.store.bind_claim(foreign_binding, expected_binding_hash=None))
        for extra in ({"owner_binding": copied}, {}, {"reviewed_orphan": True}):
            code, report = release(foreign, revision_of(foreign), **extra)
            assert code == 3, (extra, report)
            assert _status(case, foreign) == "claimed"

        # A launch in flight, then a handed-off worker, are not the supervisor's to cancel.
        handed = _new_claim(case, "handed off", claim=False)
        _claim(capsys, case, handed, "BRIEF-KEY-2", tmp_path / "handed.json")
        for phase, refused_default in (("launch_pending", "handoff_pending"), ("handed_off", "active_owner")):
            bound = _binding(case, handed, "BRIEF-KEY-2", tmp_path / "handed.json", phase=phase)
            assert _cli(capsys, "bind-claim", root=case.repo, binding_file=bound)[0] == 0
            code, report = release(handed, revision_of(handed), owner_binding=bound)
            assert (code, report["detail"]) == (3, "owner_binding_not_running"), report
            code, report = release(handed, revision_of(handed))
            assert (code, report["detail"]) == (3, refused_default), report
            assert _status(case, handed) == "claimed"

        # The verified running supervisor withdraws; its stale binding cannot touch a later claim.
        mine = _new_claim(case, "plan cancel", claim=False)
        owner = _claim(capsys, case, mine, "BRIEF-KEY-3", tmp_path / "mine.json")
        first = revision_of(mine)
        with pytest.raises(SystemExit):
            main(["--action", "release-claim", "--unknown-flag"])
        code, report = release(mine, first, owner_binding=owner, reviewed_orphan=True)
        assert code == 2 and "mutually exclusive" in report["error"], report
        code, report = release(mine, first, owner_binding=owner)
        assert code == 0 and _status(case, mine) == "open", report
        assert asyncio.run(case.service.claim(mine, _ACTOR))
        for revision in (first, revision_of(mine)):
            code, report = release(mine, revision, owner_binding=owner)
            assert code == 3 and _status(case, mine) == "claimed", report

        # A prepared closure outranks cancellation.
        binding = _claim(capsys, case, case.issue, "FEAT-900", tmp_path / "binding.json")
        code, report = _prepare(capsys, tmp_path, case)
        assert code == 0, report
        code, report = release(case.issue, revision_of(case.issue), owner_binding=binding)
        assert (code, report["detail"]) == (3, "closure_pending"), report
        assert _status(case, case.issue) == "claimed" and case.close_events() == []

    def test_partial_and_unknown_recovery(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """partial timing fixes never close and unknown activity never authorizes release"""
        case = asyncio.run(_case(tmp_path, monkeypatch, bound_to=None, claimed=False))
        _claim(capsys, case, case.issue, "FEAT-900", tmp_path / "binding.json")
        original = _index(case)

        def dry_row(validation_file: Path) -> dict:
            code, report = _cli(
                capsys,
                "prepare",
                worktree=case.worktree,
                index=case.index_path,
                base="origin/dev",
                validation_file=validation_file,
                dry_run=True,
            )
            assert code == 0, report
            return next(row for row in report["plan"]["candidates"] if row["issue_id"] == case.issue)

        # Wrapper-versus-cache evidence: a passing verdict that executed nothing proves nothing.
        cached = json.loads(case.validation.model_dump_json(by_alias=True))
        cached["verdict"]["runners"][0].update({"tests": 0, "passed": 0, "cached": 1, "status": "cached"})
        cached_file = _write(tmp_path, "cached.json", json.dumps(cached))
        row = dry_row(cached_file)
        assert not row["eligible"] and row["reason_codes"], row

        # An index-only follow-up is bookkeeping, not an implementation of the issue.
        _write(case.worktree, "sdd/tasks/index/followup.json", "{}\n")
        _git(case.worktree, "add", "sdd/tasks/index/followup.json")
        _git(case.worktree, "commit", "-m", "index-only follow-up")
        follow_up = _git(case.worktree, "rev-parse", "HEAD")
        followed = json.loads(json.dumps(original))
        followed["issue_resolutions"][case.issue].update(
            {"commit_shas": [follow_up], "resolution_files": ["sdd/tasks/index/followup.json"]}
        )
        case.index_path.write_text(json.dumps(followed), encoding="utf-8")
        row = dry_row(_validation_file(tmp_path, case))
        assert not row["eligible"], row

        # A partial timing fix is recorded, prepared and merged, and still never closes.
        partial = json.loads(json.dumps(original))
        partial["issue_resolutions"][case.issue]["outcome"] = "partial"
        case.index_path.write_text(json.dumps(partial), encoding="utf-8")
        code, report = _prepare(capsys, tmp_path, case)
        assert code == 0, report
        operation = report["operation_id"]
        _git(case.repo, "merge", "--ff-only", "feature")
        case.publish()
        code, report = _cli(capsys, "confirm", root=case.repo, operation=operation)
        assert (code, report["error_code"]) == (3, "no_eligible_issues"), report
        assert case.close_events() == [] and _status(case, case.issue) == "claimed"

        # A claim nobody bound has unknown activity: audited, never released by default.
        unbound = _new_claim(case, "unbound")
        code, report = _cli(capsys, "audit-claims", root=case.repo)
        audit = next(row for row in report["audits"] if row["issue_id"] == unbound)
        assert code == 4 and audit["state"] == "unknown" and not audit["release_eligible"], audit
        code, report = _cli(
            capsys,
            "release-claim",
            root=case.repo,
            issue=unbound,
            expected_revision=audit["expectation"]["lifecycle_event_id"],
            reason="cleanup",
        )
        assert (code, report["detail"]) == (3, "owner_identity_unknown"), report
        assert _status(case, unbound) == "claimed"
