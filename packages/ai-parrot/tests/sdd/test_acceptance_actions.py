"""Fault injection around durable writes verifies idempotence beyond a single clean call."""

import fcntl
import json
import subprocess
from pathlib import Path

import pytest

import parrot
from parrot.sdd.scripts import acceptance_actions
from parrot.sdd.scripts.acceptance_actions import RemediationRequest, apply_remediation
from parrot.sdd.scripts.converge import ConvergenceReport, HostVerification, _digest, check_convergence, main

FEATURE = "FEAT-123"
BRANCH = "feat-FEAT-123-demo"
INDEX = "sdd/tasks/index/demo.json"
SPEC = "sdd/specs/demo.spec.md"
LEDGER = "sdd/tasks/.id_ledger.json"
COMMAND = ["pytest", "test_demo.py", "-q"]
JOURNAL = ".git/parrot-acceptance/FEAT-123.json"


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


class _Feature:
    """A base checkout with a private bare remote and a linked feature worktree."""

    def __init__(self, tmp: Path, monkeypatch: pytest.MonkeyPatch, *, completed: str | None = None) -> None:
        """Create a feature whose AC1 has a verified owner and whose AC2 has none."""
        tmp.mkdir(exist_ok=True)
        monkeypatch.setenv("SDD_TEST_REPORT_DIR", str(tmp / "reports"))
        monkeypatch.setenv("PYTHONPATH", str(Path(parrot.__file__).resolve().parents[1]))
        remote, self.base, self.root = tmp / "remote.git", tmp / "base", tmp / "wt"
        _git(tmp, "init", "--bare", "-b", "dev", str(remote))
        _git(tmp, "clone", str(remote), str(self.base))
        _git(self.base, "config", "user.name", "Acceptance Tests")
        _git(self.base, "config", "user.email", "acceptance@example.invalid")
        _git(self.base, "checkout", "-b", "dev")
        criteria = [["AC1", "The export works."], ["AC2", "The preview works."]]
        spec = "## 5. Acceptance Criteria\n\n" + "\n".join(f"- [ ] **{key}** {text}" for key, text in criteria)
        _write(self.base, SPEC, spec + "\n\nModules: `src/preview.py`, `test_demo.py`\n")
        index = {
            "feature": "demo",
            "feature_id": FEATURE,
            "type": "feature",
            "base_branch": "dev",
            "spec": SPEC,
            "parallel_semantics": "exclusive",
            "acceptance_contract": "required",
            "acceptance_contract_sha": _digest([{"id": key, "text": text} for key, text in criteria]),
            "completed_at": completed,
            "tasks": [
                {
                    "id": "TASK-1",
                    "file": "sdd/tasks/completed/TASK-1.md",
                    "status": "done",
                    "depends_on": [],
                    "acceptance_criteria": ["AC1"],
                }
            ],
        }
        _write(self.base, INDEX, json.dumps(index))
        _write(self.base, "sdd/tasks/completed/TASK-1.md", self.markdown("AC1", "src/export.py"))
        _write(self.base, "src/export.py", "# export\n")
        _write(self.base, "test_demo.py", "def test_demo():\n    pass\n")
        _write(
            self.base,
            LEDGER,
            json.dumps({"next_task_id": 10, "next_feature_id": 200, "updated_by": "x", "updated_at": "x"}),
        )
        self.fixture = self.implementation = _commit(self.base, "Feature fixture")
        _git(self.base, "push", "-u", "origin", "dev")
        _git(self.base, "worktree", "add", "-b", BRANCH, str(self.root))

    @staticmethod
    def markdown(criterion: str, code: str) -> str:
        """Render a complete task blueprint."""
        return (
            f"# TASK-<NNN>: Fixture\n\n## Files to Create / Modify\n\n| `{code}` | CREATE |\n"
            "\n## Implementation Blueprint\n\nWrite the module.\n"
            f"\n## Acceptance Criteria\n\nCovers: {criterion}\n"
            "\n## Validation Commands\n\n- `pytest test_demo.py -q`\n"
        )

    def index(self) -> dict[str, object]:
        """Read the feature index."""
        return json.loads((self.root / INDEX).read_text(encoding="utf-8"))

    def verification(self, *, failed: tuple[str, ...] = ()) -> dict[str, object]:
        """Build host verdicts: done tasks are verified with a passing run unless listed as failed."""
        head = _git(self.root, "rev-parse", "HEAD")
        index = self.index()
        tasks = []
        for entry in index["tasks"]:
            task_id = entry["id"]
            closed = entry["status"] == "done"
            run = {
                "task_id": task_id,
                "head_sha": head,
                "command_sha": _digest(COMMAND),
                "source": "host",
                "outcome": "failed" if task_id in failed else "passed",
                "passed": 0 if task_id in failed else 1,
                "failed": 1 if task_id in failed else 0,
                "errors": 0,
                "skipped": 0,
                "check_ids": [],
            }
            files = ["src/export.py"] if task_id == "TASK-1" else ["src/preview.py"]
            tasks.append(
                {
                    "task_id": task_id,
                    "verification": "verified" if closed else "missing",
                    "files": files if closed else [],
                    "commits": [self.fixture if task_id == "TASK-1" else self.implementation] if closed else [],
                    "required_checks": [],
                    "runs": [run] if closed else [],
                }
            )
        return {
            "schema_version": 1,
            "feature_id": FEATURE,
            "head_sha": head,
            "index_sha": _digest(index),
            "tasks": tasks,
        }

    def check(self, payload: dict[str, object]) -> ConvergenceReport:
        """Run the read-only check."""
        return check_convergence(FEATURE, self.root, HostVerification.model_validate(payload))

    def request(self, payload: dict[str, object], *, packets: bool = True, **packet: object) -> dict[str, object]:
        """Attach a packet for every proposed obligation."""
        items = [
            {
                "obligation_key": action.obligation_key,
                "title": f"Repair {action.criterion}",
                "task_markdown": self.markdown(action.criterion, "src/preview.py"),
                "depends_on": [],
                **packet,
            }
            for action in self.check(payload).actions
        ]
        return {"verification": payload, "packets": items if packets else []}

    def apply(self, request: dict[str, object], report_id: str | None = None) -> dict[str, object]:
        """Apply against the current report unless a report ID is supplied."""
        model = RemediationRequest.model_validate(request)
        report_id = report_id or self.check(request["verification"]).report_id
        return apply_remediation(self.root, self.base, model, report_id)

    def step(self, *, failed: tuple[str, ...] = ()) -> dict[str, object]:
        """Check and apply with fresh verdicts."""
        return self.apply(self.request(self.verification(failed=failed)))

    def implement(self) -> None:
        """Close every open task with its implementation."""
        index = self.index()
        _write(self.root, "src/preview.py", f"# preview {len(index['tasks'])}\n")
        for entry in index["tasks"]:
            entry["status"] = "done"
        _write(self.root, INDEX, json.dumps(index))
        self.implementation = _commit(self.root, "Implement")

    def next_task_id(self) -> int:
        """Read the allocator state on the private remote."""
        return json.loads(_git(self.base, "show", f"origin/dev:{LEDGER}"))["next_task_id"]

    def snapshot(self) -> tuple[str, str, str]:
        """Capture feature HEAD, tracked and untracked state, and the index bytes."""
        return (
            _git(self.root, "rev-parse", "HEAD"),
            _git(self.root, "status", "--porcelain"),
            (self.root / INDEX).read_text(encoding="utf-8"),
        )


