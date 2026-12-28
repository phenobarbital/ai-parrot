"""Idempotent installer for Codex WikiToolkit infrastructure."""

from __future__ import annotations

import json
import re
import sys
import tomllib
from pathlib import Path
from typing import Any, Optional

from parrot.knowledge.wiki.codex import assets
from parrot.knowledge.wiki.project import (
    WikiProjectConfig,
    WikiRemoteConfig,
    config_path,
    load_effective_config,
    save_project_config,
)
from parrot.launcher import shared_state_root
from parrot.mcp.portability import resolve_portable_mode

_TABLE_HEADER = re.compile(r"^\s*\[([^]]+)]\s*(?:#.*)?$")


def _upsert_marker_block(text: str, block: str, begin: str, end: str) -> str:
    """Insert or replace a marker-delimited block."""
    block = block.rstrip("\n")
    if begin in text:
        head, _, rest = text.partition(begin)
        tail = rest.partition(end)[2] if end in rest else "\n"
        return f"{head}{block}{tail}"
    prefix = text
    if prefix and not prefix.endswith("\n"):
        prefix += "\n"
    separator = "\n" if prefix else ""
    return f"{prefix}{separator}{block}\n"


def _remove_marker_block(text: str, begin: str, end: str) -> str:
    """Remove a marker-delimited block, including a truncated block."""
    if begin not in text:
        return text
    head, _, rest = text.partition(begin)
    tail = rest.partition(end)[2] if end in rest else ""
    head = head.rstrip(" \t\n")
    tail = tail.lstrip("\n")
    if not head and not tail:
        return ""
    return f"{head}\n{tail}" if tail else f"{head}\n"


def _validate_toml(path: Path, text: str) -> None:
    """Fail before changing a user-owned invalid TOML file."""
    try:
        value = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise RuntimeError(f"Cannot parse {path} — fix or remove it first: {exc}") from exc
    if not isinstance(value, dict):  # pragma: no cover - tomllib contract
        raise RuntimeError(f"{path} is not a TOML document")


def _remove_toml_table(text: str, table: str) -> str:
    """Remove one TOML table hierarchy while retaining unrelated tables."""
    lines = text.splitlines(keepends=True)
    start: Optional[int] = None
    end = len(lines)
    for index, line in enumerate(lines):
        match = _TABLE_HEADER.match(line.rstrip("\n"))
        if match is None:
            continue
        current = match.group(1).strip()
        is_target = current == table or current.startswith(f"{table}.")
        if start is None:
            if is_target:
                start = index
            continue
        if not is_target:
            end = index
            break
    if start is None:
        return text
    return "".join(lines[:start] + lines[end:]).rstrip("\n") + "\n"


def _install_agents(root: Path) -> str:
    path = root / "AGENTS.md"
    before = path.read_text(encoding="utf-8") if path.exists() else ""
    after = _upsert_marker_block(before, assets.AGENTS_SECTION, assets.AGENTS_BEGIN, assets.AGENTS_END)
    after = _upsert_marker_block(
        after, assets.conventions_section(root), assets.CONVENTIONS_BEGIN, assets.CONVENTIONS_END
    )
    if after != before:
        path.write_text(after, encoding="utf-8")
        return f"AGENTS.md — wiki + conventions sections {'updated' if before else 'created'}"
    return "AGENTS.md — wiki + conventions sections already current"


def _install_skill(root: Path) -> str:
    path = root / assets.SKILL_PATH
    before = path.read_text(encoding="utf-8") if path.exists() else None
    if before == assets.SKILL:
        return f"{assets.SKILL_PATH} — already current"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(assets.SKILL, encoding="utf-8")
    return f"{assets.SKILL_PATH} — {'updated' if before is not None else 'created'}"


def _existing_table_names(text: str) -> set[str]:
    """Top-level TOML table header names present in ``text``."""
    names: set[str] = set()
    for line in text.splitlines():
        match = _TABLE_HEADER.match(line)
        if match is not None:
            names.add(match.group(1).strip())
    return names


