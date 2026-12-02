"""Compiled alias-bank file helpers (FEAT-917). Standard library only: runs in the prompt hook."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Mapping, Sequence

from parrot.knowledge.wiki.glossary.matcher import normalize_text

logger = logging.getLogger(__name__)
BANK_NAME = "bank.json"
BANK_SCHEMA_VERSION = 1


def load_bank(plane_dir: Path) -> dict[str, Any] | None:
    """Read bank.json as a plain dict.

    Args:
        plane_dir: Directory containing the compiled bank.

    Returns:
        The decoded bank, or ``None`` when it is missing, unreadable, or has
        an unsupported shape or schema version.
    """
    try:
        with (plane_dir / BANK_NAME).open("r", encoding="utf-8") as bank_file:
            bank = json.load(bank_file)
    except FileNotFoundError:
        return None
    except Exception:  # noqa: BLE001 — glossary lookup must never fail because a bank is unreadable
        logger.debug("Unable to read glossary bank from %s", plane_dir, exc_info=True)
        return None

    if not isinstance(bank, dict) or bank.get("schema_version") != BANK_SCHEMA_VERSION:
        logger.debug("Ignoring glossary bank with an unsupported schema: %s", plane_dir / BANK_NAME)
        return None
    if not isinstance(bank.get("entries"), list):
        logger.debug("Ignoring glossary bank with invalid entries: %s", plane_dir / BANK_NAME)
        return None
    return bank


def write_bank(plane_dir: Path, bank: Mapping[str, Any]) -> Path:
    """Atomically write ``bank`` to ``plane_dir/bank.json``.

    Args:
        plane_dir: Existing directory that owns the compiled bank.
        bank: JSON-serializable bank mapping.

    Returns:
        The final bank path.
    """
    bank_path = plane_dir / BANK_NAME
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=plane_dir,
            prefix=f".{BANK_NAME}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            json.dump(dict(bank), temporary_file, sort_keys=True)
        os.replace(temporary_path, bank_path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()
    return bank_path


def merge_banks(banks: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Merge banks given highest precedence first.

    Names and aliases are compared after :func:`normalize_text`. Name and
    alias claims take effect between banks, not between entries in one bank,
    so multiple senses of the same name in one layer remain intact.

    Args:
        banks: Compiled banks ordered from highest to lowest precedence.

    Returns:
        A new merged bank without mutating any input mapping.
    """
    merged_entries: list[dict[str, Any]] = []
    claimed_names: set[str] = set()
    claimed_aliases: set[str] = set()
    versions: list[str] = []

    for bank in banks:
        versions.append(str(bank.get("version", "")))
        current_names: set[str] = set()
        current_aliases: set[str] = set()
        entries = bank.get("entries", ())
        if not isinstance(entries, (list, tuple)):
            continue

        for entry in entries:
            if not isinstance(entry, Mapping):
                continue
            name = entry.get("name")
            normalized_name = normalize_text(name) if isinstance(name, str) else ""
            if normalized_name in claimed_names:
                continue

            merged_entry = dict(entry)
            aliases = entry.get("aliases", ())
            filtered_aliases: list[Any] = []
            if isinstance(aliases, (list, tuple)):
                for alias in aliases:
                    normalized_alias = normalize_text(alias) if isinstance(alias, str) else ""
                    if normalized_alias and normalized_alias in claimed_aliases:
                        continue
                    filtered_aliases.append(alias)
                    if normalized_alias:
                        current_aliases.add(normalized_alias)
            merged_entry["aliases"] = filtered_aliases
            merged_entries.append(merged_entry)
            if normalized_name:
                current_names.add(normalized_name)

        claimed_names.update(current_names)
        claimed_aliases.update(current_aliases)

    return {
        "schema_version": BANK_SCHEMA_VERSION,
        "version": "+".join(versions),
        "entries": merged_entries,
    }


def _resolve_git_common_dir(git_path: Path) -> Path:
    """Resolve a checkout's Git common directory without importing project.py."""
    if not git_path.is_file():
        return git_path

    content = git_path.read_text(encoding="utf-8").strip()
    git_dir_text = content[7:].strip() if content.startswith("gitdir:") else content
    actual_git_dir = Path(git_dir_text)
    if not actual_git_dir.is_absolute():
        actual_git_dir = git_path.parent / actual_git_dir

    common_file = actual_git_dir / "commondir"
    if not common_file.exists():
        return actual_git_dir
    common_dir = Path(common_file.read_text(encoding="utf-8").strip())
    return common_dir if common_dir.is_absolute() else (actual_git_dir / common_dir).resolve()


def find_repo_plane_dir(start: Path | None = None) -> Path | None:
    """Return the repository glossary plane when it contains a bank.

    The upward walk mirrors ``project.find_shared_root`` while remaining
    independent of that heavier module. All filesystem failures are treated as
    a missing plane.

    Args:
        start: Directory from which to search, defaulting to the current working
            directory.

    Returns:
        The resolved ``<shared root>/.parrot/glossary`` path, or ``None``.
    """
    try:
        current = (start or Path.cwd()).resolve()
        temp_root = Path(tempfile.gettempdir()).resolve()
        git_root: Path | None = None
        for candidate in (current, *current.parents):
            if candidate == temp_root:
                break
            if (candidate / ".git").exists():
                git_root = candidate
                break
        if git_root is None:
            return None

        try:
            common_dir = _resolve_git_common_dir(git_root / ".git")
            shared_root = common_dir.parent
        except (OSError, RuntimeError, ValueError):
            shared_root = git_root

        plane_dir = (shared_root / ".parrot" / "glossary").resolve()
        return plane_dir if (plane_dir / BANK_NAME).is_file() else None
    except Exception:  # noqa: BLE001 — prompt-hook discovery must never fail a request
        return None