class _Stdin:
    """Provide one payload to the CLI."""

    def __init__(self, value: str) -> None:
        """Save the payload."""
        self.value = value

    def read(self) -> str:
        """Return the payload."""
        return self.value


@pytest.mark.parametrize(
    "declared",
    ["sdd/standing", "sdd/standing/INDEX.md", "sdd/standing/notes/x.md", "alias_in.md", "sdd/standing/alias_out.py"],
)
def test_standing_task_packet_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, declared: str) -> None:
    """A standing path is refused by its written or resolved name, even when the spec approves it."""
    feature = _Feature(tmp_path, monkeypatch)
    if declared != "sdd/standing":
        _write(feature.root, "sdd/standing/INDEX.md", "# standing\n")
        (feature.root / "alias_in.md").symlink_to("sdd/standing/INDEX.md")
        (feature.root / "sdd/standing/alias_out.py").symlink_to("../../src/preview.py")
    with (feature.root / SPEC).open("a", encoding="utf-8") as handle:
        handle.write(f"\nAlso: `{declared}`\n")
    _commit(feature.root, "Standing fixtures")
    payload = feature.verification()
    request = feature.request(payload, task_markdown=feature.markdown("AC2", declared))
    clean = feature.snapshot()

    result = feature.apply(request)

    assert result["exit_code"] == 2, result
    assert "protected path" in result["message"]
    assert feature.snapshot() == clean
    assert feature.next_task_id() == 10
    assert not (feature.base / JOURNAL).exists()


