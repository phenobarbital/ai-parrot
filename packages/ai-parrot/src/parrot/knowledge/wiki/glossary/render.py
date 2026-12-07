"""Render glossary matches into a prompt block within a budget (FEAT-917). Standard library only."""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Mapping, Sequence

LAYER_ORDER = ("agent_tenant", "agent", "shared_tenant", "shared", "repo")
HEADER = "Internal terms used in this request. Apply these meanings."
MAX_ALIASES_SHOWN = 3
# Something reading as a glossary tag after a "<", however it is spaced or punctuated.
_FENCE_RE = re.compile(r"[\W_]*glossary", re.IGNORECASE)


def _fold(text: str) -> str:
    """How a reader sees ``text``: compatibility forms folded, invisible and combining characters gone."""
    folded = unicodedata.normalize("NFKC", text)
    return "".join(character for character in folded if unicodedata.category(character) not in ("Cf", "Mn"))


def _safe(value: object) -> str:
    """Return ``value`` as one line of data that cannot close or open the glossary block.

    Names, definitions and the typed surface are curator, model or user text placed in a prompt. Only
    the ``<`` of a (possibly disguised) glossary tag is replaced; everything else stays as written.
    """
    text = "".join(" " if unicodedata.category(character) == "Cc" else character for character in str(value))
    text = " ".join(text.split())
    return "".join(
        (
            "\u2039"
            if unicodedata.normalize("NFKC", character) == "<" and _FENCE_RE.match(_fold(text[index + 1 :]))
            else character
        )
        for index, character in enumerate(text)
    )


