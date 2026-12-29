"""Ownership, graph policy and closeout lifecycle of the acceptance contract, through public calls only.

Every input is synthetic and written under ``tmp_path``. The real feature indexes, specs and task files are
never read or changed by these tests.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from parrot.sdd.scripts.check_spec_criteria import parse_criteria
from parrot.sdd.scripts.check_task_graph import check_acceptance, check_graph
from parrot.sdd.scripts.close_task import update_index
from parrot.sdd.scripts.worktree_status import reconcile_feature

SPEC_REL = "sdd/specs/demo.spec.md"
INDEX_REL = "sdd/tasks/index/demo.json"
ACTIVE = "sdd/tasks/active"
COMPLETED = "sdd/tasks/completed"


def _spec() -> str:
    """A spec with four §5 criteria and one decoy AC9 in §4, which must never be read as a criterion."""
    bullets = "\n".join(f"- [ ] **AC{n}** Observable statement {n} for the demo." for n in range(1, 5))
    return (
        "# Demo feature\n\n## 4. Test Specification\n\n- [ ] **AC9** outside section five\n\n"
        f"## 5. Acceptance Criteria\n\n{bullets}\n\n## 6. Codebase Contract\n\nNothing here.\n"
    )


def _task_md(tid: str, covers: str | None) -> str:
    """A task file with one Files to Create / Modify row and an optional single Covers line."""
    lines = [
        f"# {tid}: demo",
        "",
        "## Files to Create / Modify",
        "",
        "| File | Action |",
        "|---|---|",
        f"| `pkg/{tid.lower()}.py` | CREATE |",
        "",
        "## Acceptance Criteria",
        "",
    ]
    if covers is not None:
        lines += [f"Covers: {covers}", ""]
    return "\n".join(lines)


def _entry(tid: str, criteria: list[str] | None = None, depends_on: list[str] | None = None) -> dict[str, Any]:
    """One index task entry; ``criteria`` is omitted entirely for legacy-shaped entries."""
    entry: dict[str, Any] = {
        "id": tid,
        "feature_id": "FEAT-1093",
        "feature": "demo",
        "status": "pending",
        "depends_on": list(depends_on or []),
        "file": f"{ACTIVE}/{tid}-demo.md",
    }
    if criteria is not None:
        entry["acceptance_criteria"] = list(criteria)
    return entry


def _trio() -> list[dict[str, Any]]:
    """Three tasks that cover AC1-AC4 once each, with AC2 shared between TASK-1 and TASK-2."""
    return [_entry("TASK-1", ["AC1", "AC2"]), _entry("TASK-2", ["AC2", "AC3"]), _entry("TASK-3", ["AC4"])]


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _setup(
    root: Path,
    entries: list[dict[str, Any]],
    *,
    covers: dict[str, str | None] | None = None,
    spec_text: str | None = None,
    contract: bool = True,
    feature_type: str = "feature",
    index_rel: str = INDEX_REL,
) -> Path:
    """Write the spec, every task file and the index. Covers defaults to each entry's own criteria."""
    spec_text = _spec() if spec_text is None else spec_text
    _write(root / SPEC_REL, spec_text)
    for entry in entries:
        tid = entry["id"]
        default = ", ".join(entry["acceptance_criteria"]) if "acceptance_criteria" in entry else None
        _write(root / ACTIVE / f"{tid}-demo.md", _task_md(tid, (covers or {}).get(tid, default)))
    data: dict[str, Any] = {
        "feature": "demo",
        "feature_id": "FEAT-1093",
        "spec": SPEC_REL,
        "type": feature_type,
        "base_branch": "dev",
        "created_at": "2026-01-01T00:00:00+00:00",
        "completed_at": None,
        "parallel_semantics": "exclusive",
        "owner_note": "keep-me",
        "tasks": entries,
    }
    if contract:
        data["acceptance_contract"] = "required"
        data["acceptance_contract_sha"] = parse_criteria(spec_text).digest
    index = root / index_rel
    _write(index, json.dumps(data, indent=2) + "\n")
    return index


