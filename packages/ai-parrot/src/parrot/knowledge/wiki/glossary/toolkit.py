"""GlossaryToolkit — the define_term agent tool (FEAT-917)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Optional

from parrot.knowledge.wiki.glossary.locations import DB_NAME
from parrot.knowledge.wiki.glossary.service import GlossaryService
from parrot.knowledge.wiki.glossary.view import GlossaryView
from parrot.tools import AbstractToolkit

logger = logging.getLogger(__name__)


class GlossaryToolkit(AbstractToolkit):
    """Expose the deployment glossary to the agent."""

    def __init__(self, view_provider: Callable[[], Optional[GlossaryView]], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._view_provider = view_provider

    async def define_term(self, term: str) -> str:
        """Return the full definition of an internal term: meaning, aliases, long explanation and
        related terms. Use it when a term in the conversation is unfamiliar or ambiguous."""
        unknown = f"Unknown term: {term}"
        try:
            view = self._view_provider()
            if view is None:
                return unknown

            entries = await asyncio.to_thread(view.lookup, term)
            if not entries:
                return unknown

            layers = dict(view.layers)
            definitions: list[str] = []
            for entry in entries:
                term_id = entry.get("term_id")
                layer = entry.get("layer")
                plane_dir = layers.get(layer)
                if not isinstance(term_id, str) or plane_dir is None or not (plane_dir / DB_NAME).is_file():
                    continue

                service = GlossaryService.from_dir(plane_dir, layer=layer, read_only=True)
                glossary_term = await service.get_term(term_id)
                if glossary_term is None:
                    continue

                related_names: list[str] = []
                for related_id in glossary_term.related:
                    related_term = await service.get_term(related_id)
                    if related_term is not None:
                        related_names.append(related_term.name)

                lines = [f"{glossary_term.name} ({term_id})"]
                lines.append(f"Aliases: {', '.join(glossary_term.aliases) or '-'}")
                lines.append(f"Meaning: {glossary_term.definition}")
                if glossary_term.body:
                    lines.append(glossary_term.body)
                if related_names:
                    lines.append(f"Related: {', '.join(related_names)}")
                definitions.append("\n".join(lines))

            return "\n\n".join(definitions) or unknown
        except Exception:  # noqa: BLE001 — glossary failures must not reach the agent
            logger.debug("glossary define_term failed for %r", term, exc_info=True)
            return unknown
