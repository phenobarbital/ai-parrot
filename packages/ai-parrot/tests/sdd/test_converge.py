"""Exercise acceptance evidence against real Git history and isolated suite artifacts."""

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from parrot.sdd.scripts.converge import HostVerification, check_convergence, main

FEATURE = "FEAT-123"
BRANCH = "feat-FEAT-123-demo"
INDEX = "sdd/tasks/index/demo.json"
SPEC = "sdd/specs/demo.spec.md"
TASKS = ("TASK-1", "TASK-2")
DEFERRED = "test_demo.py::test_host"
COMMAND = ["pytest", "test_demo.py", "-q"]


def _digest(value: object) -> str:
    """Calculate expected fingerprints from the specified JSON encoding."""
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _git(root: Path, *args: str) -> str:
    """Run a local fixture Git command."""
    return subprocess.run(["git", *args], cwd=root, text=True, capture_output=True, check=True).stdout.strip()


def _write(root: Path, path: str, data: str) -> None:
    """Write a fixture inside the temporary repository."""
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(data, encoding="utf-8")


def _commit(root: Path, message: str) -> str:
    """Commit a test snapshot and return its full revision."""
    _git(root, "add", "--all")
    _git(root, "commit", "-m", message)
    return _git(root, "rev-parse", "HEAD")


def _setup(root: Path, *, uncovered: bool = False) -> tuple[dict[str, object], dict[str, object]]:
    """Build a feature with a criterion shared by two owners and an optional gap."""
    _git(root, "init", "-b", BRANCH)
    _git(root, "config", "user.name", "Acceptance Tests")
    _git(root, "config", "user.email", "acceptance@example.invalid")
    index = {
        "feature": "demo",
        "feature_id": FEATURE,
        "type": "feature",
        "spec": SPEC,
        "acceptance_contract": "required",
        "completed_at": None,
        "tasks": [],
    }
    criteria = [["AC1", "Both tasks support café export."], ["AC2", "The first task supports preview."]]
    if uncovered:
        criteria.append(["AC3", "An extra requirement has no owner."])
    spec = "## 5. Acceptance Criteria\n\n" + "\n".join(f"- [ ] **{key}** {text}" for key, text in criteria)
    _write(root, SPEC, spec + "\n")
    index["acceptance_contract_sha"] = _digest([{"id": key, "text": text} for key, text in criteria])
    verdicts = []
    for task, covers in zip(TASKS, (["AC1", "AC2"], ["AC1"]), strict=True):
        task_file = f"sdd/tasks/completed/{task}.md"
        code_file = f"src/{task}.py"
        index["tasks"].append({"id": task, "file": task_file, "acceptance_criteria": covers})
        _write(
            root,
            task_file,
            (
                f"## Files to Create / Modify\n\n| `{code_file}` | CREATE |\n"
                f"\n## Acceptance Criteria\n\nCovers: {', '.join(covers)}\n"
                "\n## Validation Commands\n\n- `pytest test_demo.py -q`\n"
            ),
        )
        _write(root, code_file, "# fixture implementation\n")
        verdicts.append(
            {
                "task_id": task,
                "verification": "verified",
                "files": [code_file],
                "commits": [],
                "required_checks": [],
                "runs": [],
            }
        )
    _write(root, INDEX, json.dumps(index))
    head = _commit(root, "Fixture implementation")
    for verdict in verdicts:
        verdict["commits"] = [head]
    return index, {
        "schema_version": 1,
        "feature_id": FEATURE,
        "head_sha": head,
        "index_sha": _digest(index),
        "tasks": verdicts,
    }


def _run(task: str, head: str, **facts: object) -> dict[str, object]:
    """Build a fresh task-attributed passing host run unless overridden."""
    return {
        "task_id": task,
        "head_sha": head,
        "command_sha": _digest(COMMAND),
        "source": "host",
        "outcome": "passed",
        "passed": 1,
        "failed": 0,
        "errors": 0,
        "skipped": 0,
        "check_ids": [],
        **facts,
    }


def _suite(**facts: object) -> dict[str, object]:
    """Build a kernel suite result under the exact declared argument vector."""
    return {
        "suite": "pytest",
        "tests": 1,
        "passed": 1,
        "failed": 0,
        "errors": 0,
        "skipped": 0,
        "duration_s": 0.1,
        "exit_code": 0,
        "argv": COMMAND,
        "status": "ok",
        **facts,
    }


