"""Project conventions injected into every external ``sdd-coder`` seat (FEAT-553).

Stdlib-only LEAF module: it must never import ``parrot.flows.dev_loop`` (that
package's ``__init__`` eagerly imports every dispatcher, ~2.2 s) so that
``parrot.knowledge.wiki.coding_agents`` and the parity tests stay cheap.
"""

from __future__ import annotations

import logging
import os
import re
from importlib.resources import files
from pathlib import Path
from typing import Sequence

# One consolidated rule file: Python, Cython, Rust and the Svelte admin UI in a single document (2026-09-15).
CODER_RULE_NAMES: tuple[str, ...] = ("codebase-conventions",)
RULES_DIRNAME: str = ".agent/rules"
CONVENTIONS_PREAMBLE: str = (
    "Project conventions — binding for every file you touch; a banned import fails " "this attempt at the merge gate:"
)
_SEPARATOR: str = "\n\n---\n\n"
_NEUTRAL_RULE: str = (
    "This repository has no `{path}`. Follow the team conventions in `sdd/CONVENTIONS.md` and the "
    "repository's own agent instructions (`CLAUDE.md`, `AGENTS.md`), and match the code around the "
    "lines you change."
)
_logger = logging.getLogger(__name__)


def _strip_frontmatter(text: str) -> str:
    """Strip a leading YAML frontmatter block (``---\\n...\\n---``).

    If the file does not start with a frontmatter block, returns ``text``
    unchanged.
    """
    if not text.startswith("---"):
        return text
    # Find the closing fence on its own line.
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return text
    closing = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            closing = idx
            break
    if closing is None:
        # Malformed frontmatter — return text unchanged rather than
        # silently dropping the whole file.
        return text
    body = "\n".join(lines[closing + 1 :]).lstrip("\n")
    return body


def _package_rule(name: str) -> str:
    """Read the package-shipped copy ``_rules_data/<name>.md``; FileNotFoundError means a packaging error."""
    return (files("parrot.flows") / "_rules_data" / f"{name}.md").read_text(encoding="utf-8")


def _glob_match(path: str, pattern: str) -> bool:
    """Match POSIX paths, with stars bounded by segments and recursive directories."""
    parts: list[str] = []
    index = 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            parts.append("(?:[^/]+/)*")
            index += 3
        elif pattern[index] == "*":
            parts.append("[^/]*")
            index += 1
        else:
            parts.append(re.escape(pattern[index]))
            index += 1
    return re.fullmatch("".join(parts), path) is not None


def _scope_sections(text: str, files: Sequence[str]) -> str:
    """Remove section markers and omit marked sections that do not match files."""
    marker = re.compile(r'^\s*<!-- standing:section applies_to="([^"]*)" -->\s*$')
    output: list[str] = []
    keep = True
    awaiting_heading = False
    for line in text.splitlines(keepends=True):
        match = marker.match(line)
        if match:
            patterns = [pattern.strip() for pattern in match.group(1).split(",") if pattern.strip()]
            keep = not files or any(_glob_match(path, pattern) for path in files for pattern in patterns)
            awaiting_heading = True
            continue
        if line.startswith("## "):
            if awaiting_heading:
                awaiting_heading = False
            else:
                keep = True
        elif line.strip():
            # A marker followed by text has no heading of its own: the next heading ends its section.
            awaiting_heading = False
        if keep:
            output.append(line)
    return "".join(output)


def load_project_conventions(
    cwd: str | os.PathLike[str] | None = None,
    *,
    names: Sequence[str] = CODER_RULE_NAMES,
    files: Sequence[str] | None = None,
) -> str:
    """Return the coder rule set as ONE Markdown block for prompt injection.

    Lookup order per name: ``<cwd>/.agent/rules/<name>.md`` when it exists. When ``cwd`` is given
    and the file is missing, the neutral ``_NEUTRAL_RULE`` text (never the package copy, which holds
    ai-parrot's own conventions) and one WARNING log. With ``cwd=None``, the package copy.
    Frontmatter is stripped; each rule becomes ``## Project rule: <name>\\n\\n<body>``; blocks
    are joined by ``\\n\\n---\\n\\n``. Section markers are removed, and marked sections
    are filtered against ``files`` when it is non-empty.

    Raises:
        ValueError: ``name`` not in ``CODER_RULE_NAMES``.
        FileNotFoundError: the package copy is missing (packaging error; only reachable with ``cwd=None``).
    """
    blocks: list[str] = []
    for name in names:
        if name not in CODER_RULE_NAMES:
            raise ValueError(f"Unknown rule {name!r}; expected one of {CODER_RULE_NAMES}")
        text: str | None = None
        if cwd is not None:
            candidate = Path(cwd) / RULES_DIRNAME / f"{name}.md"
            if candidate.is_file():
                text = candidate.read_text(encoding="utf-8")
        if text is None:
            if cwd is None:
                text = _package_rule(name)
            else:
                path = f"{RULES_DIRNAME}/{name}.md"
                _logger.warning("%s missing in %s; using the neutral conventions block", path, cwd)
                text = _NEUTRAL_RULE.format(path=path)
        body = _scope_sections(_strip_frontmatter(text), files or ()).strip()
        blocks.append(f"## Project rule: {name}\n\n{body}")
    return _SEPARATOR.join(blocks)


__all__ = ["CODER_RULE_NAMES", "RULES_DIRNAME", "CONVENTIONS_PREAMBLE", "load_project_conventions"]