def _extract_toml_table(text: str, table: str) -> Optional[str]:
    """Return one TOML table hierarchy's verbatim text, or ``None`` if absent.

    Mirrors :func:`_remove_toml_table`'s header-matching walk, but returns the
    excised text instead of the remainder — used to preserve the wikitoolkit
    table byte-for-byte across a toolkit-only reconcile (FEAT-570 AC5).
    """
    lines = text.splitlines(keepends=True)
    start: Optional[int] = None
    end = len(lines)
    for index, line in enumerate(lines):
        match = _TABLE_HEADER.match(line.rstrip("\n"))
        if match is None:
            continue
        current = match.group(1).strip()
        is_target = current == table or current.startswith(f"{table}.")
        if start is None:
            if is_target:
                start = index
            continue
        if not is_target:
            end = index
            break
    if start is None:
        return None
    return "".join(lines[start:end])


def _wikitoolkit_table_is_portable(table_text: Optional[str]) -> bool:
    """Whether a preserved ``[mcp_servers.wikitoolkit]`` table uses the bare portable command."""
    if not table_text:
        return False
    try:
        doc = tomllib.loads(table_text)
    except tomllib.TOMLDecodeError:
        return False
    entry = doc.get("mcp_servers", {}).get("wikitoolkit", {})
    return isinstance(entry, dict) and entry.get("command") == "wikitoolkit"


def _toolkit_tables_are_portable(block_body: Optional[str]) -> bool:
    """Portable iff ANY managed ``parrot-*`` table uses the relative config (sticky).

    Used only when the wikitoolkit table cannot decide (http, url-only, absent or foreign).
    """
    if not block_body:
        return False
    try:
        servers = tomllib.loads(block_body).get("mcp_servers", {})
    except tomllib.TOMLDecodeError:
        return False
    tables = [entry for key, entry in servers.items() if key.startswith("parrot-") and isinstance(entry, dict)]
    return any(
        isinstance(t.get("args"), list)
        and len(t["args"]) >= 4
        and t["args"][2] == "--config"
        and t["args"][3] == assets.PORTABLE_TOOLKIT_CONFIG
        for t in tables
    )


def _has_toolkit_tables(block_body: Optional[str]) -> bool:
    """Whether the managed block body declares any ``[mcp_servers.parrot-*]`` table."""
    if not block_body:
        return False
    try:
        servers = tomllib.loads(block_body).get("mcp_servers", {})
    except tomllib.TOMLDecodeError:
        return False
    return any(key.startswith("parrot-") for key in servers)


def _current_portable_mode(root: Path) -> bool | None:
    """Infer the current mode from the managed block (FEAT-633, sticky).

    A stdio wikitoolkit table (one with a ``command``) decides it via
    :func:`_wikitoolkit_table_is_portable`. When that table is http, url-only, absent or foreign
    (``--remote`` decides only that table), the mode is inferred from the managed ``parrot-*``
    tables via :func:`_toolkit_tables_are_portable`. Never raises: any read or parse failure
    means no managed form is available.

    Args:
        root: Project root.

    Returns:
        True when the managed block is portable, False when it is baked,
        or None when no managed form is available.
    """
    path = root / ".codex" / "config.toml"
    try:
        text = path.read_text(encoding="utf-8") if path.exists() else ""
    except OSError:
        return None
    if assets.MCP_BEGIN not in text:
        return None
    _, _, rest = text.partition(assets.MCP_BEGIN)
    block_body = rest.partition(assets.MCP_END)[0] if assets.MCP_END in rest else rest
    wikitoolkit_text = _extract_toml_table(block_body, assets.MCP_TABLE)
    if wikitoolkit_text:
        try:
            entry = tomllib.loads(wikitoolkit_text).get("mcp_servers", {}).get("wikitoolkit", {})
        except tomllib.TOMLDecodeError:
            return None
        if isinstance(entry, dict) and "command" in entry:
            if not _wikitoolkit_table_is_portable(wikitoolkit_text):
                return False
            # A baked install falls back to the bare name when no venv binary resolves, so a bare
            # command is ambiguous: managed parrot-* tables (absolute vs relative --config) break the tie.
            if _has_toolkit_tables(block_body):
                return _toolkit_tables_are_portable(block_body)
            return True
    if _has_toolkit_tables(block_body):
        return _toolkit_tables_are_portable(block_body)
    return None