def _record(reports: Path, task: str, head: str, **facts: object) -> None:
    """Write a test-kernel record using its persisted shape."""
    payload = {
        "feature_id": FEATURE,
        "task_id": task,
        "head_sha": head,
        "base_ref": "dev",
        "tier": "task",
        "source": "fixture",
        "recorded_at": "2026-01-01T00:00:00Z",
        "attempts": 1,
        "suites": [_suite()],
        **facts,
    }
    _write(reports, f"{FEATURE}/{task}.json", json.dumps(payload))


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("passing", "evidenced"),
        ("stale", "unevidenced"),
        ("missing", "unevidenced"),
        ("aggregate", "unevidenced"),
        ("corrupt", "unevidenced"),
        ("cached", "unevidenced"),
        ("skipped", "unevidenced"),
        ("zero", "unevidenced"),
        ("mixed", "unevidenced"),
        ("different-argv", "unevidenced"),
        ("baseline", "unevidenced"),
        ("forced", "failed"),
        ("deferred", "failed"),
        ("deferred-unconfirmed", "failed"),
        ("zero-host", "unevidenced"),
        ("host-failure", "failed"),
        ("record-failure", "failed"),
        ("missing-file", "failed"),
    ],
)
def test_evidence_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, expected: str) -> None:
    """Distinguish positive executions, warning-only absences, and independent blockers."""
    root = tmp_path / "worktree"
    root.mkdir()
    _, payload = _setup(root, uncovered=True)
    reports = tmp_path / "reports"
    monkeypatch.setenv("SDD_TEST_REPORT_DIR", str(reports))
    head = payload["head_sha"]
    first, second = payload["tasks"]
    if case == "passing":
        _record(reports, TASKS[0], head)
        second["runs"] = [_run(TASKS[1], head)]
    elif case == "stale":
        _record(reports, TASKS[0], "a" * 40)
    elif case == "aggregate":
        _record(reports, "_rerun", head, tier="feature")
    elif case == "corrupt":
        _write(reports, f"{FEATURE}/{TASKS[0]}.json", '{"broken":')
    elif case == "cached":
        _record(reports, TASKS[0], head, suites=[], cached=["test_demo.py"])
    elif case == "skipped":
        _record(reports, TASKS[0], head, suites=[_suite(passed=0, skipped=1)])
    elif case == "zero":
        _record(reports, TASKS[0], head, suites=[_suite(tests=0, passed=0)])
    elif case == "mixed":
        _record(reports, TASKS[0], head, attempts=2, suites=[_suite(), _suite(suite="old")])
    elif case == "different-argv":
        _record(reports, TASKS[0], head, suites=[_suite(argv=[*COMMAND, "--junitxml=temporary.xml"])])
    elif case in ("baseline", "record-failure"):
        baseline = [["test_demo.py::test_red", "baseline_red"]] if case == "baseline" else []
        suite = _suite(passed=0, failed=1, exit_code=1, status="failed", baseline=baseline)
        _record(reports, TASKS[0], head, attempts=2, suites=[_suite(), suite])
    elif case == "forced":
        first["verification"] = "forced"
        first["runs"] = [_run(TASKS[0], head)]
    elif case in ("deferred", "deferred-unconfirmed"):
        if case == "deferred":
            first["verification"] = "partial"
        outcome = "pending" if case == "deferred" else "passed"
        first["required_checks"] = [{"check_id": DEFERRED, "outcome": outcome}]
        first["runs"] = [_run(TASKS[0], head)]
    elif case == "zero-host":
        first["runs"] = [_run(TASKS[0], head, passed=0)]
    elif case == "host-failure":
        first["runs"] = [_run(TASKS[0], head, outcome="failed", passed=0, errors=1), _run(TASKS[0], head)]
    elif case == "missing-file":
        first["files"] = []

    report = check_convergence(FEATURE, root, HostVerification.model_validate(payload))
    assert report.exit_code == 1
    assert [(row.criterion, row.state) for row in report.rows] == [
        ("AC1", expected),
        ("AC2", expected),
        ("AC3", "uncovered"),
    ]
    assert report.rows[0].owners == list(TASKS)
    assert "café export" in " ".join(report.rows[0].reasons)
    assert report.actions[-1].obligation_key == _digest([FEATURE, "AC3", None, None])
    assert (len(report.actions) > 1) == (expected == "failed")
    if case == "corrupt":
        assert [item.code for item in report.diagnostics] == ["criterion-uncovered", "corrupt-record"]


