"""FEAT-968 documentation contract: the §10 pages exist and name the shipped symbols."""
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "wiki").is_dir())
PAGE = ROOT / "wiki/bots/features/llm-resilience-policy.md"
CLIENT_PAGE = ROOT / "wiki/clients/abstract-client.md"


def test_resilience_page_exists_with_sections():
    text = PAGE.read_text()
    for heading in ("## Purpose", "## Public API", "## Configuration & Parameters", "## Usage Examples", "## Gotchas"):
        assert heading in text
    for symbol in ("ResiliencePolicy", "LLMRetryPolicy", "execute_llm_stream", "TimeoutError", "ModelSwitchingMixin"):
        assert symbol in text


def test_abstract_client_page_documents_retry_policy():
    text = CLIENT_PAGE.read_text()
    for symbol in ("retry_policy", "_retry_call"):
        assert symbol in text
