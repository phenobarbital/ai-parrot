"""FEAT-986: ``wikitoolkit ledger jira push|status``."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from parrot.knowledge.wiki.cli import wiki
from parrot.knowledge.wiki.ledger.events import IssueLinkedPayload
from parrot.knowledge.wiki.ledger.index import LedgerIndex
from parrot.knowledge.wiki.ledger.jira_export import JiraSyncUnavailable
from parrot.knowledge.wiki.ledger.log import LedgerLog
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.ledger.store import LedgerStore
from parrot.knowledge.wiki.store import SQLitePragmaPolicy
from parrot.sdd.config import JiraSyncSettings, SddConfig


class _FailingWriter:
    """Jira writer whose creates fail, producing per-issue error outcomes."""

    async def find_by_label(self, label: str) -> list[str]:
        """Return no existing Jira issues."""
        return []

    async def create(
        self,
        *,
        issue_type: str,
        summary: str,
        description: str,
        labels: list[str],
        parent_key: str | None,
    ) -> str:
        """Fail every Jira create call."""
        raise RuntimeError("Jira create failed")

    async def finish(self, key: str, statuses: list[str], comment: str) -> str | None:
        """Return no transition; this path is unused by the create-only fixture."""
        return None


@pytest.fixture
def service(tmp_path: Path) -> LedgerService:
    """Return an isolated local ledger service."""
    ledger_dir = tmp_path / ".parrot" / "ledger"
    ledger_dir.mkdir(parents=True)
    store = LedgerStore(
        ledger_dir / "ledger.db", wiki_name="ledger", sqlite_policy=SQLitePragmaPolicy(busy_timeout_s=1.0)
    )
    log = LedgerLog(str(ledger_dir / "events.jsonl"))
    return LedgerService(LedgerIndex(store, log), store, log, tmp_path)


def _local_cli(monkeypatch: pytest.MonkeyPatch, service: LedgerService, jira: JiraSyncSettings | None) -> None:
    """Use an isolated ledger, no remote, and a config whose ``jira`` block is ``jira``."""
    monkeypatch.setattr("parrot.knowledge.wiki.remote_cli.remote_or_none", lambda path_=None: (None, None, None))
    monkeypatch.setattr(LedgerService, "from_root", classmethod(lambda cls, root=None: service))
    monkeypatch.setattr("parrot.sdd.config.load_sdd_config", lambda root=None: SddConfig(jira=jira))


def _seed(service: LedgerService) -> dict[str, str]:
    """Open one feature issue and one unassigned issue."""

    async def run() -> dict[str, str]:
        """Open both fixture issues in one event loop."""
        return {
            "a": await service.open_issue("A", "body", "bug", "minor", "spec:FEAT-900", ["sym:a.py#a"]),
            "b": await service.open_issue("B", "body", "bug", "minor", "unknown:source", ["sym:b.py#b"]),
        }

    return asyncio.run(run())


def test_cli_module_does_not_eagerly_import_jira_export() -> None:
    """Keep the Jira exporter out of a fresh host CLI import."""
    source_root = str(Path(__file__).parents[3] / "src")
    env = dict(os.environ)
    existing_path = env.get("PYTHONPATH")
    env["PYTHONPATH"] = os.pathsep.join(part for part in (source_root, existing_path) if part)
    command = (
        "import sys; import parrot.knowledge.wiki.cli; "
        "assert 'parrot.knowledge.wiki.ledger.jira_export' not in sys.modules"
    )

    result = subprocess.run(
        [sys.executable, "-c", command],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )

    assert result.returncode == 0, result.stderr


def test_cli_push_requires_jira_block(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None:
    """Expose the subgroup and reject a push without Jira settings."""
    _local_cli(monkeypatch, service, None)
    runner = CliRunner()

    ledger_help = runner.invoke(wiki, ["ledger", "--help"])
    jira_help = runner.invoke(wiki, ["ledger", "jira", "--help"])
    result = runner.invoke(wiki, ["ledger", "jira", "push"])

    assert ledger_help.exit_code == 0 and "jira" in ledger_help.output
    assert jira_help.exit_code == 0 and "push" in jira_help.output and "status" in jira_help.output
    assert result.exit_code != 0
    assert 'no "jira" block' in result.output


def test_cli_push_dry_run_text_and_json(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None:
    """Render both dry-run formats without constructing a Jira writer."""
    issue_ids = _seed(service)
    _local_cli(monkeypatch, service, JiraSyncSettings(project="PROJ"))

    def _no_writer(settings: Any) -> Any:
        """Fail if the dry-run path tries to construct a writer."""
        raise AssertionError("dry run must not build a writer")

    monkeypatch.setattr("parrot.knowledge.wiki.ledger.jira_export.build_writer", _no_writer)
    runner = CliRunner()
    result = runner.invoke(wiki, ["ledger", "jira", "push", "--dry-run", "--json"])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output[result.output.index("{") :])
    assert payload["dry_run"] is True
    assert sorted(outcome["outcome"] for outcome in payload["outcomes"]) == ["would-create", "would-create"]

    text_result = runner.invoke(wiki, ["ledger", "jira", "push", "--dry-run"])
    assert text_result.exit_code == 0, text_result.output
    assert text_result.output.count("would-create") == 3
    assert issue_ids["a"] in text_result.output and issue_ids["b"] in text_result.output
    assert "Totals:" in text_result.output and "project PROJ, dry run" in text_result.output

    feature_result = runner.invoke(
        wiki,
        ["ledger", "jira", "push", "--dry-run", "--json", "--feature", "FEAT-900"],
    )
    feature_payload = json.loads(feature_result.output[feature_result.output.index("{") :])
    assert [outcome["issue_id"] for outcome in feature_payload["outcomes"]] == [issue_ids["a"]]

    issue_result = runner.invoke(
        wiki,
        ["ledger", "jira", "push", "--dry-run", "--json", "--issue", issue_ids["b"].removeprefix("issue:")],
    )
    issue_payload = json.loads(issue_result.output[issue_result.output.index("{") :])
    assert [outcome["issue_id"] for outcome in issue_payload["outcomes"]] == [issue_ids["b"]]

    close_only_result = runner.invoke(wiki, ["ledger", "jira", "push", "--dry-run", "--close-only"])
    assert close_only_result.exit_code == 0
    assert close_only_result.output == "Nothing to do.\n"


def test_cli_push_nothing_pending_never_builds_writer(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip Jira writer construction when the selected issue needs no action."""
    issue_id = _seed(service)["a"]
    asyncio.run(service.close_issue(issue_id, "done", "agent:test"))
    _local_cli(monkeypatch, service, JiraSyncSettings(project="PROJ"))

    def _no_writer(settings: Any) -> Any:
        """Fail if the no-op path tries to construct a writer."""
        raise AssertionError("no-op push must not build a writer")

    monkeypatch.setattr("parrot.knowledge.wiki.ledger.jira_export.build_writer", _no_writer)
    result = CliRunner().invoke(wiki, ["ledger", "jira", "push", "--close-only", "--issue", issue_id])

    assert result.exit_code == 0, result.output
    assert result.output == "Nothing to do.\n"


