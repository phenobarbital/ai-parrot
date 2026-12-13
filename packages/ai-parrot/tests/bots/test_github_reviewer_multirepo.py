"""Multi-repository GitHubReviewer regression tests (FEAT-1014)."""

from __future__ import annotations

import asyncio
import base64
import inspect
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from unittest.mock import AsyncMock, MagicMock

from parrot import conf
from parrot.bots import github_reviewer
from parrot.bots.github_reviewer import FullPRReview, FullReviewContext, GitHubReviewer, PRReviewResult
from parrot.clients.base import AbstractClient
from parrot.tools.manager import ToolManager
from parrot.tools.toolkit import AbstractToolkit
from parrot_tools import gittoolkit as gittoolkit_module
from parrot_tools.gittoolkit import (
    ContributorStats,
    ContributorWeek,
    GitToolkit,
    StatsNotReadyError,
    WeeklyCodeFrequency,
)
from parrot.integrations.core.queued import CommandUsageError
from parrot.knowledge.wiki.repo_cache import RepoCachePaths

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


# ---------------------------------------------------------------------------
# M2: Webhook admission, subscriptions and instance claims (TASK-6380)
# ---------------------------------------------------------------------------


class _HookEvent:
    """Stand-in for HookEvent — only the fields handle_hook_event reads."""

    def __init__(self, event_type: str, payload: dict) -> None:
        self.event_type = event_type
        self.payload = payload


def _attach_app(reviewer, hook=None) -> dict:
    """Give a reviewer a real app mapping with a registered webhook hook."""
    app: dict = {}
    app[GitHubReviewer.WEBHOOK_APP_KEY] = hook if hook is not None else MagicMock()
    reviewer.app = app
    return app


@pytest.mark.asyncio
async def test_hook_admits_watched_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """A delivery for a non-primary watched repository reaches review_pull_request."""
    reviewer = _make_reviewer(monkeypatch, "acme/primary", repositories=["acme/second", "acme/third"])
    reviewer.logger = MagicMock()
    _attach_app(reviewer)
    await reviewer._attach_webhook_listener()

    captured: list = []

    async def fake_review(payload):
        captured.append(payload)
        return {"status": "reviewed"}

    reviewer.review_pull_request = fake_review
    out = await reviewer.handle_hook_event(
        _HookEvent("github.pr_opened", {"repository": "ACME/Second", "pr_number": 7})
    )
    assert out == {"status": "reviewed"}
    assert captured and captured[0]["pr_number"] == 7


@pytest.mark.asyncio
async def test_hook_drops_unwatched_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """A delivery for any other repository returns None and is not reviewed."""
    reviewer = _make_reviewer(monkeypatch, "acme/primary", repositories=["acme/second"])
    reviewer.logger = MagicMock()
    _attach_app(reviewer)
    await reviewer._attach_webhook_listener()

    reviewer.review_pull_request = AsyncMock()
    out = await reviewer.handle_hook_event(_HookEvent("github.pr_opened", {"repository": "other/repo", "pr_number": 1}))
    assert out is None
    reviewer.review_pull_request.assert_not_called()


@pytest.mark.asyncio
async def test_subscription_covers_every_watched_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """ensure_webhook is called once per watched repository."""
    reviewer = _make_reviewer(
        monkeypatch,
        "acme/primary",
        repositories=["acme/second", "acme/third"],
        webhook_public_url="https://hooks.example.com/github",
    )
    reviewer.logger = MagicMock()
    _attach_app(reviewer)
    await reviewer._attach_webhook_listener()
    reviewer.git_toolkit = MagicMock()
    reviewer.git_toolkit.ensure_webhook = AsyncMock(return_value={"status": "created"})

    await reviewer._ensure_webhook_subscription()

    assert reviewer.git_toolkit.ensure_webhook.await_count == 3
    subscribed = [call.kwargs["repository"] for call in reviewer.git_toolkit.ensure_webhook.await_args_list]
    assert subscribed == ["acme/primary", "acme/second", "acme/third"]


@pytest.mark.asyncio
async def test_subscription_failure_does_not_stop_others(monkeypatch: pytest.MonkeyPatch) -> None:
    """One failing repository is logged; the rest are subscribed."""
    reviewer = _make_reviewer(
        monkeypatch,
        "acme/primary",
        repositories=["acme/second", "acme/third"],
        webhook_public_url="https://hooks.example.com/github",
    )
    reviewer.logger = MagicMock()
    _attach_app(reviewer)
    await reviewer._attach_webhook_listener()
    reviewer.git_toolkit = MagicMock()

    async def flaky_ensure(*, webhook_url, repository, secret, events):
        if repository == "acme/second":
            raise RuntimeError("boom")
        return {"status": "created"}

    reviewer.git_toolkit.ensure_webhook = flaky_ensure

    await reviewer._ensure_webhook_subscription()

    info_text = " ".join(str(call) for call in reviewer.logger.info.call_args_list)
    assert "acme/primary" in info_text
    # The failure was logged as a warning naming the failing repository.
    warning_text = " ".join(str(call) for call in reviewer.logger.warning.call_args_list)
    assert "acme/second" in warning_text
    # The third repository was still subscribed after the failure.
    assert "acme/third" in info_text


@pytest.mark.asyncio
async def test_overlap_first_instance_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    """The later instance drops the shared repository, logs ERROR, and does not review or subscribe it."""
    first = _make_reviewer(monkeypatch, "acme/primary", repositories=["acme/shared"])
    first.logger = MagicMock()
    first.agent_id = "first-agent"
    app = _attach_app(first)
    await first._attach_webhook_listener()

    second = _make_reviewer(monkeypatch, "acme/shared", repositories=["acme/other"])
    second.logger = MagicMock()
    second.agent_id = "second-agent"
    second.app = app
    await second._attach_webhook_listener()

    # The overlap was logged at ERROR naming both agent ids.
    error_text = " ".join(str(call) for call in second.logger.error.call_args_list)
    assert "acme/shared" in error_text
    assert "first-agent" in error_text
    assert "second-agent" in error_text

    # The second instance does not handle the shared repository...
    second.review_pull_request = AsyncMock()
    out = await second.handle_hook_event(_HookEvent("github.pr_opened", {"repository": "acme/shared", "pr_number": 1}))
    assert out is None
    second.review_pull_request.assert_not_called()

    # ...but keeps its other repository.
    captured: list = []

    async def fake_review(payload):
        captured.append(payload)
        return {"status": "ok"}

    second.review_pull_request = fake_review
    out = await second.handle_hook_event(_HookEvent("github.pr_opened", {"repository": "acme/other", "pr_number": 2}))
    assert out == {"status": "ok"}
    assert captured and captured[0]["pr_number"] == 2

    # The first instance still owns and handles the shared repository.
    first.review_pull_request = fake_review
    out = await first.handle_hook_event(_HookEvent("github.pr_opened", {"repository": "acme/shared", "pr_number": 3}))
    assert out == {"status": "ok"}

    # The second instance subscribes only its owned repository.
    second.webhook_public_url = "https://hooks.example.com/github"
    second.git_toolkit = MagicMock()
    second.git_toolkit.ensure_webhook = AsyncMock(return_value={"status": "created"})
    await second._ensure_webhook_subscription()
    subscribed = [call.kwargs["repository"] for call in second.git_toolkit.ensure_webhook.await_args_list]
    assert subscribed == ["acme/other"]


