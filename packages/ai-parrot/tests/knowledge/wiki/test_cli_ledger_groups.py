"""FEAT-934 local and remote ledger identifier contracts."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from click.testing import CliRunner

from parrot.knowledge.wiki.cli import wiki
from parrot.knowledge.wiki.ledger.index import LedgerIndex
from parrot.knowledge.wiki.ledger.listing import render_issue_listing
from parrot.knowledge.wiki.ledger.log import LedgerLog
from parrot.knowledge.wiki.ledger.operations import LedgerListInput, op_ledger_list
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.ledger.store import LedgerStore
from parrot.knowledge.wiki.project import WikiProjectConfig, WikiRemoteConfig, save_project_config
from parrot.knowledge.wiki.store import SQLitePragmaPolicy, WikiStoreBusy


@pytest.fixture
def service(tmp_path: Path) -> LedgerService:
    """Return an isolated temporary ledger, matching the existing service fixture."""
    ledger_dir = tmp_path / ".parrot" / "ledger"
    ledger_dir.mkdir(parents=True)
    store = LedgerStore(
        ledger_dir / "ledger.db", wiki_name="ledger", sqlite_policy=SQLitePragmaPolicy(busy_timeout_s=1.0)
    )
    log = LedgerLog(str(ledger_dir / "events.jsonl"))
    return LedgerService(LedgerIndex(store, log), store, log, tmp_path)


async def _seed(service: LedgerService) -> dict[str, str]:
    """Seed connected rows with direct, task, and unknown provenance."""
    ids = {
        "spec": await service.open_issue(
            "Spec issue", "body", "bug", "major", "spec:FEAT-934", ["sym:group/a.py#first"]
        ),
        "task": await service.open_issue(
            "Task issue", "body", "tech_debt", "minor", "task:TASK-9340", ["sym:group/a.py#second"]
        ),
        "claimed": await service.open_issue(
            "Claimed issue", "body", "bug", "minor", "review:TASK-9340", ["sym:claimed.py#third"]
        ),
        "closed": await service.open_issue(
            "Closed issue", "body", "bug", "low", "unknown:source", ["sym:closed.py#fourth"]
        ),
    }
    assert await service.claim(ids["claimed"], "agent:claimed")
    assert await service.close_issue(ids["closed"], "done", "agent:closed")
    return ids


def _local_cli(monkeypatch: pytest.MonkeyPatch, service: LedgerService) -> None:
    """Configure the CLI to use an isolated service without remote resolution."""
    monkeypatch.setattr("parrot.knowledge.wiki.remote_cli.remote_or_none", lambda path_=None: (None, None, None))
    monkeypatch.setattr(LedgerService, "from_root", classmethod(lambda cls, root=None: service))


def test_local_text_and_json(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep local text identifiers and structured nulls consistent with real listings."""
    ids = asyncio.run(_seed(service))
    _local_cli(monkeypatch, service)

    runner = CliRunner()
    text_result = runner.invoke(wiki, ["ledger", "list"])
    assert text_result.exit_code == 0, text_result.output
    assert ids["spec"] in text_result.output
    assert "group=fixgroup:" in text_result.output
    assert "feature=FEAT-934" in text_result.output
    assert (
        f"{ids['claimed']} [minor] claimed Claimed issue (bug) — claimed by agent:claimed group=- feature=-"
        in text_result.output
    )
    assert "Fix a group: $sdd-fix <fixgroup:id>" in text_result.output

    json_result = runner.invoke(wiki, ["ledger", "list", "--json"])
    assert json_result.exit_code == 0, json_result.output
    payload = json.loads(json_result.output)
    assert set(payload) == {"issues"}
    rows = {row["issue_id"]: row for row in payload["issues"]}
    assert rows[ids["spec"]]["feature_id"] == "FEAT-934"
    assert rows[ids["task"]]["feature_id"] is None
    assert rows[ids["claimed"]]["fix_group_id"] is None


