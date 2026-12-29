"""Publication and recovery tests using local Git repositories."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.sdd.jira_auto import (
    JiraAutoConfigError,
    _linked_source,
    _normalize_remote,
    _source_summary,
    _write_receipt,
    dispatch,
    prepare,
    reconcile,
)


class RecordingWriter:
    """Shared fake Jira writer with controllable search and response failures."""

    def __init__(self) -> None:
        self.created: list[dict[str, Any]] = []
        self.issues: dict[str, list[str]] = {}
        self.lose_next_response = False
        self.search_error = False

    async def find_by_label(self, label: str) -> list[str]:
        """Return recorded keys for ``label`` or raise the requested search failure."""
        if self.search_error:
            raise RuntimeError("search unavailable")
        return list(self.issues.get(label, []))

    async def create(
        self, *, issue_type: str, summary: str, description: str, labels: list[str], parent_key: str | None
    ) -> str:
        """Record one POST, optionally losing its response after the issue exists."""
        key = f"NAV-{len(self.created) + 1}"
        call = {
            "description": description,
            "issue_type": issue_type,
            "labels": labels,
            "parent_key": parent_key,
            "summary": summary,
        }
        self.created.append(call)
        for label in labels:
            self.issues.setdefault(label, []).append(key)
        if self.lose_next_response:
            self.lose_next_response = False
            raise TimeoutError("response lost")
        return key

    async def finish(self, key: str, statuses: list[str], comment: str) -> str | None:
        """Satisfy the writer protocol; automatic creation never calls this method."""
        raise AssertionError("finish must not be called")


def _git(root: Path, *args: str) -> str:
    """Run a successful Git command in a temporary test repository."""
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True)
    return result.stdout


def _repo(tmp_path: Path) -> tuple[Path, Path]:
    """Create a published primary checkout and a linked worktree."""
    remote = tmp_path / "remote.git"
    primary = tmp_path / "primary"
    _git(tmp_path, "init", "--bare", str(remote))
    _git(tmp_path, "clone", str(remote), str(primary))
    _git(primary, "config", "user.email", "test@example.invalid")
    _git(primary, "config", "user.name", "Test")
    (primary / "README.md").write_text("initial\n", encoding="utf-8")
    _git(primary, "add", "README.md")
    _git(primary, "commit", "-m", "initial")
    _git(primary, "branch", "-M", "dev")
    _git(primary, "push", "-u", "origin", "dev")
    worktree = tmp_path / "worktree"
    _git(primary, "worktree", "add", "-b", "feature", str(worktree), "dev")
    return primary, worktree


def _configure(primary: Path, value: object = True) -> None:
    """Configure automatic Jira publication in the primary checkout."""
    (primary / "sdd").mkdir(exist_ok=True)
    (primary / "sdd" / "config.json").write_text(
        json.dumps({"issue_tracker": "jira", "jira_host": "jira.example.invalid", "jira": {"project": "nav"}}),
        encoding="utf-8",
    )
    (primary / ".parrot").mkdir(exist_ok=True)
    (primary / ".parrot" / "config.json").write_text(json.dumps({"sdd_jira_auto_create": value}), encoding="utf-8")


def _clone(remote: Path, path: Path, branch: str) -> Path:
    """Create and configure an independent clone of one published branch."""
    _git(path.parent, "clone", "--branch", branch, str(remote), str(path))
    _git(path, "config", "user.email", "test@example.invalid")
    _git(path, "config", "user.name", "Test")
    _configure(path)
    return path


def _publish_intent(worktree: Path, slug: str = "dispatch-me") -> None:
    """Prepare, commit and publish one spec and its immutable intent."""
    source = _spec(worktree, slug)
    intent = prepare(worktree, source, work_kind="feature")
    assert intent is not None
    _git(worktree, "add", source.relative_to(worktree).as_posix(), intent.relative_to(worktree).as_posix())
    _git(worktree, "commit", "-m", "publish intent")
    _git(worktree, "push", "-u", "origin", "feature")


def _remote_json(root: Path, branch: str, path: str) -> dict[str, str]:
    """Read a JSON object from the current remote branch tip."""
    _git(root, "fetch", "origin", f"refs/heads/{branch}")
    return json.loads(_git(root, "show", f"FETCH_HEAD:{path}"))


def _spec(worktree: Path, slug: str, *, jira: str | None = None) -> Path:
    """Write one new direct spec source."""
    path = worktree / "sdd" / "specs" / f"{slug}.spec.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    jira_line = f"jira: {jira}\n" if jira else ""
    path.write_text(f"---\nfeature_id: FEAT-1\n{jira_line}---\n# {slug}\n", encoding="utf-8")
    return path


def _brief(worktree: Path, slug: str, source_type: str, reference: str) -> Path:
    """Write one standalone or ledger-sourced brief source."""
    path = worktree / "sdd" / "briefs" / f"{slug}.brief.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    ledger_fields = "ledger_issue: issue:abcdef123456\n" if source_type == "ledger" else ""
    path.write_text(
        "---\n"
        f"kind: brief\nslug: {slug}\nkey: {slug}\nbase_branch: dev\n"
        f"source:\n  type: {source_type}\n  ref: {reference}\n"
        f"jira_issue_key: null\n{ledger_fields}created: '2026-12-23'\n---\n# {slug}\n",
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize(
    ("work_kind", "setting", "expected"),
    [
        ("feature", {}, "Feature"),
        ("enhancement", {"feature_issue_type": "Story", "enhancement_issue_type": "Improvement"}, "Improvement"),
        ("hotfix", {"hotfix_issue_type": "Incident"}, "Incident"),
        ("feature", {"feature_issue_type": "Initiative"}, "Initiative"),
    ],
)
def test_prepare_publication(tmp_path: Path, work_kind: str, setting: dict[str, str], expected: str) -> None:
    """Check stable intent creation and every supported type mapping from a linked worktree."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    config = json.loads((primary / "sdd" / "config.json").read_text(encoding="utf-8"))
    config["jira"].update(setting)
    (primary / "sdd" / "config.json").write_text(json.dumps(config), encoding="utf-8")
    source = _spec(worktree, f"new-{work_kind}")

    intent = prepare(worktree, source, work_kind=work_kind)  # type: ignore[arg-type]

    assert intent is not None
    before = intent.read_bytes()
    assert json.loads(before) == {
        "identity": f"new-{work_kind}",
        "issue_type": expected,
        "namespace": "spec",
        "project": "NAV",
        "source": f"sdd/specs/new-{work_kind}.spec.md",
    }
    assert prepare(worktree, source, work_kind=work_kind) == intent  # type: ignore[arg-type]
    assert intent.read_bytes() == before


