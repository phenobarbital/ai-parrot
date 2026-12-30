"""Exercise both privacy modes against synthetic Git repositories."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from parrot.sdd.scripts import check_sdd_privacy as guard


def _git(repo: Path, *arguments: str) -> None:
    subprocess.run(["git", "-C", str(repo), *arguments], check=True, capture_output=True)


def _commit(repo: Path, name: str, text: str, message: str = "change") -> None:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    _git(repo, "add", name)
    _git(repo, "commit", "-m", message)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate Git identity, config, working directory and private inputs."""
    monkeypatch.delenv(guard.TERMS_ENV, raising=False)
    repository = tmp_path / "repo"
    repository.mkdir()
    _git(repository, "init", "-b", "dev")
    _git(repository, "config", "user.name", "Synthetic Tester")
    _git(repository, "config", "user.email", "tester@example.com")
    _git(repository, "config", "commit.gpgsign", "false")
    _commit(repository, "README.md", "baseline\n", "baseline")
    _git(repository, "update-ref", "refs/remotes/origin/dev", "HEAD")
    monkeypatch.chdir(repository)
    return repository


def test_forbidden_paths() -> None:
    """Check exact paths, prefix lookalikes, Jira and artifact exceptions."""
    findings = guard.forbidden_paths(
        [
            ".parrot/private-terms.txt",
            ".parrot/research/report.bin",
            "artifacts/private/run/input.txt",
            "sdd/state/FEAT-1096/raw.txt",
            "sdd/state/jira-auto/intent.json",
            "sdd/tasks/e2e/run.txt",
            "artifacts/privateish.txt",
            ".parrot/research-data.txt",
            "sdd/stateful.txt",
        ]
    )
    assert {finding.path for finding in findings} == {
        ".parrot/private-terms.txt",
        ".parrot/research/report.bin",
        "artifacts/private/run/input.txt",
        "sdd/state/FEAT-1096/raw.txt",
    }
    assert all(finding.line == 0 and finding.blocking for finding in findings)