def test_assignment_replay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Refusals have no effect. One publication allocates one ID and replay or pending work allocates none."""
    feature = _Feature(tmp_path, monkeypatch)
    payload = feature.verification()
    report = feature.check(payload)
    assert report.exit_code == 1
    request = feature.request(payload)
    clean = feature.snapshot()

    assert feature.apply(request, "a" * 64)["exit_code"] == 3
    assert feature.apply(feature.request(payload, packets=False))["missing"]
    unsupported = feature.request(payload, task_markdown=feature.markdown("AC2", "src/unknown.py"))
    assert feature.apply(unsupported)["disposition"] == "paused"
    command = feature.markdown("AC2", "src/preview.py").replace("pytest test_demo.py -q", "make everything")
    assert feature.apply(feature.request(payload, task_markdown=command))["disposition"] == "paused"
    for unsafe in ("../outside.py", ".claude/settings.json", "sdd/ledger/issues.jsonl"):
        markdown = feature.markdown("AC2", unsafe)
        assert feature.apply(feature.request(payload, task_markdown=markdown))["exit_code"] == 2
    extra = feature.request(payload)
    extra["packets"].append({**extra["packets"][0], "obligation_key": "b" * 64})
    assert feature.apply(extra)["exit_code"] == 2
    cyclic = feature.request(payload, depends_on=["TASK-77"])
    assert feature.apply(cyclic)["exit_code"] == 2
    lock = feature.base / ".git/parrot-acceptance/FEAT-123.lock"
    with lock.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        assert "Another apply" in feature.apply(request)["message"]
    assert feature.snapshot() == clean
    assert feature.next_task_id() == 10
    assert not (feature.base / JOURNAL).exists()

    monkeypatch.setattr("sys.stdin", _Stdin(json.dumps(request)))
    argv = ["apply", "--feature", FEATURE, "--worktree", str(feature.root), "--base-checkout", str(feature.base)]
    assert main([*argv, "--report-id", report.report_id, "--json"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["created"] == ["TASK-10"]
    index = feature.index()
    entry = index["tasks"][-1]
    assert entry["discovered_from"] == f"converge:{report.report_id}"
    assert entry["obligation_key"] == report.actions[0].obligation_key
    assert entry["acceptance_criteria"] == ["AC2"]
    assert [event["task_ids"] for event in index["acceptance_rounds"]] == [["TASK-10"]]
    assert (feature.root / entry["file"]).read_text(encoding="utf-8").startswith("# TASK-10: Repair AC2\n")
    changed = _git(feature.root, "diff", "--name-only", "HEAD~1").split()
    assert sorted(changed) == sorted([INDEX, entry["file"]])
    assert feature.next_task_id() == 11

    published = feature.snapshot()
    assert feature.apply(request, report.report_id)["exit_code"] == 3
    waiting = feature.step()
    assert (waiting["disposition"], waiting["task_ids"], waiting["created"]) == ("paused", ["TASK-10"], [])
    assert feature.snapshot() == published
    assert feature.next_task_id() == 11


def test_interrupted_publication(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed commit is completed from the journal. An uncertain reservation is never retried."""
    feature = _Feature(tmp_path / "commit", monkeypatch)
    request = feature.request(feature.verification())
    report_id = feature.check(request["verification"]).report_id
    real = acceptance_actions._git

    def fail_commit(root: Path, *args: str) -> str:
        """Fail at the durable commit."""
        if args[0] == "commit":
            raise subprocess.CalledProcessError(1, "git commit")
        return real(root, *args)

    monkeypatch.setattr(acceptance_actions, "_git", fail_commit)
    assert feature.apply(request, report_id)["exit_code"] == 2
    monkeypatch.setattr(acceptance_actions, "_git", real)
    assert json.loads((feature.base / JOURNAL).read_text(encoding="utf-8"))["ids"] == ["TASK-10"]

    journal_text = (feature.base / JOURNAL).read_text(encoding="utf-8")
    outside = tmp_path / "outside.txt"
    for path in (str(outside), "../outside.txt", "src/injected.py"):
        tampered = json.loads(journal_text)
        tampered["files"] = {path: "injected\n", **tampered["files"]}
        (feature.base / JOURNAL).write_text(json.dumps(tampered), encoding="utf-8")
        assert "outside the task state" in feature.apply(request, report_id)["message"]
        assert not (feature.root / path).exists()
    (feature.base / JOURNAL).write_text(journal_text, encoding="utf-8")

    planned = next((feature.root / "sdd/tasks/active").iterdir())
    content = planned.read_text(encoding="utf-8")
    planned.write_text("user edit\n", encoding="utf-8")
    assert feature.apply(request, report_id)["exit_code"] == 2
    assert planned.read_text(encoding="utf-8") == "user edit\n"
    planned.write_text(content, encoding="utf-8")

    recovered = feature.apply(request, report_id)
    assert (recovered["disposition"], recovered["task_ids"]) == ("paused", ["TASK-10"])
    assert _git(feature.root, "status", "--porcelain") == ""
    assert not (feature.base / JOURNAL).exists()
    assert [task["id"] for task in feature.index()["tasks"]] == ["TASK-1", "TASK-10"]
    assert feature.next_task_id() == 11

    failing = _Feature(tmp_path / "reserve", monkeypatch)
    request = failing.request(failing.verification())
    monkeypatch.setattr(acceptance_actions, "_reserve", lambda *args: None)
    assert failing.apply(request)["exit_code"] == 2
    monkeypatch.setattr(acceptance_actions, "_reserve", lambda *args: pytest.fail("retried an uncertain reservation"))
    assert "uncertain" in failing.apply(request)["message"]
    assert _git(failing.root, "status", "--porcelain") == ""


