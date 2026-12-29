"""Regression scenarios for FEAT-584; use isolated fixtures, never live providers.

Every scenario builds a real temporary git repository (never a mock of git
itself) and drives `scripts.sdd.finalize_task` against the real
`scripts/sdd/close_task.sh` primitive, matching the task's Codebase
Contract: "Usar repo temporal real con close_task.sh, snapshots de
index/staging antes/después; tamper hash refs, notes deterministas y
payload distinto requiere operación nueva."
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

import scripts.sdd as scripts_sdd_pkg
from parrot.flows.dev_loop.sdd_coder.optimization_models import EvidenceRef, ReviewArtifact, TaskCompletionEvidence
from parrot.flows.dev_loop.sdd_coder.telemetry import resolve_durable_root
from scripts.sdd.finalize_task import (
    InvalidEvidenceError,
    TaskEvidenceStaleError,
    TaskTwinConflictError,
    _apply_completion_note,
    _hash_evidence,
    _journal_paths,
    _strip_note_section,
    _write_journal,
    finalize_task,
)

_REAL_CLOSE_TASK_SH = Path(scripts_sdd_pkg.__file__).parent / "close_task.sh"

_TASK_MD_TEMPLATE = """# {task_id}: Demo task

**Feature**: {feature_slug}
**Spec**: sdd/specs/{feature_slug}.spec.md
**Status**: pending
**Priority**: high
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Demo task fixture for finalize_task regression tests.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `{impl_file}` | CREATE | Demo implementation file |

## Acceptance Criteria

- [ ] Demo criterion.

## Completion Note