def _toolkit_sections(cfg: Any, existing_tables: set[str]) -> tuple[dict[str, Any], list[str]]:
    """Enabled toolkit sections that do not collide with a foreign table.

    A toolkit name colliding with a table already present OUTSIDE the managed
    marker block is never overwritten: it is reported as a warning and
    omitted from the managed block instead (mirrors the Claude Code
    installer's warn-and-skip semantics for `.mcp.json`).

    Args:
        cfg: The loaded ``MCPToolkitsConfig``.
        existing_tables: Top-level table names found OUTSIDE the managed
            marker block (verified via ``_existing_table_names``).

    Returns:
        (sections, warnings) — ``sections`` is ready for
        ``assets.toolkit_mcp_block``; ``warnings`` are human-readable strings.
    """
    sections: dict[str, Any] = {}
    warnings: list[str] = []
    for name, section in cfg.toolkits.items():
        if not section.enabled:
            continue
        table_name = f"mcp_servers.parrot-{name}"
        if table_name in existing_tables:
            warnings.append(
                f"Warning: .codex/config.toml — '[{table_name}]' already exists outside "
                "the managed block and was not written by `parrot codex install`; "
                "omitting it from the managed MCP block."
            )
            continue
        sections[name] = section
    return sections, warnings


def reconcile_toolkit_tables(root: Path, *, portable: Optional[bool] = None) -> tuple[list[str], list[str]]:
    """Regenerate ONLY the `[mcp_servers.parrot-<name>]` tables in .codex/config.toml.

    The managed marker block also carries the wikitoolkit table; this function
    preserves that table's existing text verbatim and rewrites the toolkit tables
    around it (FEAT-570 AC5). A `parrot-<name>` table present OUTSIDE the managed
    block is foreign: it is reported as a warning and omitted, never overwritten.

    Codex has no per-entry managed-shape check (unlike Claude and Google) —
    ownership is structural: inside the marker block means ours.

    Args:
        root: Project root.
        portable: None infers via :func:`_current_portable_mode` (sticky — the
            ``parrot toolkits`` path via ``mcp/hosts.py::CodexAdapter.reconcile``).

    Returns:
        (actions, warnings) — human-readable strings.
    """
    from parrot.mcp.toolkit_config import load_toolkits_config

    path = root / ".codex" / "config.toml"
    before = path.read_text(encoding="utf-8") if path.exists() else ""
    _validate_toml(path, before)

    without_managed = _remove_marker_block(before, assets.MCP_BEGIN, assets.MCP_END)
    without_existing = _remove_toml_table(without_managed, assets.MCP_TABLE)
    existing_tables = _existing_table_names(without_existing)

    cfg = load_toolkits_config(root)
    sections, warnings = _toolkit_sections(cfg, existing_tables)
    decision = resolve_portable_mode(portable, current=_current_portable_mode(root), root=root)
    portable = decision.portable
    toolkit_block = assets.toolkit_mcp_block(root, sections, portable=portable)

    wikitoolkit_text: Optional[str] = None
    if assets.MCP_BEGIN in before:
        _, _, rest = before.partition(assets.MCP_BEGIN)
        block_body = rest.partition(assets.MCP_END)[0] if assets.MCP_END in rest else rest
        wikitoolkit_text = _extract_toml_table(block_body, assets.MCP_TABLE)

    parts: list[str] = []
    if wikitoolkit_text is not None:
        parts.append(wikitoolkit_text.strip("\n"))
    if toolkit_block:
        parts.append(toolkit_block)

    base_text = before if assets.MCP_BEGIN in before else without_existing
    if parts:
        new_block = f"{assets.MCP_BEGIN}\n" + "\n\n".join(parts) + f"\n{assets.MCP_END}\n"
        after = _upsert_marker_block(base_text, new_block, assets.MCP_BEGIN, assets.MCP_END)
    else:
        after = _remove_marker_block(base_text, assets.MCP_BEGIN, assets.MCP_END)
    _validate_toml(path, after)

    actions: list[str] = []
    if decision.note:
        actions.append(decision.note)
    if after == before:
        actions.append(".codex/config.toml — toolkit tables already current")
        return actions, warnings

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(after, encoding="utf-8")
    if sections:
        names = ", ".join(f"parrot-{name}" for name in sorted(sections))
        actions.append(f".codex/config.toml — {len(sections)} toolkit table(s) reconciled ({names})")
    else:
        actions.append(".codex/config.toml — toolkit tables removed (no enabled sections present)")
    return actions, warnings