def test_recheck_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two failed implementation rounds escalate once, and a later fresh pass still recovers."""
    feature = _Feature(tmp_path, monkeypatch)
    # AC1's verified owner fails validation and AC2 has no owner.
    first = feature.step(failed=("TASK-1",))
    assert first.get("created") == ["TASK-10", "TASK-11"], first["message"]
    pending = feature.snapshot()
    assert feature.step(failed=("TASK-1",))["created"] == []
    assert feature.snapshot() == pending

    feature.implement()
    # The repairs are green but the original obligation still fails: round two, one new task.
    assert feature.step(failed=("TASK-1",))["created"] == ["TASK-12"]
    events = feature.index()["acceptance_rounds"]
    assert [event["criterion"] for event in events if event["outcome"] == "failed"] == ["AC1"]
    assert [event["criterion"] for event in events if event["outcome"] == "passed"] == ["AC2"]

    feature.implement()
    escalation = feature.step(failed=("TASK-1",))
    assert (escalation["disposition"], escalation["created"]) == ("escalated", [])
    assert [e["round"] for e in feature.index()["acceptance_rounds"] if e["outcome"] == "failed"] == [1, 2]
    persisted = feature.snapshot()
    assert feature.step(failed=("TASK-1",))["disposition"] == "escalated"
    assert feature.snapshot() == persisted
    assert feature.next_task_id() == 13

    history = feature.index()["acceptance_rounds"]
    assert feature.check(feature.verification()).exit_code == 0
    recovery = feature.apply({"verification": feature.verification(), "packets": []})
    assert recovery["disposition"] == "paused"
    after = feature.index()["acceptance_rounds"]
    assert after[: len(history)] == history
    assert [event["outcome"] for event in after[len(history) :]] == ["passed"]
    assert feature.check(feature.verification()).exit_code == 0
    assert feature.apply({"verification": feature.verification(), "packets": []})["exit_code"] == 2


def test_open_original_is_reused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An unfinished owner fulfils its own obligations without a reservation."""
    feature = _Feature(tmp_path, monkeypatch)
    index = feature.index()
    index["tasks"][0]["status"] = "pending"
    index["tasks"][0]["acceptance_criteria"] = ["AC1", "AC2"]
    _write(feature.root, "sdd/tasks/completed/TASK-1.md", feature.markdown("AC1, AC2", "src/export.py"))
    _write(feature.root, INDEX, json.dumps(index))
    _commit(feature.root, "Reopen")
    result = feature.apply({"verification": feature.verification(), "packets": []})
    assert (result["reused"], result["created"]) == (["TASK-1"], [])
    assert len(feature.index()["acceptance_rounds"]) == 2
    assert feature.next_task_id() == 10