async def test_operation_text_and_data(service: LedgerService) -> None:
    """Expose the same human text and additive rows through OperationResult."""
    ids = await _seed(service)
    result = await op_ledger_list(service, LedgerListInput(all_statuses=True))

    assert not result.is_error
    assert result.data is not None
    assert set(result.data) == {"issues"}
    assert result.text == render_issue_listing(result.data["issues"])
    rows = {row["issue_id"]: row for row in result.data["issues"]}
    assert set(rows) == set(ids.values())
    assert rows[ids["spec"]]["fix_group_id"] is not None
    assert rows[ids["claimed"]]["fix_group_id"] is None
    assert rows[ids["closed"]]["feature_id"] is None


def test_remote_text_and_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Forward remote text and raw MCP JSON without touching local storage."""
    (tmp_path / ".parrot").mkdir()
    save_project_config(
        tmp_path,
        WikiProjectConfig(wiki_name="remote", remote=WikiRemoteConfig(url="http://fake/mcp/remote")),
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("WIKITOOLKIT_TOKEN", "test-token")
    monkeypatch.setattr(
        LedgerService,
        "from_root",
        classmethod(lambda cls, root=None: (_ for _ in ()).throw(AssertionError("remote request opened local ledger"))),
    )
    calls: list[tuple[str, dict[str, Any]]] = []
    remote_row = {
        "issue_id": "issue:abcdef012345",
        "title": "Remote issue",
        "status": "open",
        "kind": "bug",
        "severity": "major",
        "fix_group_id": "fixgroup:012345abcdef",
        "feature_id": "FEAT-934",
    }

    def fake_text(remote: WikiRemoteConfig, tool: str, arguments: dict[str, Any], *, by: str | None = None) -> str:
        calls.append((tool, arguments))
        return "remote text group=fixgroup:012345abcdef feature=FEAT-934"

    def fake_remote(
        remote: WikiRemoteConfig, tool: str, arguments: dict[str, Any], *, by: str | None = None
    ) -> dict[str, Any]:
        calls.append((tool, arguments))
        return {"structuredContent": {"issues": [remote_row]}, "content": []}

    monkeypatch.setattr("parrot.knowledge.wiki.cli.remote_cli.call_remote_text", fake_text)
    monkeypatch.setattr("parrot.knowledge.wiki.cli.remote_cli.call_remote", fake_remote)
    runner = CliRunner()
    text_result = runner.invoke(wiki, ["ledger", "list", "--status", "open", "--kind", "bug"])
    json_result = runner.invoke(wiki, ["ledger", "list", "--status", "open", "--json"])

    assert text_result.exit_code == 0, text_result.output
    assert "fixgroup:012345abcdef" in text_result.output
    assert json_result.exit_code == 0, json_result.output
    assert json.loads(json_result.output)["structuredContent"]["issues"] == [remote_row]
    assert calls == [
        (
            "ledger_list",
            {"statuses": ["open"], "all_statuses": False, "kind": "bug", "severity": None, "about_prefix": None},
        ),
        (
            "ledger_list",
            {"statuses": ["open"], "all_statuses": False, "kind": None, "severity": None, "about_prefix": None},
        ),
    ]


def test_empty_and_busy_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    """Preserve empty and busy messages in the local CLI."""
    fake_service = MagicMock()
    fake_service.list_issues = AsyncMock(side_effect=[[], WikiStoreBusy(Path("/tmp/ledger.db"), "sync", 1.0)])
    _local_cli(monkeypatch, fake_service)
    runner = CliRunner()

    empty_result = runner.invoke(wiki, ["ledger", "list"])
    busy_result = runner.invoke(wiki, ["ledger", "list"])

    assert empty_result.exit_code == 0, empty_result.output
    assert empty_result.output == "No matching issues.\n"
    assert busy_result.exit_code == 0, busy_result.output
    assert "Ledger index is busy (sync); no issues available (index_pending)" in busy_result.output


async def test_operation_error() -> None:
    """Preserve is_error and exception text when the service fails."""
    service = MagicMock()
    service.list_issues = AsyncMock(side_effect=RuntimeError("ledger failed"))

    result = await op_ledger_list(service, LedgerListInput())

    assert result.is_error
    assert result.text == "ledger failed"
    assert result.data is None


def test_wikitoolkit_ledger_list_end_to_end(tmp_path: Path) -> None:
    """Run the installed command and independently parse identifiers against seeded facts."""
    executable = shutil.which("wikitoolkit")
    assert executable is not None, "wikitoolkit executable is required for the CLI contract"
    (tmp_path / ".parrot").mkdir()
    save_project_config(tmp_path, WikiProjectConfig(wiki_name="e2e"))
    index_dir = tmp_path / "sdd" / "tasks" / "index"
    index_dir.mkdir(parents=True)
    (index_dir / "feature.json").write_text(
        json.dumps({"feature_id": "FEAT-935", "tasks": [{"id": "TASK-9350"}]}), encoding="utf-8"
    )
    (index_dir / "review.json").write_text(
        json.dumps({"feature_id": "FEAT-936", "tasks": [{"id": "TASK-9360"}]}), encoding="utf-8"
    )

    service = LedgerService.from_root(tmp_path)

    async def seed() -> dict[str, str]:
        ids = {
            "spec": await service.open_issue(
                "E2E spec", "body", "bug", "major", "spec:FEAT-934", ["sym:e2e/group.py#spec"]
            ),
            "task": await service.open_issue(
                "E2E task", "body", "tech_debt", "minor", "task:TASK-9350", ["sym:e2e/group.py#task"]
            ),
            "single": await service.open_issue(
                "E2E single", "body", "feature_gap", "low", "review:TASK-9360", ["sym:e2e/single.py#item"]
            ),
            "claimed": await service.open_issue(
                "E2E claimed", "body", "bug", "minor", "unknown:source", ["sym:e2e/claimed.py#item"]
            ),
            "closed": await service.open_issue(
                "E2E closed", "body", "bug", "low", "unknown:source", ["sym:e2e/closed.py#item"]
            ),
        }
        assert await service.claim(ids["claimed"], "agent:e2e")
        assert await service.close_issue(ids["closed"], "done", "agent:e2e")
        return ids

    ids = asyncio.run(seed())
    source_dir = str(Path(__file__).parents[3] / "src")
    runtime_dir = tmp_path / "runtime"
    runtime_dir.mkdir()
    # The test session's uvloop policy is process-local. Install that same
    # policy for the real console child before it imports the Click command.
    (runtime_dir / "sitecustomize.py").write_text("import uvloop\nuvloop.install()\n", encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONPATH"] = (
        str(runtime_dir) + os.pathsep + source_dir + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    )
    evidence: dict[str, Any] = {"commands": [], "parser": {}}

    def run_command(*arguments: str) -> subprocess.CompletedProcess[str]:
        command = [executable, "ledger", *arguments]
        try:
            result = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired as exc:
            evidence["commands"].append(
                {"command": command, "timeout": True, "stdout": exc.stdout, "stderr": exc.stderr}
            )
            pytest.fail(f"wikitoolkit command timed out: {command}")
        evidence["commands"].append(
            {"command": command, "returncode": result.returncode, "stdout": result.stdout, "stderr": result.stderr}
        )
        assert result.returncode == 0, result.stderr or result.stdout
        return result

    artifact = Path(__file__).parents[5] / "artifacts" / "logs" / "FEAT-934" / "TASK-5862" / "e2e.json"
    hint = "Fix a group: $sdd-fix <fixgroup:id> (all open members; list filters do not limit the fix)."
    row_pattern = re.compile(
        r"^(issue:[0-9a-f]+) \[(critical|major|minor|low)\] (open|claimed|closed|superseded) .+ "
        r"\((bug|tech_debt|feature_gap|vulnerability)\)(?: — claimed by \S+)? "
        r"group=(fixgroup:[0-9a-f]{12}|-) feature=(FEAT-\d+|-)$"
    )

    def parse_rows(stdout: str, label: str) -> dict[str, dict[str, str]]:
        """Parse every line as an issue row or the single trailing hint; reject anything else."""
        assert "\x1b" not in stdout, f"{label}: ANSI escape in output"
        lines = stdout.splitlines()
        rows = [line for line in lines if line != hint]
        matches = [row_pattern.fullmatch(line) for line in rows]
        assert rows and all(matches), f"{label}: missing, wrapped or unparseable row in {stdout!r}"
        parsed = {
            match.group(1): {"status": match.group(3), "group": match.group(5), "feature": match.group(6)}
            for match in matches
            if match
        }
        assert len(parsed) == len(rows), f"{label}: duplicate issue rows in {stdout!r}"
        shows_group = any(row["group"] != "-" for row in parsed.values())
        assert lines.count(hint) == (1 if shows_group else 0), f"{label}: hint count in {stdout!r}"
        if shows_group:
            assert lines[-1] == hint, f"{label}: hint must follow every issue row"
        evidence["parser"][label] = parsed
        return parsed

    try:
        default = parse_rows(run_command("list").stdout, "default")
        expected_features = {
            ids["spec"]: "FEAT-934",
            ids["task"]: "FEAT-935",
            ids["single"]: "FEAT-936",
            ids["claimed"]: "-",
        }
        assert {issue_id: row["feature"] for issue_id, row in default.items()} == expected_features
        connected = default[ids["spec"]]["group"]
        assert connected != "-" and default[ids["task"]]["group"] == connected
        assert default[ids["single"]]["group"] not in ("-", connected)
        assert default[ids["claimed"]]["group"] == "-"

        plan = json.loads(run_command("plan-fix", "--json").stdout)
        plan_groups = {issue["issue_id"]: group["group_id"] for group in plan["groups"] for issue in group["issues"]}
        assert {issue_id: row["group"] for issue_id, row in default.items() if row["group"] != "-"} == plan_groups
        selected = [group for group in plan["groups"] if group["group_id"] == connected]
        assert len(selected) == 1
        assert {issue["issue_id"] for issue in selected[0]["issues"]} == {ids["spec"], ids["task"]}

        # --kind bug hides the tech_debt member; the visible member keeps the unfiltered group ID.
        bug_only = parse_rows(run_command("list", "--kind", "bug").stdout, "kind_bug")
        assert set(bug_only) == {ids["spec"], ids["claimed"]}
        assert bug_only[ids["spec"]]["group"] == connected
        about = parse_rows(run_command("list", "--about", "sym:e2e/group.py").stdout, "about")
        assert set(about) == {ids["spec"], ids["task"]}
        assert {row["group"] for row in about.values()} == {connected}
        all_rows = parse_rows(run_command("list", "--status", "all").stdout, "status_all")
        assert set(all_rows) == set(default) | {ids["closed"]}
        assert all_rows[ids["closed"]]["status"] == "closed" and all_rows[ids["closed"]]["group"] == "-"

        json_stdout = run_command("list", "--json").stdout
        assert hint not in json_stdout
        json_rows = {row["issue_id"]: row for row in json.loads(json_stdout)["issues"]}
        assert set(json_rows) == set(default)
        for issue_id, row in default.items():
            assert json_rows[issue_id]["fix_group_id"] == (None if row["group"] == "-" else row["group"])
            assert json_rows[issue_id]["feature_id"] == (None if row["feature"] == "-" else row["feature"])
        empty_result = run_command("list", "--about", "sym:e2e/missing.py")
        assert empty_result.stdout == "No matching issues.\n"
    finally:
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_text(json.dumps(evidence, indent=2, default=str), encoding="utf-8")