def test_fresh_recovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A repair leaves the original failure open until matching fresh host evidence arrives."""
    monkeypatch.setenv("SDD_TEST_REPORT_DIR", str(tmp_path / "reports"))
    index, payload = _setup(tmp_path)
    old_head = payload["head_sha"]
    obligation = _digest([FEATURE, "AC1", TASKS[0], DEFERRED])
    event = {
        "event": "rechecked",
        "round": 1,
        "report_id": "1" * 64,
        "index_sha": payload["index_sha"],
        "evidence_sha": "2" * 64,
        "obligation_key": obligation,
        "criterion": "AC1",
        "original_task_id": TASKS[0],
        "check_id": DEFERRED,
        "task_ids": [TASKS[1]],
        "attempt_fingerprint": "3" * 64,
        "outcome": "failed",
        "followup_report_id": "4" * 64,
    }
    index["acceptance_rounds"] = [event]
    _write(tmp_path, INDEX, json.dumps(index))
    head = _commit(tmp_path, "Record failed original obligation")
    payload.update(head_sha=head, index_sha=_digest(index))
    first, repair = payload["tasks"]
    first["required_checks"] = [{"check_id": DEFERRED, "outcome": "pending"}]
    repair["runs"] = [_run(TASKS[1], head)]

    for run in (
        _run(TASKS[0], old_head, check_ids=[DEFERRED]),
        _run(TASKS[0], head, check_ids=[DEFERRED], source="task"),
        _run(TASKS[0], head),
    ):
        first["runs"] = [run]
        report = check_convergence(FEATURE, tmp_path, HostVerification.model_validate(payload))
        assert report.exit_code == 1
        assert {action.obligation_key for action in report.actions if action.criterion == "AC1"} == {obligation}

    failure_id = report.report_id
    first["runs"] = [_run(TASKS[0], head, check_ids=[DEFERRED])]
    recovery = check_convergence(FEATURE, tmp_path, HostVerification.model_validate(payload))
    assert recovery.exit_code == 0
    assert [row.state for row in recovery.rows] == ["evidenced", "evidenced"]
    assert recovery.report_id != failure_id
    assert json.loads((tmp_path / INDEX).read_text(encoding="utf-8"))["acceptance_rounds"] == [event]

    event["unexpected"] = True
    _write(tmp_path, INDEX, json.dumps(index))
    payload.update(head_sha=_commit(tmp_path, "Invalid event fixture"), index_sha=_digest(index))
    assert check_convergence(FEATURE, tmp_path, HostVerification.model_validate(payload)).exit_code == 2


class _Stdin:
    """Provide one payload without replacing other stream behavior globally."""

    def __init__(self, value: str) -> None:
        """Save the complete payload for the CLI."""
        self.value = value

    def read(self) -> str:
        """Return the test payload."""
        return self.value


def test_report_binding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Bind the report to local Git facts, exact evidence, and a side-effect-free replay."""
    root = tmp_path / "worktree"
    root.mkdir()
    index, payload = _setup(root)
    reports = tmp_path / "reports"
    monkeypatch.setenv("SDD_TEST_REPORT_DIR", str(reports))
    argv = ["check", "--feature", FEATURE, "--worktree", str(root), "--json"]

    def invoke(data: str, args: list[str] | None = None) -> tuple[int, str]:
        """Run one CLI invocation and collect machine-readable output."""
        monkeypatch.setattr("sys.stdin", _Stdin(data))
        code = main(args or argv)
        return code, capsys.readouterr().out

    serialized = json.dumps(payload)
    before = {name: (root / name).read_bytes() for name in (INDEX, SPEC)}
    code, report = invoke(serialized)
    assert code == 0
    assert invoke(serialized) == (code, report)
    parsed = json.loads(report)
    fingerprint = parsed.pop("report_id")
    assert fingerprint == _digest({**parsed, "policy_version": 1})
    assert parsed["mapping_sha"] == _digest({"AC1": list(TASKS), "AC2": [TASKS[0]]})
    assert not reports.exists()
    assert _git(root, "status", "--porcelain") == ""
    assert _git(root, "rev-parse", "HEAD") == payload["head_sha"]
    assert {name: (root / name).read_bytes() for name in before} == before

    for raw in (
        serialized.replace('"schema_version": 1', '"schema_version": 1, "schema_version": 1'),
        serialized.replace('"schema_version": 1', '"schema_version": true'),
        serialized.replace('"schema_version": 1', '"schema_version": NaN'),
        serialized.replace('"schema_version": 1', '"schema_version": 1e500'),
        serialized.replace("src/TASK-1.py", "../outside.py"),
        serialized.replace("src/TASK-1.py", ":(glob)**"),
        json.dumps({**payload, "tasks": [payload["tasks"][0]] * 2}),
        json.dumps({**payload, "tasks": []}),
        json.dumps({**payload, "feature_id": "FEAT-456"}),
        json.dumps({**payload, "tasks": [{**payload["tasks"][0], "verification": "partial"}, payload["tasks"][1]]}),
    ):
        code, invalid = invoke(raw)
        assert code == 2
        assert json.loads(invalid)["actions"] == []
        assert "../outside.py" not in invalid

    for field in ("head_sha", "index_sha"):
        previous = payload[field]
        code, stale = invoke(json.dumps({**payload, field: "a" * len(previous)}))
        assert code == 3
        assert json.loads(stale)["actions"] == []
    assert invoke(serialized, [*argv[:4], str(root / "src"), "--json"])[0] == 2
    code, table = invoke(serialized, argv[:-1])
    assert code == 0
    assert "AC1 | unevidenced | TASK-1, TASK-2" in table

    apply = ["apply", *argv[1:], "--base-checkout", str(root), "--report-id", fingerprint]
    assert invoke(serialized, apply)[0] == 2
    assert _git(root, "status", "--porcelain") == ""

    _record(reports, TASKS[0], payload["head_sha"])
    code, changed_evidence = invoke(serialized)
    assert code == 0
    assert json.loads(changed_evidence)["report_id"] != fingerprint

    _write(root, SPEC, (root / SPEC).read_text(encoding="utf-8").replace("café export", "file export"))
    assert invoke(serialized)[0] == 3
    payload["head_sha"] = _commit(root, "Change criterion without remapping")
    assert invoke(serialized)[0] == 3
    assert invoke(json.dumps(payload))[0] == 3

    index.pop("acceptance_contract")
    index.pop("acceptance_contract_sha")
    _write(root, INDEX, json.dumps(index))
    payload.update(head_sha=_commit(root, "Legacy feature fixture"), index_sha=_digest(index))
    payload["tasks"][0]["verification"] = "forced"
    code, advisory = invoke(json.dumps(payload))
    assert code == 0
    assert json.loads(advisory)["actions"] == []
    assert json.loads(advisory)["rows"][0]["state"] == "failed"

    escaped = tmp_path / "escaped.py"
    escaped.write_text("outside\n", encoding="utf-8")
    (root / "escape.py").symlink_to(escaped)
    payload["tasks"][0]["files"] = ["escape.py"]
    assert invoke(json.dumps(payload))[0] == 2


