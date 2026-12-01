"""FEAT-917 documentation checks."""

from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[5]
PAGE = ROOT / "wiki" / "knowledge" / "glossary.md"


def test_page_exists_with_title():
    text = PAGE.read_text(encoding="utf-8")
    assert text.startswith("---") or text.lstrip().startswith("# ")


@pytest.mark.parametrize(
    "module, symbol",
    [
        ("parrot.knowledge.wiki.glossary", "GlossaryService"),
        ("parrot.bots.mixins", "GlossaryMixin"),
        ("parrot.utils.tenancy", "resolve_request_tenant"),
    ],
)
def test_page_names_existing_symbols(module, symbol):
    assert symbol in PAGE.read_text(encoding="utf-8")
    assert getattr(importlib.import_module(module), symbol)


def test_page_documents_cli_and_hooks():
    text = PAGE.read_text(encoding="utf-8")
    for needle in ("wikitoolkit glossary add", "gaps", "UserPromptSubmit", "PreInvocation", "define_term"):
        assert needle in text


def test_term_files_excluded_from_techwiki():
    config = json.loads((ROOT / "sdd" / "config.json").read_text(encoding="utf-8"))
    assert "glossary/*.md" in config["techwiki"]["exclude"]