Pendiente de ejecución.
"""


def _git(args: list[str], *, cwd: Path, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, check=check, capture_output=True, text=True)


def _porcelain_status(repo_root: Path) -> dict[str, str]:
    """Map `path -> XY` from `git status --porcelain --no-renames`.

    `--no-renames` keeps a task's active->completed move as separate D/A
    lines instead of a heuristic `R ` pair, so assertions are exact.
    """
    out = _git(["status", "--porcelain", "--no-renames"], cwd=repo_root).stdout
    status: dict[str, str] = {}
    for line in out.splitlines():
        if not line:
            continue
        status[line[3:]] = line[:2]
    return status


def _init_git_repo(repo_root: Path) -> None:
    repo_root.mkdir(parents=True, exist_ok=True)
    _git(["init", "-q"], cwd=repo_root)
    _git(["config", "user.email", "sdd-tests@example.com"], cwd=repo_root)
    _git(["config", "user.name", "SDD Tests"], cwd=repo_root)
    _git(["config", "commit.gpgsign", "false"], cwd=repo_root)


def _build_repo(
    repo_root: Path,
    *,
    task_id: str,
    feature_slug: str,
    impl_file: str = "src/demo/foo.py",
    extra_tracked_files: dict[str, bytes] | None = None,
    declared_file: str | None = None,
    extra_impl_files: tuple[str, ...] = (),
) -> tuple[Path, Path, str]:
    """Build a real temp git repo with a task file, per-spec index and one implementation commit.

    `extra_tracked_files`, when given, is committed BEFORE the implementation
    commit -- so the returned `implementation_sha` (the LAST commit, HEAD)
    still points only at `impl_file`, while those extra paths are already
    tracked history a test can dirty/stage afterward without moving HEAD.

    `declared_file` overrides the path the task file declares (e.g. a `<NNN>`
    placeholder); `extra_impl_files` join `impl_file` in the implementation commit.

    Returns `(task_md_path, index_path, implementation_sha)`.
    """
    _init_git_repo(repo_root)

    dest_close_task = repo_root / "scripts" / "sdd" / "close_task.sh"
    dest_close_task.parent.mkdir(parents=True, exist_ok=True)
    dest_close_task.write_bytes(_REAL_CLOSE_TASK_SH.read_bytes())
    dest_close_task.chmod(0o755)

    active_dir = repo_root / "sdd" / "tasks" / "active"
    active_dir.mkdir(parents=True, exist_ok=True)
    task_md_path = active_dir / f"{task_id}-demo-task.md"
    task_md_path.write_text(
        _TASK_MD_TEMPLATE.format(task_id=task_id, feature_slug=feature_slug, impl_file=declared_file or impl_file),
        encoding="utf-8",
    )

    index_dir = repo_root / "sdd" / "tasks" / "index"
    index_dir.mkdir(parents=True, exist_ok=True)
    index_path = index_dir / f"{feature_slug}.json"
    index_path.write_text(
        json.dumps(
            {
                "feature": feature_slug,
                "feature_id": "FEAT-9001",
                "spec": f"sdd/specs/{feature_slug}.spec.md",
                "type": "feature",
                "base_branch": "dev",
                "created_at": "2026-01-01T00:00:00+00:00",
                "completed_at": None,
                "tasks": [
                    {
                        "id": task_id,
                        "feature_id": "FEAT-9001",
                        "feature": feature_slug,
                        "status": "pending",
                        "depends_on": [],
                        "file": f"sdd/tasks/active/{task_md_path.name}",
                    }
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    _git(["add", "-A"], cwd=repo_root)
    _git(["commit", "-q", "-m", "base"], cwd=repo_root)

    if extra_tracked_files:
        for rel_path, content in extra_tracked_files.items():
            extra_path = repo_root / rel_path
            extra_path.parent.mkdir(parents=True, exist_ok=True)
            extra_path.write_bytes(content)
        _git(["add", "-A"], cwd=repo_root)
        _git(["commit", "-q", "-m", "extra tracked files"], cwd=repo_root)

    for delivered in (impl_file, *extra_impl_files):
        impl_path = repo_root / delivered
        impl_path.parent.mkdir(parents=True, exist_ok=True)
        impl_path.write_text("value = 1\n", encoding="utf-8")
        _git(["add", "--", delivered], cwd=repo_root)
    _git(["commit", "-q", "-m", f"feat: {task_id} implementation"], cwd=repo_root)
    implementation_sha = _git(["rev-parse", "HEAD"], cwd=repo_root).stdout.strip()

    return task_md_path, index_path, implementation_sha


def _make_evidence_ref(durable_root: Path, relative_path: str, content: bytes) -> EvidenceRef:
    path = durable_root / relative_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    return EvidenceRef(
        artifact_id=digest,
        sha256=digest,
        relative_path=relative_path,
        size_bytes=len(content),
        media_type="application/json",
    )


def _review_artifact_bytes(
    *,
    task_id: str,
    feature_slug: str,
    execution_id: str,
    implementation_sha: str,
    fix_commits: list[str] | None = None,
) -> bytes:
    """Build the canonical review artifact content expected by finalization."""
    return (
        ReviewArtifact(
            feature_slug=feature_slug,
            task_id=task_id,
            execution_id=execution_id,
            source="manual",
            summary="Review approved.",
            fix_commits=fix_commits or [],
            head_sha=implementation_sha,
            recorded_at=datetime(2026, 11, 9, tzinfo=timezone.utc),
        )
        .model_dump_json()
        .encode("utf-8")
    )


def _build_evidence(
    durable_root: Path,
    *,
    task_id: str,
    feature_slug: str,
    implementation_sha: str,
    completion_facts: dict[str, object] | None = None,
) -> TaskCompletionEvidence:
    exec_id = "11111111-1111-4111-8111-111111111111"
    review_ref = _make_evidence_ref(
        durable_root,
        f"executions/{exec_id}/artifacts/review-{task_id}.json",
        _review_artifact_bytes(
            task_id=task_id,
            feature_slug=feature_slug,
            execution_id=exec_id,
            implementation_sha=implementation_sha,
        ),
    )
    validation_ref = _make_evidence_ref(
        durable_root, f"executions/{exec_id}/artifacts/validation-{task_id}.json", b'{"tests": "passed"}'
    )
    return TaskCompletionEvidence(
        feature_slug=feature_slug,
        task_id=task_id,
        implementation_sha=implementation_sha,
        validation_refs=[validation_ref],
        review_evidence=review_ref,
        fix_commits=[],
        completion_facts=completion_facts or {"tests_passed": True},
    )


def test_semantic_evidence_and_head_required(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing review, red tests or stale implementation SHA prevent mutation."""
    task_id = "TASK-9101"
    feature_slug = "finalize-demo-a"
    task_md_path, index_path, implementation_sha = _build_repo(
        tmp_path / "repo", task_id=task_id, feature_slug=feature_slug
    )
    repo_root = task_md_path.parents[3]
    durable_root = tmp_path / "durable"
    monkeypatch.setenv("SDD_CODER_TELEMETRY_DIR", str(durable_root))

    original_md = task_md_path.read_text(encoding="utf-8")
    original_index = index_path.read_text(encoding="utf-8")

    # (a) No validation evidence at all ("red tests") -> invalid input, nothing mutated.
    review_ref = _make_evidence_ref(durable_root, "executions/e/artifacts/review.json", b'{"verdict": "approved"}')
    bare_evidence = TaskCompletionEvidence(
        feature_slug=feature_slug,
        task_id=task_id,
        implementation_sha=implementation_sha,
        validation_refs=[],
        review_evidence=review_ref,
        fix_commits=[],
        completion_facts={},
    )
    with pytest.raises(InvalidEvidenceError):
        finalize_task(evidence=bare_evidence, worktree=repo_root, expected_head=implementation_sha)
    assert task_md_path.read_text(encoding="utf-8") == original_md
    assert index_path.read_text(encoding="utf-8") == original_index
    assert not (repo_root / "sdd" / "tasks" / "completed").exists()

    # (b) expected_head disagrees with evidence.implementation_sha -> stale, nothing mutated.
    evidence = _build_evidence(
        durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=implementation_sha
    )
    with pytest.raises(TaskEvidenceStaleError):
        finalize_task(evidence=evidence, worktree=repo_root, expected_head="0" * 40)
    assert task_md_path.read_text(encoding="utf-8") == original_md
    assert index_path.read_text(encoding="utf-8") == original_index

    # (c) expected_head matches the evidence, but the worktree HEAD has since moved -> stale.
    _git(["commit", "--allow-empty", "-q", "-m", "drift"], cwd=repo_root)
    with pytest.raises(TaskEvidenceStaleError):
        finalize_task(evidence=evidence, worktree=repo_root, expected_head=implementation_sha)
    assert task_md_path.read_text(encoding="utf-8") == original_md
    assert index_path.read_text(encoding="utf-8") == original_index