def _planner_suite(*nodes: tuple[str, str], scope: str = "test_demo.py", **facts: object) -> dict[str, object]:
    """Build a suite shaped like the test selection records it: agent flags, markers and report arguments."""
    failed = sum(status == "failed" for _, status in nodes)
    return _suite(
        argv=["pytest", "-q", "--tb=short", "-m", "not integration", scope, "-o", "junit_family=xunit1"],
        nodes=[list(node) for node in nodes],
        tests=len(nodes),
        passed=len(nodes) - failed,
        failed=failed,
        exit_code=int(bool(failed)),
        status="failed" if failed else "ok",
        **facts,
    )


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("ran", "evidenced"),
        ("other-file", "unevidenced"),
        ("deselected-marker", "unevidenced"),
        ("ignored", "unevidenced"),
        ("rerun", "unevidenced"),
        ("inside-failure", "failed"),
        ("inside-failure-rechecked", "evidenced"),
        ("outside-failure-rechecked", "failed"),
    ],
)
def test_planner_records(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, expected: str) -> None:
    """A recorded selection proves or blocks a declared command only when it can be attributed."""
    root = tmp_path / "worktree"
    root.mkdir()
    _, payload = _setup(root, uncovered=True)
    marker = "@pytest.mark.integration\n" if case == "deselected-marker" else ""
    _write(root, "test_demo.py", f"import pytest\n\n{marker}def test_export():\n    pass\n")
    head = _commit(root, "Add the declared test")
    payload["head_sha"] = head
    reports = tmp_path / "reports"
    monkeypatch.setenv("SDD_TEST_REPORT_DIR", str(reports))
    passing = ("test_demo.py::test_export", "passed")
    suite = _planner_suite(passing)
    if case == "other-file":
        suite = _planner_suite(("other.py::test_export", "passed"), scope="other.py")
    elif case == "ignored":
        suite["argv"] = [*suite["argv"], "--ignore=test_demo.py"]
    elif case.startswith("inside-failure"):
        suite = _planner_suite(("test_demo.py::test_export", "failed"))
    elif case == "outside-failure-rechecked":
        suite = _planner_suite(("other.py::test_export", "failed"), scope="other.py")
    for verdict in payload["tasks"]:
        _record(reports, verdict["task_id"], head, attempts=2 if case == "rerun" else 1, suites=[suite])
        if case.endswith("rechecked"):
            verdict["runs"] = [_run(verdict["task_id"], head)]

    report = check_convergence(FEATURE, root, HostVerification.model_validate(payload))

    assert [row.state for row in report.rows[:2]] == [expected, expected]
