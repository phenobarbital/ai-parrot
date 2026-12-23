"""Task-tier and language-agnostic validation supervisor tests for FEAT-709."""

from __future__ import annotations

import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from parrot.flows.dev_loop.sdd_coder import background as background_module
from parrot.flows.dev_loop.sdd_coder.background import (
    BackgroundRegistry,
    MAX_VERDICT_ARTIFACT_BYTES,
    ValidationSupervisor,
    VerdictArtifactReadError,
)
from parrot.flows.dev_loop.sdd_coder.evidence import ExecutionEvidenceStore, MAX_READ_LIMIT
from parrot.flows.dev_loop.test_scope.datatypes import (
    Failure,
    Invocation,
    RunnerSummary,
    ScopePlan,
    ValidationVerdict,
)
from parrot.flows.dev_loop.test_scope.verdict import verdict_to_json


def _supervisor(tmp_path: Path) -> tuple[ValidationSupervisor, BackgroundRegistry, Path]:
    """Build a supervisor with isolated durable and worktree roots."""
    store = ExecutionEvidenceStore(tmp_path / "evidence")
    registry = BackgroundRegistry(store=store, owner_instance_id="task-tier-owner")
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    return ValidationSupervisor(registry=registry, store=store), registry, worktree


def _plan(*invocations: Invocation, tier: str = "task") -> ScopePlan:
    """Return a deterministic plan containing the supplied invocations."""
    return ScopePlan(
        tier=tier,
        invocations=invocations,
        escalated=(),
        core_hits=(),
        skipped_escalations=(),
        notes=(),
    )


