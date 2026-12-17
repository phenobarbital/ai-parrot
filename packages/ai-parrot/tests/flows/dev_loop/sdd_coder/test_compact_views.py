"""Regression scenarios for FEAT-584; use isolated fixtures, never live providers."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from parrot.flows.dev_loop.sdd_coder.evidence import ExecutionEvidenceStore
from parrot.flows.dev_loop.models import DevelopmentOutput
from parrot.flows.dev_loop.sdd_coder.models import (
    AttemptRecord,
    CoderJob,
    CoderJobView,
    CoderPlan,
    NativePrep,
    OrphanBranch,
    PlanChunk,
    PlannedTask,
    SeatProbeResult,
    TaskResult,
)
from parrot.flows.dev_loop.sdd_coder.summary import summarize_job_seats
from parrot.flows.dev_loop.sdd_coder.views import COMPACT_VIEW_BUDGET_BYTES, project_response

EXECUTION_ID = "11111111-1111-4111-8111-111111111111"
FOREIGN_EXECUTION_ID = "22222222-2222-4222-8222-222222222222"


def _seat(label: str) -> SeatProbeResult:
    return SeatProbeResult(label=label, kind="mcp", backend="nova", available=True)


def _small_plan(*, pending: list[str], blocked: list[str]) -> CoderPlan:
    chunk = PlanChunk(
        index=0,
        tasks=[
            PlannedTask(task_id=t, task_file=f"sdd/tasks/active/{t}.md", seat_label="a", assessment_id=f"asm-{t}")
            for t in pending
        ],
    )
    return CoderPlan(
        feature_id="FEAT-584",
        feature="demo",
        feature_branch="feat-FEAT-584-demo",
        index_path="sdd/tasks/index/demo.json",
        pending=pending,
        blocked=blocked,
        chunks=[chunk],
        roster=[_seat("a"), _seat("b")],
        orphan_branches=[OrphanBranch(task_id="TASK-9999", branch="demo--TASK-9999-a1")],
        execution_id=EXECUTION_ID,
        pool_generation=3,
    )


def _job_view_with_heavy_attempts(n_tasks: int, turns_per_task: int) -> CoderJobView:
    tasks = []
    for i in range(n_tasks):
        task_id = f"TASK-{1000 + i}"
        attempt = AttemptRecord(
            attempt=1,
            seat_label="a",
            backend="nova",
            model="qwen",
            started_at="2026-09-21T00:00:00+00:00",
            ended_at="2026-09-21T00:05:00+00:00",
            duration_s=300.0,
            usage={"input_tokens": 1000, "output_tokens": 500, "cache_read_tokens": 200},
            attempt_uid=f"attempt-{i}",
            turns=turns_per_task,
            # The heavy, per-turn telemetry a compact view must drop (recoverable
            # in full from the durable snapshot artifact instead).
            turn_series=[(n, 100 + n, 50 + n) for n in range(turns_per_task)],
            budget_report={"window": 200000, "used": 12345, "detail": "x" * 200},
        )
        tasks.append(TaskResult(task_id=task_id, outcome="merged", branch=f"demo--{task_id}-a1", attempts=[attempt]))
    job = CoderJob(
        job_id="job-1",
        feature_id="FEAT-584",
        chunk_task_ids=[t.task_id for t in tasks],
        state="done",
        started_at="2026-09-21T00:00:00+00:00",
        ended_at="2026-09-21T00:05:00+00:00",
        tasks=tasks,
        execution_id=EXECUTION_ID,
    )
    return CoderJobView(**job.model_dump(), seats=summarize_job_seats([job]))


def _canonical_bytes(data: dict) -> int:
    return len(json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode("utf-8"))


async def _read_full(store: ExecutionEvidenceStore, execution_id: str, artifact_id: str) -> str:
    """Walk every page of one artifact (16 KiB reads) and reassemble its full content."""
    parts: list[str] = []
    offset = 0
    while True:
        page = await store.read_artifact(execution_id, artifact_id, offset=offset, limit=16384)
        parts.append(page["content"])
        if page["eof"]:
            return "".join(parts)
        offset = page["next_offset"]


async def test_full_default_wire_compatibility(tmp_path: Path) -> None:
    """Omitting response_mode preserves old plan/status/wait payloads and native feedback."""
    store = ExecutionEvidenceStore(tmp_path)
    plan = _small_plan(pending=["TASK-1", "TASK-2"], blocked=["TASK-3"])

    result = await project_response(plan, mode="full", execution_id=EXECUTION_ID, store=store)

    assert result == plan.model_dump(mode="json")
    # No projection metadata leaks into the unmodified full contract.
    assert "evidence_ref" not in result
    assert "required_pages_remaining" not in result
    assert "projection" not in result

    # `coder_prepare_native` never routes through response_mode at all -- confirm a
    # generic full projection still never touches/truncates a long coder_feedback.
    long_feedback = "binding lesson: " + ("do not truncate this. " * 200)
    prep = NativePrep(
        task_id="TASK-1",
        task_file="sdd/tasks/active/TASK-1.md",
        branch="demo--TASK-1-a1",
        worktree_path="/tmp/demo--TASK-1-a1",
        seat_label="h",
        coder_feedback=long_feedback,
        execution_id=EXECUTION_ID,
    )
    prep_result = await project_response(prep, mode="full", execution_id=EXECUTION_ID, store=store)
    assert prep_result["coder_feedback"] == long_feedback


async def test_mandatory_pages_and_roundtrip(tmp_path: Path) -> None:
    """Huge blocker sets stay fully recoverable and prevent dispatch before pages are read."""
    store = ExecutionEvidenceStore(tmp_path)
    full_blocked = [f"TASK-{n:05d}" for n in range(6000)]
    plan = _small_plan(pending=["TASK-1"], blocked=full_blocked)

    result = await project_response(plan, mode="compact", execution_id=EXECUTION_ID, store=store)

    # The compact view itself always respects the 16 KiB budget (spec AC4).
    assert _canonical_bytes(result) <= COMPACT_VIEW_BUDGET_BYTES

    # The inline copy was truncated -- a caller must not treat it as the whole set.
    assert len(result["blocked"]) < len(full_blocked)
    assert result["required_pages_remaining"], "an oversized blocked list must publish a mandatory page"
    page_ref = next(p for p in result["required_pages_remaining"] if p["field"] == "blocked")

    # Recovering the page reconstructs the COMPLETE, untruncated original list -- no id
    # is ever silently dropped, only paginated into its own durable artifact.
    recovered_text = await _read_full(store, EXECUTION_ID, page_ref["artifact_id"])
    assert json.loads(recovered_text)["ids"] == full_blocked

    # The plan's own full snapshot is ALSO recoverable via the same mechanism.
    full_ref = result["evidence_ref"]
    full_text = await _read_full(store, EXECUTION_ID, full_ref["artifact_id"])
    recovered_plan = json.loads(full_text)
    assert recovered_plan["blocked"] == full_blocked


async def test_compact_preserves_coder_blocker_in_durable_attempt_evidence(tmp_path: Path) -> None:
    """A retry's earlier coder response is recoverable after recreating the evidence store."""
    store = ExecutionEvidenceStore(tmp_path)
    job = _job_view_with_heavy_attempts(n_tasks=1, turns_per_task=1)
    output = DevelopmentOutput(
        files_changed=[],
        commit_shas=[],
        summary="Blocked by the read-only store contract. " * 200,
        incomplete_tasks=[job.tasks[0].task_id],
    )
    job.tasks[0].attempts[0].development_output = output
    job.tasks[0].attempts[0].error = "empty_delivery: coder reported a contract blocker"
    job.tasks[0].attempts[0].terminal = "failed"
    job.tasks[0].outcome = "failed"

    compact = await project_response(job, mode="compact", execution_id=EXECUTION_ID, store=store)

    assert "development_output" not in compact["tasks"][0]["attempts"][0]
    recovered = await _read_full(ExecutionEvidenceStore(tmp_path), EXECUTION_ID, compact["evidence_ref"]["artifact_id"])
    restored = CoderJobView.model_validate_json(recovered)
    assert restored.tasks[0].attempts[0].development_output == output