def test_staged_private_path_blocks_without_reading_terms(repo: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A staged terms file blocks before local content is parsed."""
    terms = repo / ".parrot" / "private-terms.txt"
    terms.parent.mkdir()
    terms.write_text("Synthetic Customer\n", encoding="utf-8")
    _git(repo, "add", "-f", str(terms.relative_to(repo)))
    assert guard.main(["--staged"]) == 1
    assert "Synthetic Customer" not in caplog.text
    assert ".parrot/private-terms.txt" in caplog.text


def test_staged_scan_uses_index_and_redacts_all_match_kinds(
    repo: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The staged patch, not an unstaged worktree edit, drives every content check."""
    secret = "synthetic-credential-value-1234"
    monkeypatch.setenv(guard.TERMS_ENV, "Synthetic Customer")
    env = repo / "env"
    env.mkdir()
    (env / ".env").write_text(f"API_TOKEN={secret}\n", encoding="utf-8")
    document = repo / "sdd" / "specs" / "doc.md"
    document.parent.mkdir(parents=True)
    document.write_text("clean\n", encoding="utf-8")
    _git(repo, "add", str(document.relative_to(repo)))
    document.write_text("Synthetic Customer person@private.example.invalid-domain\n", encoding="utf-8")
    assert guard.main(["--staged"]) == 0

    caplog.clear()
    document.write_text(f"Synthetic Customer person@private.example.invalid-domain {secret}\n", encoding="utf-8")
    _git(repo, "add", str(document.relative_to(repo)))
    document.write_text("clean\n", encoding="utf-8")
    assert guard.main(["--staged"]) == 1
    assert "kind=private-term" in caplog.text
    assert "kind=email" in caplog.text
    assert "kind=credential" in caplog.text
    assert secret not in caplog.text
    assert "Synthetic Customer" not in caplog.text
    assert "person@private.example.invalid-domain" not in caplog.text


def test_scan_lines_boundaries_and_generated_exceptions() -> None:
    """Terms obey running-text boundaries and generated exports only warn."""
    lines = [
        ("sdd/specs/doc.md", 3, "Synthetic Customer."),
        ("sdd/specs/doc.md", 4, "Synthetic-Customer and synthetic/customer"),
        ("sdd/specs/doc.md", 5, "schema.synthetic_customer"),
        ("sdd/ledger/export.json", 6, "Synthetic Customer and person@private.example"),
        ("sdd/specs/doc.md", 7, "secret-value"),
    ]
    findings = guard.scan_lines(lines, terms=["Synthetic Customer"], secrets=["secret-value"])
    assert [(finding.path, finding.line, finding.kind, finding.blocking) for finding in findings] == [
        ("sdd/specs/doc.md", 3, "private-term", True),
        ("sdd/ledger/export.json", 6, "private-term", False),
        ("sdd/specs/doc.md", 7, "credential", True),
    ]


def test_email_allowlist_and_versions() -> None:
    """Reserved domains, SSH addresses and package versions are allowed."""
    clean = [
        ("sdd/specs/doc.md", 1, "a@sample.example b@sample.test c@sample.invalid"),
        ("sdd/specs/doc.md", 2, "users.noreply.github.com noreply@anthropic.com git@host"),
        ("sdd/specs/doc.md", 3, "pkg@1.0.0.js pkg@1 pkg@1.2.3-rc.1 pkg@2.0.0-beta.2"),
    ]
    blocked = [("sdd/specs/doc.md", 4, "person@private.example.invalid-domain")]
    assert guard.scan_lines(clean, terms=[], secrets=[]) == []
    assert [finding.kind for finding in guard.scan_lines(blocked, terms=[], secrets=[])] == ["email"]


@pytest.mark.parametrize("address", ["person@private.co.", "person@123.co", "person@10.example.co"])
def test_disallowed_email_boundaries(address: str) -> None:
    """Sentence punctuation and numeric domain labels must not hide an address."""
    findings = guard.scan_lines([("sdd/specs/doc.md", 1, f"Contact {address}")], terms=[], secrets=[])
    assert [(finding.kind, finding.blocking) for finding in findings] == [("email", True)]


@pytest.mark.parametrize("setting", ["diff.mnemonicPrefix", "diff.noPrefix"])
def test_patch_prefix_settings(repo: Path, setting: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A user's diff formatting must not change the path seen by either guard mode."""
    monkeypatch.setenv(guard.TERMS_ENV, "Synthetic Customer")
    _git(repo, "config", setting, "true")
    document = repo / "sdd" / "doc.md"
    document.parent.mkdir()
    document.write_text("Synthetic Customer\n", encoding="utf-8")
    _git(repo, "add", "sdd/doc.md")
    assert guard.main(["--staged"]) == 1
    _git(repo, "commit", "-m", "synthetic")
    assert guard.main(["--base", "origin/dev"]) == 1


def test_history_detects_reverted_addition_and_missing_base(
    repo: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """An added private term remains visible after a later removal."""
    monkeypatch.setenv(guard.TERMS_ENV, "Synthetic Customer")
    _commit(repo, "sdd/specs/research.md", "Synthetic Customer\n")
    added_commit = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    _commit(repo, "sdd/specs/research.md", "clean\n")
    assert guard.main(["--base", "origin/dev"]) == 1
    assert f"commit={added_commit}" in caplog.text
    assert guard.main(["--base", "origin/missing"]) == 2
    assert "Synthetic Customer" not in caplog.text


def test_short_term_is_an_error(repo: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """Reject invalid configuration by line number alone."""
    monkeypatch.setenv(guard.TERMS_ENV, "valid\nxy\n")
    assert guard.main(["--staged"]) == 2
    assert "line 2" in caplog.text
    assert "xy" not in caplog.text


def test_missing_configuration_prints_notices(repo: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Missing local inputs skip only their corresponding content checks."""
    assert guard.main(["--staged"]) == 0
    assert "credential check skipped" in caplog.text
    assert "private-term check skipped" in caplog.text