def _install_mcp(root: Path, *, remote: Optional[WikiRemoteConfig] = None, portable: bool = False) -> str:
    """Write/refresh the managed MCP block: wikitoolkit table plus one
    ``[mcp_servers.parrot-<name>]`` table per enabled toolkit section
    (FEAT-485). Re-running regenerates the whole managed block from
    config — that IS the reconciliation (disabled/deleted sections simply
    disappear from the regenerated block; no per-table tracking needed).

    A toolkit name colliding with a table already present OUTSIDE the
    managed marker block is never overwritten: it is reported as a
    warning on stderr and omitted from our managed block instead (mirrors
    the Claude Code installer's warn-and-skip semantics for `.mcp.json`).

    Args:
        root: Project root.
        remote: Register wikitoolkit as a native HTTP MCP instead of stdio.
        portable: Emit bare launcher commands and the relative toolkit config.
    """
    from parrot.mcp.toolkit_config import load_toolkits_config

    path = root / ".codex" / "config.toml"
    before = path.read_text(encoding="utf-8") if path.exists() else ""
    _validate_toml(path, before)
    without_managed = _remove_marker_block(before, assets.MCP_BEGIN, assets.MCP_END)
    without_existing = _remove_toml_table(without_managed, assets.MCP_TABLE)

    cfg = load_toolkits_config(root)
    existing_tables = _existing_table_names(without_existing)

    sections, warnings = _toolkit_sections(cfg, existing_tables)
    for warning in warnings:
        print(warning, file=sys.stderr)

    toolkit_block = assets.toolkit_mcp_block(root, sections, portable=portable)
    after = _upsert_marker_block(
        # Replace an existing block in place: removing and appending it would
        # reorder adjacent managed integrations (such as Bookstore) on rerun.
        before if assets.MCP_BEGIN in before else without_existing,
        assets.mcp_block(root, toolkit_block, remote=remote, portable=portable),
        assets.MCP_BEGIN,
        assets.MCP_END,
    )
    _validate_toml(path, after)
    if after == before:
        return ".codex/config.toml — wikitoolkit MCP already current"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(after, encoding="utf-8")
    if sections:
        names = ", ".join(f"parrot-{name}" for name in sorted(sections))
        return (
            ".codex/config.toml — wikitoolkit MCP installed with automatic tool approval; "
            f"{len(sections)} toolkit table(s) ({names})"
        )
    return ".codex/config.toml — wikitoolkit MCP installed with automatic tool approval"


def _install_rules(root: Path, *, portable: bool = False) -> str:
    """Write/refresh the managed Codex rules block (``portable``: bare-name patterns only)."""
    path = root / assets.RULES_PATH
    before = path.read_text(encoding="utf-8") if path.exists() else ""
    after = _upsert_marker_block(
        before,
        assets.rules_block(root, portable=portable),
        assets.RULES_BEGIN,
        assets.RULES_END,
    )
    if after == before:
        return f"{assets.RULES_PATH} — WikiToolkit command surfaces already allowed"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(after, encoding="utf-8")
    return f"{assets.RULES_PATH} — WikiToolkit command surfaces allowed"


