"""Unit tests for FEAT-375 Codex `exec review` / `resume` command variants.

Covers TASK-1901 (Module 3: Dispatcher command variants).
"""

from __future__ import annotations

import pytest

from parrot.flows.dev_loop.dispatchers.codex import CodexCodeDispatcher
from parrot.flows.dev_loop.models import (
    CodexAdversarialReviewProfile,
    CodexCodeDispatchProfile,
)


@pytest.fixture
def dispatcher():
    return CodexCodeDispatcher(max_concurrent=1, redis_url="redis://x", stream_ttl_seconds=60)


def _cmd(dispatcher, profile):
    return dispatcher._build_command(
        profile=profile,
        cwd="/wt",
        schema_path="/s.json",
        output_path="/o.json",
    )


def test_legacy_shape_unchanged(dispatcher):
    cmd = _cmd(dispatcher, CodexCodeDispatchProfile())
    assert cmd[:3] == ["codex", "exec", "--json"] and "review" not in cmd
    assert "--ask-for-approval" not in cmd
    assert cmd[cmd.index("-c") + 1] == "approval_policy=never"
    assert "--sandbox" in cmd


def test_review_uncommitted_default(dispatcher):
    cmd = _cmd(dispatcher, CodexAdversarialReviewProfile())
    assert "--sandbox" in cmd and "read-only" in cmd  # read-only enforced
    assert "review" in cmd
    assert "resume" not in cmd


def test_review_base_and_commit(dispatcher):
    b = _cmd(dispatcher, CodexAdversarialReviewProfile(review_scope="base", review_base="dev"))
    assert "--base" in b and "dev" in b
    c = _cmd(dispatcher, CodexAdversarialReviewProfile(review_scope="commit", review_commit="abc123"))
    assert "--commit" in c and "abc123" in c


def test_scope_requires_target(dispatcher):
    with pytest.raises(ValueError):
        _cmd(dispatcher, CodexAdversarialReviewProfile(review_scope="base"))
    with pytest.raises(ValueError):
        _cmd(dispatcher, CodexAdversarialReviewProfile(review_scope="commit"))


def test_resume_no_sandbox_flag(dispatcher):
    cmd = _cmd(dispatcher, CodexAdversarialReviewProfile(resume_last=True))
    assert "resume" in cmd and "--last" in cmd
    assert "--sandbox" not in cmd
    assert any(a.startswith("sandbox_mode=") or 'sandbox_mode="read-only"' in a for a in cmd)


def test_command_shape_options_preserved_for_adversarial_profile(dispatcher):
    cmd = _cmd(dispatcher, CodexAdversarialReviewProfile())
    assert "--cd" in cmd and "/wt" in cmd
    assert "--model" in cmd and "gpt-5.5" in cmd
    assert "--output-schema" in cmd and "/s.json" in cmd
    assert "-o" in cmd and "/o.json" in cmd
    assert "--ignore-user-config" in cmd  # review profiles pin ignore_user_config=True (FEAT-563)


def test_adversarial_profile_never_emits_ask_for_approval(dispatcher):
    cmd = _cmd(dispatcher, CodexAdversarialReviewProfile())
    assert "--ask-for-approval" not in cmd
    resume_cmd = _cmd(dispatcher, CodexAdversarialReviewProfile(resume_last=True))
    assert "--ask-for-approval" not in resume_cmd


def test_dev_dispatch_bypasses_hook_trust_so_the_tracked_hook_fires_unattended(dispatcher):
    """FEAT-563 C2: ignore_user_config=False (dev default) must pass
    --dangerously-bypass-hook-trust, or the tracked .codex/hooks.json scope guard is
    registered but never actually engages in a headless dispatch (blocked on its
    one-time interactive trust prompt)."""
    cmd = _cmd(dispatcher, CodexCodeDispatchProfile())
    assert "--ignore-user-config" not in cmd
    assert "--dangerously-bypass-hook-trust" in cmd


def test_review_profiles_never_bypass_hook_trust(dispatcher):
    """Review profiles pin ignore_user_config=True and stay isolated from the operator's
    config (and therefore the tracked project hook) — bypassing hook trust is meaningless
    there and must not appear."""
    cmd = _cmd(dispatcher, CodexAdversarialReviewProfile())
    assert "--dangerously-bypass-hook-trust" not in cmd
    resume_cmd = _cmd(dispatcher, CodexAdversarialReviewProfile(resume_last=True))
    assert "--dangerously-bypass-hook-trust" not in resume_cmd


def test_dev_dispatch_emits_model_reasoning_effort(dispatcher):
    cmd = _cmd(dispatcher, CodexCodeDispatchProfile(reasoning_effort="high"))
    i = cmd.index("approval_policy=never")
    assert cmd[i - 1] == "-c"
    assert cmd[i + 1 : i + 3] == ["-c", "model_reasoning_effort=high"]


def test_dev_dispatch_without_effort_has_no_override(dispatcher):
    cmd = _cmd(dispatcher, CodexCodeDispatchProfile())
    assert not any("model_reasoning_effort" in part for part in cmd)


@pytest.mark.parametrize(
    "profile",
    [
        CodexCodeDispatchProfile(),
        CodexAdversarialReviewProfile(),
        CodexAdversarialReviewProfile(resume_last=True),
    ],
)
def test_every_shape_reads_the_prompt_from_stdin(dispatcher, profile):
    """issue:012e76421277: a prompt in argv hits Linux's 128 KiB limit per argument."""
    assert _cmd(dispatcher, profile)[-1] == "-"
