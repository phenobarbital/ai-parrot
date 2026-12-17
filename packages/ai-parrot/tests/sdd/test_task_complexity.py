"""Unit tests for ``parrot sdd task complexity`` (FEAT-1040, spec §2 Planning G3 / AC7-AC8).

``collect_complexity`` is patched at its source module: ``assess_index`` imports it inside the
function, so the lookup happens at call time against ``complexity_collectors``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pytest

from parrot.flows.dev_loop.sdd_coder.complexity_models import (
    ComplexityContract,
    ComplexityEvidence,
    ComplexityTarget,
    MetricEvidence,
)
from parrot.sdd.scripts.task_complexity import main

_COLLECT = "parrot.flows.dev_loop.sdd_coder.complexity_collectors.collect_complexity"


def _evidence(task_id: str, blast_details: Optional[List[Dict[str, Any]]] = None) -> ComplexityEvidence:
    """Minimal ok evidence: every scored metric measured, zero points."""
    metrics = {
        name: MetricEvidence(state="ok", value=0, reason="fixture", source="fixture")
        for name in ("cyclomatic_max", "blast_symbols", "weighted_files", "modules", "acceptance_criteria")
    }
    return ComplexityEvidence(
        task_id=task_id,
        contract=ComplexityContract(targets=(ComplexityTarget(path="x.py", action="MODIFY"),)),
        metrics=metrics,
        head_sha="0" * 40,
        task_sha256="0" * 64,
        index_sha256="0" * 64,
        policy_sha256="0" * 64,
        target_hashes={"x.py": "0" * 64},
        wiki_evidence_hashes={},
        collector_versions={},
        details={"blast_details": blast_details or [], "undeclared_modify_paths": []},
    )


def _task_md(task_id: str) -> str:
    return (
        f"# {task_id}: Demo\n\n"
        "## Complexity Contract\n\n"
        "```json\n"
        '{"schema_version": 1, "targets": [{"path": "x.py", "action": "MODIFY"}]}\n'
        "```\n"
    )


def _seed(root: Path, tasks: List[Tuple[str, str]]) -> Path:
    """Write a per-spec index plus one task file per (id, status); return the index path."""
    entries = []
    for task_id, status in tasks:
        slug = task_id.lower()
        rel = f"sdd/tasks/active/{slug}.md"
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_task_md(task_id), encoding="utf-8")
        entries.append({"id": task_id, "status": status, "file": rel})
    index = root / "sdd/tasks/index/demo.json"
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_text(json.dumps({"feature": "demo", "tasks": entries}), encoding="utf-8")
    return index


def _fake_collect(evidence_by_task: Dict[str, ComplexityEvidence], errors: Optional[Dict[str, Exception]] = None):
    async def _collect(worktree: Path, task_file: Path, index_path: Path, policy: Any) -> ComplexityEvidence:
        task_id = task_file.stem.upper()
        if errors and task_id in errors:
            raise errors[task_id]
        return evidence_by_task[task_id]

    return _collect


def test_report_share_and_threshold_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two pending tasks, one complex: 50% strong share, advisory warning, exit 0 (AC7/AC8)."""
    index = _seed(tmp_path, [("TASK-001", "pending"), ("TASK-002", "pending")])
    complex_evidence = _evidence(
        "TASK-002",
        blast_details=[{"symbol": "sym:x.py#hot", "impacted_count": 31, "file_count": 4, "truncated": False}],
    )
    complex_evidence.metrics["blast_symbols"] = MetricEvidence(
        state="ok", value=31, reason="over the hard limit", source="fixture"
    )
    monkeypatch.setattr(
        "parrot.flows.dev_loop.sdd_coder.complexity_collectors.collect_complexity",
        _fake_collect({"TASK-001": _evidence("TASK-001"), "TASK-002": complex_evidence}),
    )

    assert main([str(index), "--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "TASK-001: standard" in out
    assert "TASK-002: complex" in out
    assert "strong: 1/2 (50.0%)" in out
    assert "⚠️  strong share 50.0% exceeds 40%" in out
    assert "hard_limit_blast_symbols" in out
    assert "sym:x.py#hot" in out


def test_report_unmeasured_task_does_not_abort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A missing MODIFY target is unmeasured and left out of the share; the report still exits 0 (AC8)."""
    index = _seed(tmp_path, [("TASK-001", "pending"), ("TASK-002", "pending")])
    monkeypatch.setattr(
        "parrot.flows.dev_loop.sdd_coder.complexity_collectors.collect_complexity",
        _fake_collect(
            {"TASK-001": _evidence("TASK-001")},
            errors={"TASK-002": ValueError("MODIFY target does not exist on disk: x.py")},
        ),
    )

    assert main([str(index), "--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "TASK-002: unmeasured (MODIFY target does not exist on disk: x.py)" in out
    assert "strong: 0/1 (0.0%)" in out
    assert "⚠️" not in out


def test_report_rejects_path_outside_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An index or a task `file` resolving outside root exits 2 (trust boundary)."""
    outside = tmp_path / "outside"
    outside.mkdir()
    index = _seed(outside, [("TASK-001", "pending")])
    root = tmp_path / "root"
    root.mkdir()

    async def _unreachable(*args: Any) -> ComplexityEvidence:  # pragma: no cover - must never run
        raise AssertionError("collect_complexity must not run for an outside path")

    monkeypatch.setattr(
        "parrot.flows.dev_loop.sdd_coder.complexity_collectors.collect_complexity", _unreachable
    )
    # the index itself is outside root
    assert main([str(index), "--root", str(root)]) == 2

    # the index is inside root but its task file escapes it
    inside_index = _seed(root, [("TASK-001", "pending")])
    data = json.loads(inside_index.read_text(encoding="utf-8"))
    data["tasks"][0]["file"] = "../../outside/sdd/tasks/active/task-001.md"
    inside_index.write_text(json.dumps(data), encoding="utf-8")
    assert main([str(inside_index), "--root", str(root)]) == 2


def test_report_json_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """--json emits the machine-readable report (AC7)."""
    index = _seed(tmp_path, [("TASK-001", "pending")])
    monkeypatch.setattr(
        "parrot.flows.dev_loop.sdd_coder.complexity_collectors.collect_complexity",
        _fake_collect({"TASK-001": _evidence("TASK-001")}),
    )

    assert main([str(index), "--root", str(tmp_path), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["strong"] == 0 and report["measured"] == 1 and report["strong_pct"] == 0.0
    row = report["tasks"][0]
    assert row["id"] == "TASK-001" and row["classification"] == "standard" and row["points"] == 0
    assert row["reason_codes"] == ["score_below_threshold"]
    assert row["high_impact"] == [] and row["undeclared_modify_paths"] == [] and row["error"] is None
