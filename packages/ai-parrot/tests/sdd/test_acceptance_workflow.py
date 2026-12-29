"""Exercise acceptance through the public CLI and check the host procedures separately."""

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner
from parrot.cli import cli

REPO = Path(__file__).resolve().parents[4]
SOURCE = REPO / "packages/ai-parrot/src"
ASSETS = SOURCE / "parrot/sdd/_assets"
FEATURE = "FEAT-123"
BRANCH = f"feat-{FEATURE}-demo"
SPEC = "sdd/specs/demo.spec.md"
INDEX = "sdd/tasks/index/demo.json"
LEDGER = "sdd/tasks/.id_ledger.json"
TEST_FILE = "tests/test_demo.py"
CRITERIA = {
    "AC1": "Exporting the data succeeds.",
    "AC2": "The values have labels.",
    "AC3": "The preview is available.",
    "AC4": "The original regression check passes.",
}
ORIGINAL = "TASK-4"
REGRESSION = "src/original.txt"


def _invoke(*args: str, code: int = 0, stdin: dict | None = None) -> str:
    """Run an SDD command through Click, preserving its exit code and stdout."""
    result = CliRunner().invoke(cli, ["sdd", *args], input=json.dumps(stdin) if stdin is not None else None)
    assert result.exit_code == code, (args, result.output, result.exception)
    return result.stdout


def _read(path: Path) -> str:
    """Read a procedure or fixture as UTF-8."""
    return path.read_text(encoding="utf-8")


def _write(path: Path, text: str) -> None:
    """Write inside a private fixture repository."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _git(root: Path, *args: str) -> str:
    """Run Git against an explicitly selected fixture repository."""
    return subprocess.run(["git", *args], cwd=root, text=True, capture_output=True, check=True).stdout.strip()


def _sha(data: bytes) -> str:
    """Calculate an evidence digest independently of the convergence helper."""
    result = subprocess.run(["sha256sum"], input=data, capture_output=True, check=True)
    return result.stdout.decode("ascii").split()[0]


def _digest(value: object) -> str:
    """Apply the documented host JSON encoding before hashing."""
    return _sha(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def _ordered(text: str, *markers: str) -> None:
    """Assert that markers occur in order within one host procedure."""
    offset = 0
    for marker in markers:
        offset = text.index(marker, offset) + len(marker)


def test_host_contracts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise registered verbs and check all source, packaged and installed host contracts."""
    for verb, flags in {
        ("spec", "criteria"): ("--json",),
        ("converge", "check"): ("--feature", "--worktree", "--json"),
        ("converge", "apply"): ("--feature", "--worktree", "--base-checkout", "--report-id", "--json"),
    }.items():
        help_text = _invoke(*verb, "--help")
        assert all(flag in help_text for flag in flags)

    _git(tmp_path, "init", "-b", "dev")
    monkeypatch.chdir(tmp_path)
    _invoke("install", "--path", str(tmp_path), "--host", "claude", "--host", "codex", "--host", "google")
    manifest = {entry["target"]: entry["source"] for entry in json.loads(_read(ASSETS / "manifest.json"))["assets"]}
    for pattern in (".claude/commands/{}.md", ".agent/workflows/{}.md", ".agents/skills/{}/SKILL.md"):
        targets = [pattern.format(f"sdd-{command}") for command in ("spec", "task", "done")]
        for root, paths in ((REPO, targets), (ASSETS, [manifest[path] for path in targets]), (tmp_path, targets)):
            spec, task, done = [_read(root / path) for path in paths]
            assert "parrot sdd spec criteria" in spec
            _ordered(task, "parrot sdd spec criteria", "Covers: AC1, AC3", "parrot sdd task graph")
            assert all(key in task for key in ('"acceptance_contract"', '"acceptance_contract_sha"', "legacy"))
            _ordered(
                done,
                "parrot sdd lint check",
                "parrot sdd tests e2e-closeout",
                "parrot sdd techwiki check",
                "--event pre_pr",
                "parrot sdd converge check",
                "## Acceptance",
                "--dry-run",
                "--force",
                "parrot sdd converge apply",
                "sdd-fix",
                "identical input",
                "parrot sdd task close",
                "completed_at",
                "criterion table",
                "--event post_pr",
            )
            preview = done.split("parrot sdd converge check", 1)[1].split("parrot sdd converge apply", 1)[0]
            preview = " ".join(preview.split()).replace("`", "").replace("*", "")
            assert "--dry-run ends here" in preview and "even with --force" in preview
            assert all(effect in preview for effect in ("IDs", "issues", "round", "stamp", "on_failure"))
            assert "--base-checkout" in done and "--report-id" in done and "report_id" in done
            assert "parrot sdd tests select --tier feature" in done and "jira.transition" in done
            pr = done.split("criterion table", 1)[1]
            assert "warnings" in pr and "evaluated HEAD" in pr and "gh pr create" in done

    for root, spec_path, task_path in (
        (REPO, "sdd/templates/spec.md", "sdd/templates/task.md"),
        (tmp_path, "sdd/templates/spec.md", "sdd/templates/task.md"),
        (ASSETS, manifest["sdd/templates/spec.md"], manifest["sdd/templates/task.md"]),
    ):
        example = _read(root / spec_path).split("## 5. Acceptance Criteria\n", 1)[1].split("\n## ", 1)[0]
        _write(tmp_path / "example.md", f"## 5. Acceptance Criteria\n{example}")
        parsed = json.loads(_invoke("spec", "criteria", str(tmp_path / "example.md"), "--json"))
        assert [row["id"] for row in parsed["criteria"]] == list(CRITERIA)
        assert _read(root / task_path).splitlines().count("Covers: AC1, AC3") == 1