def test_review_evidence_must_be_a_review_artifact(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A validation log cannot satisfy the semantic review-evidence requirement."""
    task_id = "TASK-9105"
    feature_slug = "finalize-demo-d"
    task_md_path, _index_path, implementation_sha = _build_repo(
        tmp_path / "repo", task_id=task_id, feature_slug=feature_slug
    )
    repo_root = task_md_path.parents[3]
    durable_root = tmp_path / "durable"
    monkeypatch.setenv("SDD_CODER_TELEMETRY_DIR", str(durable_root))
    evidence = _build_evidence(
        durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=implementation_sha
    )
    evidence.review_evidence = _make_evidence_ref(
        durable_root,
        "executions/11111111-1111-4111-8111-111111111111/artifacts/validation-used-as-review.json",
        b'{"tests": "passed"}',
    )

    with pytest.raises(InvalidEvidenceError, match="validation-used-as-review"):
        finalize_task(evidence=evidence, worktree=repo_root, expected_head=implementation_sha)

    assert task_md_path.is_file()
    assert not (repo_root / "sdd" / "tasks" / "completed").exists()


def test_review_artifact_must_match_task_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A valid review artifact cannot finalize a different task."""
    task_id = "TASK-9106"
    feature_slug = "finalize-demo-e"
    task_md_path, _index_path, implementation_sha = _build_repo(
        tmp_path / "repo", task_id=task_id, feature_slug=feature_slug
    )
    repo_root = task_md_path.parents[3]
    durable_root = tmp_path / "durable"
    monkeypatch.setenv("SDD_CODER_TELEMETRY_DIR", str(durable_root))
    evidence = _build_evidence(
        durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=implementation_sha
    )
    execution_id = "11111111-1111-4111-8111-111111111111"
    evidence.review_evidence = _make_evidence_ref(
        durable_root,
        f"executions/{execution_id}/artifacts/review-other-task.json",
        _review_artifact_bytes(
            task_id="TASK-9199",
            feature_slug=feature_slug,
            execution_id=execution_id,
            implementation_sha=implementation_sha,
        ),
    )

    with pytest.raises(InvalidEvidenceError, match="review-other-task"):
        finalize_task(evidence=evidence, worktree=repo_root, expected_head=implementation_sha)

    assert task_md_path.is_file()
    assert not (repo_root / "sdd" / "tasks" / "completed").exists()


def test_review_artifact_non_json_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Malformed review evidence is rejected before task files are changed."""
    task_id = "TASK-9107"
    feature_slug = "finalize-demo-f"
    task_md_path, _index_path, implementation_sha = _build_repo(
        tmp_path / "repo", task_id=task_id, feature_slug=feature_slug
    )
    repo_root = task_md_path.parents[3]
    durable_root = tmp_path / "durable"
    monkeypatch.setenv("SDD_CODER_TELEMETRY_DIR", str(durable_root))
    evidence = _build_evidence(
        durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=implementation_sha
    )
    evidence.review_evidence = _make_evidence_ref(
        durable_root,
        "executions/11111111-1111-4111-8111-111111111111/artifacts/review-malformed.json",
        b"not JSON",
    )

    with pytest.raises(InvalidEvidenceError, match="review-malformed"):
        finalize_task(evidence=evidence, worktree=repo_root, expected_head=implementation_sha)

    assert task_md_path.is_file()
    assert not (repo_root / "sdd" / "tasks" / "completed").exists()


def _replace_review(
    evidence: TaskCompletionEvidence,
    durable_root: Path,
    name: str,
    **artifact_fields: object,
) -> None:
    """Swap the evidence's review artifact for one built from *artifact_fields*."""
    execution_id = "11111111-1111-4111-8111-111111111111"
    fields: dict[str, object] = {
        "task_id": evidence.task_id,
        "feature_slug": evidence.feature_slug,
        "execution_id": execution_id,
        "implementation_sha": evidence.implementation_sha,
    }
    fields.update(artifact_fields)
    evidence.review_evidence = _make_evidence_ref(
        durable_root,
        f"executions/{execution_id}/artifacts/{name}.json",
        _review_artifact_bytes(**fields),  # type: ignore[arg-type]
    )


def _review_binding_setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, task_id: str, feature_slug: str
) -> tuple[Path, Path, Path, str]:
    """Build a repo plus durable root; return `(task_md_path, repo_root, durable_root, implementation_sha)`."""
    task_md_path, _index_path, implementation_sha = _build_repo(
        tmp_path / "repo", task_id=task_id, feature_slug=feature_slug
    )
    durable_root = tmp_path / "durable"
    monkeypatch.setenv("SDD_CODER_TELEMETRY_DIR", str(durable_root))
    return task_md_path, task_md_path.parents[3], durable_root, implementation_sha


def test_empty_diff_is_refused_when_files_are_declared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty implementation commit cannot close a task declaring files."""
    task_id, feature_slug = "TASK-9171", "finalize-empty-a"
    task_path, repo_root, durable_root, _ = _review_binding_setup(
        tmp_path, monkeypatch, task_id=task_id, feature_slug=feature_slug
    )
    _git(["commit", "--allow-empty", "-q", "-m", "empty implementation"], cwd=repo_root)
    sha = _git(["rev-parse", "HEAD"], cwd=repo_root).stdout.strip()
    evidence = _build_evidence(durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=sha)
    journal_path, _ = _journal_paths(durable_root, feature_slug, task_id)
    original = task_path.read_bytes()

    with pytest.raises(InvalidEvidenceError, match="changed none"):
        finalize_task(evidence=evidence, worktree=repo_root, expected_head=sha)

    assert task_path.read_bytes() == original
    assert not (repo_root / "sdd" / "tasks" / "completed").exists()
    assert not journal_path.exists()


def test_fenced_note_heading_is_not_the_note_section(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Finalization preserves a quoted heading and writes after the real heading."""
    task_id, feature_slug = "TASK-9170", "finalize-fence-a"
    task_path, repo_root, durable_root, sha = _review_binding_setup(
        tmp_path, monkeypatch, task_id=task_id, feature_slug=feature_slug
    )
    block = "```markdown\n## Completion Note\nquoted content\n## Next\nmore content\n```\n\n"
    task_path.write_text(task_path.read_text().replace("## Completion Note\n", block + "## Completion Note\n"))
    evidence = _build_evidence(durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=sha)

    finalize_task(evidence=evidence, worktree=repo_root, expected_head=sha)

    completed = next((repo_root / "sdd" / "tasks" / "completed").glob(f"{task_id}*.md")).read_text()
    assert block in completed
    assert completed.rfind("## Completion Note") > completed.index(block)
    assert completed.index("- Task: TASK-9170") > completed.rfind("## Completion Note")