REPO_ROOT = Path(__file__).resolve().parents[6]
WORKER_PROMPTS = (".claude/agents/sdd-worker.md", ".agents/agents/sdd-worker/agent.md")


def _retry_job(n_tasks: int, *, feedback: str, briefing: str) -> CoderJobView:
    """A job whose every task came back `retry_native` with its attempt-2 reservation."""
    view = _job_view_with_heavy_attempts(n_tasks=n_tasks, turns_per_task=1)
    for task in view.tasks:
        task.outcome = "retry_native"
        task.native_retry = NativePrep(
            task_id=task.task_id,
            task_file=f"sdd/tasks/active/{task.task_id}.md",
            branch=f"demo--{task.task_id}-a2",
            worktree_path=f"/tmp/demo--{task.task_id}-a2",
            seat_label="native",
            model="opus",
            attempt_uid=f"uid-{task.task_id}",
            coder_feedback=feedback,
            experience_briefing=briefing,
            assessment_id=f"asm-{task.task_id}",
            execution_id=EXECUTION_ID,
            bg_handle=f"uid-{task.task_id}",
        )
    return view


async def test_compact_attempt_keeps_escalated_from(tmp_path: Path) -> None:
    """The escalated_from field survives the compact projection (FEAT-1040)."""
    store = ExecutionEvidenceStore(tmp_path)
    job = _job_view_with_heavy_attempts(1, turns_per_task=2)

    # Set escalated_from on the single attempt
    job.tasks[0].attempts[0].escalated_from = "native"

    compact = await project_response(job, mode="compact", execution_id=EXECUTION_ID, store=store)

    # Assert the field is preserved in the compact view
    assert compact["tasks"][0]["attempts"][0]["escalated_from"] == "native"


