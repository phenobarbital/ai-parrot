"""FEAT-1005 AC10: the PBAC wiki page documents fresh and assurance-aware session checks."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
PAGE = ROOT / "wiki/security/pbac-guardrails.md"


@pytest.mark.parametrize("text", ["### Assurance conditions", "check_access_fresh", "unmet_assurance_conditions"])
def test_session_pdp_docs_present(text: str) -> None:
    """The page carries the new subsection and names both helpers."""
    assert text in PAGE.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "text",
    [
        "No MFA/assurance enforcement on either branch.",
        "branch keeps its roles-cache gap",
    ],
)
def test_session_pdp_docs_limitations_removed(text: str) -> None:
    """The two limitations FEAT-1005 fixes are no longer listed."""
    assert text not in PAGE.read_text(encoding="utf-8")
