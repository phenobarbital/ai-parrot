"""Unattended GitHub CLI credentials and persistent reviewer startup login."""

import asyncio
import os
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from parrot.bots.github_reviewer import GitHubReviewer
from parrot_tools.gittoolkit import GitToolkit


async def test_reviewer_pat_authenticates_gh_without_login(tmp_path: Path) -> None:
    """Startup toolkit wiring suffices to authenticate the first private clone."""
    reviewer = GitHubReviewer.__new__(GitHubReviewer)
    reviewer.repository = "owner/repo"
    reviewer.logger = MagicMock()
    settings = {"GITHUB_TOKEN": "reviewer-test-pat"}
    with (
        patch(
            "parrot.bots.github_reviewer.config.get", side_effect=lambda key, fallback=None: settings.get(key, fallback)
        ),
        patch.object(GitToolkit, "_gh_available", return_value=True),
        patch.object(GitToolkit, "_run_subprocess", new_callable=AsyncMock, return_value=(0, "", "")) as run,
    ):
        toolkit = reviewer._build_git_toolkit()
        assert toolkit is not None
        result = await toolkit.clone_repo(reviewer.repository, str(tmp_path / "repo"), private=True)
    run.assert_awaited_once()
    assert run.call_args.args[0][:3] == ["gh", "repo", "clone"]
    assert run.call_args.kwargs["env"]["GH_TOKEN"] == settings["GITHUB_TOKEN"]
    assert run.call_args.kwargs["env"]["GH_PROMPT_DISABLED"] == "1"
    assert settings["GITHUB_TOKEN"] not in str(result)


@pytest.fixture
def gh_reviewer(monkeypatch: pytest.MonkeyPatch) -> GitHubReviewer:
    """Prepare startup auth without real GitHub credentials or CLI processes."""
    reviewer = GitHubReviewer.__new__(GitHubReviewer)
    reviewer.logger = MagicMock()
    settings = {"GITHUB_TOKEN": "reviewer-test-pat"}
    monkeypatch.setattr(
        "parrot.bots.github_reviewer.config.get", lambda key, fallback=None: settings.get(key, fallback)
    )
    monkeypatch.setattr("parrot.bots.github_reviewer.shutil.which", lambda name: "/usr/bin/gh")
    return reviewer


@pytest.mark.parametrize("stored_code,stored_token", [(1, b""), (0, b"old-pat\n")])
async def test_startup_persists_missing_or_rotated_pat(
    gh_reviewer: GitHubReviewer, monkeypatch: pytest.MonkeyPatch, stored_code: int, stored_token: bytes
) -> None:
    """Only stdin carries the new PAT; ambient auth cannot bypass persistence."""
    monkeypatch.setenv("GH_TOKEN", "ambient-pat")
    monkeypatch.setenv("GITHUB_TOKEN", "reviewer-test-pat")
    monkeypatch.setenv("GH_CONFIG_DIR", "/tmp/reviewer-gh-config")
    lookup = MagicMock(returncode=stored_code)
    lookup.communicate = AsyncMock(return_value=(stored_token, None))
    login = MagicMock(returncode=0)
    login.communicate = AsyncMock(return_value=(b"", None))
    with patch("parrot.bots.github_reviewer.asyncio.create_subprocess_exec", side_effect=[lookup, login]) as spawn:
        assert await gh_reviewer._configure_gh_cli() is True

    assert spawn.call_args_list[0].args == ("/usr/bin/gh", "auth", "token", "--hostname", "github.com")
    assert spawn.call_args_list[1].args == (
        "/usr/bin/gh",
        "auth",
        "login",
        "--hostname",
        "github.com",
        "--git-protocol",
        "https",
        "--with-token",
    )
    login.communicate.assert_awaited_once_with(input=b"reviewer-test-pat")
    for call in spawn.call_args_list:
        child_env = call.kwargs["env"]
        assert "GH_TOKEN" not in child_env
        assert "GITHUB_TOKEN" not in child_env
        assert child_env["GH_PROMPT_DISABLED"] == "1"
        assert child_env["GH_CONFIG_DIR"] == "/tmp/reviewer-gh-config"
        assert "reviewer-test-pat" not in str(call.args)
    assert os.environ["GH_TOKEN"] == "ambient-pat"
    assert os.environ["GITHUB_TOKEN"] == "reviewer-test-pat"
    assert "reviewer-test-pat" not in str(gh_reviewer.logger.mock_calls)