def _install_gitignore(root: Path) -> str:
    path = root / ".gitignore"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    ignored = {".parrot", ".parrot/", "/.parrot", "/.parrot/"}
    if any(line.strip() in ignored for line in text.splitlines()):
        return ".gitignore — .parrot/ already ignored"
    if text and not text.endswith("\n"):
        text += "\n"
    path.write_text(
        text + "# parrot LLM-wiki state (local retrieval plane)\n.parrot/\n",
        encoding="utf-8",
    )
    return ".gitignore — added .parrot/"


GLOSSARY_HOOKS_PATH = Path(".codex/hooks.json")
_GLOSSARY_EVENT = "UserPromptSubmit"
_GLOSSARY_TRUST_NOTE = "(codex runs project hooks only in a trusted project)"


def _load_hooks_file(path: Path) -> dict[str, Any]:
    """Read ``.codex/hooks.json``; a missing or empty file is an empty document.

    Args:
        path: The hooks file.

    Returns:
        The parsed JSON object.

    Raises:
        RuntimeError: The file cannot be parsed or does not have the expected shape.
    """
    if not path.exists():
        return {}
    try:
        raw = path.read_text(encoding="utf-8").strip()
        data = json.loads(raw) if raw else {}
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"{path}: cannot parse — fix or remove it first: {exc}") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"{path}: not a JSON object — fix or remove it first")
    hooks = data.get("hooks", {})
    if not isinstance(hooks, dict) or not isinstance(hooks.get(_GLOSSARY_EVENT, []), list):
        raise RuntimeError(f"{path}: unexpected 'hooks' structure — fix or remove it first")
    return data


