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
    out = await reviewer.handle_hook_event(
        _HookEvent("github.pr_opened", {"repository": "other/repo", "pr_number": 1})
    )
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
    out = await second.handle_hook_event(
        _HookEvent("github.pr_opened", {"repository": "acme/shared", "pr_number": 1})
    )
    assert out is None
    second.review_pull_request.assert_not_called()

    # ...but keeps its other repository.
    captured: list = []

    async def fake_review(payload):
        captured.append(payload)
        return {"status": "ok"}

    second.review_pull_request = fake_review
    out = await second.handle_hook_event(
        _HookEvent("github.pr_opened", {"repository": "acme/other", "pr_number": 2})
    )
    assert out == {"status": "ok"}
    assert captured and captured[0]["pr_number"] == 2

    # The first instance still owns and handles the shared repository.
    first.review_pull_request = fake_review
    out = await first.handle_hook_event(
        _HookEvent("github.pr_opened", {"repository": "acme/shared", "pr_number": 3})
    )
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
    out = await second.handle_hook_event(
        _HookEvent("github.pr_opened", {"repository": "acme/shared", "pr_number": 1})
    )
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