async def test_supervisor_task_tier_admission(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Task validation requires one task id, a fork SHA and an attempt uid before spawn."""
    supervisor, _registry, worktree = _supervisor(tmp_path)
    spawned = False

    async def fake_spawn(*_args: object, **_kwargs: object) -> None:
        nonlocal spawned
        spawned = True

    monkeypatch.setattr(background_module.asyncio, "create_subprocess_exec", fake_spawn)
    common = {
        "feature": "FEAT-709",
        "worktree": worktree,
        "execution_id": str(uuid.uuid4()),
        "tier": "task",
        "timeout_seconds": 5,
        "request_id": "task-admission",
    }
    with pytest.raises(ValueError, match="exactly one"):
        await supervisor.start(task_ids=["TASK-1", "TASK-2"], base_ref="abc123", attempt_uid="a1", **common)
    with pytest.raises(ValueError, match="explicit base_ref"):
        await supervisor.start(task_ids=["TASK-1"], base_ref=None, attempt_uid="a1", **common)
    with pytest.raises(ValueError, match="attempt_uid"):
        await supervisor.start(task_ids=["TASK-1"], base_ref="abc123", attempt_uid=None, **common)
    assert spawned is False


async def test_supervisor_verdict_persisted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A runner timeout keeps later evidence and persists the verdict before settlement."""
    supervisor, registry, worktree = _supervisor(tmp_path)
    config = worktree / ".parrot" / "test_runners.toml"
    config.parent.mkdir()
    config.write_text("[runners.pytest]\ntimeout_s = 1\n", encoding="utf-8")

    passing_child = (
        "import sys;"
        "p=[a for a in sys.argv if a.startswith('--junitxml=')][0].split('=',1)[1];"
        "open(p,'w').write(\"<testsuites><testsuite tests='1'><testcase file='tests/test_ok.py' "
        "classname='tests.test_ok' name='test_ok'/></testsuite></testsuites>\")"
    )
    invocations = (
        Invocation("root", (sys.executable, "-c", "import time; time.sleep(5)"), ()),
        Invocation("root", (sys.executable, "-c", passing_child), ()),
    )
    monkeypatch.setattr(background_module, "plan_tests", lambda **_kwargs: _plan(*invocations))
    monkeypatch.setattr(background_module, "protected_argv", lambda _cwd, argv: list(argv))
    real_load_registry = background_module.load_registry
    registry_refs: list[str | None] = []

    def load_at_ref(path: Path, *, ref: str | None = None):
        # The worktree is not a git repo: stand in for the TOML committed at the fork SHA.
        registry_refs.append(ref)
        return real_load_registry(path)

    monkeypatch.setattr(background_module, "load_registry", load_at_ref)

    def unexpected_green(*_args: object, **_kwargs: object) -> None:
        pytest.fail("a partial validation run must not write the green cache")

    monkeypatch.setattr(background_module.green_cache, "record_green", unexpected_green)
    transition = registry._record_transition

    async def checked_transition(*args: object, **kwargs: object) -> None:
        if kwargs.get("state") == "finished":
            assert supervisor._verdict_refs
        await transition(*args, **kwargs)

    monkeypatch.setattr(registry, "_record_transition", checked_transition)
    execution_id = str(uuid.uuid4())
    registration = await supervisor.start(
        feature="FEAT-709",
        worktree=worktree,
        execution_id=execution_id,
        task_ids=["TASK-4530"],
        tier="task",
        timeout_seconds=5,
        request_id="task-verdict",
        base_ref="abc123",
        attempt_uid="attempt-1",
    )
    assert registration.backend == "validation-subprocess"

    verdict = await supervisor.wait_verdict(execution_id, registration.handle, 10)
    assert registry_refs == ["abc123"]  # task tier reads the runner TOML at the fork SHA, never the working tree
    assert verdict.status == "timed_out"
    assert [runner.status for runner in verdict.runners] == ["timed_out", "ok"]
    assert len(verdict.evidence) == 1
    assert (await registry.status(execution_id, registration.handle)).outcome == "timed_out"


async def test_merge_tier_includes_vitest_runner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A merge plan executes a Vitest invocation and reports its runner-qualified suite."""
    supervisor, _registry, worktree = _supervisor(tmp_path)
    passing_child = (
        "import sys;"
        "p=[a for a in sys.argv if a.startswith('--outputFile=')][0].split('=',1)[1];"
        "open(p,'w').write(\"<testsuites><testsuite tests='1'><testcase file='src/a.test.ts' "
        "classname='src.a' name='renders'/></testsuite></testsuites>\")"
    )
    invocation = Invocation(
        distribution="admin-ui",
        argv=(sys.executable, "-c", passing_child, "--outputFile="),
        targets=(),
        runner="vitest",
        report_format="junit",
    )
    monkeypatch.setattr(background_module, "plan_tests", lambda **_kwargs: _plan(invocation, tier="merge"))
    monkeypatch.setattr(background_module, "protected_argv", lambda _cwd, argv: list(argv))
    execution_id = str(uuid.uuid4())
    registration = await supervisor.start(
        feature="FEAT-709",
        worktree=worktree,
        execution_id=execution_id,
        task_ids=["TASK-4530"],
        tier="merge",
        timeout_seconds=5,
        request_id="merge-vitest",
    )
    verdict = await supervisor.wait_verdict(execution_id, registration.handle, 10)
    assert verdict.status == "passed"
    assert [(runner.runner, runner.suite) for runner in verdict.runners] == [("vitest", "vitest:admin-ui")]


# ---------------------------------------------------------------------------
# FEAT-736 / TASK-4674 -- the schema layer and the supervisor guard must agree
# on tier='task' (issue:146f4be4ee6d). Before FEAT-736 `CoderRunValidationArgs`
# refused tier='task' and `attempt_uid` outright, so an MCP caller never
# reached the supervisor rule below.
# ---------------------------------------------------------------------------


async def test_task_tier_schema_and_runner_guard_agree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The schema admits tier='task'; the SUPERVISOR, not the schema, enforces its obligations."""
    from parrot.flows.dev_loop.sdd_coder.models import CoderRunValidationArgs

    supervisor, _registry, worktree = _supervisor(tmp_path)
    execution_id = str(uuid.uuid4())
    attempt_uid = str(uuid.uuid4())
    spawned = False

    async def fake_spawn(*_args: object, **_kwargs: object) -> None:
        nonlocal spawned
        spawned = True

    monkeypatch.setattr(background_module.asyncio, "create_subprocess_exec", fake_spawn)

    # Layer 1 -- the schema accepts tier='task' with and without an attempt_uid,
    # and accepts a brief task id while it is at it.
    with_uid = CoderRunValidationArgs(
        feature="BRIEF-CS-228",
        worktree=str(worktree),
        execution_id=execution_id,
        task_ids=["HOTFIX-CS-228-1"],
        tier="task",
        timeout_seconds=5,
        request_id="task-agree",
        attempt_uid=attempt_uid,
    )
    assert with_uid.tier == "task"
    assert with_uid.attempt_uid == attempt_uid

    without_uid = CoderRunValidationArgs(
        feature="BRIEF-CS-228",
        worktree=str(worktree),
        execution_id=execution_id,
        task_ids=["HOTFIX-CS-228-1"],
        tier="task",
        timeout_seconds=5,
        request_id="task-agree",
    )
    assert without_uid.attempt_uid is None

    # Layer 2 -- the obligation the schema deliberately does NOT duplicate.
    with pytest.raises(ValueError, match="explicit base_ref"):
        await supervisor.start(
            feature=without_uid.feature,
            worktree=worktree,
            execution_id=without_uid.execution_id,
            task_ids=list(without_uid.task_ids),
            tier=without_uid.tier,
            timeout_seconds=without_uid.timeout_seconds,
            request_id=without_uid.request_id,
            base_ref=None,
            attempt_uid=without_uid.attempt_uid,
        )
    assert spawned is False


# -----------------------------------------------------------------------------
# FEAT-1084 / TASK-6802 -- Multi-page validation verdict reader tests
# -----------------------------------------------------------------------------


def _verdict(
    *, status: str = "passed", notes: tuple[str, ...] = (), failures: tuple[Failure, ...] = ()
) -> ValidationVerdict:
    """Build a minimal task-tier verdict."""
    return ValidationVerdict(
        schema=1,
        status=status,
        tier="task",
        runners=(),
        failures=failures,
        cached=(),
        notes=notes,
        evidence=(),
    )


async def _stored(
    supervisor: ValidationSupervisor, monkeypatch: pytest.MonkeyPatch, payload: dict
) -> tuple[str, str]:
    """Persist *payload* as the verdict of a settled handle; return (execution_id, artifact_id)."""
    execution_id = str(uuid.uuid4())
    ref = await supervisor.store.put_artifact(execution_id, background_module._VerdictArtifact(payload=payload))
    supervisor._verdict_refs[(execution_id, "handle")] = ref

    async def settled(*_args: object, **_kwargs: object) -> bool:
        return True

    async def finished(*_args: object, **_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(state="finished")

    monkeypatch.setattr(supervisor, "wait", settled)
    monkeypatch.setattr(supervisor.registry, "status", finished)
    return execution_id, ref.artifact_id


def _tamper(supervisor: ValidationSupervisor, monkeypatch: pytest.MonkeyPatch, **overrides: object) -> None:
    """Override fields of every page after the first one returned by the store."""
    real_read = supervisor.store.read_artifact

    async def read(execution_id: str, artifact_id: str, offset: int = 0, limit: int = 8192) -> dict[str, object]:
        page = await real_read(execution_id, artifact_id, offset=offset, limit=limit)
        return {**page, **overrides} if offset else page

    monkeypatch.setattr(supervisor.store, "read_artifact", read)


_LARGE_NOTES = ("x" * 40_000,)


async def test_wait_verdict_reads_passed_verdict_over_16kib(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A passed verdict spanning several pages is returned intact."""
    supervisor, _registry, _worktree = _supervisor(tmp_path)
    verdict = _verdict(notes=_LARGE_NOTES)
    execution_id, artifact_id = await _stored(supervisor, monkeypatch, verdict_to_json(verdict))

    result = await supervisor.wait_verdict(execution_id, "handle", 5)

    assert result.status == "passed"
    assert result.notes == _LARGE_NOTES
    assert result.evidence == (artifact_id,)


async def test_wait_verdict_reads_failed_verdict_over_16kib(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed verdict spanning several pages keeps every failure."""
    supervisor, _registry, _worktree = _supervisor(tmp_path)
    failures = tuple(Failure("pytest", f"tests/test_x.py::test_{n}", "failed", "boom " * 40) for n in range(200))
    execution_id, _artifact_id = await _stored(
        supervisor, monkeypatch, verdict_to_json(_verdict(status="failed", failures=failures))
    )

    result = await supervisor.wait_verdict(execution_id, "handle", 5)

    assert result.status == "failed"
    assert result.failures == failures


@pytest.mark.parametrize("char", ["€", "🚀"])
async def test_wait_verdict_handles_multibyte_utf8_on_page_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, char: str
) -> None:
    """A multi-byte character spanning byte 16384 of the stored artifact decodes losslessly."""
    supervisor, _registry, _worktree = _supervisor(tmp_path)
    # Locate where the note starts in the canonical serialization, then pad up to the boundary.
    probe_id, probe_artifact = await _stored(supervisor, monkeypatch, verdict_to_json(_verdict(notes=("@",))))
    probe = await supervisor.store.read_artifact(probe_id, probe_artifact, limit=MAX_READ_LIMIT)
    note_start = str(probe["content"]).encode("utf-8").index(b"@")
    note = "a" * (MAX_READ_LIMIT - 1 - note_start) + char + "tail"
    execution_id, artifact_id = await _stored(supervisor, monkeypatch, verdict_to_json(_verdict(notes=(note,))))
    first_page = await supervisor.store.read_artifact(execution_id, artifact_id, limit=MAX_READ_LIMIT)
    assert first_page["next_offset"] == MAX_READ_LIMIT - 1, "the character must straddle the page boundary"

    result = await supervisor.wait_verdict(execution_id, "handle", 5)

    assert result.notes == (note,)


async def test_wait_verdict_rejects_verdict_above_ceiling(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A verdict larger than the documented ceiling raises the typed error."""
    supervisor, _registry, _worktree = _supervisor(tmp_path)
    notes = ("x" * (MAX_VERDICT_ARTIFACT_BYTES + 1),)
    execution_id, _artifact_id = await _stored(supervisor, monkeypatch, verdict_to_json(_verdict(notes=notes)))

    with pytest.raises(VerdictArtifactReadError, match="exceeds"):
        await supervisor.wait_verdict(execution_id, "handle", 5)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"sha256": "b" * 64}, "sha256 mismatch"),
        ({"size_bytes": 1}, "snapshot size changed"),
        ({"eof": False, "next_offset": 0}, "invalid cursor"),
        ({"eof": False, "next_offset": True}, "next_offset"),
    ],
)
async def test_wait_verdict_rejects_inconsistent_pages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, overrides: dict, message: str
) -> None:
    """A later page that changes the snapshot or stalls the cursor raises the typed error."""
    supervisor, _registry, _worktree = _supervisor(tmp_path)
    execution_id, _artifact_id = await _stored(supervisor, monkeypatch, verdict_to_json(_verdict(notes=_LARGE_NOTES)))
    _tamper(supervisor, monkeypatch, **overrides)

    with pytest.raises(VerdictArtifactReadError, match=message):
        await supervisor.wait_verdict(execution_id, "handle", 5)


async def test_wait_verdict_rejects_missing_artifact(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A settled handle whose artifact is gone raises the typed error."""
    supervisor, _registry, _worktree = _supervisor(tmp_path)
    execution_id, artifact_id = await _stored(supervisor, monkeypatch, verdict_to_json(_verdict()))
    next(supervisor.store.root.rglob(f"{artifact_id}.json")).unlink()

    with pytest.raises(VerdictArtifactReadError, match="Failed to read"):
        await supervisor.wait_verdict(execution_id, "handle", 5)


@pytest.mark.parametrize("payload", [{}, {"schema": None, "runners": [], "failures": []}])
async def test_wait_verdict_rejects_invalid_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, payload: dict
) -> None:
    """A readable artifact that is not a verdict raises the typed error."""
    supervisor, _registry, _worktree = _supervisor(tmp_path)
    execution_id, _artifact_id = await _stored(supervisor, monkeypatch, payload)

    with pytest.raises(VerdictArtifactReadError, match="invalid payload"):
        await supervisor.wait_verdict(execution_id, "handle", 5)


async def test_evidence_max_read_limit_preserved(tmp_path: Path) -> None:
    """MAX_READ_LIMIT stays 16384 and the agent-facing reader still rejects more."""
    store = ExecutionEvidenceStore(tmp_path / "evidence")
    execution_id = str(uuid.uuid4())
    ref = await store.put_artifact(execution_id, background_module._VerdictArtifact(payload={}))

    assert MAX_READ_LIMIT == 16384
    with pytest.raises(ValueError, match="limit must be"):
        await store.read_artifact(execution_id, ref.artifact_id, limit=MAX_READ_LIMIT + 1)