@pytest.mark.parametrize(
    "md",
    [
        "# Task\n\n## Completion Note\n\nold\n",
        "# Task\n",
        "# Task\n```\n## Completion Note\n",
        "# Task\n\n## Completion Note\n```\n## Quoted\n```\n## Next\npreserved\n",
    ],
)
def test_apply_completion_note_is_idempotent(md: str) -> None:
    """Repeated application is stable even when no unfenced heading exists."""
    note = "new completion note\n"
    result = _apply_completion_note(md, note)
    assert _apply_completion_note(result, note) == result
    if not md.startswith("# Task\n\n## Completion Note"):
        assert result.startswith(md)
    if "## Next\n" in md:
        assert "## Quoted" not in result
        assert result.endswith("## Next\npreserved\n")


def test_unclosed_fence_in_the_note_keeps_later_sections() -> None:
    """A fence left open inside the note section must not swallow the sections after it."""
    md = "# Task\n\n## Completion Note\n\n```\nlog\n\n## Keep Me\nimportant\n"
    note = "new completion note\n"
    result = _apply_completion_note(md, note)
    assert result == f"# Task\n\n## Completion Note\n\n{note}## Keep Me\nimportant\n"
    assert _apply_completion_note(result, note) == result


def test_twin_comparison_sees_text_after_a_fenced_heading() -> None:
    """A fenced heading does not hide differences before the real note."""
    prefix = "# Task\n```\n## Completion Note\nquoted\n```\n"
    assert _strip_note_section(prefix + "first\n## Completion Note\nold\n") != _strip_note_section(
        prefix + "second\n## Completion Note\nnew\n"
    )