def test_completed_issue_route(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Existing issues are reused, a missing one is filed once and ledger failures stay visible."""
    feature = _Feature(tmp_path, monkeypatch, completed="2026-01-01T00:00:00Z")
    payload = feature.verification(failed=("TASK-1",))
    issues: list[dict[str, str]] = []
    requests: list[tuple[str, ...]] = []
    mode = {"list": "ok", "open": "lost"}

    def ledger(root: Path, *args: str) -> str | None:
        """Record requests and emulate the ledger."""
        requests.append(args)
        if args[0] == "list":
            return "banner\n" + json.dumps({"issues": issues}) if mode["list"] == "ok" else "Ledger index is busy"
        if mode["open"] == "lost":
            return None
        issues.append({"issue_id": f"issue:{len(issues)}", "title": args[args.index("--title") + 1]})
        return f"Opened {issues[-1]['issue_id']}\n"

    def opens() -> list[tuple[str, ...]]:
        """Return the recorded filing requests."""
        return [args for args in requests if args[0] == "open"]

    monkeypatch.setattr(acceptance_actions, "_ledger", ledger)
    before = feature.snapshot()
    request = {"verification": payload, "packets": []}

    mode["list"] = "busy"
    assert feature.apply(request)["exit_code"] == 2
    assert [args[0] for args in requests] == ["list"]

    mode["list"] = "ok"
    assert feature.apply(request)["exit_code"] == 2
    assert "uncertain" in feature.apply(request)["message"]
    assert len(opens()) == 1

    (feature.base / JOURNAL).unlink()
    mode["open"] = "ok"
    first, second = feature.check(payload).actions
    issues.append({"issue_id": "issue:claimed", "title": f"Existing [converge:{first.obligation_key}]"})
    routed = feature.apply(request)
    assert routed["disposition"] == "routed"
    assert "issue:claimed" in routed["issue_ids"]
    assert len(routed["filed"]) == 1
    opened = opens()[-1]
    assert opened[opened.index("--discovered-from") + 1] == f"spec:{FEATURE}"
    assert opened[opened.index("--kind") + 1] == "feature_gap"
    assert second.obligation_key in opened[opened.index("--title") + 1]
    assert feature.apply(request)["filed"] == []
    assert len(issues) == 2
    assert feature.snapshot() == before
    assert feature.next_task_id() == 10