def test_cli_push_nothing_pending_json_is_a_report(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None:
    """Render a valid empty PushReport as JSON for a no-op selection."""
    issue_id = _seed(service)["a"]
    asyncio.run(service.close_issue(issue_id, "done", "agent:test"))
    _local_cli(monkeypatch, service, JiraSyncSettings(project="PROJ"))

    def _no_writer(settings: Any) -> Any:
        """Fail if the no-op path tries to construct a writer."""
        raise AssertionError("no-op push must not build a writer")

    monkeypatch.setattr("parrot.knowledge.wiki.ledger.jira_export.build_writer", _no_writer)
    result = CliRunner().invoke(
        wiki,
        ["ledger", "jira", "push", "--close-only", "--issue", issue_id, "--json"],
    )

    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == {
        "project": "PROJ",
        "dry_run": False,
        "epics": {},
        "epics_to_create": [],
        "outcomes": [],
    }


def test_cli_push_unknown_issue_fails(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject an unknown issue id before constructing a Jira writer."""
    _local_cli(monkeypatch, service, JiraSyncSettings(project="PROJ"))

    def _no_writer(settings: Any) -> Any:
        """Fail if validation reaches Jira writer construction."""
        raise AssertionError("unknown issue must not build a writer")

    monkeypatch.setattr("parrot.knowledge.wiki.ledger.jira_export.build_writer", _no_writer)
    result = CliRunner().invoke(wiki, ["ledger", "jira", "push", "--issue", "000000000000"])

    assert result.exit_code == 1
    assert "unknown ledger issue id(s): issue:000000000000" in result.output


def test_cli_push_feature_is_case_insensitive(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None:
    """Treat lower-case and canonical feature filters identically."""
    issue_id = _seed(service)["a"]
    _local_cli(monkeypatch, service, JiraSyncSettings(project="PROJ"))
    runner = CliRunner()

    lower = runner.invoke(wiki, ["ledger", "jira", "push", "--dry-run", "--feature", "feat-900", "--json"])
    canonical = runner.invoke(wiki, ["ledger", "jira", "push", "--dry-run", "--feature", "FEAT-900", "--json"])

    assert lower.exit_code == 0, lower.output
    assert canonical.exit_code == 0, canonical.output
    assert json.loads(lower.output) == json.loads(canonical.output)
    assert [outcome["issue_id"] for outcome in json.loads(lower.output)["outcomes"]] == [issue_id]


def test_cli_push_exit_code_on_error(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exit with code one after rendering a per-issue Jira failure."""
    _seed(service)
    _local_cli(monkeypatch, service, JiraSyncSettings(project="PROJ"))
    monkeypatch.setattr("parrot.knowledge.wiki.ledger.jira_export.build_writer", lambda settings: _FailingWriter())

    result = CliRunner().invoke(wiki, ["ledger", "jira", "push"])

    assert result.exit_code == 1
    assert "error" in result.output
    assert "Jira create failed" in result.output


def test_cli_push_unavailable(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None:
    """Map a missing Jira writer dependency to a Click error."""
    _seed(service)
    _local_cli(monkeypatch, service, JiraSyncSettings(project="PROJ"))

    def _unavailable(settings: Any) -> Any:
        """Raise the exporter-specific unavailable error."""
        raise JiraSyncUnavailable("ai-parrot-tools Jira support is unavailable")

    monkeypatch.setattr("parrot.knowledge.wiki.ledger.jira_export.build_writer", _unavailable)
    result = CliRunner().invoke(wiki, ["ledger", "jira", "push"])

    assert result.exit_code != 0
    assert "ai-parrot-tools Jira support is unavailable" in result.output


def test_cli_push_refuses_remote(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject the Jira subgroup when the selected ledger is remote."""
    monkeypatch.setattr(
        "parrot.knowledge.wiki.remote_cli.remote_or_none",
        lambda path_=None: (service.shared_root, None, object()),
    )
    monkeypatch.setattr(
        LedgerService,
        "from_root",
        classmethod(lambda cls, root=None: (_ for _ in ()).throw(AssertionError("remote opened local ledger"))),
    )

    result = CliRunner().invoke(wiki, ["ledger", "jira", "push"])

    assert result.exit_code != 0
    assert "ledger jira is not supported with a remote ledger" in result.output


def test_cli_status_counts(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None:
    """Count linked, unlinked, and pending-finish issues without Jira configuration."""
    issue_ids = _seed(service)
    asyncio.run(
        service.link_issue(
            issue_ids["a"],
            IssueLinkedPayload(key="PROJ-2", parent_key="PROJ-1", group="FEAT-900"),
            "agent:test",
        )
    )
    asyncio.run(service.close_issue(issue_ids["a"], "done", "agent:test"))
    _local_cli(monkeypatch, service, None)
    runner = CliRunner()

    result = runner.invoke(wiki, ["ledger", "jira", "status", "--json"])

    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == {
        "groups": {
            "FEAT-900": {"linked": 1, "unlinked": 0, "pending_finish": 1},
            "unassigned": {"linked": 0, "unlinked": 1, "pending_finish": 0},
        }
    }

    text_result = runner.invoke(wiki, ["ledger", "jira", "status"])
    assert text_result.exit_code == 0, text_result.output
    assert "FEAT-900  linked 1  unlinked 0  pending-finish 1" in text_result.output
    assert "unassigned  linked 0  unlinked 1  pending-finish 0" in text_result.output
    assert "Totals: linked 1, unlinked 1, pending-finish 1" in text_result.output


def test_cli_status_feature_is_case_insensitive(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None:
    """``status --feature feat-<n>`` counts the same group as the upper-case spelling (issue 6bc2)."""
    _seed(service)
    _local_cli(monkeypatch, service, None)
    runner = CliRunner()

    lower = runner.invoke(wiki, ["ledger", "jira", "status", "--feature", "feat-900", "--json"])
    canonical = runner.invoke(wiki, ["ledger", "jira", "status", "--feature", "FEAT-900", "--json"])

    assert lower.exit_code == 0, lower.output
    assert json.loads(lower.output) == json.loads(canonical.output)
    assert json.loads(lower.output)["groups"]["FEAT-900"]["unlinked"] == 1


def test_cli_push_dry_run_shows_epics_to_create(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None:
    """The text dry run names the Epic a push would create (issue c1b0)."""
    _seed(service)
    _local_cli(monkeypatch, service, JiraSyncSettings(project="PROJ"))

    result = CliRunner().invoke(wiki, ["ledger", "jira", "push", "--dry-run", "--feature", "FEAT-900"])

    assert result.exit_code == 0, result.output
    assert "new-epic  FEAT-900" in result.output
