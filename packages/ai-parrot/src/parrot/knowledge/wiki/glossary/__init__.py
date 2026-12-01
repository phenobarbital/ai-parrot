"""parrot.knowledge.wiki.glossary — glossary of internal terms (FEAT-917).

Exports resolve lazily (PEP 562) so the prompt hook can import ``matcher`` / ``bank`` / ``render``
without loading pydantic models or the SQLite store.
"""

from __future__ import annotations

import importlib
from typing import Any

_EXPORT_MODULES: dict[str, str] = {
    "GlossaryTerm": "parrot.knowledge.wiki.glossary.models",
    "BankEntry": "parrot.knowledge.wiki.glossary.models",
    "AliasBank": "parrot.knowledge.wiki.glossary.models",
    "TermMatch": "parrot.knowledge.wiki.glossary.models",
    "GlossaryBudget": "parrot.knowledge.wiki.glossary.models",
    "GapCandidate": "parrot.knowledge.wiki.glossary.models",
    "term_id_for": "parrot.knowledge.wiki.glossary.models",
    "GlossaryMatcher": "parrot.knowledge.wiki.glossary.matcher",
    "normalize_text": "parrot.knowledge.wiki.glossary.matcher",
    "load_bank": "parrot.knowledge.wiki.glossary.bank",
    "merge_banks": "parrot.knowledge.wiki.glossary.bank",
    "layer_dirs": "parrot.knowledge.wiki.glossary.locations",
    "GlossaryStore": "parrot.knowledge.wiki.glossary.store",
    "GlossaryService": "parrot.knowledge.wiki.glossary.service",
    "GlossaryView": "parrot.knowledge.wiki.glossary.view",
    "render_glossary_block": "parrot.knowledge.wiki.glossary.render",
}
__all__ = list(_EXPORT_MODULES)


def __getattr__(name: str) -> Any:
    """Resolve a public export lazily on first attribute access.

    Raises:
        AttributeError: If ``name`` is not a public glossary export.
    """
    module_path = _EXPORT_MODULES.get(name)
    if module_path is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module_path), name)
    globals()[name] = value
    return value