async def test_compact_keeps_native_retry_reservation(tmp_path: Path) -> None:
    """The reservation the orchestrator launches from survives the projection (issue:edea156035e9)."""
    store = ExecutionEvidenceStore(tmp_path)
    job = _retry_job(1, feedback="binding lesson: keep the reservation.", briefing="briefing note.")

    compact = await project_response(job, mode="compact", execution_id=EXECUTION_ID, store=store)

    full_retry = job.model_dump(mode="json")["tasks"][0]["native_retry"]
    assert compact["tasks"][0]["native_retry"] == full_retry
    assert compact["required_pages_remaining"] == []


async def test_compact_omits_native_retry_for_other_outcomes(tmp_path: Path) -> None:
    """A result without a reservation gains no key."""
    store = ExecutionEvidenceStore(tmp_path)
    job = _job_view_with_heavy_attempts(n_tasks=2, turns_per_task=1)
    assert all(task.outcome == "merged" for task in job.tasks)

    compact = await project_response(job, mode="compact", execution_id=EXECUTION_ID, store=store)

    assert all("native_retry" not in task for task in compact["tasks"])


async def test_compact_pages_oversized_native_retry_text(tmp_path: Path) -> None:
    """Oversized retry text moves to mandatory pages and is never truncated."""
    store = ExecutionEvidenceStore(tmp_path)
    feedback = "レッスン: 予約を保持せよ。 " * 400  # non-ASCII, >8 KB of UTF-8 per task
    briefing = "briefing: read the pages before dispatch."
    job = _retry_job(3, feedback=feedback, briefing=briefing)
    full_dump = job.model_dump(mode="json")

    compact = await project_response(job, mode="compact", execution_id=EXECUTION_ID, store=store)

    assert _canonical_bytes(compact) <= COMPACT_VIEW_BUDGET_BYTES
    assert compact["required_pages_remaining"], "oversized retry text must publish at least one mandatory page"
    pages_by_field = {page["field"]: page for page in compact["required_pages_remaining"]}
    for task, full_task in zip(compact["tasks"], full_dump["tasks"], strict=True):
        retry = task["native_retry"]
        full_retry = full_task["native_retry"]
        for name, full_text in full_retry.items():
            inline = retry[name]
            if name in ("coder_feedback", "validation_verdict", "experience_briefing"):
                assert inline == full_text or inline.startswith("[paged:")
                if inline != full_text:
                    field = f"tasks.{task['task_id']}.native_retry.{name}"
                    assert field in inline, "the marker must name its page"
                    page_text = await _read_full(store, EXECUTION_ID, pages_by_field[field]["artifact_id"])
                    assert json.loads(page_text)["text"] == full_text
            else:
                # Identity fields always stay inline, byte-identical to the full dump.
                assert inline == full_text


