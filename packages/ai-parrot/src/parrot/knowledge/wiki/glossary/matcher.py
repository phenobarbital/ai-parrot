"""Deterministic glossary matching: exact longest-match plus a typo-tolerant lane (FEAT-917).

Standard library only at module level: this module runs in the coding-host prompt hook.
"""

from __future__ import annotations

import logging
import unicodedata
from typing import Any, Mapping

logger = logging.getLogger(__name__)

FUZZY_MIN_ALIAS_LEN = 6
MAX_NGRAM = 6
MAX_INPUT_CHARS = 4000

_rapidfuzz_warning_emitted = False


def normalize_text(text: str) -> str:
    """Casefold, strip accents and punctuation, collapse whitespace."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    unaccented = "".join(character for character in decomposed if not unicodedata.combining(character))
    return " ".join("".join(character if character.isalnum() else " " for character in unaccented).split())


def _normalize_case_sensitive(text: str) -> str:
    """Strip accents and punctuation while preserving character case."""
    decomposed = unicodedata.normalize("NFKD", text)
    unaccented = "".join(character for character in decomposed if not unicodedata.combining(character))
    return " ".join("".join(character if character.isalnum() else " " for character in unaccented).split())


def _tokenize(text: str) -> list[tuple[str, int, int]]:
    """Return normalized tokens with character spans into ``text``."""
    tokens: list[tuple[str, int, int]] = []
    token_characters: list[str] = []
    token_start: int | None = None
    token_end = 0

    def finish_token() -> None:
        nonlocal token_characters, token_start, token_end
        if token_start is not None:
            tokens.append(("".join(token_characters), token_start, token_end))
        token_characters = []
        token_start = None
        token_end = 0

    for offset, character in enumerate(text):
        decomposed = unicodedata.normalize("NFKD", character.casefold())
        normalized = "".join(
            part for part in decomposed if not unicodedata.combining(part) and part.isalnum()
        )
        if normalized:
            if token_start is None:
                token_start = offset
            token_characters.append(normalized)
            token_end = offset + 1
        elif decomposed and all(unicodedata.combining(part) for part in decomposed):
            if token_start is not None:
                token_end = offset + 1
        else:
            finish_token()
    finish_token()
    return tokens


def _allowed_distance(alias_len: int) -> int:
    """Return the edit distance tolerated for an alias length."""
    if alias_len < FUZZY_MIN_ALIAS_LEN:
        return 0
    return 1 if alias_len <= 9 else 2


class GlossaryMatcher:
    """Resolve a text to the glossary aliases it contains."""

    def __init__(self, bank: Mapping[str, Any], *, fuzzy: bool = True) -> None:
        """Index the bank by normalized alias and by alias token count."""
        self._fuzzy = fuzzy
        self._consumed: list[tuple[int, int]] = []
        self._aliases: dict[str, list[Mapping[str, Any]]] = {}
        self._aliases_by_token_count: dict[int, set[str]] = {}
        self._alias_labels: dict[str, str] = {}
        self._case_sensitive_aliases: dict[str, list[Mapping[str, Any]]] = {}
        self._case_sensitive_by_token_count: dict[int, set[str]] = {}
        self._case_sensitive_labels: dict[str, str] = {}
        self._alias_rank: dict[str, int] = {}
        self._entries: list[Mapping[str, Any]] = []

        entries = bank.get("entries", ())
        if not isinstance(entries, (list, tuple)):
            return

        for entry in entries:
            if not isinstance(entry, Mapping):
                continue
            self._entries.append(entry)
            aliases = entry.get("aliases", ())
            if not isinstance(aliases, (list, tuple)):
                continue
            case_sensitive = bool(entry.get("case_sensitive", False))
            for alias_value in aliases:
                if not isinstance(alias_value, str):
                    continue
                alias = _normalize_case_sensitive(alias_value) if case_sensitive else normalize_text(alias_value)
                if not alias:
                    continue
                alias_index = self._case_sensitive_aliases if case_sensitive else self._aliases
                token_index = (
                    self._case_sensitive_by_token_count if case_sensitive else self._aliases_by_token_count
                )
                labels = self._case_sensitive_labels if case_sensitive else self._alias_labels
                senses = alias_index.setdefault(alias, [])
                if not any(existing is entry for existing in senses):
                    senses.append(entry)
                token_index.setdefault(len(alias.split()), set()).add(alias)
                labels.setdefault(alias, alias_value if case_sensitive else alias)
                self._alias_rank.setdefault(alias, len(self._alias_rank))

    def match(self, text: str) -> list[dict[str, Any]]:
        """Return match dicts (keys of TermMatch) in text order; never raises."""
        try:
            return self._match(text[:MAX_INPUT_CHARS])
        except Exception:  # noqa: BLE001 — matching must never fail a request or a hook
            logger.warning("glossary match failed", exc_info=True)
            self._consumed = []
            return []

    def consumed_spans(self) -> list[tuple[int, int]]:
        """Return character spans consumed by the last ``match`` call."""
        return list(self._consumed)

    def _match(self, text: str) -> list[dict[str, Any]]:
        """Run exact and optional fuzzy matching against ``text``."""
        tokens = _tokenize(text)
        consumed = [False] * len(tokens)
        matches: list[dict[str, Any]] = []
        available_lengths = set(self._aliases_by_token_count) | set(self._case_sensitive_by_token_count)
        longest = min(MAX_NGRAM, max(available_lengths, default=0), len(tokens))

        for size in range(longest, 0, -1):
            for start in range(len(tokens) - size + 1):
                stop = start + size
                if any(consumed[start:stop]):
                    continue
                span = (tokens[start][1], tokens[stop - 1][2])
                normalized = " ".join(token[0] for token in tokens[start:stop])
                case_sensitive = _normalize_case_sensitive(text[span[0] : span[1]])
                alias: str | None = None
                senses: list[Mapping[str, Any]] | None = None
                label: str | None = None

                if case_sensitive in self._case_sensitive_by_token_count.get(size, set()):
                    alias = case_sensitive
                    senses = self._case_sensitive_aliases[alias]
                    label = self._case_sensitive_labels[alias]
                elif normalized in self._aliases_by_token_count.get(size, set()):
                    alias = normalized
                    senses = self._aliases[alias]
                    label = self._alias_labels[alias]

                if alias is None or senses is None or label is None:
                    continue
                consumed[start:stop] = [True] * size
                matches.append(
                    {
                        "surface": text[span[0] : span[1]],
                        "alias": label,
                        "lane": "exact",
                        "confidence": 1.0,
                        "senses": list(senses),
                        "span": span,
                    }
                )

        if self._fuzzy and self._aliases and any(not value for value in consumed):
            self._match_fuzzy(text, tokens, consumed, matches)

        matches.sort(key=lambda match: match["span"][0])
        self._consumed = [match["span"] for match in matches]
        return matches

    def _match_fuzzy(
        self,
        text: str,
        tokens: list[tuple[str, int, int]],
        consumed: list[bool],
        matches: list[dict[str, Any]],
    ) -> None:
        """Append fuzzy matches while importing rapidfuzz only on demand."""
        global _rapidfuzz_warning_emitted

        try:
            from rapidfuzz.distance import Levenshtein
        except ImportError:
            if not _rapidfuzz_warning_emitted:
                logger.warning("rapidfuzz is unavailable; glossary fuzzy matching is disabled")
                _rapidfuzz_warning_emitted = True
            return

        longest = min(MAX_NGRAM, max(self._aliases_by_token_count, default=0), len(tokens))
        for size in range(longest, 0, -1):
            candidates = sorted(
                self._aliases_by_token_count.get(size, set()),
                key=lambda alias: self._alias_rank[alias],
            )
            candidates = [alias for alias in candidates if _allowed_distance(len(alias))]
            if not candidates:
                continue
            for start in range(len(tokens) - size + 1):
                stop = start + size
                if any(consumed[start:stop]):
                    continue
                normalized = " ".join(token[0] for token in tokens[start:stop])
                best_distance: int | None = None
                tied_aliases: list[str] = []
                for alias in candidates:
                    allowed = _allowed_distance(len(alias))
                    distance = Levenshtein.distance(normalized, alias, score_cutoff=allowed)
                    if distance > allowed:
                        continue
                    if best_distance is None or distance < best_distance:
                        best_distance = distance
                        tied_aliases = [alias]
                    elif distance == best_distance:
                        tied_aliases.append(alias)
                if best_distance is None:
                    continue

                tied_entries = {
                    id(entry): entry
                    for alias in tied_aliases
                    for entry in self._aliases[alias]
                }
                senses = [entry for entry in self._entries if id(entry) in tied_entries]
                alias = tied_aliases[0]
                span = (tokens[start][1], tokens[stop - 1][2])
                consumed[start:stop] = [True] * size
                matches.append(
                    {
                        "surface": text[span[0] : span[1]],
                        "alias": self._alias_labels[alias],
                        "lane": "fuzzy",
                        "confidence": 1 - best_distance / len(alias),
                        "senses": senses,
                        "span": span,
                    }
                )
