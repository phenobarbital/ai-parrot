"""FEAT-1031 regression coverage using temporary state only."""

import hashlib
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from parrot.flows.dev_loop.sdd_coder.optimization_models import EvidenceRef
from parrot.knowledge.wiki.ledger.resolution_models import (
    ClaimAudit,
    ClaimBinding,
    ClosureIntent,
    ClosureReceipt,
    ClosureValidation,
    GuardedMutationResult,
    IssueExpectation,
    IssueResolution,
    ResolutionCandidate,
    ResolutionPlan,
)
from parrot.sdd.scripts.brief_meta import BriefMeta, write_brief_index
from parrot.sdd.scripts.close_resolved_issues import (
    close_resolved_issues,
    collect_resolution_plan,
    record_resolution,
    validate_closure_evidence,
)


class TestResolutionModels:
    """Exercise the acceptance boundaries owned by this task."""

    def test_valid_roundtrip(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """All ten model schemas round-trip with the declared types."""
        issue = "issue:aaaaaaaaaaaa"
        sha = "a" * 40
        operation = "b" * 64
        expectation = IssueExpectation(status="claimed", lifecycle_event_id="c" * 12, claimed_by="agent:test")
        resolution = IssueResolution(
            issue_id=issue,
            outcome="partial",
            reason="unfinished",
            task_ids=[],
            commit_shas=[sha],
            resolution_files=["src/file.py"],
        )
        evidence = EvidenceRef(
            artifact_id="review",
            sha256="d" * 64,
            relative_path="evidence/review.json",
            size_bytes=1,
            media_type="application/json",
        )
        validation = ClosureValidation(
            head_sha=sha,
            checked_files={"src/file.py": sha, "deleted.py": None},
            verdict=None,
            documentation_only=False,
            artifacts=[evidence],
            review=evidence,
        )
        candidate = ResolutionCandidate(
            issue_id=issue,
            sources=["index"],
            task_ids=[],
            resolution=resolution,
            eligible=False,
            reason_codes=["partial"],
        )
        key = "inline:12345678-1234-1234-1234-123456789abc"
        plan = ResolutionPlan(
            repository="repo", feature_key=key, base_sha=sha, head_sha=sha, candidates=[candidate], valid=True
        )
        intent = ClosureIntent(
            schema_version=1,
            operation_id=operation,
            repository="repo",
            feature_key=key,
            base_branch="dev",
            base_sha=sha,
            head_sha=sha,
            resolutions=[resolution],
            expectations={issue: expectation},
            validation=validation,
            file_manifest={"src/file.py": ("100755", sha), "deleted.py": None},
            plan=plan,
        )
        receipt = ClosureReceipt(
            operation_id=operation,
            phase="prepared",
            issue_results={issue: "pending"},
            event_ids={issue: "c" * 12},
            pr_number=None,
            integration_sha=None,
            observed_base_sha=None,
            error_code=None,
            detail="",
        )
        binding = ClaimBinding(
            issue_id=issue,
            expectation=expectation,
            execution_key=key,
            host_id="host",
            boot_id=None,
            pid=None,
            process_start=None,
            tmux_session=None,
            tmux_pane=None,
            phase="running",
        )
        mutation = GuardedMutationResult(outcome="conflict", event_id=None, detail="changed")
        audit = ClaimAudit(
            issue_id=issue,
            expectation=expectation,
            binding=binding,
            state="unknown",
            observed_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            observations={},
            release_eligible=False,
        )
        for model in (expectation, resolution, validation, intent, receipt, binding, mutation, candidate, plan, audit):
            assert type(model).model_validate_json(model.model_dump_json()) == model
        assert intent.file_manifest["deleted.py"] is None
        assert intent.file_manifest["src/file.py"] == ("100755", sha)
        assert not intent.plan.candidates[0].eligible
        assert intent.validation.review == evidence

    def test_reject_invalid_identity(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Malformed issue IDs, short SHAs and escaped paths fail validation."""
        base = dict(
            issue_id="issue:aaaaaaaaaaaa",
            outcome="resolved",
            reason="fixed",
            task_ids=[],
            commit_shas=["a" * 40],
            resolution_files=["src/file.py"],
        )
        for changes in (
            {"issue_id": "issue:bad"},
            {"commit_shas": ["abc"]},
            {"resolution_files": ["../escape"]},
            {"task_ids": ["invalid"]},
        ):
            with pytest.raises(ValidationError):
                IssueResolution(**(base | changes))
        with pytest.raises(ValidationError):
            IssueExpectation(status="open", lifecycle_event_id="bad", claimed_by=None)
        with pytest.raises(ValidationError):
            ResolutionPlan(
                repository="repo",
                feature_key="inline:bad",
                base_sha="a" * 40,
                head_sha="a" * 40,
                candidates=[],
                valid=True,
            )

    def test_reject_extra_and_inconsistent_fields(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Extra fields, naive audit timestamps and inconsistent claims are rejected."""
        for status, claimant in (("open", "agent:test"), ("claimed", None), ("claimed", "")):
            with pytest.raises(ValidationError):
                IssueExpectation(status=status, lifecycle_event_id="a" * 12, claimed_by=claimant)
        with pytest.raises(ValidationError):
            IssueExpectation(status="open", lifecycle_event_id="a" * 12, claimed_by=None, extra=True)
        with pytest.raises(ValidationError):
            ClaimAudit(
                issue_id="issue:aaaaaaaaaaaa",
                expectation=None,
                binding=None,
                state="unknown",
                observed_at=datetime(2026, 1, 1),
                observations={},
                release_eligible=False,
            )


_ISSUE = "issue:aaaaaaaaaaaa"
_OTHER = "issue:bbbbbbbbbbbb"
_INDEX = Path("sdd/tasks/index/demo.json")
_VERDICT_MEDIA = "application/vnd.parrot.closure-verdict+json"


def _git(root: Path, *args: str) -> str:
    """Run Git against the temporary fixture repository."""
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


def _write(root: Path, path: str | Path, text: str) -> Path:
    """Write a temporary file with any needed parent directories."""
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


def _commit(root: Path, message: str, *paths: str) -> str:
    """Commit only the named fixture files."""
    if paths:
        _git(root, "add", "--", *paths)
    _git(root, "commit", "--no-gpg-sign", "--allow-empty", "-m", message)
    return _git(root, "rev-parse", "HEAD")


def _repo(root: Path, filename: str = "lib/followup.py") -> tuple[str, str, dict]:
    """Create a dev base, an implementing commit and one verified task."""
    _git(root, "init", "-b", "dev")
    _git(root, "config", "user.name", "SDD Test")
    _git(root, "config", "user.email", "sdd@example.test")
    base = _commit(root, "base")
    _git(root, "checkout", "-b", "feature")
    _write(root, filename, "fixed\n")
    head = _commit(root, "implement fix", filename)
    resolution = IssueResolution(
        issue_id=_ISSUE,
        outcome="resolved",
        reason="Fix the cause at its source",
        task_ids=["TASK-10"],
        commit_shas=[head],
        resolution_files=[filename],
    )
    index = {
        "feature_id": "FEAT-900",
        "base_branch": "dev",
        "tasks": [{"id": "TASK-10", "status": "done", "verification": "verified", "discovered_from": _ISSUE}],
        "issue_resolutions": {_ISSUE: resolution.model_dump(mode="json")},
    }
    return base, head, index


def _artifact(root: Path, name: str, payload: dict, media_type: str = "application/json") -> EvidenceRef:
    """Write content-addressed evidence in the temporary worktree."""
    path = f"evidence/{name}.json"
    content = _write(root, path, json.dumps(payload)).read_bytes()
    return EvidenceRef(
        artifact_id=name,
        sha256=hashlib.sha256(content).hexdigest(),
        relative_path=path,
        size_bytes=len(content),
        media_type=media_type,
    )


def _validation(
    root: Path, head: str, filename: str = "lib/followup.py", *, state: str = "executed"
) -> ClosureValidation:
    """Construct the host's revision-bound review and selector artifact."""
    verdict = None
    refs = []
    if state != "docs":
        runners = []
        if state != "cached":
            runners.append(
                {
                    "runner": "pytest",
                    "suite": "demo",
                    "tests": 1,
                    "passed": int(state != "skipped"),
                    "failed": 0,
                    "errors": 0,
                    "skipped": int(state == "skipped"),
                    "cached": 0,
                    "duration_s": 0.1,
                    "exit_code": 0,
                    "status": "ok",
                }
            )
        verdict = {
            "schema": 1,
            "status": "passed",
            "tier": "merge",
            "runners": runners,
            "failures": [],
            "cached": ["test_demo.py"] if state == "cached" else [],
            "notes": [],
            "evidence": [],
        }
        payload = {"schema_version": 1, "head_sha": head, "verdict": verdict}
        refs = [_artifact(root, "verdict", payload, _VERDICT_MEDIA)]
    return ClosureValidation(
        head_sha=head,
        checked_files={filename: _git(root, "rev-parse", f"{head}:{filename}")},
        verdict=verdict,
        documentation_only=state == "docs",
        artifacts=refs,
        review=_artifact(root, "review", {"head_sha": head, "summary": "Reviewed implementation"}),
    )


class TestResolutionPlanning:
    """Check explicit attribution, immutable evidence and confined assertion writes."""

    def test_complete_union(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Deduplicate all explicit sources, keeping provenance and empty attribution."""
        base, head, index = _repo(tmp_path)
        index.update(
            ledger_issue=_ISSUE,
            ledger_issues=[_ISSUE, _OTHER],
            discovered_from=[_ISSUE],
            spec="sdd/briefs/demo.plan.md",
        )
        task_file = "sdd/tasks/active/TASK-10-demo.md"
        index["tasks"][0]["file"] = task_file
        _write(tmp_path, task_file, f"# Task\n**Discovered-from**: `{_ISSUE}`\n")
        _write(tmp_path, index["spec"], f"---\nsource: 'ledger {_ISSUE}'\n---\n\nissue:cccccccccccc\n")
        _write(tmp_path, "sdd/briefs/demo.brief.md", "---\nledger_issue: issue:dddddddddddd\n---\n")
        plan = collect_resolution_plan(tmp_path, index, base_sha=base, head_sha=head)
        rows = {row.issue_id: row for row in plan.candidates}
        assert set(rows) == {_ISSUE, _OTHER}
        assert rows[_ISSUE].task_ids == ["TASK-10"]
        assert set(rows[_ISSUE].sources) == {
            "index:ledger_issue",
            "index:ledger_issues",
            "index:discovered_from",
            "task:TASK-10:discovered_from",
            f"{task_file}:discovered_from",
            f"{index['spec']}:frontmatter",
        }
        assert rows[_OTHER].task_ids == []
        assert rows[_OTHER].reason_codes == ["missing_resolution", "no_attributed_tasks"]

    def test_assertions_and_validation(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Forced, partial, missing, cached and skipped evidence never grants eligibility."""
        base, head, index = _repo(tmp_path)
        resolution = index["issue_resolutions"][_ISSUE]
        task = index["tasks"][0]
        validation = _validation(tmp_path, head)
        for status, verification in [("done", "forced"), ("done", None), ("done-with-issues", "verified")]:
            task.update(status=status, verification=verification)
            plan = collect_resolution_plan(tmp_path, index, base_sha=base, head_sha=head)
            assert not validate_closure_evidence(tmp_path, plan, validation).candidates[0].eligible
            assert "unverified_tasks" in plan.candidates[0].reason_codes
        task.update(status="done", verification="verified")
        for outcome in ("partial", "deferred"):
            resolution["outcome"] = outcome
            plan = collect_resolution_plan(tmp_path, index, base_sha=base, head_sha=head)
            assert not validate_closure_evidence(tmp_path, plan, validation).candidates[0].eligible
            assert outcome in plan.candidates[0].reason_codes
        resolution["outcome"] = "resolved"
        plan = collect_resolution_plan(tmp_path, index, base_sha=base, head_sha=head)
        assert not plan.candidates[0].eligible
        assert validate_closure_evidence(tmp_path, plan, validation).candidates[0].eligible
        assert not validate_closure_evidence(tmp_path, plan, validation.model_copy(update={"artifacts": []})).valid
        for state in ("cached", "skipped", "docs"):
            checked = validate_closure_evidence(tmp_path, plan, _validation(tmp_path, head, state=state))
            assert not checked.candidates[0].eligible

    def test_followup_and_bookkeeping(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Only asserted changed files and unchanged checked blobs survive bookkeeping."""
        base, head, index = _repo(tmp_path)
        validation = _validation(tmp_path, head)
        index["issue_resolutions"][_ISSUE]["resolution_files"] = ["lib/unrelated.py"]
        plan = collect_resolution_plan(tmp_path, index, base_sha=base, head_sha=head)
        assert plan.candidates[0].reason_codes == ["resolution_file_not_changed"]
        index["issue_resolutions"][_ISSUE]["resolution_files"] = ["lib/followup.py"]
        _write(tmp_path, _INDEX, json.dumps(index))
        bookkeeping = _commit(tmp_path, "record bookkeeping", str(_INDEX))
        plan = collect_resolution_plan(tmp_path, index, base_sha=base, head_sha=bookkeeping)
        assert validate_closure_evidence(tmp_path, plan, validation).candidates[0].eligible
        _write(tmp_path, "lib/followup.py", "different implementation\n")
        changed = _commit(tmp_path, "alter checked source", "lib/followup.py")
        changed_plan = collect_resolution_plan(tmp_path, index, base_sha=base, head_sha=changed)
        assert not validate_closure_evidence(tmp_path, changed_plan, validation).candidates[0].eligible

    def test_rewritten_same_tree_requires_re_attestation_and_fresh_review(self, tmp_path: Path) -> None:
        """A rewritten commit invalidates old assertions and verdicts even for identical trees."""
        base, head, index = _repo(tmp_path)
        stale_validation = _validation(tmp_path, head)
        tree = _git(tmp_path, "rev-parse", "HEAD^{tree}")
        rewritten = _git(tmp_path, "commit-tree", tree, "-p", base, "-m", "rewritten implementation")
        _git(tmp_path, "checkout", "--detach", rewritten)
        path = _write(tmp_path, _INDEX, json.dumps(index))
        stale_plan = collect_resolution_plan(tmp_path, index, base_sha=base, head_sha=rewritten)
        assert stale_plan.candidates[0].reason_codes == ["commit_outside_range"]
        old_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        newer = IssueResolution.model_validate(index["issue_resolutions"][_ISSUE]).model_copy(
            update={"commit_shas": [rewritten]}
        )
        record_resolution(tmp_path, _INDEX, newer, expected_index_hash=old_hash)
        with pytest.raises(ValueError, match="stale index hash"):
            record_resolution(tmp_path, _INDEX, newer, expected_index_hash=old_hash)
        fresh_index = json.loads(path.read_bytes())
        assert fresh_index == {**index, "issue_resolutions": {_ISSUE: newer.model_dump(mode="json")}}
        assert _git(tmp_path, "diff", "--cached", "--name-only") == ""
        plan = collect_resolution_plan(tmp_path, fresh_index, base_sha=base, head_sha=rewritten)
        assert not validate_closure_evidence(tmp_path, plan, stale_validation).candidates[0].eligible
        assert validate_closure_evidence(tmp_path, plan, _validation(tmp_path, rewritten)).candidates[0].eligible

    def test_inline_uses_only_the_canonical_index(self, tmp_path: Path) -> None:
        """Only the confined inline lane may use commit evidence without tasks."""
        base, head, index = _repo(tmp_path)
        run = "1b861ee7-5f5f-45a1-9ab9-55eb88f7040b"
        path = Path(f"sdd/state/.brief/{run}/closure.index.json")
        assertion = {**index["issue_resolutions"][_ISSUE], "task_ids": []}
        inline = {
            "type": "inline",
            "feature_id": f"inline:{run}",
            "base_branch": "dev",
            "claim_actor": "agent:test",
            "ledger_issues": [_ISSUE],
            "tasks": [],
            "issue_resolutions": {_ISSUE: assertion},
        }
        fake = _write(tmp_path, "fake.json", json.dumps(inline))
        with pytest.raises(ValueError, match="run UUID"):
            close_resolved_issues(worktree=tmp_path, index_path=fake, base="dev")
        with pytest.raises(ValueError, match="canonical run index|cannot read index"):
            collect_resolution_plan(tmp_path, inline, base_sha=base, head_sha=head)
        _write(tmp_path, path, json.dumps(inline))
        plan = collect_resolution_plan(tmp_path, inline, base_sha=base, head_sha=head)
        validation = _validation(tmp_path, head)
        assert validate_closure_evidence(tmp_path, plan, validation).candidates[0].eligible
        forged = {**inline, "issue_resolutions": {_OTHER: {**assertion, "issue_id": _OTHER}}}
        _write(tmp_path, path, json.dumps(forged))
        with pytest.raises(ValueError, match="does not match an associated issue"):
            collect_resolution_plan(tmp_path, forged, base_sha=base, head_sha=head)
        for lane in ("feature", "brief", "plan"):
            empty = {
                **index,
                "type": lane,
                "ledger_issues": [_ISSUE],
                "tasks": [],
                "issue_resolutions": {_ISSUE: assertion},
            }
            plan = collect_resolution_plan(tmp_path, empty, base_sha=base, head_sha=head)
            assert plan.candidates[0].reason_codes == ["no_attributed_tasks"]
            assert not validate_closure_evidence(tmp_path, plan, validation).candidates[0].eligible

    def test_documentation_evidence_and_unreadable_artifacts(self, tmp_path: Path) -> None:
        """Only reviewed documentation can omit executed tests and symlinks are refused."""
        filename = "docs/guide.md"
        base, head, index = _repo(tmp_path, filename)
        plan = collect_resolution_plan(tmp_path, index, base_sha=base, head_sha=head)
        validation = _validation(tmp_path, head, filename, state="docs")
        assert validate_closure_evidence(tmp_path, plan, validation).candidates[0].eligible
        ref_path = tmp_path / validation.review.relative_path
        payload_path = ref_path.rename(ref_path.with_name("payload.json"))
        ref_path.symlink_to(payload_path)
        assert not validate_closure_evidence(tmp_path, plan, validation).candidates[0].eligible

    def test_artifact_must_match_the_submitted_verdict(self, tmp_path: Path) -> None:
        """Matching reference hashes cannot authenticate a different verdict or revision."""
        base, head, index = _repo(tmp_path)
        plan = collect_resolution_plan(tmp_path, index, base_sha=base, head_sha=head)
        validation = _validation(tmp_path, head)
        verdict_ref = validation.artifacts[0]
        duplicate = validation.model_copy(update={"artifacts": [verdict_ref, verdict_ref]})
        assert not validate_closure_evidence(tmp_path, plan, duplicate).valid
        mismatched = _artifact(
            tmp_path,
            "wrong-verdict",
            {"schema_version": 1, "head_sha": base, "verdict": validation.verdict},
            _VERDICT_MEDIA,
        )
        wrong_revision = validation.model_copy(update={"artifacts": [mismatched]})
        assert not validate_closure_evidence(tmp_path, plan, wrong_revision).valid
        wrong_review = _artifact(tmp_path, "review", {"head_sha": base, "summary": "Older review"})
        stale_review = validation.model_copy(update={"review": wrong_review})
        assert not validate_closure_evidence(tmp_path, plan, stale_review).valid

    def test_record_resolution_preserves_an_edit_during_publication(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An index edit during assertion recording is retained and the temp file is discarded."""
        _, _, index = _repo(tmp_path)
        resolution = IssueResolution.model_validate(index.pop("issue_resolutions")[_ISSUE])
        path = _write(tmp_path, _INDEX, json.dumps(index))
        original_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        external = json.dumps({**index, "feature": "concurrent edit"})
        fsync = os.fsync

        def edit_index(fd: int) -> None:
            """Simulate a separate index writer before assertion publication."""
            fsync(fd)
            path.write_text(external, encoding="utf-8")

        monkeypatch.setattr(os, "fsync", edit_index)
        with pytest.raises(ValueError, match="changed during assertion recording"):
            record_resolution(tmp_path, _INDEX, resolution, expected_index_hash=original_hash)
        assert path.read_text(encoding="utf-8") == external
        assert list(path.parent.iterdir()) == [path]

    def test_brief_writer_preserves_discovery_and_rejects_conflicting_assertions(self, tmp_path: Path) -> None:
        """Use the indexed plan document and normalize task assertions exactly once."""
        base, head, index = _repo(tmp_path)
        meta = BriefMeta.model_validate(
            {
                "kind": "brief",
                "slug": "demo",
                "key": "demo",
                "lane": "plan",
                "base_branch": "dev",
                "source": {"type": "ledger", "ref": _ISSUE},
                "ledger_issue": _ISSUE,
                "created": "2026-12-30",
            }
        )
        path = "sdd/briefs/demo/tasks/HOTFIX-demo-1-fix.md"
        _write(tmp_path, meta.brief_path, f"---\nledger_issue: {_OTHER}\n---\n")
        assertion = {**index["issue_resolutions"][_ISSUE], "task_ids": ["HOTFIX-demo-1"]}
        task = {
            "id": "HOTFIX-demo-1",
            "slug": "fix",
            "title": "Fix",
            "file": path,
            "discovered_from": [_ISSUE],
            "issue_resolutions": {_ISSUE: assertion},
        }
        index_path = write_brief_index(meta, [task], tmp_path)
        written = json.loads(index_path.read_bytes())
        assert written["spec"].endswith(".plan.md")
        assert written["tasks"][0]["discovered_from"] == [_ISSUE]
        assert "issue_resolutions" not in written["tasks"][0]
        assert written["issue_resolutions"] == {_ISSUE: assertion}
        plan = collect_resolution_plan(tmp_path, written, base_sha=base, head_sha=head)
        assert plan.candidates[1].sources == [f"{meta.brief_path}:frontmatter"]
        assert plan.candidates[1].task_ids == ["HOTFIX-demo-1"]
        other = {**task, "id": "HOTFIX-demo-2", "issue_resolutions": {_ISSUE: {**assertion, "reason": "Different"}}}
        with pytest.raises(ValueError, match="conflicting assertions"):
            write_brief_index(meta, [task, other], tmp_path)
        assert json.loads(index_path.read_bytes()) == written
