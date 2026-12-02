"""FEAT-940 Module 4: NotifyConfig env defaults and NotifyAction acceptance."""
from __future__ import annotations

import pytest

from parrot.human.actions.notify import NotifyAction, NotifyConfig


def test_notify_config_env_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """Defaults come from the environment; explicit args win; repr hides provider_options."""
    monkeypatch.delenv("HITL_NOTIFY_PROVIDER", raising=False)
    monkeypatch.setenv("HITL_SMTP_FROM", "hitl@example.com")
    monkeypatch.setenv("HITL_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("HITL_SMTP_PORT", "587")
    monkeypatch.setenv("HITL_SMTP_USERNAME", "smtp-user")
    monkeypatch.setenv("HITL_SMTP_PASSWORD", "s3cret")
    monkeypatch.setenv("HITL_SMTP_STARTTLS", "true")
    monkeypatch.setenv("HITL_SMTP_SSL", "false")

    cfg = NotifyConfig()

    assert cfg.default_provider == "email"
    assert cfg.default_from == "hitl@example.com"
    assert cfg.provider_options == {
        "hostname": "smtp.example.com",
        "port": 587,
        "username": "smtp-user",
        "password": "s3cret",
        "use_tls": True,
        "use_ssl": False,
    }
    assert NotifyConfig(default_provider="ses").default_provider == "ses"
    assert "provider_options" not in repr(cfg)
    assert "s3cret" not in repr(cfg)


def test_notify_action_accepts_config_and_dict() -> None:
    """AC14: a NotifyConfig and the equivalent dict build the same backend kwargs."""
    cfg = NotifyConfig(
        default_provider="email",
        default_from="a@x.com",
        provider_options={"hostname": "h", "port": 25},
    )

    assert NotifyAction(notify_cfg=cfg)._notify_cfg == NotifyAction(
        notify_cfg=cfg.backend_kwargs()
    )._notify_cfg
    assert NotifyAction()._notify_cfg == {}
