"""Reconcile existing sdd-coder Codex identities during project installation."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

import yaml

from parrot.flows.dev_loop.sdd_coder.codex_catalog import load_codex_catalog
from parrot.mcp.toolkit_seed import _atomic_write

_VERSIONED_MODEL = re.compile(r"gpt-([0-9]+(?:\.[0-9]+)*)-([a-z][a-z0-9-]*)")


def _successor(model: str, catalog: dict[str, str]) -> str | None:
    """Select the newest visible, strictly newer version of the same GPT family."""
    match = _VERSIONED_MODEL.fullmatch(model)
    if not match:
        return None
    current = tuple(map(int, match[1].split(".")))
    candidates = []
    for slug, visibility in catalog.items():
        candidate = _VERSIONED_MODEL.fullmatch(slug)
        if visibility == "list" and candidate and candidate[2] == match[2]:
            version = tuple(map(int, candidate[1].split(".")))
            if version > current:
                candidates.append((version, slug))
    return max(candidates)[1] if candidates else None


def _codex_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return only Codex records, preserving references to the loaded YAML."""
    return [row for row in rows if row.get("backend") == "codex"]


def _migrate(kwargs: dict[str, Any], catalog: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """Update model IDs and matching default names in memory, preserving custom names."""
    roster = kwargs["roster"]
    seats = _codex_rows(roster)
    policy = kwargs.get("complexity") or {}
    identities = _codex_rows(policy.get("strong_models", []) + policy.get("cheap_models", []))
    configured = {row[key] for row in seats for key in ("model", "fallback_model") if row.get(key)}
    occupied = {row.get("model") for row in seats + identities}
    labels = {row.get("label") for row in roster}
    replacements: dict[str, str] = {}
    warnings = []
    for old in sorted(configured - catalog.keys()):
        target = _successor(old, catalog)
        if not target:
            warnings.append(f"warning: sdd-coder model {old!r} unavailable, no newer visible model in its family")
            continue
        if target in occupied or (old in labels and target in labels):
            warnings.append(f"warning: sdd-coder kept {old!r} because {target!r} is already configured")
            continue
        replacements[old] = target
        occupied.add(target)

    for row in seats + identities:
        model = row.get("model")
        if model in replacements:
            row["model"] = replacements[model]
            for field in ("label", "canonical_model"):
                if row.get(field) == model:
                    row[field] = replacements[model]
    for seat in seats:
        fallback = seat.get("fallback_model")
        if fallback in replacements:
            seat["fallback_model"] = replacements[fallback]
    return replacements, warnings


def _scalar_edits(node: yaml.Node, before: Any, after: Any) -> list[tuple[int, int, str]]:
    """Locate changed YAML scalars so comments, quoting and unrelated settings survive."""
    if before == after:
        return []
    if node.start_mark.buffer[node.start_mark.index] in ("&", "!"):
        raise ValueError("anchored or explicitly tagged YAML value")
    edits = []
    if isinstance(node, yaml.MappingNode):
        for key, value in node.value:
            if key.value in before and before[key.value] != after[key.value]:
                edits.extend(_scalar_edits(value, before[key.value], after[key.value]))
    elif isinstance(node, yaml.SequenceNode):
        for child, old, new in zip(node.value, before, after, strict=True):
            edits.extend(_scalar_edits(child, old, new))
    elif isinstance(node, yaml.ScalarNode) and node.style in (None, "'", '"') and node.value == before:
        quote = node.style or ""
        edits.append((node.start_mark.index, node.end_mark.index, f"{quote}{after}{quote}"))
    else:
        raise ValueError("unsupported YAML scalar")
    return edits


def reconcile_codex_roster(root: Path) -> list[str]:
    """Migrate existing enabled sdd-coder seats, leaving the file intact on failure."""
    path = root / ".parrot" / "mcp-toolkits.yaml"
    try:
        original = path.read_bytes()
        text = original.decode("utf-8")
        document = yaml.safe_load(text)
        section = document["toolkits"]["sdd-coder"]
        kwargs = section.get("kwargs", {})
        if not section.get("enabled", True) or not _codex_rows(kwargs.get("roster", [])):
            return []
        if path.is_symlink():
            return ["warning: sdd-coder roster unchanged because the toolkit file is a symlink"]
        catalog = asyncio.run(load_codex_catalog(cwd=str(root)))
        replacements, warnings = _migrate(kwargs, catalog)
        if not replacements:
            return warnings
        edits = _scalar_edits(yaml.compose(text, Loader=yaml.SafeLoader), yaml.safe_load(text), document)
        for start, end, value in sorted(edits, reverse=True):
            text = text[:start] + value + text[end:]
        if yaml.safe_load(text) != document or path.read_bytes() != original:
            return ["warning: sdd-coder roster unchanged because the YAML edits could not be verified"]
        _atomic_write(path, text)
    except RuntimeError as exc:
        return [f"warning: sdd-coder roster unchanged, {exc}"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError):
        return ["warning: sdd-coder roster could not be safely updated in .parrot/mcp-toolkits.yaml"]
    return [f"sdd-coder — replaced {old} with {new}" for old, new in replacements.items()] + warnings