@pytest.mark.parametrize("value", [False, "true", 1])
def test_prepare_respects_or_rejects_strict_switch(tmp_path: Path, value: object) -> None:
    """False suppresses preparation and malformed setting values fail before any state write."""
    primary, worktree = _repo(tmp_path)
    _configure(primary, value)
    source = _spec(worktree, "switch")

    if value is False:
        assert prepare(worktree, source, work_kind="feature") is None
    else:
        with pytest.raises(JiraAutoConfigError, match="sdd_jira_auto_create"):
            prepare(worktree, source, work_kind="feature")
    assert not (worktree / "sdd" / "state").exists()


def test_prepare_defaults_when_local_switch_file_or_key_is_absent(tmp_path: Path) -> None:
    """A missing local switch file or missing switch key both retain the enabled default."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    (primary / ".parrot" / "config.json").unlink()
    assert prepare(worktree, _spec(worktree, "missing-file"), work_kind="feature") is not None

    (primary / ".parrot" / "config.json").write_text(json.dumps({"other": True}), encoding="utf-8")
    assert prepare(worktree, _spec(worktree, "missing-key"), work_kind="feature") is not None


def test_prepare_rejects_malformed_local_switch_file(tmp_path: Path) -> None:
    """Malformed local configuration identifies the automatic-publication setting before writing state."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    (primary / ".parrot" / "config.json").write_text("{not-json", encoding="utf-8")

    with pytest.raises(JiraAutoConfigError, match="sdd_jira_auto_create"):
        prepare(worktree, _spec(worktree, "malformed"), work_kind="feature")
    assert not (worktree / "sdd" / "state").exists()


def test_prepare_historical_and_adopted_sources(tmp_path: Path) -> None:
    """Historical paths remain ineligible while a Jira source records its adopted key."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    historical = _spec(worktree, "old")
    _git(worktree, "add", historical.relative_to(worktree).as_posix())
    _git(worktree, "commit", "-m", "historic source")
    assert prepare(worktree, historical, work_kind="feature") is None

    source = _spec(worktree, "from-jira", jira="NAV-42")
    intent = prepare(worktree, source, work_kind="feature")
    assert intent is not None
    assert json.loads(intent.read_text(encoding="utf-8"))["adopted_key"] == "NAV-42"


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("**Jira**: NAV-6239", "NAV-6239"),
        ("**Jira**: [NAV-7712](https://jira.example.invalid/browse/NAV-7712)", "NAV-7712"),
        ("**Jira**: TBD", None),
        ("**Jira**: none", None),
        ("## Notes\n**Jira**: NAV-1", None),
    ],
)
def test_prepare_adopts_header_jira_line(tmp_path: Path, header: str, expected: str | None) -> None:
    """A spec header Jira line is adopted; placeholders, later prose and an empty field are not."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    source = _spec(worktree, "header-line")
    source.write_text(f"---\njira:\nbase_branch: dev\n---\n# Title\n\n{header}\n", encoding="utf-8")

    intent = prepare(worktree, source, work_kind="feature")

    assert intent is not None
    assert json.loads(intent.read_text(encoding="utf-8")).get("adopted_key") == expected


def test_prepare_rejects_renamed_and_recreated_historical_sources(tmp_path: Path) -> None:
    """A path rename or later recreation cannot turn an already published source into a new artifact."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    original = _spec(worktree, "old-name")
    _git(worktree, "add", original.relative_to(worktree).as_posix())
    _git(worktree, "commit", "-m", "original source")
    renamed = original.with_name("new-name.spec.md")
    _git(worktree, "mv", original.relative_to(worktree).as_posix(), renamed.relative_to(worktree).as_posix())
    _git(worktree, "commit", "-m", "rename source")
    assert prepare(worktree, renamed, work_kind="feature") is None

    recreated = _spec(worktree, "old-name")
    assert prepare(worktree, recreated, work_kind="feature") is None


def test_prepare_adopts_jira_briefs_and_skips_ledger_repairs(tmp_path: Path) -> None:
    """Jira briefs adopt their source key while ledger repair briefs leave group creation to the ledger producer."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)

    jira_intent = prepare(worktree, _brief(worktree, "hotfix-brief", "jira", "NAV-77"), work_kind="hotfix")
    assert jira_intent is not None
    assert json.loads(jira_intent.read_text(encoding="utf-8"))["adopted_key"] == "NAV-77"
    repair = _brief(worktree, "repair-brief", "ledger", "issue:abcdef123456")
    assert prepare(worktree, repair, work_kind="hotfix") is None


@pytest.mark.asyncio
async def test_dispatch_ambiguous(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Lose a POST response and verify search-only recovery from another clone."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    _publish_intent(worktree)
    second = _clone(tmp_path / "remote.git", tmp_path / "second", "feature")
    writer = RecordingWriter()
    writer.lose_next_response = True
    monkeypatch.setattr("parrot.sdd.jira_auto.build_writer", lambda settings: writer)

    assert await dispatch(worktree, "feature") == 1
    assert len(writer.created) == 1
    sending = _remote_json(worktree, "sdd-jira-receipts", "receipts/spec/dispatch-me.json")
    assert sending["status"] == "sending"
    assert "key" not in sending

    assert await dispatch(second, "feature") == 0
    assert len(writer.created) == 1
    confirmed = _remote_json(second, "sdd-jira-receipts", "receipts/spec/dispatch-me.json")
    assert confirmed["status"] == "confirmed"
    assert confirmed["key"] == "NAV-1"
    _git(second, "fetch", "origin", "refs/heads/feature")
    linked_source = _git(second, "show", "FETCH_HEAD:sdd/specs/dispatch-me.spec.md")
    assert "jira: NAV-1" in linked_source


@pytest.mark.asyncio
async def test_dispatch_racing_clones_create_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Independent publishers contend on the receipt CAS and never POST twice."""
    primary, first = _repo(tmp_path)
    _configure(primary)
    _publish_intent(first, "racing")
    second = _clone(tmp_path / "remote.git", tmp_path / "racing-second", "feature")
    writer = RecordingWriter()
    monkeypatch.setattr("parrot.sdd.jira_auto.build_writer", lambda settings: writer)

    await asyncio.gather(dispatch(first, "feature"), dispatch(second, "feature"))
    assert len(writer.created) == 1
    assert await dispatch(second, "feature", identity="racing") == 0
    assert len(writer.created) == 1
    receipt = _remote_json(second, "sdd-jira-receipts", "receipts/spec/racing.json")
    assert receipt["status"] == "confirmed"
    assert receipt["key"] == "NAV-1"


@pytest.mark.asyncio
async def test_dispatch_failed_publication_and_search_never_post(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An absent source ref and an unavailable search both fail before Jira creation."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    writer = RecordingWriter()
    monkeypatch.setattr("parrot.sdd.jira_auto.build_writer", lambda settings: writer)

    with pytest.raises(RuntimeError, match="cannot resolve published ref"):
        await dispatch(worktree, "not-pushed")
    assert writer.created == []

    _publish_intent(worktree, "search-failure")
    writer.search_error = True
    assert await dispatch(worktree, "feature", identity="search-failure") == 1
    assert writer.created == []
    assert _git(worktree, "ls-remote", "--heads", "origin", "refs/heads/sdd-jira-receipts") == ""


@pytest.mark.asyncio
async def test_dispatch_multiple_matches_and_adopted_key_do_not_post(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ambiguous search is a conflict while an explicit Jira source is adopted directly."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    _publish_intent(worktree, "multiple")
    writer = RecordingWriter()
    monkeypatch.setattr("parrot.sdd.jira_auto.build_writer", lambda settings: writer)
    label = next(iter((await _labels_for_dispatch(worktree, writer, monkeypatch))))
    writer.issues[label] = ["NAV-3", "NAV-4"]

    assert await dispatch(worktree, "feature", identity="multiple") == 1
    assert writer.created == []

    adopted_source = _spec(worktree, "adopted", jira="NAV-88")
    adopted_intent = prepare(worktree, adopted_source, work_kind="feature")
    assert adopted_intent is not None
    _git(
        worktree,
        "add",
        adopted_source.relative_to(worktree).as_posix(),
        adopted_intent.relative_to(worktree).as_posix(),
    )
    _git(worktree, "commit", "-m", "publish adopted intent")
    _git(worktree, "push", "origin", "feature")
    assert await dispatch(worktree, "feature", identity="adopted") == 0
    assert writer.created == []
    receipt = _remote_json(worktree, "sdd-jira-receipts", "receipts/spec/adopted.json")
    assert receipt["key"] == "NAV-88"
    assert receipt["status"] == "confirmed"


async def _labels_for_dispatch(root: Path, writer: RecordingWriter, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Capture the deterministic search label without permitting a create."""
    labels: list[str] = []
    original = writer.find_by_label

    async def capture(label: str) -> list[str]:
        labels.append(label)
        raise RuntimeError("capture")

    monkeypatch.setattr(writer, "find_by_label", capture)
    assert await dispatch(root, "feature", identity="multiple") == 1
    monkeypatch.setattr(writer, "find_by_label", original)
    return labels


@pytest.mark.parametrize(
    "remote",
    [
        "git@Example.com:org/repo.git",
        "ssh://git@example.com:22/org/repo.git",
        "https://token@example.com/org/repo",
        "https://example.com/org/repo.git/",
    ],
)
def test_remote_identity_ignores_url_spelling(remote: str) -> None:
    """Every spelling of one repository yields the same dedupe identity."""
    assert _normalize_remote(remote) == "example.com/org/repo"


def test_link_only_edits_frontmatter() -> None:
    """A ``jira:`` line in the document body is never rewritten."""
    text = "---\ntype: feature\n---\n# T\n\n```yaml\njira:\n  project: NAV\n```\n"

    linked = _linked_source(text, "spec", "NAV-9")

    assert linked == text.replace("---\ntype", "---\njira: NAV-9\ntype")


@pytest.mark.asyncio
async def test_dispatch_retries_rejected_type_and_skips_stale_mapping_for_confirmed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rejected create is retryable, and a later mapping change does not disturb confirmed work."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    _publish_intent(worktree, "rejected")
    writer = RecordingWriter()
    monkeypatch.setattr("parrot.sdd.jira_auto.build_writer", lambda settings: writer)
    original = writer.create

    class Rejected(Exception):
        status_code = 400

    async def reject(**kwargs: object) -> str:
        raise Rejected("type not allowed")

    monkeypatch.setattr(writer, "create", reject)
    assert await dispatch(worktree, "feature") == 1
    assert _remote_json(worktree, "sdd-jira-receipts", "receipts/spec/rejected.json")["status"] == "rejected"

    monkeypatch.setattr(writer, "create", original)
    assert await dispatch(worktree, "feature") == 0
    assert len(writer.created) == 1

    config_path = primary / "sdd" / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["jira"]["feature_issue_type"] = "Story"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    assert await dispatch(worktree, "feature") == 0
    assert len(writer.created) == 1


def test_source_summary_skips_template_comments_and_metadata() -> None:
    """YAML comments, HTML comments and metadata blocks never become the title or description."""
    text = (
        "---\n# SDD flow type and base branch.\ntype: feature\n---\n\n<!-- note -->\n# Feature Specification: Demo\n\n"
        "**Feature ID**: FEAT-1\n**Date**: today\n\n---\n\n## 1. Motivation\n\n> Why does this exist?\n\n"
        "### Problem Statement\n<!--\n# hidden\n-->\nPeople forget tickets.\n"
    )

    summary, description = _source_summary({"identity": "demo", "namespace": "spec"}, text)

    assert summary == "[demo] Feature Specification: Demo"
    assert description.endswith("\n\nPeople forget tickets.")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "error", "detail"),
    [
        (None, ValueError("Issue type 'Feature' is not valid"), "project NAV rejected type Feature"),
        (403, RuntimeError("forbidden"), "not authorized to create in project NAV"),
    ],
)
async def test_dispatch_records_refusal_before_write_as_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status_code: int | None, error: Exception, detail: str
) -> None:
    """A refusal that cannot have created a ticket leaves a retryable receipt."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    _publish_intent(worktree, "refused")
    writer = RecordingWriter()
    monkeypatch.setattr("parrot.sdd.jira_auto.build_writer", lambda settings: writer)
    original = writer.create
    if status_code is not None:
        error.status_code = status_code  # type: ignore[attr-defined]

    async def refuse(**kwargs: object) -> str:
        raise error

    monkeypatch.setattr(writer, "create", refuse)
    assert await dispatch(worktree, "feature") == 1
    receipt = _remote_json(worktree, "sdd-jira-receipts", "receipts/spec/refused.json")
    assert (receipt["status"], receipt["detail"]) == ("rejected", detail)

    monkeypatch.setattr(writer, "create", original)
    assert await dispatch(worktree, "feature") == 0
    assert len(writer.created) == 1


def test_prepare_repair_brief_references_group_bug(tmp_path: Path) -> None:
    """A ledger repair brief names its group's confirmed Bug and creates no intent of its own."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    service = LedgerService.from_dir(primary / ".parrot" / "ledger")
    issue_id = asyncio.run(
        service.open_issue(
            title="defect",
            body="body",
            kind="bug",
            severity="minor",
            discovered_from="spec:FEAT-77",
            about=[],
            actor="agent:test",
        )
    )
    receipt = {"identity": "FEAT-77", "key": "NAV-9", "namespace": "group", "status": "confirmed"}
    assert _write_receipt(worktree, None, {"identity": "FEAT-77", "namespace": "group"}, receipt)
    brief = _brief(worktree, "repair-brief", "ledger", issue_id)
    brief.write_text(brief.read_text(encoding="utf-8").replace("issue:abcdef123456", issue_id), encoding="utf-8")

    assert prepare(worktree, brief, work_kind="hotfix") is None
    assert prepare(worktree, brief, work_kind="hotfix") is None
    assert brief.read_text(encoding="utf-8").count("**Jira group**: NAV-9") == 1
    assert not (worktree / "sdd" / "state" / "jira-auto").exists()