async def test_startup_reuses_persisted_pat_after_restart(gh_reviewer: GitHubReviewer) -> None:
    """A new reviewer and repeated configuration both skip an existing login."""
    with patch.object(
        gh_reviewer, "_run_gh_auth_command", new_callable=AsyncMock, return_value=(0, b"reviewer-test-pat\n")
    ) as run:
        assert await gh_reviewer._configure_gh_cli() is True
        assert await gh_reviewer._configure_gh_cli() is True
    assert run.await_count == 2
    assert all(call.args[1] == ["auth", "token", "--hostname", "github.com"] for call in run.call_args_list)


@pytest.mark.parametrize("missing", ["token", "gh", "pat_mode"])
async def test_startup_skips_unavailable_prerequisites(
    gh_reviewer: GitHubReviewer, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    """Missing CLI/PAT and expiring GitHub App credentials never trigger login."""
    if missing == "gh":
        monkeypatch.setattr("parrot.bots.github_reviewer.shutil.which", lambda name: None)
    else:
        settings = {} if missing == "token" else {"GITHUB_AUTH_TYPE": "github_app", "GITHUB_TOKEN": "unrelated-pat"}
        monkeypatch.setattr(
            "parrot.bots.github_reviewer.config.get", lambda key, fallback=None: settings.get(key, fallback)
        )
    with patch.object(gh_reviewer, "_run_gh_auth_command", new_callable=AsyncMock) as run:
        assert await gh_reviewer._configure_gh_cli() is False
    run.assert_not_awaited()


@pytest.mark.parametrize("failure", [(1, b"reviewer-test-pat"), OSError("reviewer-test-pat"), TimeoutError()])
async def test_startup_login_failure_is_nonfatal_and_secret_free(gh_reviewer: GitHubReviewer, failure: object) -> None:
    """Neither subprocess output nor exception text reaches application logs."""
    with patch.object(gh_reviewer, "_run_gh_auth_command", new_callable=AsyncMock, side_effect=[(1, b""), failure]):
        assert await gh_reviewer._configure_gh_cli() is False
    gh_reviewer.logger.warning.assert_called_once()
    assert "reviewer-test-pat" not in str(gh_reviewer.logger.mock_calls)


@pytest.mark.parametrize("interruption", [TimeoutError, asyncio.CancelledError])
async def test_auth_subprocess_is_reaped_on_interruption(
    gh_reviewer: GitHubReviewer, interruption: type[BaseException]
) -> None:
    """Aborted login cannot outlive startup and write credentials afterwards."""
    proc = MagicMock(returncode=None)
    proc.communicate = AsyncMock(side_effect=[interruption(), (b"", None)])
    with patch("parrot.bots.github_reviewer.asyncio.create_subprocess_exec", return_value=proc):
        with pytest.raises(interruption):
            await gh_reviewer._run_gh_auth_command("/usr/bin/gh", ["auth", "login"], env={}, token="test-pat")
    proc.kill.assert_called_once()
    assert proc.communicate.await_count == 2


async def test_startup_propagates_cancellation(gh_reviewer: GitHubReviewer) -> None:
    """Shutdown cancellation must not be swallowed as an optional login failure."""
    with patch.object(gh_reviewer, "_run_gh_auth_command", new_callable=AsyncMock, side_effect=asyncio.CancelledError):
        with pytest.raises(asyncio.CancelledError):
            await gh_reviewer._configure_gh_cli()
