"""Merged, refreshing glossary view over one or more planes (FEAT-917)."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any, Mapping, Sequence

from parrot.knowledge.wiki.glossary.bank import BANK_NAME, load_bank, merge_banks
from parrot.knowledge.wiki.glossary.matcher import GlossaryMatcher, normalize_text
from parrot.knowledge.wiki.glossary.render import render_glossary_block

logger = logging.getLogger(__name__)


class GlossaryView:
    """Compose layer banks (highest precedence first) and match text against the result."""

    def __init__(
        self,
        layers: Sequence[tuple[str, Path]],
        *,
        fuzzy: bool = True,
        refresh_seconds: float = 30.0,
    ) -> None:
        """Initialize a view over ``layers`` ordered from highest to lowest precedence."""
        self._layers = list(layers)
        self._fuzzy = fuzzy
        self._refresh_seconds = refresh_seconds
        self._checked_at = 0.0
        self._lock = threading.Lock()
        self._mtimes: tuple[int | None, ...] = ()
        self._bank: dict[str, Any] = {"schema_version": 1, "version": "", "entries": []}
        self._matcher = GlossaryMatcher(self._bank, fuzzy=fuzzy)

    def _is_fresh(self) -> bool:
        """Whether the last completed check is still inside the refresh interval."""
        return bool(self._checked_at) and time.monotonic() - self._checked_at < self._refresh_seconds

    def _refresh(self) -> None:
        """Reload and re-merge when any bank file changed, subject to the refresh interval.

        The view is shared by concurrent requests that resolve in worker threads, so a caller must
        never see the interval as checked before the banks of that check are loaded.
        """
        if self._is_fresh():
            return
        with self._lock:
            if self._is_fresh():
                return
            self._reload()
            self._checked_at = time.monotonic()

    def _reload(self) -> None:
        """Re-merge the layer banks when any bank file changed."""
        mtimes: list[int | None] = []
        for _, plane_dir in self._layers:
            try:
                mtimes.append((plane_dir / BANK_NAME).stat().st_mtime_ns)
            except OSError:
                mtimes.append(None)
        current_mtimes = tuple(mtimes)
        if current_mtimes == self._mtimes:
            return

        # The view knows which layer each plane is; a bank may say otherwise (the CLI compiles every
        # ``--dir`` plane as "repo"), and precedence and define_term both key on the entry's layer.
        banks = [
            {**bank, "entries": [{**entry, "layer": layer} for entry in bank["entries"] if isinstance(entry, Mapping)]}
            for layer, plane_dir in self._layers
            if (bank := load_bank(plane_dir)) is not None
        ]
        self._bank = merge_banks(banks)
        self._matcher = GlossaryMatcher(self._bank, fuzzy=self._fuzzy)
        self._mtimes = current_mtimes

    def resolve(self, text: str) -> list[dict[str, Any]]:
        """Return matches for ``text`` against the merged bank, or an empty list for no bank."""
        self._refresh()
        return self._matcher.match(text)

    def render(
        self,
        matches: Sequence[Mapping[str, Any]],
        budget: Any,
        *,
        tool_hint: str | None = "define_term",
    ) -> str:
        """Render ``matches`` with a duck-typed GlossaryBudget."""
        return render_glossary_block(
            matches,
            self._bank,
            max_terms=budget.max_terms,
            max_tokens=budget.max_tokens,
            max_expansion=budget.max_expansion,
            tool_hint=tool_hint,
        )

    def lookup(self, ref: str) -> list[dict[str, Any]]:
        """Return entries whose id, normalized name, or alias equals ``ref`` in bank order."""
        self._refresh()
        normalized_ref = normalize_text(ref)
        matches: list[dict[str, Any]] = []
        entries = self._bank.get("entries", ())
        if not isinstance(entries, (list, tuple)):
            return matches

        for entry in entries:
            if not isinstance(entry, Mapping):
                continue
            term_id = entry.get("term_id")
            name = entry.get("name")
            aliases = entry.get("aliases", ())
            matched = term_id == ref or (isinstance(name, str) and normalize_text(name) == normalized_ref)
            if not matched and isinstance(aliases, (list, tuple)):
                case_sensitive = bool(entry.get("case_sensitive", False))
                matched = any(
                    isinstance(alias, str)
                    and (alias == ref if case_sensitive else normalize_text(alias) == normalized_ref)
                    for alias in aliases
                )
            if matched:
                matches.append(dict(entry))
        return matches

    @property
    def bank(self) -> Mapping[str, Any]:
        """Return the current merged bank, refreshing it when due."""
        self._refresh()
        return self._bank

    @property
    def layers(self) -> list[tuple[str, Path]]:
        """Return the ``(layer_name, plane_dir)`` pairs, highest precedence first."""
        return list(self._layers)