def _close(root: Path, index: Path, tid: str, now: str) -> None:
    """Close one required task as ``close_task`` does: update the index, then move its task file to completed/."""
    update_index(index, tid, "verified", f"{COMPLETED}/{tid}-demo.md", now)
    source = root / ACTIVE / f"{tid}-demo.md"
    if source.exists():
        target = root / COMPLETED / f"{tid}-demo.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        source.rename(target)


def _edit(index: Path, change: Any) -> None:
    """Apply one in-place mutation to the index JSON, keeping every other key."""
    data = json.loads(index.read_text(encoding="utf-8"))
    change(data)
    index.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _snapshot(root: Path) -> dict[str, bytes]:
    """Every file under ``root`` with its exact bytes."""
    return {str(path.relative_to(root)): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


def _keys(findings: list[Any]) -> list[tuple[str, str, tuple[str, ...]]]:
    """Level, code and tasks of each finding, sorted, so expectations compare as multisets."""
    return sorted((f.level, f.code, tuple(f.tasks)) for f in findings)


def _line_of(text: str, needle: str) -> int:
    """1-based physical line of the first line containing ``needle``."""
    return next(index for index, line in enumerate(text.split("\n"), start=1) if needle in line)


def _cases() -> list[dict[str, Any]]:
    """Required-policy mapping cases. Each changes exactly one input from the valid many-to-many base."""
    duplicate_criterion = _trio()
    duplicate_criterion[0]["acceptance_criteria"] = ["AC1", "AC1", "AC2"]

    duplicate_task = _trio() + [_entry("TASK-2", ["AC2", "AC3"])]

    missing_owner = _trio()
    missing_owner[1]["acceptance_criteria"] = ["AC2"]

    no_criterion = _trio()
    no_criterion[2]["acceptance_criteria"] = []

    unknown_reference = _trio()
    unknown_reference[2]["acceptance_criteria"] = ["AC4", "AC9"]

    drift = _trio()

    escaping_task = _trio()
    escaping_task[1]["file"] = "../outside/TASK-2.md"

    return [
        {
            "name": "many_to_many",
            "entries": _trio(),
            "expected": [],
            "owners": {"AC1": ["TASK-1"], "AC2": ["TASK-1", "TASK-2"], "AC3": ["TASK-2"], "AC4": ["TASK-3"]},
        },
        {
            "name": "duplicate_criterion_in_task",
            "entries": duplicate_criterion,
            "covers": {"TASK-1": "AC1, AC1, AC2"},
            "expected": [("error", "criterion-duplicate-id", ("TASK-1",))] * 2,
            "fragments": ["remove the repeated reference to AC1"],
        },
        {
            "name": "duplicate_task_entry",
            "entries": duplicate_task,
            "expected": [("error", "criteria-mismatch", ("TASK-2",)), ("error", "criterion-uncovered", ())],
            "fragments": ["Remove the repeated index entry for TASK-2"],
        },
        {
            "name": "missing_owner",
            "entries": missing_owner,
            "covers": {"TASK-2": "AC2"},
            "expected": [("error", "criterion-uncovered", ())],
            "fragments": [f"AC3 at spec line {_line_of(_spec(), '**AC3**')} has no covering task"],
        },
        {
            "name": "task_without_criterion",
            "entries": no_criterion,
            "covers": {"TASK-3": "AC4"},
            "expected": [
                ("error", "task-without-criterion", ("TASK-3",)),
                ("error", "criteria-mismatch", ("TASK-3",)),
                ("error", "criterion-uncovered", ()),
            ],
            "fragments": ["list at least one §5 criterion"],
        },
        {
            "name": "unknown_reference",
            "entries": unknown_reference,
            "covers": {"TASK-3": "AC4, AC9"},
            "expected": [("error", "criterion-unknown", ("TASK-3",))] * 2,
            "fragments": ["AC9 is absent from §5"],
        },
        {
            "name": "covers_drifts_from_index",
            "entries": drift,
            "covers": {"TASK-1": "AC1"},
            "index_edit": lambda d: d["tasks"][0].update(acceptance_criteria=["AC1", "AC2"]),
            "expected": [("error", "criteria-mismatch", ("TASK-1",))],
            "fragments": [f"line {_line_of(_task_md('TASK-1', 'AC1'), 'Covers:')}"],
        },
        {
            "name": "stale_digest",
            "entries": _trio(),
            "index_edit": lambda d: d.update(acceptance_contract_sha="0" * 64),
            "expected": [("error", "criteria-stale", ())],
            "fragments": ["Spec §5 changed"],
            "stale": True,
        },
        {
            "name": "malformed_digest",
            "entries": _trio(),
            "index_edit": lambda d: d.update(acceptance_contract_sha="NOT-A-DIGEST"),
            "expected": [("error", "criteria-mismatch", ())],
            "fragments": ["reviewed §5 digest"],
        },
        {
            "name": "missing_digest",
            "entries": _trio(),
            "index_edit": lambda d: d.pop("acceptance_contract_sha"),
            "expected": [("error", "criteria-mismatch", ())],
            "fragments": ["reviewed §5 digest"],
        },
        {
            "name": "unsupported_policy",
            "entries": _trio(),
            "index_edit": lambda d: d.update(acceptance_contract="optional"),
            "expected": [("error", "criteria-mismatch", ())],
            "fragments": ['Unsupported acceptance_contract. Use "required".'],
            "policy": "invalid",
        },
        {
            "name": "escaping_task_path",
            "entries": escaping_task,
            "expected": [("error", "criteria-mismatch", ("TASK-2",)), ("error", "criterion-uncovered", ())],
            "fragments": ["must identify a readable UTF-8 task inside the worktree"],
        },
        {
            "name": "escaping_spec_path",
            "entries": _trio(),
            "index_edit": lambda d: d.update(spec="../secret/spec.md"),
            "expected": [("error", "criteria-mismatch", ())],
            "fragments": ["must identify a readable UTF-8 file inside the worktree"],
            "policy": "required",
        },
    ]


def _legacy_cases() -> list[dict[str, Any]]:
    """Legacy-policy cases: acceptance findings are warnings and the reverse map is only inverted for display."""
    full_map = {"AC1": ["TASK-1"], "AC2": ["TASK-1", "TASK-2"], "AC3": ["TASK-2"], "AC4": ["TASK-3"]}
    return [
        {
            "name": "legacy_map_inverts",
            "map": full_map,
            "expected": [],
            "owners": full_map,
        },
        {
            "name": "legacy_unmappable_key_warns_once",
            "map": {**full_map, "AC9": ["TASK-1"]},
            "expected": [("warning", "criteria-mismatch", ())],
        },
        {
            "name": "legacy_uncovered_warns",
            "map": {"AC1": ["TASK-1"], "AC2": ["TASK-1", "TASK-2"], "AC3": ["TASK-2"]},
            "expected": [("warning", "criterion-uncovered", ())],
            "fragments": [f"AC4 at spec line {_line_of(_spec(), '**AC4**')} has no covering task"],
        },
    ]


@pytest.mark.parametrize("case", _cases(), ids=lambda c: c["name"])
def test_mapping_matrix_required(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: dict[str, Any]) -> None:
    """Required mapping: exact codes, owning tasks, severity and source lines; graph reads leave files unchanged."""
    monkeypatch.chdir(tmp_path)
    index = _setup(tmp_path, case["entries"], covers=case.get("covers"))
    if "index_edit" in case:
        _edit(index, case["index_edit"])
    before = _snapshot(tmp_path)

    report = check_acceptance(index, tmp_path)
    graph = check_graph(index, tmp_path)

    assert _snapshot(tmp_path) == before, case["name"]
    assert _keys(report.findings) == sorted(case["expected"]), case["name"]
    assert report.policy == case.get("policy", "required"), case["name"]
    for finding in report.findings:
        assert finding.level == "error", case["name"]
        assert finding in graph.findings, f"{case['name']}: graph must carry every acceptance finding"
    messages = " ".join(f.message for f in report.findings)
    for fragment in case.get("fragments", []):
        assert fragment in messages, f"{case['name']}: missing {fragment!r} in {messages!r}"
    if "owners" in case:
        assert report.owners == case["owners"], case["name"]
    if case.get("stale"):
        assert report.stale is True and report.invalid is False, case["name"]
    elif case["expected"] and case.get("policy", "required") == "required":
        assert report.invalid is (case["expected"] != [("error", "criterion-uncovered", ())]), case["name"]


@pytest.mark.parametrize("case", _legacy_cases(), ids=lambda c: c["name"])
def test_mapping_matrix_legacy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: dict[str, Any]) -> None:
    """Legacy mapping only warns, never repairs, and never claims required-policy errors."""
    monkeypatch.chdir(tmp_path)
    index = _setup(tmp_path, [_entry("TASK-1"), _entry("TASK-2"), _entry("TASK-3")], contract=False)
    _edit(index, lambda d: d.update(acceptance_coverage=case["map"]))
    before = _snapshot(tmp_path)

    report = check_acceptance(index, tmp_path)
    graph = check_graph(index, tmp_path)

    assert _snapshot(tmp_path) == before, "legacy checks must not migrate or repair the index"
    assert report.policy == "legacy", case["name"]
    assert _keys(report.findings) == sorted(case["expected"]), case["name"]
    assert all(f.level == "warning" for f in report.findings), case["name"]
    assert all(f in graph.findings for f in report.findings), case["name"]
    assert not any(f.level == "error" and f.code.startswith("criterion") for f in graph.findings), case["name"]
    if "owners" in case:
        assert report.owners == case["owners"], case["name"]
    for fragment in case.get("fragments", []):
        assert fragment in " ".join(f.message for f in report.findings), case["name"]


