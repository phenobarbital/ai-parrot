"""Multi-repository GitHubReviewer regression tests (FEAT-1014)."""

from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, MagicMock

from parrot.bots import github_reviewer
from parrot.bots.github_reviewer import GitHubReviewer
from parrot.integrations.core.queued import CommandUsageError

WATCHED = ("acme/primary", "acme/second", "acme/third")


def _make_reviewer(monkeypatch: pytest.MonkeyPatch, repository: str = "acme/primary", **kwargs):
    """Build a real GitHubReviewer with external initialization mocked out."""
    monkeypatch.setattr(github_reviewer.Agent, "__init__", lambda self, **kw: None)
    monkeypatch.setattr(GitHubReviewer, "_apply_google_api_key", lambda self, explicit=None: False)
    return GitHubReviewer(repository, **kwargs)


def test_single_repository_form_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify single repository form unchanged."""
    reviewer = _make_reviewer(monkeypatch, "o/a")
    assert reviewer.repositories == ("o/a",)
    assert reviewer._watched_list_configured is False


def test_repositories_primary_first_and_deduped(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify repositories primary first and deduped."""
    reviewer = _make_reviewer(monkeypatch, "o/a", repositories=["o/b", "O/A"])
    assert reviewer.repositories == ("o/a", "o/b")
    assert reviewer._watched_list_configured is True


def test_malformed_slug_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify malformed slug rejected."""
    with pytest.raises(ValueError):
        _make_reviewer(monkeypatch, "o/a", repositories=["not-a-slug"])
    with pytest.raises(ValueError):
        _make_reviewer(monkeypatch, "o/a", repositories=[123])


def test_cache_key_collision_rejected_before_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify cache key collision rejected before startup."""
    # primary/additional collision, wiki disabled by default (no wiki kwargs).
    with pytest.raises(ValueError) as excinfo:
        _make_reviewer(monkeypatch, "acme-tools/service", repositories=["acme/tools-service"])
    assert "acme-tools/service" in str(excinfo.value)
    assert "acme/tools-service" in str(excinfo.value)

    # additional/additional collision.
    with pytest.raises(ValueError) as excinfo2:
        _make_reviewer(monkeypatch, "acme/primary", repositories=["acme-tools/service", "acme/tools-service"])
    assert "acme-tools/service" in str(excinfo2.value)
    assert "acme/tools-service" in str(excinfo2.value)


def test_cache_key_validation_preserves_case_deduplication(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify cache key validation preserves case deduplication."""
    reviewer = _make_reviewer(monkeypatch, "acme/service", repositories=["ACME/SERVICE"])
    assert reviewer.repositories == ("acme/service",)
    assert reviewer._watched_list_configured is False

    # Distinct non-colliding repositories remain valid.
    reviewer2 = _make_reviewer(monkeypatch, "acme/primary", repositories=["acme/second", "acme/third"])
    assert reviewer2.repositories == WATCHED
    assert reviewer2._watched_list_configured is True


@pytest.mark.asyncio
async def test_command_allowlist_uses_watched_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify command allowlist uses watched list."""
    reviewer = _make_reviewer(monkeypatch, "acme/primary", repositories=["acme/second"])
    assert reviewer._command_allowlist() == ("acme/primary", "acme/second")
    # /review_pr refuses an unwatched repository.
    with pytest.raises(CommandUsageError, match="not enabled for this command"):
        await reviewer._prepare_review_pr("https://github.com/other/repo/pull/1")
    # /pr_review refuses an unwatched repository.
    with pytest.raises(CommandUsageError, match="not enabled for this command"):
        await reviewer._prepare_pr_review("https://github.com/other/repo/pull/1")
    # A watched repository is accepted.
    prepared = await reviewer._prepare_review_pr("https://github.com/acme/second/pull/3")
    assert prepared.dedup_key == "review_pr:acme/second#3"


@pytest.mark.asyncio
async def test_command_allowlist_none_without_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify command allowlist none without list."""
    reviewer = _make_reviewer(monkeypatch, "acme/primary")
    assert reviewer._command_allowlist() is None
    # Any repository is accepted.
    prepared = await reviewer._prepare_review_pr("https://github.com/other/repo/pull/1")
    assert prepared.dedup_key == "review_pr:other/repo#1"


@pytest.mark.asyncio
async def test_explicit_allowed_repositories_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify explicit allowed repositories wins."""
    reviewer = _make_reviewer(monkeypatch, "acme/primary", repositories=["acme/second"])
    reviewer.allowed_repositories = ("acme/only",)
    assert reviewer._command_allowlist() == ("acme/only",)
    # The explicit allowlist overrides the watched set: a watched repo not in
    # the explicit list is refused, the explicit one is accepted.
    with pytest.raises(CommandUsageError, match="not enabled for this command"):
        await reviewer._prepare_review_pr("https://github.com/acme/second/pull/3")
    prepared = await reviewer._prepare_review_pr("https://github.com/acme/only/pull/3")
    assert prepared.dedup_key == "review_pr:acme/only#3"