def _task(criterion: str, path: str, test: str, operation: str = "CREATE", task_id: str = "TASK-<NNN>") -> str:
    """Render the approved paths and validation command for one fixture task."""
    return (
        f"# {task_id}: Implement {criterion}\n\n## Files to Create / Modify\n\n"
        f"| File | Action | Description |\n|---|---|---|\n| `{path}` | {operation} | Fixture implementation. |\n"
        f"\n## Implementation Blueprint\n\nImplement the expected result in `{path}`.\n"
        f"\n## Acceptance Criteria\n\nCovers: {criterion}\n"
        f"\n## Validation Commands\n\n- `pytest {TEST_FILE}::{test} -q`\n"
    )


class _Feature:
    """A private feature checkout with a real allocator and a recorded issue boundary."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Seed the spec's four-row scenario and constrain Git to local transports."""
        self.tmp = tmp_path
        self.base = tmp_path / "base"
        self.origin = tmp_path / "origin.git"
        self.root = self.base / ".parrot/worktrees" / BRANCH
        self.requests: list[tuple[str, ...]] = []
        self.issues: list[dict[str, str]] = []
        self.ledger_available = True
        monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        monkeypatch.setenv("SDD_TEST_REPORT_DIR", str(tmp_path / "reports"))
        monkeypatch.setenv("SDD_CODER_TELEMETRY_DIR", str(tmp_path / "durable"))
        monkeypatch.setenv("PYTHONPATH", str(SOURCE))
        monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
        monkeypatch.delenv("SDD_LEDGER_PYTHON", raising=False)
        _git(tmp_path, "init", "--bare", "-b", "dev", str(self.origin))
        _git(tmp_path, "clone", str(self.origin), str(self.base))
        _git(self.base, "config", "user.name", "Acceptance tests")
        _git(self.base, "config", "user.email", "acceptance@example.invalid")
        _write(self.base / ".gitignore", ".parrot/\n__pycache__/\n.pytest_cache/\n")
        spec = "## 5. Acceptance Criteria\n\n" + "\n".join(
            f"- [ ] **{key}** {value}" for key, value in CRITERIA.items()
        )
        _write(self.base / SPEC, f"{spec}\n\n## 6. Edit Sites\n\n`src/preview.txt` and `{TEST_FILE}`.\n")
        digest = json.loads(_invoke("spec", "criteria", str(self.base / SPEC), "--json"))["digest"]
        _write(
            self.base / LEDGER,
            json.dumps(
                {
                    "next_task_id": 10,
                    "next_feature_id": 200,
                    "updated_by": "fixture",
                    "updated_at": "2026-01-01T00:00:00Z",
                }
            ),
        )
        _write(
            self.base / TEST_FILE,
            "from pathlib import Path\n\nimport pytest\n\n"
            "@pytest.mark.parametrize('row', [0, 1, 2])\n"
            "def test_export(row):\n    assert Path('src/export.txt').read_text().split().count(str(row)) == 1\n\n"
            "def test_labels():\n    assert Path('src/labels.txt').read_text() == 'labels'\n\n"
            "def test_other():\n    assert Path('src/other.txt').read_text() == 'other'\n\n"
            "def test_regression():\n    assert Path('src/original.txt').read_text() == 'fixed'\n\n"
            "def test_preview():\n    assert Path('src/preview.txt').read_text() == 'preview'\n\n"
            "def test_repair():\n    assert Path('src/original.txt').read_text() != 'broken'\n",
        )
        self.tasks = {
            "TASK-1": ("AC1", "src/export.txt", "test_export", "0 1 2"),
            "TASK-2": ("AC2", "src/labels.txt", "test_labels", "labels"),
            "TASK-3": ("AC4", "src/other.txt", "test_other", "other"),
            ORIGINAL: ("AC4", REGRESSION, "test_regression", "broken"),
        }
        self.commits: dict[str, str] = {}
        entries = []
        for task_id, (criterion, path, test, _) in self.tasks.items():
            status = "active" if task_id == "TASK-1" else "completed"
            task_file = f"sdd/tasks/{status}/{task_id}-implementation.md"
            _write(self.base / task_file, _task(criterion, path, test, task_id=task_id))
            entries.append(
                {
                    "id": task_id,
                    "file": task_file,
                    "status": "pending" if status == "active" else "done",
                    "depends_on": [],
                    "acceptance_criteria": [criterion],
                }
            )
        index = {
            "feature": "demo",
            "feature_id": FEATURE,
            "type": "feature",
            "base_branch": "dev",
            "spec": SPEC,
            "parallel_semantics": "exclusive",
            "acceptance_contract": "required",
            "acceptance_contract_sha": digest,
            "completed_at": None,
            "tasks": entries,
        }
        _write(self.base / INDEX, json.dumps(index))
        _git(self.base, "add", "--", ".gitignore", "sdd", TEST_FILE)
        _git(self.base, "commit", "-m", "Seed acceptance contracts")
        _git(self.base, "push", "-u", "origin", "dev")
        _git(self.base, "worktree", "add", "-b", BRANCH, str(self.root))
        monkeypatch.chdir(self.root)
        for task_id in ("TASK-2", "TASK-3", ORIGINAL, "TASK-1"):
            _, path, _, contents = self.tasks[task_id]
            self.implement(task_id, path, contents)
        self.finalize_last_task()

        run = subprocess.run

        def capture(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess:
            """Record allocator calls and keep feature-gap ledger traffic in memory."""
            if "parrot.sdd.scripts.reserve_ids" in argv:
                assert kwargs["cwd"] == self.base
                self.requests.append(("reserve", *argv[4:]))
            if argv[:2] == ["wikitoolkit", "ledger"]:
                assert kwargs["cwd"] == self.root
                self.requests.append(tuple(argv[2:]))
                if argv[2] == "list":
                    return subprocess.CompletedProcess(
                        argv, int(not self.ledger_available), json.dumps({"issues": self.issues})
                    )
                assert argv[2] == "open"
                self.issues.append({"issue_id": "issue:fixture", "title": argv[argv.index("--title") + 1]})
                return subprocess.CompletedProcess(argv, 0, "Opened issue:fixture\n")
            return run(argv, **kwargs)

        monkeypatch.setattr(subprocess, "run", capture)

    def index(self) -> dict:
        """Read the current feature index."""
        return json.loads(_read(self.root / INDEX))

    def head(self) -> str:
        """Get the current implementation or metadata revision."""
        return _git(self.root, "rev-parse", "HEAD")

    def snapshot(self) -> tuple:
        """Capture tracked and untracked files, staging, refs and reservation or issue calls."""
        files = _git(self.root, "ls-files", "--cached", "--others", "--exclude-standard").splitlines()
        return (
            self.head(),
            _git(self.root, "diff", "--cached", "--binary"),
            {name: (self.root / name).read_bytes() for name in files if (self.root / name).exists()},
            _git(self.origin, "show-ref"),
            tuple(self.requests),
        )

    def implement(self, task_id: str, path: str, contents: str) -> None:
        """Commit the declared implementation path on its own for evidence attribution."""
        _write(self.root / path, contents)
        _git(self.root, "add", "--", path)
        _git(self.root, "commit", "-m", f"Implement {task_id}")
        self.commits[task_id] = self.head()

    def finalize_last_task(self) -> None:
        """Finalize the last original task using isolated, content-addressed evidence."""
        task_id = "TASK-1"
        head = self.commits[task_id]

        def artifact(name: str, payload: dict) -> dict:
            """Persist a content-addressed artifact in the private evidence root."""
            data = json.dumps(payload)
            _write(self.tmp / "durable" / name, data)
            content = data.encode("utf-8")
            return {
                "artifact_id": name,
                "relative_path": name,
                "sha256": _sha(content),
                "size_bytes": len(content),
                "media_type": "application/json",
            }

        validation = self.run(task_id, "test_export", 3)
        evidence = {
            "feature_slug": "demo",
            "task_id": task_id,
            "implementation_sha": head,
            "validation_refs": [artifact("validation.json", validation)],
            "review_evidence": artifact(
                "review.json",
                {
                    "feature_slug": "demo",
                    "task_id": task_id,
                    "head_sha": head,
                    "source": "manual",
                    "execution_id": "11111111-1111-4111-8111-111111111111",
                    "summary": "Fixture approval.",
                    "recorded_at": "2026-01-01T00:00:00Z",
                },
            ),
            "completion_facts": {"tests_passed": True},
        }
        _write(self.tmp / "evidence.json", json.dumps(evidence))
        _invoke(
            "task",
            "finalize",
            "--worktree",
            str(self.root),
            "--expected-head",
            head,
            "--evidence",
            str(self.tmp / "evidence.json"),
        )
        _git(self.root, "commit", "-m", "Finalize last original task")

    def run(self, task_id: str, test: str, passed: int, *, failed: bool = False) -> dict:
        """Run an actual declared check and attribute its outcome to this revision."""
        argv = ["pytest", f"{TEST_FILE}::{test}", "-q"]
        proc = subprocess.run(argv, cwd=self.root, text=True, capture_output=True)
        assert proc.returncode == int(failed), proc.stdout + proc.stderr
        assert ("1 failed" if failed else f"{passed} passed") in proc.stdout
        return {
            "task_id": task_id,
            "head_sha": self.head(),
            "command_sha": _digest(argv),
            "source": "host",
            "outcome": "failed" if failed else "passed",
            "passed": passed,
            "failed": int(failed),
            "errors": 0,
            "skipped": 0,
            "check_ids": [],
        }

    def verification(self, *, original: str = "failed") -> dict:
        """Build the host envelope, with missing optional evidence for AC2."""
        index = self.index()
        tasks = []
        for entry in index["tasks"]:
            task_id = entry["id"]
            _, path, test, _ = self.tasks[task_id]
            done = entry["status"] == "done"
            runs = []
            if done and task_id not in {"TASK-2", ORIGINAL}:
                runs.append(self.run(task_id, test, 3 if task_id == "TASK-1" else 1))
            elif task_id == ORIGINAL and original != "omit":
                runs.append(self.run(task_id, test, int(original == "passed"), failed=original == "failed"))
            tasks.append(
                {
                    "task_id": task_id,
                    "verification": "verified" if done else "missing",
                    "files": [path] if done else [],
                    "commits": [self.commits[task_id]] if done else [],
                    "runs": runs,
                    "required_checks": [],
                }
            )
        return {
            "schema_version": 1,
            "feature_id": FEATURE,
            "head_sha": self.head(),
            "index_sha": _digest(index),
            "tasks": tasks,
        }

    def check(self, verification: dict, code: int = 1) -> dict:
        """Run the read-only CLI and verify the exit code agrees with its JSON report."""
        output = json.loads(
            _invoke(
                "converge",
                "check",
                "--feature",
                FEATURE,
                "--worktree",
                str(self.root),
                "--json",
                code=code,
                stdin=verification,
            )
        )
        assert output["exit_code"] == code
        return output

    def packets(self, report: dict) -> list[dict]:
        """Supply complete scoped packets for uncovered work and the original failure."""
        return [
            {
                "obligation_key": action["obligation_key"],
                "title": f"Repair {action['criterion']}",
                "depends_on": [],
                "task_markdown": (
                    _task("AC3", "src/preview.txt", "test_preview")
                    if action["criterion"] == "AC3"
                    else _task("AC4", REGRESSION, "test_repair", "MODIFY")
                ),
            }
            for action in report["actions"]
        ]

    def apply(self, verification: dict, report: dict, packets: list[dict] | None = None, code: int = 1) -> dict:
        """Apply the report through the mounted CLI with explicit host-supplied packets."""
        output = json.loads(
            _invoke(
                "converge",
                "apply",
                "--feature",
                FEATURE,
                "--worktree",
                str(self.root),
                "--base-checkout",
                str(self.base),
                "--report-id",
                report["report_id"],
                "--json",
                stdin={"verification": verification, "packets": packets or []},
                code=code,
            )
        )
        assert output["exit_code"] == code
        for entry in self.index()["tasks"]:
            if entry["id"] in output.get("created", []):
                (criterion,) = entry["acceptance_criteria"]
                self.tasks[entry["id"]] = (
                    ("AC3", "src/preview.txt", "test_preview", "preview")
                    if criterion == "AC3"
                    else ("AC4", REGRESSION, "test_repair", "fixed")
                )
        return output

    def implement_batch(self, ids: list[str], *, repair: str) -> None:
        """Commit and close each assigned task using the task lane's CLI."""
        for task_id in ids:
            criterion, path, _, contents = self.tasks[task_id]
            self.implement(task_id, path, repair if criterion == "AC4" else contents)
            _invoke("task", "close", task_id, "demo", "verified")
            _git(self.root, "commit", "-m", f"Close {task_id}")


def test_feature_acceptance_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise finalization, deterministic preview, publication, repair and the host stamp."""
    feature = _Feature(tmp_path, monkeypatch)
    index = feature.index()
    task = index["tasks"][0]
    assert task["status"] == "done" and task["completed_at"] and index["completed_at"] is None
    assert "## Completion Note" in _read(feature.root / task["file"])
    status = json.loads(_invoke("worktree", "status", "--reconcile", "--json"))
    assert not status[0]["dev_closed"] and all(item["status"] == "done" for item in status[0]["tasks"])
    # Simulate the health check's synchronized base ref without any remote write.
    tracking_ref = "refs/remotes/origin/dev"
    original_ref = _git(feature.base, "rev-parse", tracking_ref)
    _git(feature.base, "update-ref", tracking_ref, feature.head())
    try:
        reports = json.loads(_invoke("worktree", "status", "--json"))
        assert next(report for report in reports if report["branch"] == BRANCH)["ready_for_done"]
    finally:
        _git(feature.base, "update-ref", tracking_ref, original_ref)
    assert "criterion-uncovered" in _invoke("task", "graph", INDEX, "--json", code=1)

    payload = feature.verification()
    before = feature.snapshot()
    report = feature.check(payload)
    assert feature.check(payload) == report and feature.snapshot() == before
    assert [(row["criterion"], row["state"], row["owners"]) for row in report["rows"]] == [
        ("AC1", "evidenced", ["TASK-1"]),
        ("AC2", "unevidenced", ["TASK-2"]),
        ("AC3", "uncovered", []),
        ("AC4", "failed", ["TASK-3", ORIGINAL]),
    ]
    assert all(row["reasons"] for row in report["rows"])
    assert {action["criterion"] for action in report["actions"]} == {"AC3", "AC4"}
    assert {action["check_id"] for action in report["actions"] if action["criterion"] == "AC4"} == {
        payload["tasks"][-1]["runs"][0]["command_sha"]
    }

    result = feature.apply(payload, report, feature.packets(report))
    assert result["disposition"] == "paused" and result["created"] == ["TASK-10", "TASK-11"]
    new_tasks = feature.index()["tasks"][-2:]
    assert all(
        task["status"] == "pending" and task["discovered_from"] == f"converge:{report['report_id']}"
        for task in new_tasks
    )
    assert set(_git(feature.root, "diff", "--name-only", "HEAD^", "HEAD").splitlines()) == {
        INDEX,
        *(task["file"] for task in new_tasks),
    }
    assert _git(feature.origin, "diff", "--name-only", "dev^", "dev") == LEDGER
    assert _git(feature.origin, "for-each-ref", "--format=%(refname)", "refs/heads") == "refs/heads/dev"
    assert feature.requests == [
        ("reserve", "--kind", "task", "--count", "2", "--base-branch", "dev", "--label", "demo")
    ]
    assert not json.loads(_invoke("task", "graph", INDEX, "--json"))[0]["findings"]

    feature.implement_batch(result["created"], repair="fixed")
    repair_only = feature.check(feature.verification(original="omit"))
    assert "original obligation" in " ".join(repair_only["rows"][-1]["reasons"])
    failed_history = feature.index()["acceptance_rounds"]
    payload = feature.verification(original="passed")
    clear = feature.check(payload, code=0)
    assert feature.apply(payload, clear)["disposition"] == "paused"
    assert feature.index()["acceptance_rounds"][: len(failed_history)] == failed_history
    assert _git(feature.root, "diff", "--name-only", "HEAD^", "HEAD") == INDEX

    # Execute the host's actual stamp filter after a fresh preview and confirmation recheck.
    procedure = _read(REPO / ".claude/commands/sdd-done.md")
    stamp = procedure.split('jq --arg now "$NOW" \'\n  if all(.tasks[];', 1)[1].split("\n'", 1)[0]
    stamp = "if all(.tasks[];" + stamp
    original_task_stamp = task["completed_at"]
    before_stamp = feature.head()
    for now in ("2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"):
        payload = feature.verification(original="passed")
        clear = feature.check(payload, code=0)
        assert clear["rows"][1]["state"] == "unevidenced" and clear["actions"] == []
        assert feature.check(payload, code=0)["report_id"] == clear["report_id"]
        stamped = subprocess.run(
            ["jq", "--arg", "now", now, stamp, INDEX], cwd=feature.root, capture_output=True, text=True, check=True
        ).stdout
        _write(feature.root / INDEX, stamped)
        assert feature.index()["completed_at"] == "2026-01-01T00:00:00Z"
        assert feature.index()["tasks"][0]["completed_at"] == original_task_stamp
        if _git(feature.root, "status", "--porcelain"):
            _git(feature.root, "add", "--", INDEX)
            _git(feature.root, "commit", "-m", "Host completion stamp")
    assert _git(feature.root, "rev-list", "--count", f"{before_stamp}..HEAD") == "1"
    assert json.loads(_invoke("worktree", "status", "--reconcile", "--json"))[0]["dev_closed"]
    assert _git(feature.root, "diff", "--name-only", "HEAD^", "HEAD") == INDEX


def test_blocked_closeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject stale inputs, bound retries, and route completed gaps to the isolated ledger."""
    feature = _Feature(tmp_path, monkeypatch)
    payload = feature.verification()
    preview = feature.check(payload)
    before = feature.snapshot()
    assert feature.check(payload) == preview and feature.snapshot() == before

    # Swapping evidence invalidates the report even when the new evidence leaves the same plan.
    record = tmp_path / "reports" / FEATURE / "TASK-2.json"
    _write(record, "{corrupt")
    assert feature.apply(payload, preview, feature.packets(preview), code=3)["disposition"] == "stale"
    assert feature.snapshot() == before
    record.unlink()
    _git(feature.root, "commit", "--allow-empty", "-m", "Change HEAD after preview")
    before = feature.snapshot()
    assert feature.apply(payload, preview, feature.packets(preview), code=3)["disposition"] == "stale"
    assert feature.snapshot() == before

    payload = feature.verification()
    preview = feature.check(payload)
    packets = feature.packets(preview)
    assert set(feature.apply(payload, preview)["missing"]) == {packet["obligation_key"] for packet in packets}
    incomplete = [
        {**packet, "task_markdown": packet["task_markdown"].replace("## Implementation Blueprint", "")}
        for packet in packets
    ]
    assert "Implementation Blueprint" in feature.apply(payload, preview, incomplete)["message"]
    assert feature.snapshot() == before

    batch = feature.apply(payload, preview, packets)["created"]
    assert len(batch) == 2
    payload = feature.verification()
    preview = feature.check(payload)
    waiting = feature.snapshot()
    assert feature.apply(payload, preview)["created"] == []
    assert feature.snapshot() == waiting
    for round_number in (1, 2):
        feature.implement_batch(batch, repair=f"unsuccessful attempt {round_number}")
        payload = feature.verification()
        preview = feature.check(payload)
        result = feature.apply(payload, preview, feature.packets(preview) if round_number == 1 else [])
        batch = result["created"]
        assert (result["disposition"], len(batch)) == (("paused", 1) if round_number == 1 else ("escalated", 0))
    assert [event["round"] for event in feature.index()["acceptance_rounds"] if event["outcome"] == "failed"] == [1, 2]
    payload = feature.verification()
    preview = feature.check(payload)
    escalated = feature.snapshot()
    assert feature.apply(payload, preview)["disposition"] == "escalated"
    assert feature.snapshot() == escalated and len(feature.requests) == 2
    assert _git(feature.origin, "for-each-ref", "--format=%(refname)", "refs/heads") == "refs/heads/dev"

    # Model a previously closed feature independently of the blocked open-feature run.
    index = feature.index()
    index["completed_at"] = "2026-01-01T00:00:00Z"
    _write(feature.root / INDEX, json.dumps(index))
    _git(feature.root, "add", "--", INDEX)
    _git(feature.root, "commit", "-m", "Seed previously completed feature")
    payload = feature.verification()
    preview = feature.check(payload)
    completed = feature.snapshot()[:-1]
    feature.ledger_available = False
    assert "ledger lookup failed" in feature.apply(payload, preview, code=2)["message"]
    assert feature.snapshot()[:-1] == completed
    feature.ledger_available = True
    routed = feature.apply(payload, preview)
    assert routed["disposition"] == "routed" and routed["filed"] == ["issue:fixture"]
    assert "sdd-fix" in routed["message"]
    repeated = feature.apply(payload, preview)
    assert repeated["issue_ids"] == ["issue:fixture"] and repeated["filed"] == []
    assert feature.snapshot()[:-1] == completed
    opens = [request for request in feature.requests if request[0] == "open"]
    assert len(opens) == 1 and opens[0][opens[0].index("--discovered-from") + 1] == f"spec:{FEATURE}"