def test_prepare_rejects_edited_uncommitted_rename(tmp_path: Path) -> None:
    """Renaming and editing a published spec in one step does not make it new."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    original = _spec(worktree, "old-name")
    original.write_text(original.read_text(encoding="utf-8") + "body line\n" * 20, encoding="utf-8")
    _git(worktree, "add", original.relative_to(worktree).as_posix())
    _git(worktree, "commit", "-m", "original source")
    renamed = original.with_name("new-name.spec.md")
    original.rename(renamed)
    renamed.write_text(renamed.read_text(encoding="utf-8") + "one more line\n", encoding="utf-8")

    assert prepare(worktree, renamed, work_kind="feature") is None
    assert not _git(worktree, "diff", "--cached", "--name-only")


@pytest.mark.asyncio
async def test_dispatch_settles_confirmed_intent_whose_source_is_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A deleted source cannot keep a confirmed intent pending forever."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    _publish_intent(worktree)
    _git(worktree, "rm", "sdd/specs/dispatch-me.spec.md")
    _git(worktree, "commit", "-m", "drop source")
    _git(worktree, "push", "origin", "feature")
    writer = RecordingWriter()
    monkeypatch.setattr("parrot.sdd.jira_auto.build_writer", lambda settings: writer)

    assert await dispatch(worktree, "feature") == 0
    assert await dispatch(worktree, "feature") == 0
    assert len(writer.created) == 1


@pytest.mark.parametrize(
    ("key", "status"),
    [("NAV-5", "confirmed"), (None, "rejected")],
)
def test_reconcile_settles_only_uncertain_claims(tmp_path: Path, key: str | None, status: str) -> None:
    """An operator confirms or releases a ``sending`` claim and cannot touch any other state."""
    _, worktree = _repo(tmp_path)
    intent = {"identity": "stuck", "namespace": "spec"}
    assert reconcile(worktree, "spec", "stuck", key=key) == 1
    claim = {**intent, "claim_id": "abc", "status": "sending"}
    assert _write_receipt(worktree, None, intent, claim)

    assert reconcile(worktree, "spec", "stuck", key=key) == 0
    assert _remote_json(worktree, "sdd-jira-receipts", "receipts/spec/stuck.json")["status"] == status
    assert reconcile(worktree, "spec", "stuck", key=key) == 1


def test_prepare_accepts_plan_source(tmp_path: Path) -> None:
    """FEAT-1092 AC15: a plan-lane document is a brief source; any other suffix is still refused."""
    primary, worktree = _repo(tmp_path)
    _configure(primary)
    brief = _brief(worktree, "planned", "text", "demo")
    plan = brief.rename(brief.with_name("planned.plan.md"))

    intent = prepare(worktree, plan, work_kind="hotfix")

    assert intent is not None
    recorded = json.loads(intent.read_text(encoding="utf-8"))
    assert (recorded["namespace"], recorded["source"]) == ("brief", "sdd/briefs/planned.plan.md")
    with pytest.raises(ValueError, match="must end in"):
        prepare(worktree, plan.rename(plan.with_name("planned.notes.md")), work_kind="hotfix")
