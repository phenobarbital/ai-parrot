"""
Skill file parser for .md files with YAML frontmatter.

Parses skill definitions from markdown files that follow the format:
---
name: resumen
description: Resume textos largos en bullet points
triggers:
  - /resumen
source: authored
---

<skill instructions body>
"""

import logging
import threading
from pathlib import Path
from typing import Iterable, List, Optional

import frontmatter
import tiktoken

from .models import SkillDefinition, SkillLoadReject, SkillSource, SkillTokenLimitError

_LOGGER = logging.getLogger(__name__)


# Reuse encoder across calls for performance. Left unset at import time so
# importing this module never fetches tokenizer data; it is lazily created
# on first use by ``_get_encoding()`` and cached for every call after that.
_ENCODING = None
_ENCODING_LOCK = threading.Lock()


def _get_encoding():
    """Lazily create and cache the cl100k_base tiktoken encoder.

    The encoder is not acquired at import time — only on first use — so a
    bare ``import parrot.skills.parsers`` never triggers a tokenizer data
    fetch. A failed acquisition does not poison the cache: ``_ENCODING``
    stays unset and a subsequent call retries.

    Returns:
        The cached ``tiktoken.Encoding`` instance for cl100k_base.
    """
    global _ENCODING
    if _ENCODING is None:
        with _ENCODING_LOCK:
            if _ENCODING is None:
                _ENCODING = tiktoken.get_encoding("cl100k_base")
    return _ENCODING


def _count_tokens(text: str) -> int:
    """Count tokens using cl100k_base encoding (GPT-4 tokenizer)."""
    return len(_get_encoding().encode(text))


def resolve_skill_max_tokens(explicit: Optional[int] = None) -> int:
    """Resolve the explicit, deployment, or class-default skill body limit."""
    limit = explicit
    if limit is None:
        try:
            from parrot.conf import SKILL_MAX_TOKENS
        except (ImportError, OSError):
            # OSError: navconfig cannot bootstrap (no env/ project, e.g. a wheel-only foreign repo building the
            # procedure plane); no deployment setting exists, so the class default applies (issue:0f0861c130bc).
            limit = SkillDefinition.MAX_TOKENS
        else:
            limit = SKILL_MAX_TOKENS

    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError("Skill max tokens must be a positive integer")
    return limit