def estimate_tokens(text: str) -> int:
    """Return a cheap token estimate using ``len(text) // 4`` with a minimum of one."""
    return max(1, len(text) // 4)


def _normalize(text: str) -> str:
    """Normalize text for display-only alias comparisons."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    unaccented = "".join(character for character in decomposed if not unicodedata.combining(character))
    return " ".join("".join(character if character.isalnum() else " " for character in unaccented).split())


def _entries(bank: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Return mapping entries from a compiled bank."""
    entries = bank.get("entries", ())
    if not isinstance(entries, (list, tuple)):
        return []
    return [entry for entry in entries if isinstance(entry, Mapping)]


def _sense_id(sense: Mapping[str, Any]) -> str:
    """Return a stable identity for a bank sense."""
    term_id = sense.get("term_id")
    if isinstance(term_id, str) and term_id:
        return term_id
    name = sense.get("name")
    return f"name:{_normalize(name)}" if isinstance(name, str) else f"object:{id(sense)}"


def _match_sort_key(match: Mapping[str, Any]) -> tuple[int, int, int]:
    """Order a match by layer precedence, lane, and decreasing alias length."""
    senses = match.get("senses", ())
    first_sense = senses[0] if isinstance(senses, (list, tuple)) and senses else {}
    layer = first_sense.get("layer") if isinstance(first_sense, Mapping) else None
    try:
        layer_rank = LAYER_ORDER.index(layer)
    except ValueError:
        layer_rank = len(LAYER_ORDER)
    lane_rank = 0 if match.get("lane") == "exact" else 1
    alias = match.get("alias")
    alias_length = len(alias.split()) if isinstance(alias, str) else 0
    return layer_rank, lane_rank, -alias_length


def _aliases_for(entry: Mapping[str, Any]) -> list[str]:
    """Return up to three display aliases that differ from the normalized name."""
    name = entry.get("name")
    normalized_name = _normalize(name) if isinstance(name, str) else ""
    aliases = entry.get("aliases", ())
    if not isinstance(aliases, (list, tuple)):
        return []

    shown: list[str] = []
    seen: set[str] = set()
    for alias in aliases:
        if not isinstance(alias, str):
            continue
        normalized_alias = _normalize(alias)
        if not normalized_alias or normalized_alias == normalized_name or normalized_alias in seen:
            continue
        shown.append(alias)
        seen.add(normalized_alias)
        if len(shown) == MAX_ALIASES_SHOWN:
            break
    return shown


def _replacement_names(bank_entries: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """Index replacement display names by term id."""
    replacements: dict[str, str] = {}
    for entry in bank_entries:
        term_id = entry.get("term_id")
        name = entry.get("name")
        if isinstance(term_id, str) and isinstance(name, str):
            replacements.setdefault(term_id, _safe(name))
    return replacements


def _deprecation(entry: Mapping[str, Any], replacements: Mapping[str, str]) -> str:
    """Return the deprecation qualifier for ``entry``, or an empty string when the term is current.

    Every line that shows a term carries it — single, per-sense and one-hop expansion alike — so a
    deprecated term never reads as current.
    """
    if entry.get("status") != "deprecated":
        return ""
    replacement_id = entry.get("replaced_by")
    if isinstance(replacement_id, str) and replacement_id:
        return f"deprecated, use {replacements.get(replacement_id) or _safe(replacement_id)}"
    return "deprecated"


def _format_single(
    entry: Mapping[str, Any],
    match: Mapping[str, Any],
    replacements: Mapping[str, str],
    *,
    expansion: bool = False,
) -> str:
    """Format one glossary sense as a bullet line."""
    name = _safe(entry.get("name", entry.get("term_id", "")))
    definition = _safe(entry.get("definition", ""))
    qualifiers: list[str] = []

    if not expansion and match.get("lane") == "fuzzy":
        qualifiers.append(f'possible match for "{_safe(match.get("surface", ""))}"')
    deprecation = _deprecation(entry, replacements)
    if deprecation:
        qualifiers.append(deprecation)
    if not qualifiers and not expansion:
        aliases = _aliases_for(entry)
        if aliases:
            qualifiers.append(f"also: {', '.join(map(_safe, aliases))}")

    suffix = f" ({'; '.join(qualifiers)})" if qualifiers else ""
    return f"- {name}{suffix}: {definition}"


def _format_match(
    match: Mapping[str, Any],
    senses: Sequence[Mapping[str, Any]],
    replacements: Mapping[str, str],
) -> str:
    """Format one de-duplicated match."""
    if len(senses) == 1:
        return _format_single(senses[0], match, replacements)

    names = [_safe(sense.get("name", sense.get("term_id", ""))) for sense in senses]
    shared = len(set(names)) == 1
    # Different terms behind one alias (or a fuzzy tie) must each keep their own name.
    surface = _safe(match.get("surface") or "")
    title = names[0] if shared else surface or names[0]
    marker = f' (possible match for "{surface}")' if match.get("lane") == "fuzzy" else ""
    lines = [f"- {title}{marker} — {len(senses)} senses, pick the one that fits:"]
    for index, (name, sense) in enumerate(zip(names, senses, strict=True), start=1):
        deprecation = _deprecation(sense, replacements)
        deprecated = f" ({deprecation})" if deprecation else ""
        label = f"{name}{deprecated}: " if not shared else (f"{deprecated.strip()} " if deprecated else "")
        lines.append(f"  {index}. {label}{_safe(sense.get('definition', ''))}")
    return "\n".join(lines)


def _build_block(lines: Sequence[str], tail_names: Sequence[str], tool_hint: str | None) -> str:
    """Assemble a complete glossary block."""
    parts = ["<glossary>", HEADER, *lines]
    if tool_hint is not None and tail_names:
        parts.append(f"Also known, not shown — call {tool_hint}: {', '.join(tail_names)}")
    parts.append("</glossary>")
    return "\n".join(parts)


def render_glossary_block(
    matches: Sequence[Mapping[str, Any]],
    bank: Mapping[str, Any],
    *,
    max_terms: int = 12,
    max_tokens: int = 600,
    max_expansion: int = 3,
    tool_hint: str | None = "define_term",
) -> str:
    """Return the ``<glossary>`` block, or an empty string when nothing can be rendered."""
    if not matches:
        return ""

    bank_entries = _entries(bank)
    replacements = _replacement_names(bank_entries)
    ordered_matches = sorted(matches, key=_match_sort_key)
    candidates: list[tuple[Mapping[str, Any], list[Mapping[str, Any]], str, list[str]]] = []
    seen_senses: set[str] = set()

    for match in ordered_matches:
        raw_senses = match.get("senses", ())
        if not isinstance(raw_senses, (list, tuple)):
            continue
        senses = [sense for sense in raw_senses if isinstance(sense, Mapping) and _sense_id(sense) not in seen_senses]
        if not senses:
            continue
        seen_senses.update(_sense_id(sense) for sense in senses)
        # Different terms behind one alias each need their own name in the tail.
        names = list(dict.fromkeys(_safe(sense.get("name", sense.get("term_id", ""))) for sense in senses))
        candidates.append((match, senses, _format_match(match, senses, replacements), names))

    if not candidates:
        return ""

    selected: list[tuple[Mapping[str, Any], list[Mapping[str, Any]], str, list[str]]] = []
    for candidate in candidates:
        if len(selected) >= max(0, max_terms):
            continue
        candidate_lines = [item[2] for item in (*selected, candidate)]
        if estimate_tokens(_build_block(candidate_lines, (), None)) <= max_tokens:
            selected.append(candidate)

    def omitted_names() -> list[str]:
        """Return omitted candidate names in priority order without duplicates."""
        selected_ids = {id(candidate) for candidate in selected}
        names: list[str] = []
        for candidate in candidates:
            if id(candidate) in selected_ids:
                continue
            names.extend(name for name in candidate[3] if name not in names)
        return names

    # Definitions come first: keep room for a few tail names, then list as many as still fit.
    while selected:
        reserved = omitted_names()[:3] if tool_hint is not None else []
        block = _build_block([candidate[2] for candidate in selected], reserved, tool_hint)
        if estimate_tokens(block) <= max_tokens:
            break
        selected.pop()

    tail_names = omitted_names() if tool_hint is not None else []
    selected_lines = [candidate[2] for candidate in selected]
    while tail_names and estimate_tokens(_build_block(selected_lines, tail_names, tool_hint)) > max_tokens:
        tail_names.pop()
    base_block = _build_block([candidate[2] for candidate in selected], tail_names, tool_hint)
    if estimate_tokens(base_block) > max_tokens:
        return ""
    if not selected and not tail_names:
        return ""

    entry_by_id = {entry["term_id"]: entry for entry in bank_entries if isinstance(entry.get("term_id"), str)}
    included_ids = {_sense_id(sense) for _, senses, _, _ in selected for sense in senses}
    expansion_lines: list[str] = []
    expanded_ids: set[str] = set()
    expansion_limit = max(0, max_expansion)

    for _, senses, _, _ in selected:
        for sense in senses:
            related = sense.get("related", ())
            if not isinstance(related, (list, tuple)):
                continue
            for related_id in related:
                if len(expansion_lines) >= expansion_limit:
                    break
                if not isinstance(related_id, str) or related_id in included_ids or related_id in expanded_ids:
                    continue
                related_entry = entry_by_id.get(related_id)
                if related_entry is None:
                    continue
                line = _format_single(related_entry, {}, replacements, expansion=True)
                proposed = _build_block(
                    [candidate[2] for candidate in selected] + expansion_lines + [line],
                    tail_names,
                    tool_hint,
                )
                if estimate_tokens(proposed) > max_tokens:
                    continue
                expansion_lines.append(line)
                expanded_ids.add(related_id)
            if len(expansion_lines) >= expansion_limit:
                break
        if len(expansion_lines) >= expansion_limit:
            break

    return _build_block([candidate[2] for candidate in selected] + expansion_lines, tail_names, tool_hint)