async def test_compact_native_retry_over_budget_keeps_identity_and_warns(tmp_path: Path, caplog) -> None:
    """When only identity fields are large, nothing is truncated, no useless page is made, and a warning is logged."""
    store = ExecutionEvidenceStore(tmp_path)
    job = _retry_job(60, feedback="short", briefing="short")
    full_dump = job.model_dump(mode="json")

    with caplog.at_level("WARNING", logger="parrot.flows.dev_loop.sdd_coder.views"):
        compact = await project_response(job, mode="compact", execution_id=EXECUTION_ID, store=store)

    assert compact["required_pages_remaining"] == []
    for task, full_task in zip(compact["tasks"], full_dump["tasks"], strict=True):
        assert task["native_retry"] == full_task["native_retry"]
    assert _canonical_bytes(compact) > COMPACT_VIEW_BUDGET_BYTES, "fixture must exceed the budget"
    assert any("over budget" in r.getMessage() for r in caplog.records)


async def test_compact_native_retry_covers_worker_prompt_fields(tmp_path: Path) -> None:
    """Every `native_retry.<field>` a worker prompt reads exists on the reservation it gets."""
    store = ExecutionEvidenceStore(tmp_path)
    job = _retry_job(1, feedback="feedback", briefing="briefing")

    compact = await project_response(job, mode="compact", execution_id=EXECUTION_ID, store=store)

    reservation = compact["tasks"][0]["native_retry"]
    for prompt_path in WORKER_PROMPTS:
        prompt = (REPO_ROOT / prompt_path).read_text(encoding="utf-8")
        fields = set(re.findall(r"native_retry\.(\w+)", prompt))
        assert fields, f"{prompt_path} must name at least one native_retry field"
        assert fields <= set(reservation), f"{prompt_path} reads fields missing from the compact reservation"


async def test_byte_reduction_and_foreign_artifact(tmp_path: Path) -> None:
    """Representative plan shrinks at least 50 percent; cross-execution artifact access fails."""
    store = ExecutionEvidenceStore(tmp_path)
    job = _job_view_with_heavy_attempts(n_tasks=20, turns_per_task=50)

    full_dump = job.model_dump(mode="json")
    full_bytes = _canonical_bytes(full_dump)

    result = await project_response(job, mode="compact", execution_id=EXECUTION_ID, store=store)
    compact_bytes = _canonical_bytes(result)

    assert compact_bytes <= full_bytes * 0.5, (full_bytes, compact_bytes)

    # Every task outcome/decision survives the projection -- never hidden.
    assert {t["task_id"] for t in result["tasks"]} == {t["task_id"] for t in full_dump["tasks"]}
    assert all(t["outcome"] == "merged" for t in result["tasks"])
    # The heavy per-turn telemetry is what was dropped, never the decision itself.
    for task in result["tasks"]:
        for attempt in task["attempts"]:
            assert "turn_series" not in attempt
            assert "usage" not in attempt
            assert "budget_report" not in attempt

    # Cross-execution access to the SAME artifact_id is always confined -- never found.
    full_ref = result["evidence_ref"]
    with pytest.raises(FileNotFoundError):
        await store.read_artifact(FOREIGN_EXECUTION_ID, full_ref["artifact_id"])
