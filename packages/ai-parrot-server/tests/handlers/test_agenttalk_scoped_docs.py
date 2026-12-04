"""FEAT-969 documentation contract: the §10 pages exist and name the shipped symbols."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]  # packages/ai-parrot-server/tests/handlers -> repo root


def test_scoped_agents_page():
    text = (ROOT / "wiki/server/agenttalk-scoped-agents.md").read_text()
    for token in (
        "AGENT_TALK_SCOPED_AGENTS",
        "AGENT_TALK_SCOPED_IDLE_TTL",
        "AGENT_TALK_SCOPED_MAX_PER_USER",
        "scoped_instances",
        "clone_for_user",
        "429",
        "503",
    ):
        assert token in text


def test_handlers_and_manager_mentions_scoped_lifecycle():
    text = (ROOT / "wiki/server/handlers-and-manager.md").read_text()
    for token in ("lease_scoped_bot", "release_scoped_bot", "reload_agent"):
        assert token in text