def test_last_task_stamp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Required last task stays ready and open. Existing timestamp, legacy, brief and hotfix behavior survive reruns."""
    monkeypatch.chdir(tmp_path)
    entries = _trio()
    entries[2]["depends_on"] = ["TASK-1", "TASK-2"]
    index = _setup(tmp_path, entries)
    mapping_before = check_acceptance(index, tmp_path).findings
    assert mapping_before == []

    _close(tmp_path, index, "TASK-1", "2026-05-01T09:00:00+00:00")
    _close(tmp_path, index, "TASK-2", "2026-05-01T09:30:00+00:00")
    data = json.loads(index.read_text(encoding="utf-8"))
    assert data.get("completed_at") is None, "a required feature must not be stamped before the last task"

    _close(tmp_path, index, "TASK-3", "2026-05-01T10:00:00+00:00")
    data = json.loads(index.read_text(encoding="utf-8"))
    last = next(t for t in data["tasks"] if t["id"] == "TASK-3")
    assert all(t["status"] == "done" for t in data["tasks"])
    assert last["completed_at"] == "2026-05-01T10:00:00+00:00"
    assert last["verification"] == "verified"
    assert last["file"] == f"{COMPLETED}/TASK-3-demo.md"
    assert data.get("completed_at") is None, "the last required task leaves feature completion to the host"
    assert data["owner_note"] == "keep-me"
    ready = reconcile_feature(data, None)
    assert ready.dev_closed is False, "all tasks done but no host stamp: ready, not closed"
    assert all(t.status == "done" for t in ready.tasks)
    assert check_acceptance(index, tmp_path).findings == [], "closeout must not change the mapping"

    settled = index.read_bytes()
    _close(tmp_path, index, "TASK-3", "2026-05-02T08:00:00+00:00")
    assert index.read_bytes() == settled, "a rerun on a closed required task is idempotent"

    data = json.loads(index.read_text(encoding="utf-8"))
    data["completed_at"] = "2026-05-02T07:00:00+00:00"
    index.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    _close(tmp_path, index, "TASK-3", "2026-05-03T07:00:00+00:00")
    stamped = json.loads(index.read_text(encoding="utf-8"))
    assert stamped["completed_at"] == "2026-05-02T07:00:00+00:00", "the host stamp is written once and kept"
    assert next(t for t in stamped["tasks"] if t["id"] == "TASK-3")["completed_at"] == "2026-05-01T10:00:00+00:00"
    assert reconcile_feature(stamped, None).dev_closed is True

    legacy = _setup(tmp_path / "legacy", [_entry("TASK-1")], contract=False, index_rel="sdd/tasks/index/legacy.json")
    update_index(legacy, "TASK-1", "verified", f"{COMPLETED}/TASK-1-demo.md", "2026-05-01T11:00:00+00:00")
    update_index(legacy, "TASK-1", "verified", f"{COMPLETED}/TASK-1-demo.md", "2026-05-09T11:00:00+00:00")
    legacy_data = json.loads(legacy.read_text(encoding="utf-8"))
    assert legacy_data["completed_at"] == "2026-05-01T11:00:00+00:00", "legacy stamp survives reruns"
    assert reconcile_feature(legacy_data, None).dev_closed is True

    brief = _setup(
        tmp_path / "brief",
        [_entry("HOTFIX-DEMO-1")],
        contract=False,
        feature_type="brief",
        index_rel="sdd/briefs/demo.index.json",
    )
    update_index(brief, "HOTFIX-DEMO-1", "verified", "sdd/briefs/demo.md", "2026-05-01T12:00:00+00:00")
    update_index(brief, "HOTFIX-DEMO-1", "verified", "sdd/briefs/demo.md", "2026-05-09T12:00:00+00:00")
    brief_data = json.loads(brief.read_text(encoding="utf-8"))
    assert brief_data["completed_at"] == "2026-05-01T12:00:00+00:00", "brief stamp survives reruns"

    hotfix = _setup(
        tmp_path / "hotfix",
        [_entry("HOTFIX-DEMO-2")],
        contract=False,
        feature_type="hotfix",
        index_rel="sdd/tasks/index/hotfix.json",
    )
    update_index(hotfix, "HOTFIX-DEMO-2", "verified", "sdd/tasks/completed/h.md", "2026-05-01T13:00:00+00:00")
    update_index(hotfix, "HOTFIX-DEMO-2", "verified", "sdd/tasks/completed/h.md", "2026-05-09T13:00:00+00:00")
    hotfix_data = json.loads(hotfix.read_text(encoding="utf-8"))
    assert hotfix_data["completed_at"] == "2026-05-01T13:00:00+00:00", "hotfix stamp survives reruns"


def test_graph_read_is_read_only_and_keeps_dependency_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A malformed task cannot erase an independent dependency error, and no graph read writes any file."""
    monkeypatch.chdir(tmp_path)
    entries = _trio()
    entries[1]["depends_on"] = ["TASK-9"]
    index = _setup(tmp_path, entries, covers={"TASK-1": None})
    before = _snapshot(tmp_path)

    graph = check_graph(index, tmp_path)
    report = check_acceptance(index, tmp_path)

    assert _snapshot(tmp_path) == before, "a graph read must leave every file byte-identical"
    assert any(
        f.level == "error" and f.code == "unknown-dependency" and f.tasks == ["TASK-2", "TASK-9"]
        for f in graph.findings
    ), "the malformed TASK-1 must not hide the unknown dependency on TASK-9"
    assert any(f.code == "criteria-mismatch" and f.tasks == ["TASK-1"] for f in graph.findings)
    assert any(f.code == "criteria-mismatch" and f.tasks == ["TASK-1"] for f in report.findings)
    assert graph.errors
