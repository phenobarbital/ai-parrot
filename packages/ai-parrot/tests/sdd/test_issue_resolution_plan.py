"""FEAT-1031 regression coverage using temporary state only."""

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