def _save_hooks_file(path: Path, data: dict[str, Any]) -> None:
    """Write the hooks document with two-space indentation and a trailing newline."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _is_glossary_handler(handler: Any) -> bool:
    """Whether a hook handler runs our ``glossary-hook --host codex`` command."""
    command = handler.get("command") if isinstance(handler, dict) else None
    if not isinstance(command, str):
        return False
    tokens = command.split()
    return "glossary-hook" in tokens and ("--host", "codex") in zip(tokens, tokens[1:], strict=False)


def _strip_glossary_handlers(entries: list[Any], replacement: Optional[dict[str, Any]]) -> tuple[list[Any], bool]:
    """Drop our handlers from event entries, optionally upgrading the first one in place.

    Args:
        entries: The ``UserPromptSubmit`` entry list.
        replacement: Handler that takes the first managed slot; ``None`` removes all of ours.

    Returns:
        The new entry list (foreign entries and handlers untouched) and whether one of ours was found.
    """
    result: list[Any] = []
    found = False
    for entry in entries:
        handlers = entry.get("hooks") if isinstance(entry, dict) else None
        if not isinstance(handlers, list) or not any(_is_glossary_handler(h) for h in handlers):
            result.append(entry)
            continue
        kept: list[Any] = []
        for handler in handlers:
            if not _is_glossary_handler(handler):
                kept.append(handler)
                continue
            if not found and replacement is not None:
                kept.append(replacement)
            found = True
        if kept:
            result.append({**entry, "hooks": kept})
    return result, found


def _install_glossary_hook(root: Path, *, portable: bool = False) -> str:
    """Merge the UserPromptSubmit glossary entry into .codex/hooks.json; idempotent.

    Args:
        root: Project root.
        portable: Emit the bare ``wikitoolkit`` command instead of a resolved path.

    Returns:
        Human-readable status line.

    Raises:
        RuntimeError: The existing hooks file is malformed; it is left untouched.
    """
    path = root / GLOSSARY_HOOKS_PATH
    data = _load_hooks_file(path)
    binary = "wikitoolkit" if portable else assets.resolve_binary(root, "wikitoolkit")
    handler = {"type": "command", "command": f"{binary} glossary-hook --host codex", "timeout": 5}

    hooks = data.get("hooks", {})
    before = hooks.get(_GLOSSARY_EVENT, [])
    after, found = _strip_glossary_handlers(before, handler)
    if not found:
        after.append({"hooks": [handler]})
    if after == before:
        return f"{GLOSSARY_HOOKS_PATH} — glossary prompt hook already current {_GLOSSARY_TRUST_NOTE}"
    data["hooks"] = {**hooks, _GLOSSARY_EVENT: after}
    _save_hooks_file(path, data)
    return f"{GLOSSARY_HOOKS_PATH} — glossary prompt hook installed {_GLOSSARY_TRUST_NOTE}"


def _uninstall_glossary_hook(root: Path) -> str | None:
    """Remove only our glossary handler; None when nothing was removed.

    Args:
        root: Project root.

    Returns:
        Human-readable status line, or ``None``.

    Raises:
        RuntimeError: The existing hooks file is malformed; it is left untouched.
    """
    path = root / GLOSSARY_HOOKS_PATH
    data = _load_hooks_file(path)
    hooks = data.get("hooks", {})
    after, found = _strip_glossary_handlers(hooks.get(_GLOSSARY_EVENT, []), None)
    if not found:
        return None
    if after:
        hooks[_GLOSSARY_EVENT] = after
    else:
        del hooks[_GLOSSARY_EVENT]
    if not hooks:
        del data["hooks"]
    if data:
        _save_hooks_file(path, data)
    else:
        path.unlink()
    return f"{GLOSSARY_HOOKS_PATH} — glossary prompt hook removed"


def install_codex_integration(
    root: Path,
    config: Optional[WikiProjectConfig] = None,
    gitignore: bool = True,
    bookstore: bool = True,
    remote: Optional[WikiRemoteConfig] = None,
    portable: Optional[bool] = None,
) -> list[str]:
    """Install project-scoped Codex instructions, skill, MCP, and rules.

    Args:
        root: Repository root.
        config: Wiki project config; loaded from `root` when omitted.
        gitignore: Add `.parrot/` to .gitignore.
        bookstore: Install the Bookstore MCP server and skill when an
            indexed library exists (no indexing performed).
        remote: Register wikitoolkit as a native HTTP MCP (FEAT-569).
        portable: True: bare launcher commands, False: baked absolute paths,
            None: keep the current form (inferred from the managed block —
            the stdio wikitoolkit table, else the managed ``parrot-*`` tables),
            or follow the managed launcher on a fresh host.

    Returns:
        Human-readable list of actions performed.

    Note:
        Seeding `.parrot/mcp-toolkits.yaml` sections no longer happens
        here — use `parrot toolkits install` (FEAT-570). For existing
        sdd-coder seats, unavailable Codex IDs are migrated within their family.
    """
    root = root.resolve()
    state_root = shared_state_root(root)
    config = config or load_effective_config(state_root).config
    existed = config_path(state_root).exists()
    save_project_config(state_root, config)
    decision = resolve_portable_mode(portable, current=_current_portable_mode(root), root=root)
    portable = decision.portable
    actions = [
        (
            ".parrot/wiki.json — config already present"
            if existed
            else f".parrot/wiki.json — config written (wiki '{config.wiki_name}', backend {config.backend})"
        ),
        _install_agents(root),
        _install_skill(root),
    ]
    if decision.note:
        actions.append(decision.note)

    actions.append(_install_mcp(root, remote=remote, portable=portable))
    actions.append(_install_rules(root, portable=portable))
    actions.append(_install_glossary_hook(root, portable=portable))
    if gitignore:
        actions.append(_install_gitignore(root))
    if bookstore:
        from .bookstore import install_bookstore

        actions.extend(install_bookstore(root, portable=portable))

    from parrot.mcp.toolkit_config import load_toolkits_config

    toolkits = load_toolkits_config(root).toolkits
    if not toolkits:
        actions.append("no local MCP toolkits configured — add them with: parrot toolkits install")
    elif "sdd-coder" in toolkits and toolkits["sdd-coder"].enabled:
        from .roster import reconcile_codex_roster

        actions.extend(reconcile_codex_roster(root))
    return actions


def uninstall_codex_integration(root: Path) -> list[str]:
    """Remove only Codex artifacts managed by this installer."""
    root = root.resolve()
    actions: list[str] = []
    from .bookstore import uninstall_bookstore

    actions.extend(uninstall_bookstore(root))

    agents_path = root / "AGENTS.md"
    if agents_path.exists():
        before = agents_path.read_text(encoding="utf-8")
        after = _remove_marker_block(before, assets.AGENTS_BEGIN, assets.AGENTS_END)
        after = _remove_marker_block(after, assets.CONVENTIONS_BEGIN, assets.CONVENTIONS_END)
        if after != before:
            agents_path.write_text(after, encoding="utf-8")
            actions.append("AGENTS.md — wiki + conventions sections removed")

    skill_path = root / assets.SKILL_PATH
    if skill_path.exists() and skill_path.read_text(encoding="utf-8") == assets.SKILL:
        skill_path.unlink()
        actions.append(f"{assets.SKILL_PATH} — removed")

    config_file = root / ".codex" / "config.toml"
    if config_file.exists():
        before = config_file.read_text(encoding="utf-8")
        _validate_toml(config_file, before)
        after = _remove_marker_block(before, assets.MCP_BEGIN, assets.MCP_END)
        if after != before:
            config_file.write_text(after, encoding="utf-8")
            actions.append(".codex/config.toml — wikitoolkit MCP removed")

    rules_path = root / assets.RULES_PATH
    if rules_path.exists():
        before = rules_path.read_text(encoding="utf-8")
        after = _remove_marker_block(before, assets.RULES_BEGIN, assets.RULES_END)
        if after != before:
            if after.strip():
                rules_path.write_text(after, encoding="utf-8")
            else:
                rules_path.unlink()
            actions.append(f"{assets.RULES_PATH} — WikiToolkit permissions removed")

    removed = _uninstall_glossary_hook(root)
    if removed:
        actions.append(removed)

    if not actions:
        actions.append("nothing to remove — integration not installed")
    return actions


def integration_status(root: Path) -> dict[str, Any]:
    """Report whether each Codex integration artifact is installed."""
    root = root.resolve()
    config = load_effective_config(root).config
    agents_path = root / "AGENTS.md"
    codex_config = root / ".codex" / "config.toml"
    rules_path = root / assets.RULES_PATH

    # FEAT-485: count enabled toolkit sections actually present as managed
    # tables inside the current MCP block (0 when the block is absent or
    # a name collided and was omitted at install time).
    toolkit_count = 0
    if codex_config.exists():
        text = codex_config.read_text(encoding="utf-8")
        if assets.MCP_BEGIN in text:
            _, _, rest = text.partition(assets.MCP_BEGIN)
            block = rest.partition(assets.MCP_END)[0]
            toolkit_count = len(re.findall(r"^\[mcp_servers\.parrot-", block, flags=re.MULTILINE))

    from .bookstore import bookstore_status

    return {
        **bookstore_status(root),
        "root": str(root),
        "config": config_path(root).exists(),
        "wiki_built": config.is_built(root),
        "agents_md_section": agents_path.exists() and assets.AGENTS_BEGIN in agents_path.read_text(encoding="utf-8"),
        "skill": (root / assets.SKILL_PATH).exists(),
        "mcp": codex_config.exists() and assets.MCP_BEGIN in codex_config.read_text(encoding="utf-8"),
        "toolkit_count": toolkit_count,
        "permissions": rules_path.exists() and assets.RULES_BEGIN in rules_path.read_text(encoding="utf-8"),
    }