def test_review_artifact_must_match_feature_slug(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A review recorded for the same task id in another feature cannot finalize this one."""
    task_id, feature_slug = "TASK-9108", "finalize-demo-g"
    task_md_path, repo_root, durable_root, implementation_sha = _review_binding_setup(
        tmp_path, monkeypatch, task_id=task_id, feature_slug=feature_slug
    )
    evidence = _build_evidence(
        durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=implementation_sha
    )
    _replace_review(evidence, durable_root, "review-other-feature", feature_slug="another-feature")

    with pytest.raises(InvalidEvidenceError, match="feature_slug.*review-other-feature"):
        finalize_task(evidence=evidence, worktree=repo_root, expected_head=implementation_sha)

    assert task_md_path.is_file()
    assert not (repo_root / "sdd" / "tasks" / "completed").exists()


def test_review_head_must_be_ancestor_of_implementation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A review recorded on unrelated history is refused."""
    task_id, feature_slug = "TASK-9109", "finalize-demo-h"
    task_md_path, repo_root, durable_root, implementation_sha = _review_binding_setup(
        tmp_path, monkeypatch, task_id=task_id, feature_slug=feature_slug
    )
    # A parentless commit with the same tree: it exists in the repo but is not an ancestor of HEAD.
    side_sha = _git(["commit-tree", "HEAD^{tree}", "-m", "side"], cwd=repo_root).stdout.strip()
    evidence = _build_evidence(
        durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=implementation_sha
    )
    _replace_review(evidence, durable_root, "review-side-branch", implementation_sha=side_sha)

    with pytest.raises(InvalidEvidenceError, match="head_sha.*not an ancestor.*review-side-branch"):
        finalize_task(evidence=evidence, worktree=repo_root, expected_head=implementation_sha)

    assert task_md_path.is_file()
    assert not (repo_root / "sdd" / "tasks" / "completed").exists()


def test_review_head_unknown_to_repo_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A well-formed head_sha that does not exist in the repository is refused (fail-closed)."""
    task_id, feature_slug = "TASK-9110", "finalize-demo-i"
    task_md_path, repo_root, durable_root, implementation_sha = _review_binding_setup(
        tmp_path, monkeypatch, task_id=task_id, feature_slug=feature_slug
    )
    evidence = _build_evidence(
        durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=implementation_sha
    )
    _replace_review(evidence, durable_root, "review-unknown-head", implementation_sha="f" * 40)

    with pytest.raises(InvalidEvidenceError, match="head_sha.*review-unknown-head"):
        finalize_task(evidence=evidence, worktree=repo_root, expected_head=implementation_sha)

    assert task_md_path.is_file()
    assert not (repo_root / "sdd" / "tasks" / "completed").exists()


def test_review_head_older_ancestor_is_accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A review recorded before a later (lint) commit still finalizes the moved HEAD."""
    task_id, feature_slug = "TASK-9111", "finalize-demo-j"
    task_md_path, repo_root, durable_root, review_sha = _review_binding_setup(
        tmp_path, monkeypatch, task_id=task_id, feature_slug=feature_slug
    )
    (repo_root / "src" / "demo" / "foo.py").write_text("value = 1  # lint\n", encoding="utf-8")
    _git(["add", "--", "src/demo/foo.py"], cwd=repo_root)
    _git(["commit", "-q", "-m", f"style: {task_id} lint"], cwd=repo_root)
    new_head = _git(["rev-parse", "HEAD"], cwd=repo_root).stdout.strip()
    assert new_head != review_sha
    evidence = _build_evidence(durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=new_head)
    _replace_review(evidence, durable_root, "review-before-lint", implementation_sha=review_sha)

    result = finalize_task(evidence=evidence, worktree=repo_root, expected_head=new_head)

    assert result["replayed"] is False
    assert (repo_root / "sdd" / "tasks" / "completed" / task_md_path.name).exists()


def test_unrelated_commit_on_top_does_not_block_close(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A non-task commit at HEAD no longer fails the close; only the task's commit is diffed (issue:ed7f13cf3767)."""
    task_id, feature_slug = "TASK-9113", "finalize-demo-l"
    task_md_path, repo_root, durable_root, implementation_sha = _review_binding_setup(
        tmp_path, monkeypatch, task_id=task_id, feature_slug=feature_slug
    )
    # A host commit lands on top of the task's commit, touching a file the task does not declare.
    host_file = repo_root / ".parrot" / "test_runners.toml"
    host_file.parent.mkdir(parents=True, exist_ok=True)
    host_file.write_text("timeout = 600\n", encoding="utf-8")
    _git(["add", "--", ".parrot/test_runners.toml"], cwd=repo_root)
    _git(["commit", "-q", "-m", "chore: raise pytest timeout"], cwd=repo_root)
    new_head = _git(["rev-parse", "HEAD"], cwd=repo_root).stdout.strip()
    assert new_head != implementation_sha
    evidence = _build_evidence(
        durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=implementation_sha
    )

    result = finalize_task(evidence=evidence, worktree=repo_root, expected_head=new_head)

    assert result["replayed"] is False
    assert result["implementation_sha"] == implementation_sha
    assert (repo_root / "sdd" / "tasks" / "completed" / task_md_path.name).exists()
    assert not task_md_path.exists()


def test_task_commit_outside_head_history_is_stale(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An implementation commit that is not an ancestor of HEAD is refused before any mutation."""
    task_id, feature_slug = "TASK-9114", "finalize-demo-m"
    task_md_path, repo_root, durable_root, implementation_sha = _review_binding_setup(
        tmp_path, monkeypatch, task_id=task_id, feature_slug=feature_slug
    )
    # Move HEAD to a sibling of the task commit: the task commit is no longer in HEAD's history.
    _git(["checkout", "-q", "-b", "side", "HEAD~1"], cwd=repo_root)
    _git(["commit", "--allow-empty", "-q", "-m", "side"], cwd=repo_root)
    side_head = _git(["rev-parse", "HEAD"], cwd=repo_root).stdout.strip()
    evidence = _build_evidence(
        durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=implementation_sha
    )

    with pytest.raises(TaskEvidenceStaleError, match="implementation_sha.*not an ancestor"):
        finalize_task(evidence=evidence, worktree=repo_root, expected_head=side_head)

    assert task_md_path.is_file()
    assert not (repo_root / "sdd" / "tasks" / "completed").exists()


def test_fix_commit_outside_head_history_is_stale(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A fix commit off HEAD's history is refused, and an unresolvable one is invalid input."""
    task_id, feature_slug = "TASK-9115", "finalize-demo-n"
    task_md_path, repo_root, durable_root, implementation_sha = _review_binding_setup(
        tmp_path, monkeypatch, task_id=task_id, feature_slug=feature_slug
    )
    _git(["checkout", "-q", "-b", "side"], cwd=repo_root)
    _git(["commit", "--allow-empty", "-q", "-m", "fix: off-branch correction"], cwd=repo_root)
    off_branch_fix = _git(["rev-parse", "HEAD"], cwd=repo_root).stdout.strip()
    _git(["checkout", "-q", "-"], cwd=repo_root)
    evidence = _build_evidence(
        durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=implementation_sha
    )

    evidence.fix_commits = [off_branch_fix]
    with pytest.raises(TaskEvidenceStaleError, match="fix_commits entry.*not an ancestor"):
        finalize_task(evidence=evidence, worktree=repo_root, expected_head=implementation_sha)

    evidence.fix_commits = ["f" * 40]
    with pytest.raises(InvalidEvidenceError, match="fix_commits entry.*could not be checked"):
        finalize_task(evidence=evidence, worktree=repo_root, expected_head=implementation_sha)

    assert task_md_path.is_file()
    assert not (repo_root / "sdd" / "tasks" / "completed").exists()


def test_review_fix_commits_must_be_in_evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A review's reviewer corrections must all appear in the evidence's fix_commits."""
    task_id, feature_slug = "TASK-9112", "finalize-demo-k"
    task_md_path, repo_root, durable_root, implementation_sha = _review_binding_setup(
        tmp_path, monkeypatch, task_id=task_id, feature_slug=feature_slug
    )
    fix_sha = _git(["rev-parse", "HEAD~1"], cwd=repo_root).stdout.strip()
    evidence = _build_evidence(
        durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=implementation_sha
    )
    _replace_review(evidence, durable_root, "review-with-fixes", fix_commits=[fix_sha])
    assert evidence.fix_commits == []

    with pytest.raises(InvalidEvidenceError, match=f"fix_commits.*{fix_sha}.*review-with-fixes"):
        finalize_task(evidence=evidence, worktree=repo_root, expected_head=implementation_sha)

    assert task_md_path.is_file()
    assert not (repo_root / "sdd" / "tasks" / "completed").exists()


def test_crash_resume_and_twin_conflict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each journal phase resumes once and divergent twins remain intact."""
    task_id = "TASK-9102"
    feature_slug = "finalize-demo-b"
    task_md_path, index_path, implementation_sha = _build_repo(
        tmp_path / "repo", task_id=task_id, feature_slug=feature_slug
    )
    repo_root = task_md_path.parents[3]
    durable_root = tmp_path / "durable"
    monkeypatch.setenv("SDD_CODER_TELEMETRY_DIR", str(durable_root))
    evidence = _build_evidence(
        durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=implementation_sha
    )

    # -- a divergent twin (active + completed disagree) is never destroyed. --
    completed_dir = repo_root / "sdd" / "tasks" / "completed"
    completed_dir.mkdir(parents=True, exist_ok=True)
    twin_path = completed_dir / task_md_path.name
    twin_path.write_text("# totally different content, not produced by this wrapper\n", encoding="utf-8")
    original_active = task_md_path.read_text(encoding="utf-8")

    with pytest.raises(TaskTwinConflictError):
        finalize_task(evidence=evidence, worktree=repo_root, expected_head=implementation_sha)
    assert task_md_path.exists()
    assert task_md_path.read_text(encoding="utf-8") == original_active
    assert twin_path.read_text(encoding="utf-8") == "# totally different content, not produced by this wrapper\n"

    twin_path.unlink()  # clear the poisoned twin before the real run

    # -- first run closes the task. --
    result = finalize_task(evidence=evidence, worktree=repo_root, expected_head=implementation_sha)
    assert result["replayed"] is False
    assert not task_md_path.exists()
    completed_path = completed_dir / task_md_path.name
    assert completed_path.is_file()
    closed_note = result["note"]
    assert closed_note.strip() in completed_path.read_text(encoding="utf-8")

    # -- idempotent replay: identical evidence returns the same result, no re-mutation. --
    staged_before = _git(["diff", "--cached", "--name-only"], cwd=repo_root).stdout
    replay = finalize_task(evidence=evidence, worktree=repo_root, expected_head=implementation_sha)
    assert replay["replayed"] is True
    assert replay["note"] == closed_note
    staged_after = _git(["diff", "--cached", "--name-only"], cwd=repo_root).stdout
    assert staged_before == staged_after

    # -- a different (tampered) evidence payload for an already-closed task is rejected. --
    before_tamper = completed_path.read_text(encoding="utf-8")
    tampered = _build_evidence(
        durable_root,
        task_id=task_id,
        feature_slug=feature_slug,
        implementation_sha=implementation_sha,
        completion_facts={"tests_passed": True, "tampered": True},
    )
    with pytest.raises(TaskEvidenceStaleError):
        finalize_task(evidence=tampered, worktree=repo_root, expected_head=implementation_sha)
    assert completed_path.read_text(encoding="utf-8") == before_tamper

    # -- crash resume: a journal at phase "validated" (crash before any mutation)
    #    resumes to completion once, reusing the journaled closed_at instead of
    #    restarting the operation. --
    task_id_c = "TASK-9103"
    task_md_path_c, index_path_c, implementation_sha_c = _build_repo(
        tmp_path / "repo_c", task_id=task_id_c, feature_slug=feature_slug
    )
    repo_root_c = task_md_path_c.parents[3]
    evidence_c = _build_evidence(
        durable_root, task_id=task_id_c, feature_slug=feature_slug, implementation_sha=implementation_sha_c
    )

    durable_root_resolved = resolve_durable_root(str(durable_root), worktree_base_path=str(repo_root_c))
    journal_path, _lock_path = _journal_paths(durable_root_resolved, feature_slug, task_id_c)
    evidence_hash = _hash_evidence(evidence_c)
    operation_key = f"{task_id_c}:{implementation_sha_c}:{evidence_hash}"
    frozen_closed_at = "2020-01-01T00:00:00+00:00"
    _write_journal(
        journal_path,
        operation_key=operation_key,
        phase="validated",
        note="placeholder-note-from-before-the-crash",
        closed_at=frozen_closed_at,
        feature_slug=feature_slug,
        task_id=task_id_c,
    )

    result_c = finalize_task(evidence=evidence_c, worktree=repo_root_c, expected_head=implementation_sha_c)
    assert result_c["replayed"] is False
    assert f"Closed at (UTC): {frozen_closed_at}" in result_c["note"]
    completed_path_c = repo_root_c / "sdd" / "tasks" / "completed" / task_md_path_c.name
    assert completed_path_c.is_file()
    assert not task_md_path_c.exists()


def test_preserve_foreign_staging(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the task and its index are staged; unrelated staged/unstaged content stays unchanged."""
    task_id = "TASK-9104"
    other_task_id = "TASK-9199"
    feature_slug = "finalize-demo-c"
    other_active_relpath = f"sdd/tasks/active/{other_task_id}-other-task.md"
    task_md_path, index_path, implementation_sha = _build_repo(
        tmp_path / "repo",
        task_id=task_id,
        feature_slug=feature_slug,
        extra_tracked_files={other_active_relpath: b"# other pending task\n\noriginal\n"},
    )
    repo_root = task_md_path.parents[3]
    durable_root = tmp_path / "durable"
    monkeypatch.setenv("SDD_CODER_TELEMETRY_DIR", str(durable_root))
    evidence = _build_evidence(
        durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=implementation_sha
    )

    # Foreign, UNSTAGED pending edit to a different task's active file (tracked
    # since the "base" commit, dirtied here WITHOUT creating a new commit so
    # `implementation_sha`/HEAD is untouched).
    other_active = repo_root / other_active_relpath
    other_active.write_text("# other pending task\n\nEDITED, not yet staged\n", encoding="utf-8")

    # Foreign, STAGED but uncommitted change to an unrelated source file.
    foreign_src = repo_root / "src" / "unrelated.py"
    foreign_src.parent.mkdir(parents=True, exist_ok=True)
    foreign_src.write_text("x = 1\n", encoding="utf-8")
    _git(["add", "--", "src/unrelated.py"], cwd=repo_root)

    before = _porcelain_status(repo_root)
    assert before[other_active_relpath] == " M"
    assert before["src/unrelated.py"] == "A "
    other_active_before = other_active.read_text(encoding="utf-8")

    result = finalize_task(evidence=evidence, worktree=repo_root, expected_head=implementation_sha)

    # Our own task closed normally.
    assert not task_md_path.exists()
    completed_relpath = f"sdd/tasks/completed/{task_md_path.name}"
    assert (repo_root / completed_relpath).is_file()
    index_relpath = f"sdd/tasks/index/{feature_slug}.json"
    assert set(result["staged_paths"]) <= {completed_relpath, index_relpath}
    assert result["removed_paths"] == [f"sdd/tasks/active/{task_md_path.name}"]

    after = _porcelain_status(repo_root)

    # The foreign unstaged edit is completely untouched: same content, still unstaged.
    assert other_active.read_text(encoding="utf-8") == other_active_before
    assert after[other_active_relpath] == " M"

    # The foreign pre-staged file remains staged, byte-identical, never re-touched.
    assert after["src/unrelated.py"] == "A "

    # Only our own task's paths changed status.
    assert after.get(f"sdd/tasks/active/{task_md_path.name}") == "D "
    assert after.get(completed_relpath) == "A "
    assert after.get(index_relpath) == "M "


def test_merge_commit_changed_files_use_first_parent(tmp_path: Path) -> None:
    """FEAT-1050: a merge commit's files are the ones its branch brought in, never an empty list."""
    from parrot.sdd.scripts.finalize_task import _collect_changed_files

    _init_git_repo(tmp_path)

    def commit(name: str) -> None:
        (tmp_path / name).write_text(name, encoding="utf-8")
        _git(["add", name], cwd=tmp_path)
        _git(["commit", "-q", "-m", name], cwd=tmp_path)

    commit("base.txt")
    main = _git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=tmp_path).stdout.strip()
    _git(["checkout", "-q", "-b", "side"], cwd=tmp_path)
    commit("delivered.txt")
    _git(["checkout", "-q", main], cwd=tmp_path)
    commit("unrelated.txt")
    _git(["merge", "-q", "--no-ff", "-m", "merge side", "side"], cwd=tmp_path)
    head = _git(["rev-parse", "HEAD"], cwd=tmp_path).stdout.strip()

    assert _collect_changed_files(tmp_path, head, []) == ["delivered.txt"]


def test_review_after_later_merge_accepts_own_merge_commit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """issue:801b22685410: the earlier task names its own merge commit while its review names the later merge."""
    task_id, feature_slug = "TASK-9116", "finalize-demo-o"
    task_md_path, repo_root, durable_root, impl_sha = _review_binding_setup(
        tmp_path, monkeypatch, task_id=task_id, feature_slug=feature_slug
    )
    # impl_sha is HEAD on the default branch (changes src/demo/foo.py)
    # Create a branch from HEAD~1 (the base commit, which holds the task file and index)
    _git(["checkout", "-q", "-b", "feature", f"{impl_sha}~1"], cwd=repo_root)
    # Merge the default branch (which has impl_sha) into feature
    _git(["merge", "-q", "--no-ff", "-m", "merge task A", "-"], cwd=repo_root)
    mA = _git(["rev-parse", "HEAD"], cwd=repo_root).stdout.strip()

    # Create task-b branch from the base commit
    _git(["checkout", "-q", "-b", "task-b", f"{impl_sha}~1"], cwd=repo_root)
    # Add a new file for task B
    (repo_root / "src" / "demo").mkdir(parents=True, exist_ok=True)
    (repo_root / "src" / "demo" / "bar.py").write_text("value = 2\n", encoding="utf-8")
    _git(["add", "--", "src/demo/bar.py"], cwd=repo_root)
    _git(["commit", "-q", "-m", "feat: task B implementation"], cwd=repo_root)

    # Switch back to feature branch and merge task-b
    _git(["checkout", "-q", "feature"], cwd=repo_root)
    _git(["merge", "-q", "--no-ff", "-m", "merge task B", "task-b"], cwd=repo_root)
    mB = _git(["rev-parse", "HEAD"], cwd=repo_root).stdout.strip()

    # Build evidence with implementation_sha=mA, review head=mB, expected_head=mB
    evidence = _build_evidence(durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=mA)
    _replace_review(evidence, durable_root, "review-later-merge", implementation_sha=mB)

    result = finalize_task(evidence=evidence, worktree=repo_root, expected_head=mB)

    assert result["replayed"] is False
    assert (repo_root / "sdd" / "tasks" / "completed" / task_md_path.name).exists()


def test_host_commit_after_coder_commit_finalizes_on_coder_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """issue:ff4409b74c35: a host commit after the coder commit no longer blocks finalizing the coder commit."""
    task_id, feature_slug = "TASK-9117", "finalize-demo-p"
    task_md_path, repo_root, durable_root, implementation_sha = _review_binding_setup(
        tmp_path, monkeypatch, task_id=task_id, feature_slug=feature_slug
    )
    # Create a host commit of .claude/commands/demo.md
    host_file = repo_root / ".claude" / "commands" / "demo.md"
    host_file.parent.mkdir(parents=True, exist_ok=True)
    host_file.write_text("# Demo command\n", encoding="utf-8")
    _git(["add", "--", ".claude/commands/demo.md"], cwd=repo_root)
    _git(["commit", "-q", "-m", "chore: add demo command"], cwd=repo_root)
    host_sha = _git(["rev-parse", "HEAD"], cwd=repo_root).stdout.strip()

    # Review head = host commit, expected_head = host commit
    evidence = _build_evidence(
        durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=implementation_sha
    )
    _replace_review(evidence, durable_root, "review-host-commit", implementation_sha=host_sha)

    result = finalize_task(evidence=evidence, worktree=repo_root, expected_head=host_sha)

    assert result["replayed"] is False
    assert result["implementation_sha"] == implementation_sha
    assert (repo_root / "sdd" / "tasks" / "completed" / task_md_path.name).exists()
    assert not task_md_path.exists()


def test_review_descendant_outside_expected_head_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A review recorded on an unmerged branch that descends from the task commit is still refused."""
    task_id, feature_slug = "TASK-9118", "finalize-demo-q"
    task_md_path, repo_root, durable_root, implementation_sha = _review_binding_setup(
        tmp_path, monkeypatch, task_id=task_id, feature_slug=feature_slug
    )
    # Create a side-branch commit
    _git(["checkout", "-q", "-b", "side", implementation_sha], cwd=repo_root)
    (repo_root / "src" / "demo" / "side.py").write_text("value = 3\n", encoding="utf-8")
    _git(["add", "--", "src/demo/side.py"], cwd=repo_root)
    _git(["commit", "-q", "-m", "feat: side branch"], cwd=repo_root)
    side_sha = _git(["rev-parse", "HEAD"], cwd=repo_root).stdout.strip()

    # Back to the default branch
    _git(["checkout", "-q", "-"], cwd=repo_root)

    # Review head = side commit, expected_head = implementation_sha
    evidence = _build_evidence(
        durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=implementation_sha
    )
    _replace_review(evidence, durable_root, "review-unmerged-descendant", implementation_sha=side_sha)

    with pytest.raises(InvalidEvidenceError, match="not an ancestor of expected_head.*review-unmerged-descendant"):
        finalize_task(evidence=evidence, worktree=repo_root, expected_head=implementation_sha)

    # Task file should still be in active/
    assert task_md_path.is_file()
    assert not (repo_root / "sdd" / "tasks" / "completed").exists()


def test_fidelity_failure_names_host_protected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """issue:ff4409b74c35, issue:2dbafd651d08: the error lists host_protected and the host close path."""
    task_id, feature_slug = "TASK-9119", "finalize-demo-r"
    task_md_path, _index_path, implementation_sha = _build_repo(
        tmp_path / "repo", task_id=task_id, feature_slug=feature_slug, impl_file=".claude/commands/demo.md"
    )
    repo_root = task_md_path.parents[3]
    durable_root = tmp_path / "durable"
    monkeypatch.setenv("SDD_CODER_TELEMETRY_DIR", str(durable_root))

    evidence = _build_evidence(
        durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=implementation_sha
    )

    # Finalize should raise InvalidEvidenceError with host_protected message
    with pytest.raises(InvalidEvidenceError) as exc_info:
        finalize_task(evidence=evidence, worktree=repo_root, expected_head=implementation_sha)

    error_message = str(exc_info.value)
    assert "host_protected=['.claude/commands/demo.md']" in error_message
    assert f"parrot sdd task close {task_id} {feature_slug} verified" in error_message

    # The task file should still be in active/
    assert task_md_path.is_file()
    assert not (repo_root / "sdd" / "tasks" / "completed").exists()


@pytest.mark.parametrize(
    ("facts", "verification"),
    [
        ({"tests_passed": True}, "verified"),
        ({"host_deferred": "tests/x.py::t :: command=pytest tests/x.py :: prerequisite=PG_HOST"}, "partial"),
    ],
)
def test_host_deferred_check_survives_finalize_and_is_not_verified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, facts: dict[str, object], verification: str
) -> None:
    """FEAT-1076: the pending check stays in the Completion Note and the task is not stamped verified."""
    task_id, feature_slug = "TASK-9150", "finalize-deferred"
    task_md_path, index_path, sha = _build_repo(tmp_path / "repo", task_id=task_id, feature_slug=feature_slug)
    repo_root = task_md_path.parents[3]
    durable_root = tmp_path / "durable"
    monkeypatch.setenv("SDD_CODER_TELEMETRY_DIR", str(durable_root))
    evidence = _build_evidence(
        durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=sha, completion_facts=facts
    )

    finalize_task(evidence=evidence, worktree=repo_root, expected_head=sha)

    note = next((repo_root / "sdd" / "tasks" / "completed").glob(f"{task_id}-*.md")).read_text(encoding="utf-8")
    entry = next(t for t in json.loads(index_path.read_text(encoding="utf-8"))["tasks"] if t["id"] == task_id)
    assert entry["status"] == "done"
    assert entry["verification"] == verification
    assert ("| host_deferred | tests/x.py::t ::" in note) is (verification == "partial")


@pytest.mark.parametrize("value", ["", "a | b", "one\ntwo", ["tests/x.py::t"]])
def test_malformed_host_deferred_is_refused_before_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: object
) -> None:
    """A value the note table cannot hold is invalid input; nothing is closed."""
    task_id, feature_slug = "TASK-9151", "finalize-deferred-bad"
    task_md_path, _index_path, sha = _build_repo(tmp_path / "repo", task_id=task_id, feature_slug=feature_slug)
    repo_root = task_md_path.parents[3]
    durable_root = tmp_path / "durable"
    monkeypatch.setenv("SDD_CODER_TELEMETRY_DIR", str(durable_root))
    evidence = _build_evidence(
        durable_root,
        task_id=task_id,
        feature_slug=feature_slug,
        implementation_sha=sha,
        completion_facts={"host_deferred": value},
    )

    with pytest.raises(InvalidEvidenceError):
        finalize_task(evidence=evidence, worktree=repo_root, expected_head=sha)
    assert task_md_path.exists()


@pytest.mark.parametrize(
    ("delivered", "extra", "accepted"),
    [
        ("migrations/0042_init.py", (), True),
        ("migrations/0042_init.py", ("migrations/0043_init.py",), False),
        ("migrations/0042_other.py", (), False),
    ],
    ids=["concrete-match", "two-migrations", "wrong-name"],
)
def test_finalize_with_migration_placeholder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, delivered: str, extra: tuple[str, ...], accepted: bool
) -> None:
    """FEAT-1085 AC 12: one concrete migration satisfies a `<NNN>` declaration; two or a wrong name do not."""
    task_id, feature_slug = "TASK-9160", "finalize-placeholder"
    task_md_path, _index_path, sha = _build_repo(
        tmp_path / "repo",
        task_id=task_id,
        feature_slug=feature_slug,
        impl_file=delivered,
        declared_file="migrations/<NNN>_init.py",
        extra_impl_files=extra,
    )
    repo_root = task_md_path.parents[3]
    durable_root = tmp_path / "durable"
    monkeypatch.setenv("SDD_CODER_TELEMETRY_DIR", str(durable_root))
    evidence = _build_evidence(durable_root, task_id=task_id, feature_slug=feature_slug, implementation_sha=sha)

    if accepted:
        finalize_task(evidence=evidence, worktree=repo_root, expected_head=sha)
        assert not task_md_path.exists()
        assert (repo_root / "sdd" / "tasks" / "completed" / task_md_path.name).exists()
    else:
        with pytest.raises(InvalidEvidenceError, match="fidelity check failed"):
            finalize_task(evidence=evidence, worktree=repo_root, expected_head=sha)
        assert task_md_path.is_file()