@pytest.mark.asyncio
async def test_overlap_same_agent_id_still_first_instance_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two distinct instances with the same agent id: only the first owns the overlap."""
    first = _make_reviewer(monkeypatch, "acme/primary", repositories=["acme/shared"])
    first.logger = MagicMock()
    first.agent_id = "same-agent"
    app = _attach_app(first)
    await first._attach_webhook_listener()

    second = _make_reviewer(monkeypatch, "acme/shared", repositories=["acme/other"])
    second.logger = MagicMock()
    second.agent_id = "same-agent"  # identical id, distinct object
    second.app = app
    await second._attach_webhook_listener()

    # Equal agent ids do not imply equal objects: the second instance lost the overlap.
    assert app[GitHubReviewer.WEBHOOK_REPOSITORIES_KEY]["acme/shared"] is first
    assert second._handles_webhook_for("acme/shared") is False
    # ...but keeps its non-overlapping claim.
    assert app[GitHubReviewer.WEBHOOK_REPOSITORIES_KEY]["acme/other"] is second
    assert second._handles_webhook_for("acme/other") is True

    # Only the first subscribes/reviews the overlapping repository.
    second.review_pull_request = AsyncMock()
    out = await second.handle_hook_event(_HookEvent("github.pr_opened", {"repository": "acme/shared", "pr_number": 1}))
    assert out is None
    second.review_pull_request.assert_not_called()

    second.webhook_public_url = "https://hooks.example.com/github"
    second.git_toolkit = MagicMock()
    second.git_toolkit.ensure_webhook = AsyncMock(return_value={"status": "created"})
    await second._ensure_webhook_subscription()
    subscribed = [call.kwargs["repository"] for call in second.git_toolkit.ensure_webhook.await_args_list]
    assert subscribed == ["acme/other"]


@pytest.mark.asyncio
async def test_same_instance_reattach_preserves_claims(monkeypatch: pytest.MonkeyPatch) -> None:
    """Repeated attachment of the identical object preserves claims and one listener."""
    reviewer = _make_reviewer(monkeypatch, "acme/primary", repositories=["acme/second"])
    reviewer.logger = MagicMock()
    app = _attach_app(reviewer)

    # An unclaimed repository is not handled before attachment.
    assert reviewer._handles_webhook_for("acme/primary") is False
    reviewer.review_pull_request = AsyncMock()
    out = await reviewer.handle_hook_event(
        _HookEvent("github.pr_opened", {"repository": "acme/primary", "pr_number": 1})
    )
    assert out is None
    reviewer.review_pull_request.assert_not_called()

    await reviewer._attach_webhook_listener()
    await reviewer._attach_webhook_listener()

    claims = app[GitHubReviewer.WEBHOOK_REPOSITORIES_KEY]
    assert claims["acme/primary"] is reviewer
    assert claims["acme/second"] is reviewer
    # One listener registration, no overlap errors on reattachment.
    listeners = app[GitHubReviewer.WEBHOOK_LISTENERS_KEY]
    assert listeners.count(reviewer.handle_hook_event) == 1
    reviewer.logger.error.assert_not_called()

    # After attachment the repositories are handled.
    captured: list = []

    async def fake_review(payload):
        captured.append(payload)
        return {"status": "ok"}

    reviewer.review_pull_request = fake_review
    out = await reviewer.handle_hook_event(
        _HookEvent("github.pr_opened", {"repository": "acme/second", "pr_number": 5})
    )
    assert out == {"status": "ok"}
    assert captured and captured[0]["pr_number"] == 5


@pytest.mark.asyncio
async def test_no_app_handles_every_watched_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without an app, all watched repositories are handled (no claim registry)."""
    reviewer = _make_reviewer(monkeypatch, "acme/primary", repositories=["acme/second"])
    reviewer.logger = MagicMock()
    reviewer.app = None

    assert reviewer._handles_webhook_for("acme/primary") is True
    assert reviewer._handles_webhook_for("ACME/Second") is True
    assert reviewer._handles_webhook_for("other/repo") is False

    captured: list = []

    async def fake_review(payload):
        captured.append(payload)
        return {"status": "ok"}

    reviewer.review_pull_request = fake_review
    out = await reviewer.handle_hook_event(
        _HookEvent("github.pr_opened", {"repository": "acme/second", "pr_number": 9})
    )
    assert out == {"status": "ok"}
    assert captured and captured[0]["pr_number"] == 9


@pytest.mark.asyncio
async def test_delivery_without_repository_still_passes_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    """A delivery without a repository still passes the guard, as today."""
    reviewer = _make_reviewer(monkeypatch, "acme/primary", repositories=["acme/second"])
    reviewer.logger = MagicMock()
    _attach_app(reviewer)
    await reviewer._attach_webhook_listener()

    captured: list = []

    async def fake_review(payload):
        captured.append(payload)
        return {"status": "ok"}

    reviewer.review_pull_request = fake_review
    out = await reviewer.handle_hook_event(_HookEvent("github.pr_opened", {"pr_number": 11}))
    assert out == {"status": "ok"}
    assert captured and captured[0]["pr_number"] == 11


# ---------------------------------------------------------------------------
# M3: Per-repository wiki context (TASK-6381)
# ---------------------------------------------------------------------------


def _wiki_paths(slug: str):
    """Build a RepoCachePaths-shaped stand-in for a watched slug."""
    key = slug.lower().replace("/", "-")
    return RepoCachePaths(
        slug=key,
        repository=slug.lower(),
        clone_dir=Path(f"cache/repos/{key}"),
        plane_dir=Path(f"cache/planes/{key}"),
        lock_path=Path(f"cache/locks/{key}.lock"),
    )