def _parse_bool(value: object) -> bool:
    """Coerce a frontmatter value to a boolean."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "yes", "1", "on"}
    return bool(value)


def parse_skill_file(file_path: Path, *, max_tokens: Optional[int] = None) -> SkillDefinition:
    """Parse a .md skill file with YAML frontmatter into a SkillDefinition.

    Args:
        file_path: Path to the .md file.

    Returns:
        Parsed and validated SkillDefinition.

    Raises:
        ValueError: If required frontmatter fields are missing.
        SkillTokenLimitError: If the skill body exceeds the effective token limit.
        FileNotFoundError: If the file does not exist.
    """
    limit = resolve_skill_max_tokens(max_tokens)
    post = frontmatter.load(str(file_path))

    # Extract required fields from frontmatter
    metadata = post.metadata
    name: str = metadata.get("name", "")
    description: str = metadata.get("description", "")
    # triggers may be an empty list (for composite/directory skills) — allow it
    # but raise if the key is entirely absent from frontmatter
    _triggers_sentinel = object()
    _raw_triggers = metadata.get("triggers", _triggers_sentinel)
    if _raw_triggers is _triggers_sentinel:
        raise ValueError(f"Skill file missing 'triggers' field: {file_path}")
    if isinstance(_raw_triggers, str):
        triggers: List[str] = [_raw_triggers]
    elif isinstance(_raw_triggers, list):
        triggers = _raw_triggers
    else:
        triggers = list(_raw_triggers)

    if not name:
        raise ValueError(f"Skill file missing 'name' field: {file_path}")
    if not description:
        raise ValueError(f"Skill file missing 'description' field: {file_path}")

    # Body is everything after the frontmatter
    template_body = post.content.strip()

    # Auto-detect source based on path
    source_str = metadata.get("source", None)
    if source_str:
        source = SkillSource(source_str)
    elif "learned" in file_path.parts:
        source = SkillSource.LEARNED
    else:
        source = SkillSource.AUTHORED

    # Optional fields
    version = str(metadata.get("version", "1.0"))
    category = metadata.get("category", None)
    priority = int(metadata.get("priority", 90))
    global_only = _parse_bool(metadata.get("global_only", False))
    raw_suggestions = metadata.get("suggestions", None)
    if raw_suggestions is None:
        suggestions: list = []
    elif isinstance(raw_suggestions, list):
        suggestions = raw_suggestions
    else:
        raise ValueError(f"Skill file 'suggestions' must be a list: {file_path}")
    raw_procedure = metadata.get("procedure", None)
    if raw_procedure is not None and not isinstance(raw_procedure, dict):
        raise ValueError(f"Skill file 'procedure' must be a mapping: {file_path}")

    # Count tokens
    token_count = _count_tokens(template_body)
    if token_count > limit:
        raise SkillTokenLimitError(name, token_count, limit)

    return SkillDefinition(
        name=name,
        description=description,
        triggers=triggers,
        source=source,
        priority=priority,
        version=version,
        category=category,
        global_only=global_only,
        suggestions=suggestions,
        procedure=raw_procedure,
        template_body=template_body,
        token_count=token_count,
        file_path=file_path,
    )


def parse_skill_directory(skill_dir: Path, *, max_tokens: Optional[int] = None) -> SkillDefinition:
    """Parse a composite skill: ``{dir}/SKILL.md`` plus adjacent asset files.

    A composite skill is a directory containing a ``SKILL.md`` entry point
    (parsed via :func:`parse_skill_file`) and zero or more adjacent asset
    files (scripts, templates, examples). The ``assets_dir`` field on the
    returned :class:`~parrot.skills.models.SkillDefinition` is set to the
    directory path so downstream components can enumerate assets.

    Args:
        skill_dir: Path to the skill directory (must contain ``SKILL.md``).

    Returns:
        Parsed and validated SkillDefinition with ``assets_dir`` set to
        ``skill_dir``.

    Raises:
        FileNotFoundError: If ``SKILL.md`` is absent in ``skill_dir``.
        ValueError: If required frontmatter fields are missing from
            ``SKILL.md``.
        SkillTokenLimitError: If the skill body exceeds the effective token limit.
    """
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.exists():
        raise FileNotFoundError(f"Missing SKILL.md in composite skill directory: {skill_dir}")
    skill = parse_skill_file(skill_md, max_tokens=max_tokens)
    skill = skill.model_copy(update={"assets_dir": skill_dir})
    return skill


def discover_skills_in_dir(
    directory: Path,
    logger: logging.Logger = _LOGGER,
    exclude_names: Iterable[str] = (),
    *,
    max_tokens: Optional[int] = None,
    rejects: Optional[List[SkillLoadReject]] = None,
) -> List[SkillDefinition]:
    """Discover single-file and composite skills in a directory (non-recursive).

    Implements the per-directory contract shared by Claude Code, Cursor and
    Gemini: a directory entry is a skill if it is either a single ``.md`` file
    or a subdirectory containing a ``SKILL.md`` entry point.

    - **Single-file**: ``{directory}/{name}.md`` → :func:`parse_skill_file`.
    - **Composite**: ``{directory}/{name}/SKILL.md`` → :func:`parse_skill_directory`.

    Entries are iterated in sorted order for deterministic discovery. Entries
    whose name appears in ``exclude_names`` are skipped (e.g. the reserved
    ``learned`` subdirectory). Non-``.md`` files and directories lacking a
    ``SKILL.md`` are silently ignored. Malformed skills are logged as warnings
    and skipped so one bad skill never aborts discovery.

    Args:
        directory: Directory to scan. Returns an empty list if it does not
            exist or is not a directory.
        logger: Logger for malformed-skill warnings.
        exclude_names: Entry names to skip (matched against ``entry.name``).
        max_tokens: Optional effective token limit for every discovered skill.
        rejects: Optional collector for records describing skipped skills.

    Returns:
        List of successfully parsed :class:`~parrot.skills.models.SkillDefinition`.
    """
    skills: List[SkillDefinition] = []
    limit = resolve_skill_max_tokens(max_tokens)
    if not directory.exists() or not directory.is_dir():
        return skills

    excluded = set(exclude_names)
    for entry in sorted(directory.iterdir()):
        if entry.name in excluded:
            continue
        try:
            if entry.is_file() and entry.suffix == ".md":
                skills.append(parse_skill_file(entry, max_tokens=limit))
            elif entry.is_dir() and (entry / "SKILL.md").exists():
                skills.append(parse_skill_directory(entry, max_tokens=limit))
            # Non-.md files and dirs without SKILL.md are silently skipped
        except Exception as exc:  # noqa: BLE001 — one bad skill must not abort discovery
            if isinstance(exc, SkillTokenLimitError):
                reject = SkillLoadReject(
                    path=entry,
                    name=exc.name,
                    reason="token_limit",
                    detail=str(exc),
                    token_count=exc.token_count,
                    max_tokens=exc.max_tokens,
                )
            else:
                reject = SkillLoadReject(
                    path=entry,
                    reason="invalid",
                    detail=str(exc),
                )
            if rejects is not None:
                rejects.append(reject)
            logger.warning(
                "Skill rejected: %s: %s (%s)",
                reject.name or reject.path,
                reject.reason,
                reject.detail,
            )
    return skills