def _wire_wiki_reviewer(monkeypatch: pytest.MonkeyPatch, repository: str = "acme/primary", **kwargs):
    """A real reviewer with a mocked wiki cache and no external I/O."""
    reviewer = _make_reviewer(monkeypatch, repository, **kwargs)
    reviewer.logger = MagicMock()
    reviewer._wiki_cache = MagicMock()
    reviewer._wiki_cache.ensure_fresh = AsyncMock(side_effect=lambda slug: _wiki_paths(slug))
    reviewer._wiki_cache._git_output = AsyncMock(return_value="main")
    reviewer._wiki_cache.build_runner = MagicMock()
    reviewer._wiki_cache.build_runner.last_good = MagicMock(return_value=datetime(2026, 10, 15, tzinfo=timezone.utc))
    reviewer._wiki_cache.paths_for = MagicMock(side_effect=lambda slug: _wiki_paths(slug))
    reviewer._attach_toolkit = MagicMock()
    reviewer.system_prompt_template = "BASE PROMPT"
    return reviewer


@pytest.mark.asyncio
async def test_refresh_uses_configured_slug(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify refresh uses configured slug."""
    reviewer = _wire_wiki_reviewer(monkeypatch, "acme/primary", repositories=["AcMe/Second"])
    monkeypatch.setattr(github_reviewer, "create_wiki_store", MagicMock(return_value=MagicMock()))

    result = await reviewer._refresh_wiki_context("ACME/SECOND")

    assert result is not None
    # ensure_fresh received the configured spelling, not the caller's case.
    reviewer._wiki_cache.ensure_fresh.assert_awaited_once_with("AcMe/Second")
    assert reviewer._wiki_planes["acme/second"].available is True


@pytest.mark.asyncio
async def test_refresh_refuses_unwatched_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify refresh refuses unwatched repository."""
    reviewer = _wire_wiki_reviewer(monkeypatch, "acme/primary", repositories=["acme/second"])

    assert await reviewer._refresh_wiki_context("other/repo") is None
    reviewer._wiki_cache.ensure_fresh.assert_not_awaited()
    assert reviewer._start_wiki_refresh("other/repo") is None
    async with reviewer._wiki_review_lease("other/repo") as leased:
        assert leased is False
    reviewer._wiki_cache.read_lease.assert_not_called()
    assert "other/repo" not in reviewer._wiki_planes


@pytest.mark.asyncio
async def test_wiki_context_selected_by_payload_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify wiki context selected by payload repository."""
    reviewer = _wire_wiki_reviewer(monkeypatch, "acme/primary", repositories=["acme/second"])
    primary_store = MagicMock(name="primary-store")
    second_store = MagicMock(name="second-store")
    reviewer._wiki_planes["acme/primary"] = github_reviewer._WikiPlane(
        store=primary_store,
        branch="main",
        built_at=datetime(2026, 10, 15, tzinfo=timezone.utc),
        available=True,
    )
    reviewer._wiki_planes["acme/second"] = github_reviewer._WikiPlane(
        store=second_store,
        branch="release",
        built_at=datetime(2026, 10, 16, tzinfo=timezone.utc),
        available=True,
    )
    search = MagicMock()
    search.search = AsyncMock(
        return_value=[{"concept_id": "file:src/widget.py", "title": "Widget", "summary": "Widget helpers."}]
    )
    search_factory = MagicMock(return_value=search)
    monkeypatch.setattr(github_reviewer, "WikiCombinedSearch", search_factory)
    monkeypatch.setattr(conf, "GITHUB_REVIEW_WIKI_CONTEXT_TOKENS", 4000)

    context = await reviewer._build_wiki_context(
        {"repository": "ACME/Second", "pr_title": "Add widget"},
        "diff --git a/src/widget.py b/src/widget.py\n",
    )

    assert context is not None
    # The search ran against the second repository's store and branch label.
    assert search_factory.call_args.kwargs["store"] is second_store
    assert "SNAPSHOT OF BRANCH release" in context


@pytest.mark.asyncio
async def test_wiki_tools_attached_for_primary_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify wiki tools attached for primary only."""
    reviewer = _wire_wiki_reviewer(monkeypatch, "acme/primary", repositories=["acme/second"])
    store_factory = MagicMock(side_effect=lambda *a, **k: MagicMock())
    monkeypatch.setattr(github_reviewer, "create_wiki_store", store_factory)
    monkeypatch.setattr(github_reviewer, "CodeStructuralToolkit", MagicMock())
    monkeypatch.setattr(github_reviewer, "LLMWikiToolkit", MagicMock())

    await reviewer._refresh_wiki_context("acme/second")

    # A store was opened for the non-primary plane, but no toolkit was attached.
    assert store_factory.call_count == 1
    reviewer._attach_toolkit.assert_not_called()
    assert reviewer._wiki_toolkits_attached is False
    assert reviewer._wiki_planes["acme/second"].available is True

    await reviewer._refresh_wiki_context("acme/primary")

    # The primary refresh attaches the two wiki toolkits, exactly once.
    attached = [call.args[1] for call in reviewer._attach_toolkit.call_args_list]
    assert attached == ["Wiki structural", "Wiki"]
    assert reviewer._wiki_toolkits_attached is True
    assert reviewer._wiki_planes["acme/primary"].available is True


@pytest.mark.asyncio
async def test_warmup_refreshes_every_watched_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify warmup refreshes every watched repository."""
    reviewer = _wire_wiki_reviewer(monkeypatch, "acme/primary", repositories=["acme/second", "acme/third"])
    monkeypatch.setattr(github_reviewer, "create_wiki_store", MagicMock(return_value=MagicMock()))
    monkeypatch.setattr(github_reviewer, "CodeStructuralToolkit", MagicMock())
    monkeypatch.setattr(github_reviewer, "LLMWikiToolkit", MagicMock())

    await reviewer._schedule_wiki_warmup()
    task = reviewer._wiki_warmup_task
    assert task is not None
    # The single warm-up task is the in-flight refresh of every watched slug.
    for key in ("acme/primary", "acme/second", "acme/third"):
        assert reviewer._wiki_refresh_tasks[key] is task
    await task

    refreshed = [call.args[0] for call in reviewer._wiki_cache.ensure_fresh.await_args_list]
    assert refreshed == ["acme/primary", "acme/second", "acme/third"]
    # Shutdown cancels the one owned task and clears the in-flight registry.
    await reviewer._shutdown_wiki_warmup()
    assert reviewer._wiki_warmup_task is None
    assert reviewer._wiki_refresh_tasks == {}


# ---------------------------------------------------------------------------
# M4: Repository-pinned review tools and file-path confinement (TASK-6382)
# ---------------------------------------------------------------------------

PRIMARY = "acme/primary"
SECOND = "acme/second"

#: Inputs the review path policy must refuse before any toolkit call.
_BAD_PATHS = [
    None,
    123,
    "",
    "/etc/passwd",
    "a//b.py",
    "a/b/",
    ".",
    "..",
    "../secret",
    "a/./b.py",
    "a/../b.py",
    "a\\b.py",
    "%2e%2e/secret",
    "%252e%252e/secret",
    "a%2fb.py",
    "a.py?ref=other",
    "a.py#frag",
    "a\x00b.py",
    "a\nb.py",
    "a\x1fb.py",
    "a\x7fb.py",
]

#: Names a safe path may take; each must reach the toolkit unchanged.
_SAFE_PATHS = ["src/a.py", ".github/workflows/ci.yml", "docs/a b/read me.md", "src/é/ü.py", "README"]


class _Recorder:
    """Async read tool with the real file-read signatures that records every invocation."""

    def __init__(self) -> None:
        self.calls: list = []

    async def get_file_content_at_ref(
        self, path: str, ref: str, repository: str | None = None, start_line: int | None = None
    ) -> dict:
        """Record a file read."""
        self.calls.append(("get_file_content_at_ref", path, ref, repository))
        return {"path": path, "repository": repository}

    async def compare_pr_versions(self, pr_number: int, path: str, repository: str | None = None) -> dict:
        """Record a version comparison."""
        self.calls.append(("compare_pr_versions", path, pr_number, repository))
        return {"path": path, "repository": repository}


class _FakeWikiToolkit(AbstractToolkit):
    """Stand-in wiki toolkit exposing every audited wiki read."""

    async def search_compact(self, query: str) -> list:
        """Search the wiki."""
        return [query]

    async def read_page(self, page_id: str) -> str:
        """Read a page."""
        return page_id

    async def expand(self, page_id: str) -> list:
        """Expand a page."""
        return [page_id]

    async def find_related(self, page_id: str) -> list:
        """Find related pages."""
        return [page_id]

    async def browse_pages(self, prefix: str = "") -> list:
        """Browse pages."""
        return [prefix]


class _FakeStructuralToolkit(AbstractToolkit):
    """Stand-in structural toolkit exposing every audited structural read."""

    async def symbol_lookup(self, name: str) -> list:
        """Look a symbol up."""
        return [name]

    async def outline(self, path: str) -> list:
        """Outline a file."""
        return [path]

    async def blast_radius(self, symbol: str) -> list:
        """Compute a blast radius."""
        return [symbol]


class _ProbeClient(AbstractClient):
    """Real ``AbstractClient`` (real context-bound tool attributes) with no provider behind it."""

    client_type = "probe"
    client_name = "probe"

    def __init__(self, **kwargs: Any) -> None:
        kwargs.setdefault("model", "probe")
        super().__init__(**kwargs)

    async def get_client(self) -> "_ProbeClient":
        """Return this in-process client."""
        return self

    async def ask(self, prompt: Any, **kwargs: Any) -> Any:
        """Unused: the reviewer's ``ask`` is replaced in these tests."""
        raise NotImplementedError

    async def ask_stream(self, prompt: Any, **kwargs: Any) -> Any:
        """Unused."""
        yield str(prompt)

    async def resume(self, session_id: str, user_input: str, state: dict) -> Any:
        """Unused."""
        raise NotImplementedError

    async def invoke(self, prompt: Any, **kwargs: Any) -> Any:
        """Unused."""
        raise NotImplementedError


class _Resp:
    """Minimal ``requests.Response`` stand-in."""

    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.text = str(payload)
        self.headers: dict = {}

    def json(self) -> Any:
        """Return the canned JSON body."""
        return self._payload


class _Http:
    """Records every GitHub request instead of performing it."""

    def __init__(self) -> None:
        self.calls: list = []

    def __call__(self, method: str, url: str, **kwargs: Any) -> _Resp:
        self.calls.append((method, url, kwargs.get("params")))
        if "/pulls/" in url:
            return _Resp({"base": {"sha": "base-sha"}, "head": {"sha": "head-sha"}})
        if url.endswith("/commits"):
            return _Resp([])
        ref = (kwargs.get("params") or {}).get("ref", "")
        return _Resp({"sha": f"blob-{ref}", "size": 2, "content": base64.b64encode(b"ok").decode()})


def _review_env(monkeypatch: pytest.MonkeyPatch, *, patch_git: _Recorder | None = None):
    """A real reviewer whose shared manager carries a real GitToolkit and fake wiki toolkits."""
    monkeypatch.setattr(github_reviewer, "LLMWikiToolkit", _FakeWikiToolkit)
    monkeypatch.setattr(github_reviewer, "CodeStructuralToolkit", _FakeStructuralToolkit)
    reviewer = _make_reviewer(monkeypatch, PRIMARY, repositories=[SECOND])
    reviewer.logger = MagicMock()
    git = GitToolkit(default_repository=PRIMARY, github_token="tok")
    manager = ToolManager(include_search_tool=False)
    manager.register_toolkit(git)
    if patch_git is not None:
        # After registration, so the shared tools stay owned by the real toolkit.
        monkeypatch.setattr(git, "get_file_content_at_ref", patch_git.get_file_content_at_ref)
        monkeypatch.setattr(git, "compare_pr_versions", patch_git.compare_pr_versions)
    manager.register_toolkit(_FakeWikiToolkit())
    manager.register_toolkit(_FakeStructuralToolkit())
    reviewer.tool_manager = manager
    reviewer.enable_tools = True
    reviewer.git_toolkit = git
    reviewer.jira_toolkit = None
    reviewer._llm = _ProbeClient()
    reviewer._llm.tool_manager = manager
    reviewer._build_wiki_context = AsyncMock(return_value=None)
    return reviewer, git, manager


def _git_tool_names(manager: ToolManager) -> set:
    return {
        tool.name
        for tool in manager.get_tools()
        if isinstance(getattr(getattr(tool, "bound_method", None), "__self__", None), GitToolkit)
    }


def _result(summary: str = "ok") -> PRReviewResult:
    return PRReviewResult(jira_key="NAV-1", discrepancies=[], summary=summary, approve=True)


_STANDARD_ARGS = {
    "ticket_key": "NAV-1",
    "ticket": {"fields": {"summary": "S", "description": "D"}},
    "diff_text": "diff",
    "diff_truncated": False,
    "diff_available": True,
}


def _call(name: str, tool_input: dict) -> dict:
    return {"name": name, "input": tool_input, "id": f"call-{name}"}


@pytest.mark.asyncio
async def test_review_manager_pins_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify review manager pins repository."""
    rec = _Recorder()
    reviewer, _git, shared = _review_env(monkeypatch, patch_git=rec)
    review = reviewer._review_tool_manager(SECOND)

    for given in ({"repository": "evil/other"}, {}):
        await review.execute_tool_call(_call("get_file_content_at_ref", {"path": "a.py", "ref": "main", **given}))
        await review.execute_tool_call(_call("compare_pr_versions", {"pr_number": 3, "path": "a.py", **given}))

    assert [call[3] for call in rec.calls] == [SECOND] * 4
    # The shared manager's own tool is untouched by the pin.
    assert review.get_tool("get_file_content_at_ref") is not shared.get_tool("get_file_content_at_ref")


@pytest.mark.parametrize("route", ["standard", "full"])
@pytest.mark.parametrize("tool_name", ["get_file_content_at_ref", "compare_pr_versions"])
@pytest.mark.parametrize("style", ["keyword", "positional"])
@pytest.mark.asyncio
async def test_review_file_paths_rejected_before_dispatch(
    monkeypatch: pytest.MonkeyPatch, route: str, tool_name: str, style: str
) -> None:
    """Verify review file paths rejected before dispatch."""
    rec = _Recorder()
    if route == "standard":
        reviewer, _git, _shared = _review_env(monkeypatch, patch_git=rec)
        wrapped = reviewer._review_tool_manager(SECOND).get_tool(tool_name)
        method = getattr(wrapped, "function", None) or getattr(wrapped, "_tool_instance", None)
    else:
        method = github_reviewer._pin_arguments(getattr(rec, tool_name), {"repository": SECOND}, confine_path=True)
    assert method is not None
    for bad in _BAD_PATHS:
        if tool_name == "get_file_content_at_ref":
            args, kwargs = (bad, "main"), {"path": bad, "ref": "main"}
        else:
            args, kwargs = (4, bad), {"pr_number": 4, "path": bad}
        with pytest.raises(ValueError):
            await (method(*args) if style == "positional" else method(**kwargs))
    assert rec.calls == []


@pytest.mark.parametrize("tool_name", ["get_file_content_at_ref", "compare_pr_versions"])
@pytest.mark.parametrize("style", ["keyword", "positional"])
@pytest.mark.asyncio
async def test_review_file_paths_preserve_safe_names(tool_name: str, style: str) -> None:
    """Verify review file paths preserve safe names."""
    rec = _Recorder()
    method = github_reviewer._pin_arguments(getattr(rec, tool_name), {"repository": SECOND}, confine_path=True)
    for good in _SAFE_PATHS:
        if tool_name == "get_file_content_at_ref":
            args, kwargs = (good, "main", "evil/other"), {"path": good, "ref": "main", "repository": "evil/other"}
        else:
            args, kwargs = (4, good, "evil/other"), {"pr_number": 4, "path": good, "repository": "evil/other"}
        await (method(*args) if style == "positional" else method(**kwargs))
    assert [call[1] for call in rec.calls] == _SAFE_PATHS
    assert {call[3] for call in rec.calls} == {SECOND}
    # AC17: one module-level definition serves both review routes.
    assert "def pin_arguments" not in inspect.getsource(GitHubReviewer)


@pytest.mark.asyncio
async def test_review_manager_drops_non_read_git_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify review manager drops non read git tools."""
    reviewer, _git, shared = _review_env(monkeypatch)
    review = reviewer._review_tool_manager(PRIMARY)

    assert _git_tool_names(shared) > set(github_reviewer._FULL_REVIEW_GIT_READ_TOOLS)
    # Pinned reads are plain definitions, so ownership is checked by name.
    audited = set(github_reviewer._FULL_REVIEW_GIT_READ_TOOLS)
    assert audited <= set(review.list_tools())
    assert _git_tool_names(review) == set()
    for name in ("add_pr_comment", "submit_pr_review", "convert_pr_to_draft", "create_pull_request"):
        assert name in shared.list_tools()
        assert name not in review.list_tools()


@pytest.mark.asyncio
async def test_review_manager_drops_wiki_tools_for_non_primary(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify review manager drops wiki tools for non primary."""
    reviewer, _git, _shared = _review_env(monkeypatch)

    primary = reviewer._review_tool_manager(PRIMARY.upper())
    second = reviewer._review_tool_manager(SECOND)

    assert {"search_compact", "symbol_lookup"} <= set(primary.list_tools())
    assert {"search_compact", "symbol_lookup"}.isdisjoint(second.list_tools())
    assert "get_pull_request" in second.list_tools()
    assert "diff-only" not in reviewer._review_tool_notice(PRIMARY)
    assert "not available" in reviewer._review_tool_notice(SECOND)


@pytest.mark.asyncio
async def test_ask_runs_on_review_manager_and_restores_shared(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify ask runs on review manager and restores shared."""
    reviewer, _git, shared = _review_env(monkeypatch)
    before = sorted(shared.list_tools())
    seen: list = []

    async def fake_ask(**kwargs: Any) -> Any:
        seen.append((reviewer.tool_manager, reviewer._llm.tool_manager))
        if len(seen) == 3:
            raise RuntimeError("provider down")
        return SimpleNamespace(output=_result(), tool_calls=[])

    reviewer.ask = fake_ask
    payload = {"repository": SECOND, "pr_number": 1}
    # Three reviews in ONE task: success, success, then a provider failure.
    for _ in range(3):
        await reviewer._ask_llm_for_review(payload=payload, **_STANDARD_ARGS)
        assert reviewer.tool_manager is shared
        assert reviewer._llm.tool_manager is shared

    assert len(seen) == 3
    for bot_manager, client_manager in seen:
        assert bot_manager is client_manager
        assert bot_manager is not shared
    assert seen[0][0] is not seen[1][0]
    assert sorted(shared.list_tools()) == before


@pytest.mark.asyncio
async def test_concurrent_reviews_keep_their_own_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify concurrent reviews keep their own repository."""
    rec = _Recorder()
    reviewer, _git, shared = _review_env(monkeypatch, patch_git=rec)
    started = asyncio.Event()
    arrivals: list = []

    async def fake_ask(**kwargs: Any) -> Any:
        arrivals.append(1)
        if len(arrivals) == 2:
            started.set()
        await started.wait()  # both reviews are inside their ask at once
        await reviewer.tool_manager.execute_tool_call(
            _call("get_file_content_at_ref", {"path": "a.py", "ref": "main", "repository": "evil/x"})
        )
        assert reviewer._llm.tool_manager is reviewer.tool_manager
        return SimpleNamespace(output=_result(), tool_calls=[])

    reviewer.ask = fake_ask
    await asyncio.gather(
        reviewer._ask_llm_for_review(payload={"repository": PRIMARY, "pr_number": 1}, **_STANDARD_ARGS),
        reviewer._ask_llm_for_review(payload={"repository": SECOND, "pr_number": 2}, **_STANDARD_ARGS),
    )

    assert sorted(call[3] for call in rec.calls) == sorted([PRIMARY, SECOND])
    assert reviewer.tool_manager is shared
    assert reviewer._llm.tool_manager is shared


class _FakeAgent:
    """Replaces the review ``Agent``: dispatches planned tool calls through the real manager."""

    plan: list = []
    last: "_FakeAgent | None" = None

    def __init__(self, **kwargs: Any) -> None:
        self._llm = MagicMock()
        self.tool_manager = None
        self.names: list = []
        self.results: list = []
        type(self).last = self

    async def ask(self, **kwargs: Any) -> Any:
        """Record the visible tools, run the plan, return a valid review."""
        self.names = sorted(self.tool_manager.list_tools())
        for call in type(self).plan:
            self.results.append(await self.tool_manager.execute_tool_call(call))
        return SimpleNamespace(structured_output=FullPRReview(verdict="approved", recommended_action="APPROVE"))

    async def cleanup(self) -> None:
        """Nothing to release."""


def _full_env(monkeypatch: pytest.MonkeyPatch, *, patch_git: _Recorder | None = None):
    reviewer, git, shared = _review_env(monkeypatch, patch_git=patch_git)
    monkeypatch.setattr(github_reviewer, "Agent", _FakeAgent)
    _FakeAgent.plan = []
    _FakeAgent.last = None
    reviewer.name = "reviewer"
    reviewer.agent_id = "reviewer"
    reviewer.max_full_review_tool_calls = 4
    reviewer._llm_config = MagicMock(client_class=_ProbeClient, client_instance=None, extra={})
    return reviewer, git, shared


def _full_context(repository: str) -> FullReviewContext:
    return FullReviewContext(
        repository=repository,
        pr_number=9,
        payload={"repository": repository, "pr_number": 9},
        ticket_status="not_linked",
    )


@pytest.mark.asyncio
async def test_full_review_skips_wiki_reads_for_non_primary(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify full review skips wiki reads for non primary."""
    reviewer, _git, shared = _full_env(monkeypatch)

    await reviewer._ask_llm_for_full_review(_full_context(SECOND))
    second_names = _FakeAgent.last.names
    await reviewer._ask_llm_for_full_review(_full_context(PRIMARY))
    primary_names = _FakeAgent.last.names

    assert {"search_compact", "symbol_lookup"}.isdisjoint(second_names)
    assert {"search_compact", "symbol_lookup"} <= set(primary_names)
    assert set(github_reviewer._FULL_REVIEW_GIT_READ_TOOLS) <= set(second_names)
    assert reviewer.tool_manager is shared


@pytest.mark.parametrize("tool_name", ["get_file_content_at_ref", "compare_pr_versions"])
@pytest.mark.asyncio
async def test_full_review_dispatch_rejects_bad_paths(monkeypatch: pytest.MonkeyPatch, tool_name: str) -> None:
    """The full-review dispatcher refuses every bad path before the toolkit runs."""
    rec = _Recorder()
    reviewer, _git, _shared = _full_env(monkeypatch, patch_git=rec)
    extra = {"ref": "main"} if tool_name == "get_file_content_at_ref" else {"pr_number": 9}
    _FakeAgent.plan = [
        _call(tool_name, {"path": bad, "repository": "evil/other", **extra})
        for bad in _BAD_PATHS
        if isinstance(bad, str)
    ]

    await reviewer._ask_llm_for_full_review(_full_context(SECOND))

    assert rec.calls == []
    assert all(result.get("is_error") for result in _FakeAgent.last.results)


@pytest.mark.asyncio
async def test_webhook_review_of_second_repository_end_to_end(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify webhook review of second repository end to end."""
    rec = _Recorder()
    reviewer, _git, shared = _review_env(monkeypatch, patch_git=rec)
    reviewer.max_review_tool_calls = 5
    reviewer.jira_project = "NAV"
    reviewer._fetch_ticket = AsyncMock(return_value={"fields": {"summary": "S", "description": "D"}})
    reviewer._fetch_diff = AsyncMock(return_value=("diff", False, True))
    reviewer._resolve_requirement = AsyncMock(return_value=("NAV-1", "jira", {"fields": {"summary": "S"}}))
    asked: list = []

    async def fake_ask(**kwargs: Any) -> Any:
        asked.append(kwargs["question"])
        await reviewer.tool_manager.execute_tool_call(_call("get_file_content_at_ref", {"path": "a.py", "ref": "main"}))
        return SimpleNamespace(output=_result("second ok"), tool_calls=[])

    reviewer.ask = fake_ask
    result = await reviewer._ask_llm_for_review(
        payload={"repository": SECOND, "pr_number": 5, "pr_title": "NAV-1"}, **_STANDARD_ARGS
    )

    assert result.summary == "second ok"
    assert f"{SECOND}#5" in asked[0]
    assert rec.calls == [("get_file_content_at_ref", "a.py", "main", SECOND)]
    assert reviewer.tool_manager is shared


@pytest.mark.parametrize("route", ["standard", "full"])
@pytest.mark.asyncio
async def test_review_file_request_confinement_end_to_end(monkeypatch: pytest.MonkeyPatch, route: str) -> None:
    """Verify review file request confinement end to end."""
    http = _Http()
    monkeypatch.setattr(gittoolkit_module.requests, "request", http)
    safe = "src/a b/é.py"
    plan = [
        _call("compare_pr_versions", {"pr_number": 7, "path": "../x", "repository": "evil/other"}),
        _call("get_file_content_at_ref", {"path": "a%2fb.py", "ref": "main", "repository": "evil/other"}),
        _call("compare_pr_versions", {"pr_number": 7, "path": "a.py?x=1", "repository": "evil/other"}),
        _call("compare_pr_versions", {"pr_number": 7, "path": safe, "repository": "evil/other"}),
    ]
    if route == "full":
        reviewer, _git, _shared = _full_env(monkeypatch)
        _FakeAgent.plan = plan
        await reviewer._ask_llm_for_full_review(_full_context(SECOND))
        results = _FakeAgent.last.results
    else:
        reviewer, _git, _shared = _review_env(monkeypatch)
        results: list = []

        async def fake_ask(**kwargs: Any) -> Any:
            for call in plan:
                results.append(await reviewer.tool_manager.execute_tool_call(call))
            return SimpleNamespace(output=_result(), tool_calls=[])

        reviewer.ask = fake_ask
        await reviewer._ask_llm_for_review(payload={"repository": SECOND, "pr_number": 7}, **_STANDARD_ARGS)

    assert [bool(item.get("is_error")) for item in results] == [True, True, True, False]
    # Only the valid comparison reached HTTP: the PR lookup plus base and head contents.
    assert http.calls, "the valid comparison must reach the mocked API"
    assert all(url.startswith(f"https://api.github.com/repos/{SECOND}/") for _m, url, _p in http.calls)
    urls = [url for _m, url, _p in http.calls]
    assert f"https://api.github.com/repos/{SECOND}/pulls/7" in urls
    contents = [url for url in urls if "/contents/" in url]
    assert len(contents) == 2 and all(url.endswith(f"/contents/{safe}") for url in contents)
    assert not any("evil" in url or "%" in url for url in urls)


# ---------------------------------------------------------------------------
# M5: Scheduled reports and weekly retries per repository (TASK-6383)
# ---------------------------------------------------------------------------

_W_PREV = datetime(2026, 5, 10, tzinfo=timezone.utc)
_W_CURR = datetime(2026, 5, 17, tzinfo=timezone.utc)
_PUBLIC_CHAT = "-100-public"
_MANAGEMENT_CHAT = "-200-management"


def _iso_hours_ago(hours: float) -> str:
    """Timestamp in the ISO-8601 ``Z`` form GitHub returns for ``created_at``."""
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pull_requests(repository: str) -> list:
    """Open PRs shaped like ``GitToolkit.list_pull_requests``: one stale, one new."""
    owner_repo = repository.replace("/", "-")
    return [
        {
            "number": 1,
            "title": f"old work in {repository}",
            "html_url": f"https://github.com/{repository}/pull/1",
            "user": {"login": f"dev-{owner_repo}"},
            "state": "open",
            "created_at": _iso_hours_ago(100),
        },
        {
            "number": 2,
            "title": f"new work in {repository}",
            "html_url": f"https://github.com/{repository}/pull/2",
            "user": {"login": f"dev-{owner_repo}"},
            "state": "open",
            "created_at": _iso_hours_ago(1),
        },
    ]


def _weekly_stats(login: str = "alice") -> list:
    """Contributor stats built from the real ``ContributorStats`` model."""
    weeks = [
        ContributorWeek(week_start=_W_PREV, commits=3, additions=50, deletions=10),
        ContributorWeek(week_start=_W_CURR, commits=5, additions=100, deletions=20),
    ]
    return [ContributorStats(login=login, total_commits=8, weeks=weeks)]


def _code_frequency() -> list:
    return [
        WeeklyCodeFrequency(week_start=_W_PREV, additions=50, deletions=10),
        WeeklyCodeFrequency(week_start=_W_CURR, additions=100, deletions=20),
    ]


def _not_ready() -> StatsNotReadyError:
    return StatsNotReadyError(
        "GitHub stats call returned 202 after 7 attempts; giving up.",
        attempts=7,
        url="https://api.github.com/repos/o/r/stats/contributors",
    )


def _report_env(monkeypatch: pytest.MonkeyPatch, additional: list | None = None):
    """A real reviewer wired to a fake toolkit and a recording Telegram bot."""
    reviewer = _make_reviewer(
        monkeypatch, PRIMARY, repositories=additional if additional is not None else [SECOND, "acme/third"]
    )
    reviewer.logger = MagicMock()
    reviewer.public_channel_id = _PUBLIC_CHAT
    reviewer.management_chat_id = _MANAGEMENT_CHAT
    reviewer.use_llm_summary = False
    reviewer._stats_retry_delay = 3600
    reviewer._stats_retry_max = 3

    sent: list = []
    bot = MagicMock()
    bot.send_message = AsyncMock(side_effect=lambda **kwargs: sent.append(kwargs))
    monkeypatch.setattr(reviewer, "_get_telegram_bot", lambda: bot)

    calls: dict = {"pulls": [], "contributors": [], "frequency": []}

    async def list_pull_requests(repository=None, state="open", per_page=100):
        calls["pulls"].append(repository)
        return _pull_requests(repository)

    async def get_contributor_stats(repository=None):
        calls["contributors"].append(repository)
        return _weekly_stats()

    async def get_code_frequency(repository=None):
        calls["frequency"].append(repository)
        return _code_frequency()

    git = MagicMock()
    git.list_pull_requests = list_pull_requests
    git.get_contributor_stats = get_contributor_stats
    git.get_code_frequency = get_code_frequency
    reviewer.git_toolkit = git
    return reviewer, git, sent, calls


async def _drain(reviewer: GitHubReviewer) -> None:
    await reviewer._shutdown_weekly_retry()


@pytest.mark.asyncio
async def test_reports_send_one_message_per_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each of the three reports sends one message per watched repository, headed with it."""
    reviewer, _git, sent, calls = _report_env(monkeypatch)
    try:
        for report, chat in (
            (reviewer.report_stale_pull_requests, _PUBLIC_CHAT),
            (reviewer.today_pr, _MANAGEMENT_CHAT),
            (reviewer.report_weekly_activity, _MANAGEMENT_CHAT),
        ):
            sent.clear()
            result = await report()

            assert [msg["chat_id"] for msg in sent] == [chat] * 3
            for slug, msg in zip(("acme/primary", "acme/second", "acme/third"), sent, strict=True):
                assert f"<code>{slug}</code>" in msg["text"]
            # AC19: the primary's dict at the top level plus one independent entry per repository.
            assert result["repository"] == "acme/primary"
            assert list(result["by_repository"]) == ["acme/primary", "acme/second", "acme/third"]
            for slug, entry in result["by_repository"].items():
                assert entry["repository"] == slug
                assert entry["status"] == "ok"
                assert "by_repository" not in entry
            assert {k: v for k, v in result.items() if k != "by_repository"} == result["by_repository"]["acme/primary"]

        assert calls["pulls"] == ["acme/primary", "acme/second", "acme/third"] * 2
        assert calls["contributors"] == ["acme/primary", "acme/second", "acme/third"]
    finally:
        await _drain(reviewer)


@pytest.mark.asyncio
async def test_report_single_repository_shape_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """With one watched repository every report returns today's dict, without ``by_repository``."""
    reviewer, _git, sent, _calls = _report_env(monkeypatch, additional=[])
    try:
        stale = await reviewer.report_stale_pull_requests()
        today = await reviewer.today_pr()
        weekly = await reviewer.report_weekly_activity()
    finally:
        await _drain(reviewer)

    assert set(stale) == {"status", "repository", "open_count", "stale_count", "announced", "messages_sent", "stale"}
    assert set(today) == {"status", "repository", "window_hours", "today_count", "announced", "messages_sent", "today"}
    assert set(weekly) == {
        "status",
        "repository",
        "period_start",
        "period_end",
        "active",
        "silent",
        "rendered_via",
        "telegram_sent",
        "partial",
    }
    for result in (stale, today, weekly):
        assert result["status"] == "ok"
        assert result["repository"] == PRIMARY
        assert "by_repository" not in result
    assert (stale["stale_count"], today["today_count"], weekly["active"]) == (1, 1, 1)
    assert len(sent) == 3


@pytest.mark.asyncio
async def test_report_failure_in_one_repository_does_not_stop_others(monkeypatch: pytest.MonkeyPatch) -> None:
    """An error in one repository is recorded and the others still report."""
    reviewer, git, sent, _calls = _report_env(monkeypatch)
    real_pulls = git.list_pull_requests
    real_stats = git.get_contributor_stats
    real_format = reviewer._format_stale_prs_digest

    async def flaky_pulls(repository=None, state="open", per_page=100):
        if repository == SECOND:
            raise RuntimeError("pulls down")
        return await real_pulls(repository=repository, state=state, per_page=per_page)

    async def flaky_stats(repository=None):
        if repository == SECOND:
            raise RuntimeError("stats down")
        return await real_stats(repository=repository)

    git.list_pull_requests = flaky_pulls
    git.get_contributor_stats = flaky_stats
    try:
        today = await reviewer.today_pr()
        weekly = await reviewer.report_weekly_activity()
    finally:
        await _drain(reviewer)

    for result in (today, weekly):
        assert result["status"] == "ok"
        assert result["by_repository"][SECOND]["status"] == "error"
        assert result["by_repository"]["acme/third"]["status"] == "ok"
    assert [msg["text"].count("<code>acme/second</code>") for msg in sent] == [0, 0, 0, 0]
    assert len(sent) == 4  # primary and third, for both reports

    # An exception that escapes the per-repository helper is contained as well.
    sent.clear()
    git.list_pull_requests = real_pulls

    def exploding_digest(stale, *, repository=None):
        if repository == SECOND:
            raise ValueError("render failed")
        return real_format(stale, repository=repository)

    monkeypatch.setattr(reviewer, "_format_stale_prs_digest", exploding_digest)
    stale = await reviewer.report_stale_pull_requests()

    assert stale["by_repository"][SECOND] == {"status": "error", "repository": SECOND, "reason": "render failed"}
    assert stale["by_repository"]["acme/third"]["status"] == "ok"
    assert [msg["text"].count("<code>acme/third</code>") for msg in sent] == [0, 1]

    # Cancellation is never swallowed as a per-repository error.
    async def cancelled_pulls(repository=None, state="open", per_page=100):
        raise asyncio.CancelledError

    git.list_pull_requests = cancelled_pulls
    with pytest.raises(asyncio.CancelledError):
        await reviewer.report_stale_pull_requests()


@pytest.mark.asyncio
async def test_weekly_retry_is_per_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """A deferred retry re-runs only the repository whose stats were not ready."""
    reviewer, git, sent, calls = _report_env(monkeypatch)
    cold = {"left": 1}  # how many calls for SECOND still hit a cold GitHub stats cache
    real_stats = git.get_contributor_stats

    async def second_cold_once(repository=None):
        if repository == SECOND and cold["left"] > 0:
            cold["left"] -= 1
            calls["contributors"].append(repository)
            raise _not_ready()
        return await real_stats(repository=repository)

    git.get_contributor_stats = second_cold_once
    try:
        # Phase 1: a long delay lets us observe exactly what was armed.
        result = await reviewer.report_weekly_activity()

        assert result["by_repository"][SECOND]["status"] == "stats_pending"
        assert result["by_repository"][SECOND]["retry_scheduled"] is True
        assert result["by_repository"]["acme/third"]["status"] == "ok"
        assert set(reviewer._weekly_retry_tasks) == {SECOND}
        assert reviewer._weekly_retry_tasks[SECOND].get_name() == f"github-reviewer-weekly-retry:{SECOND}"
        assert reviewer._weekly_retry_attempts == {SECOND: 1}
        assert len(sent) == 2  # primary and third; nothing for the pending repository
        armed = reviewer._weekly_retry_tasks[SECOND]

        await reviewer._shutdown_weekly_retry()
        assert armed.cancelled()
        assert reviewer._weekly_retry_tasks == {} and reviewer._weekly_retry_attempts == {}

        # Phase 2: a zero delay runs the retry; the stats are warm by then.
        sent.clear()
        calls["contributors"].clear()
        reviewer._stats_retry_delay = 0
        cold["left"] = 1
        await reviewer.report_weekly_activity()
        await asyncio.gather(*reviewer._weekly_retry_tasks.values())

        # Only the pending repository ran a second time; the other reports were not resent.
        assert sorted(calls["contributors"]) == sorted([PRIMARY, SECOND, SECOND, "acme/third"])
        texts = [msg["text"] for msg in sent]
        assert len(texts) == 3
        for slug in (PRIMARY, SECOND, "acme/third"):
            assert sum(f"<code>{slug}</code>" in text for text in texts) == 1
        assert reviewer._weekly_retry_attempts == {}  # the completed retry reset its budget
    finally:
        await _drain(reviewer)


@pytest.mark.asyncio
async def test_shutdown_releases_only_own_claims(monkeypatch: pytest.MonkeyPatch) -> None:
    """Shutdown frees this instance's claims so a replacement can attach."""
    reviewer = _make_reviewer(monkeypatch, "acme/primary", repositories=["acme/second"])
    reviewer.logger = MagicMock()
    app = _attach_app(reviewer)
    await reviewer._attach_webhook_listener()
    other = object()
    claims = app[GitHubReviewer.WEBHOOK_REPOSITORIES_KEY]
    claims["acme/foreign"] = other

    reviewer._release_webhook_claims()

    assert "acme/primary" not in claims and "acme/second" not in claims
    assert claims["acme/foreign"] is other


def test_conf_review_repositories_defaults_to_empty_list() -> None:
    """AC3: the setting exists, is a list, and is empty by default."""
    assert isinstance(conf.GITHUB_REVIEW_REPOSITORIES, list)
    assert conf.GITHUB_REVIEW_REPOSITORIES == []


@pytest.mark.asyncio
async def test_warmup_skips_repository_claimed_by_other(monkeypatch: pytest.MonkeyPatch) -> None:
    """A claim loser does not warm the wiki of a repository another instance owns."""
    reviewer = _make_reviewer(monkeypatch, "acme/primary", repositories=["acme/second"])
    reviewer.app = {GitHubReviewer.WEBHOOK_REPOSITORIES_KEY: {"acme/second": object()}}
    assert reviewer._claimed_by_other("acme/second") is True
    assert reviewer._claimed_by_other("acme/primary") is False
    reviewer.app[GitHubReviewer.WEBHOOK_REPOSITORIES_KEY]["acme/primary"] = reviewer
    assert reviewer._claimed_by_other("acme/primary") is False
