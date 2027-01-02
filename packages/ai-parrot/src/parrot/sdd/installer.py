"""Deploy the packaged SDD flow (``parrot/sdd/_assets/``) into a repository (FEAT-633 M6, rev 0.2).

Conflict rule (C4, receipt-driven — ``sdd/.sdd-installed.json`` records the SHA-256 of every
byte sequence this installer wrote): absent → write + record; matches the receipt → upgrade;
differs from the receipt → edited; not in the receipt and not byte-identical → foreign;
unrecorded but byte-identical → adopt as current. Every manifest target is a parrot-owned SDD asset,
so by default install overwrites edited and foreign targets (an upgrade replaces them) and
uninstall removes them; ``keep_edits`` restores the conservative rule (skip/keep them + warning).
Seeds (``sdd/config.json`` and manifest entries flagged ``"seed": true``) are written once and
never touched again.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import logging
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from importlib import metadata, resources
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Sequence

from pydantic import BaseModel

from parrot.launcher import managed_launcher_on_path, script_path
from parrot.mcp.portability import project_venv_active
from parrot.sdd.audit import EXTERNAL_TOOL_RE, missing_tools, scan_paths  # TASK-4070

if TYPE_CHECKING:  # pragma: no cover
    from parrot.sdd.config import SddConfig
    from parrot.sdd.conventions.generate import _ProjectionPlan

logger = logging.getLogger(__name__)

SUPPORTED_HOSTS: tuple[str, ...] = ("claude", "codex", "google")
#: C34 — MCP toolkits the SDD flow needs (``sdd-worker`` frontmatter references both servers).
SDD_TOOLKITS: tuple[str, ...] = ("sdd-coder", "bounded-source")
MANIFEST_SCHEMA_VERSION = 1
SETTINGS_PATH = Path(".claude/settings.json")
RECEIPT_PATH = Path("sdd/.sdd-installed.json")  # C4: committed with sdd/; .parrot/ is gitignored (.gitignore:411)
RECEIPT_SCHEMA_VERSION = 1
GITIGNORE_BEGIN = "# >>> parrot sdd (managed) >>>"
GITIGNORE_END = "# <<< parrot sdd (managed) <<<"
GITIGNORE_BLOCK = (
    f"{GITIGNORE_BEGIN}\n"
    "# parrot's local state (ledger index, wiki store), ignored as parrot claude|codex|google install do\n.parrot/\n"
    "# Claude Code per-user settings (personal permissions written by parrot claude install)\n"
    ".claude/settings.local.json\n"
    "# navconfig environment files hold credentials (env/.env, env/<ENV>/.env); env/.env.example stays tracked\n"
    "/.env\nenv/**/.env\n"
    "# navconfig runtime log directory (LOG_DIR at the project root only)\n/logs/\n"
    "# parrot runtime output (OUTPUT_DIR at the project root: generated charts, files)\n/outputs/\n"
    "# Private scratch and local SDD state\n"
    "/artifacts/private/\nsdd/state/*\n!sdd/state/jira-auto/\n!sdd/state/jira-auto-deferred/\n"
    f"{GITIGNORE_END}"
)
_WORKTREE_IGNORE_COMMENT = "# SDD feature worktrees (parrot sdd worktree ensure)"


def worktree_root_scope(root: Path) -> tuple[str, str | None]:
    """Classify ``worktree_root(root)``: ``("inside", rel)``, ``("external", None)`` or ``("repo-root", None)``.

    Canonical paths are compared, so relative ``../`` overrides and symlinks classify like absolute paths.

    Args:
        root: Primary repository root.

    Returns:
        The scope and, for ``"inside"``, the repository-relative POSIX path of the resolved root.
    """
    from parrot.sdd.config import worktree_root

    resolved, repo = worktree_root(root).resolve(), Path(root).resolve()
    if resolved == repo:
        return "repo-root", None
    try:
        rel = resolved.relative_to(repo)
    except ValueError:
        return "external", None
    return "inside", rel.as_posix()


def _gitignore_literal(rel: str) -> str:
    """Escape gitignore metacharacters so ``/<rel>/`` matches only the literal directory.

    Args:
        rel: Repository-relative POSIX path.

    Returns:
        ``rel`` with ``\\``, ``*``, ``?``, ``[``, a leading ``!``/``#`` and trailing spaces backslash-escaped.
    """
    escaped = "".join(f"\\{ch}" if ch in "\\*?[" else ch for ch in rel)
    if escaped[:1] in ("!", "#"):
        escaped = f"\\{escaped}"
    stripped = escaped.rstrip(" ")
    return stripped + "\\ " * (len(escaped) - len(stripped))


def gitignore_block(root: Path) -> str:
    """The managed block for ``root``: the fixed rules plus the resolved in-repository worktree rule.

    Args:
        root: Primary repository root.

    Returns:
        The managed ``.gitignore`` block; an external worktree root gets no worktree rule.

    Raises:
        SddConfigError: the resolved worktree root is the repository itself.
    """
    from parrot.sdd.config import SddConfigError

    scope, rel = worktree_root_scope(root)
    if scope == "repo-root":
        raise SddConfigError("WORKTREE_BASE_PATH resolves to the repository root itself; point it at a subdirectory")
    if scope == "external" or rel is None:
        return GITIGNORE_BLOCK
    rule = f"{_WORKTREE_IGNORE_COMMENT}\n/{_gitignore_literal(rel)}/\n"
    return GITIGNORE_BLOCK.replace(f"{GITIGNORE_BEGIN}\n", f"{GITIGNORE_BEGIN}\n{rule}", 1)


#: rev 0.5 C23 — the shared ledger's union merge (FEAT-694), same marker pair as the .gitignore block.
GITATTRIBUTES_BLOCK = (
    f"{GITIGNORE_BEGIN}\n"
    "# FEAT-694: the shared ledger event log is append-only on every machine; take both sides.\n"
    "sdd/ledger/events.jsonl merge=union\n"
    "sdd/ledger/archive/*.jsonl merge=union\n"
    f"{GITIGNORE_END}"
)
#: rev 0.6 C25 — the guard-hook line as packaged in the Claude ``sdd-coder`` / ``sdd-worker`` agents.
GUARD_HOOK_LINE = "parrot sdd worktree guard --hook || exit 2"
_GUARD_HOOK_SUFFIX = " sdd worktree guard --hook || exit 2"
#: substrings that mark a frontmatter command as the guard hook (C30 spelling, or a legacy/programmatic module path)
_GUARD_MARKERS = ("worktree guard --hook", "worktree_environment")

FileState = Literal["missing", "current", "outdated", "edited", "foreign"]
#: Plan vocabulary (C5). install: write | upgrade | overwrite | skip-current | skip-edited | skip-foreign |
#: seed | skip-seed | gitignore | gitattributes | ledger-hooks | ledger-seed | config-seed | base-branch | dangerous-guard |
#: experience-hooks | experience-namespace | toolkits | procedure-index | generate | skip-generated | skip-empty |
#: skip-too-large | retire-generated | refresh-index. uninstall: remove |
#: keep-edited | keep-foreign | skip-missing | keep-shared | gitignore-remove | gitattributes-remove |
#: keep-gitattributes | ledger-hooks-remove | keep-ledger-hooks | toolkits-remove | receipt-remove.
#: stale: stale-remove | keep-stale | skip-symlink.   [rev 0.5 C23 / D5]
PlanAction = Literal[
    "write",
    "upgrade",
    "overwrite",
    "skip-current",
    "skip-edited",
    "skip-foreign",
    "seed",
    "skip-seed",
    "gitignore",
    "gitattributes",
    "ledger-hooks",
    "ledger-seed",
    "config-seed",
    "base-branch",
    "dangerous-guard",
    "experience-hooks",
    "experience-namespace",
    "dangerous-guard-remove",
    "experience-hooks-remove",
    "agy-permissions",
    "agy-permissions-remove",
    "toolkits",
    "procedure-index",
    "toolkits-remove",
    "remove",
    "keep-edited",
    "keep-foreign",
    "skip-missing",
    "keep-shared",
    "gitignore-remove",
    "gitattributes-remove",
    "keep-gitattributes",
    "ledger-hooks-remove",
    "keep-ledger-hooks",
    "receipt-remove",
    "stale-remove",
    "keep-stale",
    "skip-symlink",
    "generate",
    "skip-generated",
    "skip-empty",
    "skip-too-large",
    "retire-generated",
    "refresh-index",
]


class PlannedAction(BaseModel):
    """One step of an install/uninstall plan; ``str()`` is the ``--dry-run`` line."""

    action: PlanAction
    target: str
    note: str = ""

    def __str__(self) -> str:
        return f"plan: {self.action} {self.target}" + (f" ({self.note})" if self.note else "")


HOOK_WIRING_NOTE = (
    "note: .claude/hooks/sdd-worker-format.sh is installed but not registered — add it to "
    ".claude/settings.json (SubagentStop/Stop) if you want post-run formatting"
)
_LEDGER_HOOK_BEGIN = "# >>> parrot-ledger >>>"
_LEDGER_HOOK_EVENTS = ("pre-commit", "post-merge", "post-checkout", "post-rewrite")


def _assets_root() -> Traversable:
    """Packaged asset tree (works from a wheel; never a repo checkout path)."""
    return resources.files("parrot.sdd") / "_assets"


def load_manifest() -> list[dict[str, Any]]:
    """Return the manifest's ``assets`` list.

    Raises:
        RuntimeError: manifest missing or ``schema_version`` unsupported.
    """
    path = _assets_root() / "manifest.json"
    if not path.is_file():
        raise RuntimeError("parrot/sdd/_assets/manifest.json is missing — broken ai-parrot install")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != MANIFEST_SCHEMA_VERSION:
        raise RuntimeError(f"unsupported SDD asset manifest schema_version {data.get('schema_version')!r}")
    return list(data["assets"])


def _validate_hosts(hosts: Sequence[str]) -> tuple[str, ...]:
    """Normalise ``hosts`` (dedupe, keep order) and reject unknown names with ``ValueError``."""
    unknown = sorted(set(hosts) - set(SUPPORTED_HOSTS))
    if unknown or not hosts:
        raise ValueError(f"unknown/empty SDD host(s) {unknown or list(hosts)}; choose from {SUPPORTED_HOSTS}")
    return tuple(dict.fromkeys(hosts))


def _selected(entries: list[dict[str, Any]], hosts: Sequence[str]) -> list[dict[str, Any]]:
    """Assets whose ``hosts`` intersect ``hosts``."""
    wanted = set(hosts)
    return [e for e in entries if wanted & set(e["hosts"])]


def _upsert_marker_block(text: str, block: str, begin: str, end: str) -> str:
    """Own copy of claude_code/installer.py::_upsert_marker_block (keys on BEGIN; repairs a missing END)."""
    block = block.rstrip("\n")
    if begin in text:
        head, _, rest = text.partition(begin)
        tail = rest.partition(end)[2] if end in rest else "\n"
        return f"{head}{block}{tail}"
    if text and not text.endswith("\n"):
        text += "\n"
    separator = "\n" if text else ""
    return f"{text}{separator}{block}\n"


def _remove_marker_block(text: str, begin: str, end: str) -> str:
    """Own copy of claude_code/installer.py::_remove_marker_block."""
    if begin not in text:
        return text
    head, _, rest = text.partition(begin)
    tail = rest.partition(end)[2] if end in rest else ""
    head = head.rstrip(" \t").rstrip("\n")
    if not head and not tail.strip():
        return ""
    return head + ("\n" + tail.lstrip("\n") if tail.strip() else "\n")


def _extract_block(text: str, begin: str, end: str) -> str | None:
    """Return the marker-delimited block (markers included) found in ``text``, or None."""
    if begin not in text:
        return None
    start = text.index(begin)
    stop = text.find(end, start)
    if stop == -1:
        return text[start:]
    return text[start : stop + len(end)]


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _empty_receipt() -> dict[str, Any]:
    return {
        "schema_version": RECEIPT_SCHEMA_VERSION,
        "version": None,
        "files": {},
        "blocks": {},
        "ledger_hooks": [],
        "generated": {},
        "packs": {},
    }


def load_receipt(root: Path) -> dict[str, Any]:
    """Return ``<root>/sdd/.sdd-installed.json`` or an empty receipt when absent.

    Shape: ``{"schema_version": 1, "version": "<ai-parrot that wrote it>" | None, "files": {target: sha256},
    "blocks": {".gitattributes": sha256}, "ledger_hooks": [event, ...], "generated": {target: sha256},
    "packs": {name: metadata}}`` — missing ``blocks`` / ``ledger_hooks`` / ``generated`` / ``packs`` keys default to
    ``{}`` / ``[]`` / ``{}`` / ``{}``; a non-mapping ``generated`` or ``packs`` value also becomes ``{}``. An unreadable or wrong-schema receipt is treated as empty and logged at
    WARNING (never raises).
    """
    path = root / RECEIPT_PATH
    if not path.is_file():
        return _empty_receipt()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("sdd: unreadable receipt %s (%s); treating as empty", path, exc)
        return _empty_receipt()
    if not isinstance(data, dict) or data.get("schema_version") != RECEIPT_SCHEMA_VERSION:
        logger.warning("sdd: receipt %s has an unsupported schema; treating as empty", path)
        return _empty_receipt()
    files = data.get("files")
    blocks = data.get("blocks")
    hooks = data.get("ledger_hooks")
    receipt: dict[str, Any] = {
        "schema_version": RECEIPT_SCHEMA_VERSION,
        "version": data.get("version"),
        "files": dict(files) if isinstance(files, dict) else {},
        "blocks": dict(blocks) if isinstance(blocks, dict) else {},
        "ledger_hooks": list(hooks) if isinstance(hooks, list) else [],
    }
    settings_hooks = data.get("settings_hooks")
    if isinstance(settings_hooks, list):
        receipt["settings_hooks"] = [h for h in settings_hooks if isinstance(h, str)]  # C32
    if isinstance(data.get("base_branch_created"), str):
        receipt["base_branch_created"] = data["base_branch_created"]  # C31, status only
    toolkits = data.get("toolkits")
    if isinstance(toolkits, list):
        receipt["toolkits"] = [t for t in toolkits if isinstance(t, str)]  # C34
    for key in ("generated", "packs"):
        value = data.get(key)
        receipt[key] = dict(value) if isinstance(value, dict) else {}
    return receipt


def _package_version() -> str:
    try:
        return metadata.version("ai-parrot")
    except metadata.PackageNotFoundError:  # pragma: no cover — running from a bare source tree
        return "0+unknown"


def _save_receipt(root: Path, receipt: dict[str, Any]) -> None:
    """Write the receipt once (sorted keys, indent 2, trailing newline), stamped with the running ai-parrot version."""
    receipt["schema_version"] = RECEIPT_SCHEMA_VERSION
    receipt["version"] = _package_version()
    path = root / RECEIPT_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------
# C25 — guard-hook rendering
# --------------------------------------------------------------------------


def _under(path: Path, base: Path) -> bool:
    """True when ``path`` is ``base`` or lives below it (lexically)."""
    return path == base or base in path.parents


def guard_hook_command(*, portable: bool | None, root: Path | None = None) -> tuple[str, Literal["bare", "baked"]]:
    """Return the guard-hook command to render and its form (rev 0.6 C25).

    ``bare`` when ``portable`` is true or when it is unspecified and either ``parrot`` on PATH resolves under the
    managed launcher home or the running interpreter's venv lives inside ``root`` (a repo-only install);
    otherwise ``baked``: the absolute path of this interpreter's venv ``parrot`` script.
    An explicit false value always selects the baked form.
    """
    if portable is True:
        return GUARD_HOOK_LINE, "bare"
    if portable is None and (managed_launcher_on_path() or project_venv_active(root)):
        return GUARD_HOOK_LINE, "bare"
    baked = shlex.quote(script_path(Path(sys.prefix), "parrot").as_posix())
    return baked + _GUARD_HOOK_SUFFIX, "baked"


#: rev 0.11 C32 — the dangerous-actions guard command (one executable plus arguments: no shell operators, so the
#: same line runs under cmd, PowerShell and bash).
DANGEROUS_HOOK_LINE = "parrot sdd hooks dangerous-actions --hook"
_DANGEROUS_SUFFIX = " sdd hooks dangerous-actions --hook"
_DANGEROUS_MATCHER = "Bash|Edit|Write|MultiEdit"
_EXPERIENCE_EVENTS = (("PostToolUse", "post"), ("PostToolUseFailure", "post-failure"))
_EXPERIENCE_RECEIPT_NAME = "experience"


def dangerous_hook_command(*, portable: bool | None, root: Path | None = None) -> tuple[str, Literal["bare", "baked"]]:
    """Return the dangerous-actions guard command and its form; same bare/baked rule as :func:`guard_hook_command`."""
    guard, form = guard_hook_command(portable=portable, root=root)
    if form == "bare":
        return DANGEROUS_HOOK_LINE, "bare"
    return guard.removesuffix(_GUARD_HOOK_SUFFIX) + _DANGEROUS_SUFFIX, "baked"


#: HOTFIX-worker-coder-fallback-gate-3 — the coder fallback gate (PreToolUse) and engine mark (PostToolUse) lines.
CODER_GATE_HOOK_LINE = (
    'parrot sdd hooks coder-gate --hook || [ "${PARROT_SDD_CODER_PREFLIGHT:-}" != reachable ] || exit 2'
)
_CODER_GATE_SUFFIX = ' sdd hooks coder-gate --hook || [ "${PARROT_SDD_CODER_PREFLIGHT:-}" != reachable ] || exit 2'
CODER_MARK_HOOK_LINE = "parrot sdd hooks coder-mark --hook || true"
_CODER_MARK_SUFFIX = " sdd hooks coder-mark --hook || true"


def coder_gate_hook_commands(guard: str) -> tuple[str, str]:
    """Return the (gate, mark) hook commands for ``guard``: bare lines, or the baked guard's executable plus suffix."""
    if guard == GUARD_HOOK_LINE or not guard.endswith(_GUARD_HOOK_SUFFIX):
        return CODER_GATE_HOOK_LINE, CODER_MARK_HOOK_LINE
    base = guard.removesuffix(_GUARD_HOOK_SUFFIX)
    return base + _CODER_GATE_SUFFIX, base + _CODER_MARK_SUFFIX


def _is_dangerous_command(command: object) -> bool:
    return isinstance(command, str) and command.rstrip().endswith(_DANGEROUS_SUFFIX.strip())


def _pre_tool_use(settings: dict[str, Any], path: Path, *, create: bool) -> list[Any] | None:
    hooks = settings.get("hooks")
    if hooks is None:
        if not create:
            return None
        hooks = settings["hooks"] = {}
    if not isinstance(hooks, dict):
        raise RuntimeError(f"{path}: 'hooks' is not a JSON object")
    pre = hooks.get("PreToolUse")
    if pre is None:
        if not create:
            return None
        pre = hooks["PreToolUse"] = []
    if not isinstance(pre, list):
        raise RuntimeError(f"{path}: 'hooks.PreToolUse' is not a list")
    return pre


def _install_dangerous_guard(root: Path, receipt: dict[str, Any], *, portable: bool | None) -> list[str]:
    """C32: merge one dangerous-actions PreToolUse entry into ``.claude/settings.json`` (foreign entries untouched)."""
    from parrot.knowledge.wiki.claude_code.installer import _load_settings, _write_settings  # lazy, as for ledger hooks

    path = root / SETTINGS_PATH
    settings = _load_settings(path) or {}
    pre = _pre_tool_use(settings, path, create=True)
    assert pre is not None
    for entry in pre:
        for hook in entry.get("hooks", []) if isinstance(entry, dict) else []:
            command = hook.get("command") if isinstance(hook, dict) else None
            if isinstance(command, str) and "dangerous-actions-blocker" in command:
                return [
                    f"note: {SETTINGS_PATH} — a dangerous-actions-blocker hook is already registered; guard skipped"
                ]
    command, form = dangerous_hook_command(portable=portable, root=root)
    ours = [
        hook
        for entry in pre
        if isinstance(entry, dict)
        for hook in entry.get("hooks", [])
        if isinstance(hook, dict) and _is_dangerous_command(hook.get("command"))
    ]
    if ours:
        if all(h.get("command") == command for h in ours):
            result = f"{SETTINGS_PATH} — dangerous-actions guard already registered"
        else:
            for hook in ours:
                hook["command"] = command
            _write_settings(path, settings)
            result = f"{SETTINGS_PATH} — dangerous-actions guard updated ({form})"
    else:
        pre.append({"matcher": _DANGEROUS_MATCHER, "hooks": [{"type": "command", "command": command, "timeout": 10}]})
        _write_settings(path, settings)
        result = f"{SETTINGS_PATH} — dangerous-actions guard registered ({form})"
    recorded = receipt.setdefault("settings_hooks", [])
    if "dangerous-actions" not in recorded:
        recorded.append("dangerous-actions")
    return [result]


def _experience_event(command: object) -> str | None:
    """Return the Claude experience event from a managed or legacy command."""
    if not isinstance(command, str):
        return None
    try:
        tokens = shlex.split(command)
    except ValueError:
        return None
    for index in range(len(tokens) - 5):
        if tokens[index : index + 3] != ["sdd", "experience", "hook"]:
            continue
        if tokens[index + 3 : index + 5] != ["--host", "claude"] or index + 5 >= len(tokens):
            continue
        if tokens[index + 5] in {event for _name, event in _EXPERIENCE_EVENTS}:
            return tokens[index + 5]
        if tokens[index + 5] == "--event" and index + 6 < len(tokens):
            event = tokens[index + 6]
            if event in {event_name for _name, event_name in _EXPERIENCE_EVENTS}:
                return event
    return None


def _experience_command(event: str) -> str:
    """Return the portable installer command for one Claude experience event."""
    return f"parrot sdd experience hook --host claude --event {event}"


def _experience_entry(event: str) -> dict[str, Any]:
    """Return the managed Claude settings entry for one experience event."""
    return {
        "matcher": "Bash",
        "hooks": [{"type": "command", "command": _experience_command(event), "timeout": 5}],
    }


def _install_experience_hooks(root: Path, receipt: dict[str, Any], *, portable: bool | None) -> list[str]:
    """Idempotently install portable Claude PostToolUse/PostToolUseFailure hooks."""
    del portable  # Installed settings are always portable; launch-time settings use the isolated interpreter.
    from parrot.knowledge.wiki.claude_code.installer import _load_settings, _write_settings

    path = root / SETTINGS_PATH
    settings = _load_settings(path) or {}
    hooks = settings.get("hooks")
    if hooks is None:
        hooks = settings["hooks"] = {}
    if not isinstance(hooks, dict):
        raise RuntimeError(f"{path}: 'hooks' is not a JSON object")

    changed = False
    statuses: list[str] = []
    for hook_name, event in _EXPERIENCE_EVENTS:
        groups = hooks.get(hook_name)
        if groups is None:
            groups = hooks[hook_name] = []
        if not isinstance(groups, list):
            raise RuntimeError(f"{path}: 'hooks.{hook_name}' is not a list")

        matches = [
            entry
            for entry in groups
            if isinstance(entry, dict)
            and any(
                _experience_event(hook.get("command")) == event
                for hook in entry.get("hooks", [])
                if isinstance(hook, dict)
            )
        ]
        expected = _experience_entry(event)
        if not matches:
            groups.append(expected)
            changed = True
            statuses.append("registered")
            continue

        primary = matches[0]
        foreign_hooks = [
            hook
            for hook in primary.get("hooks", [])
            if isinstance(hook, dict) and _experience_event(hook.get("command")) != event
        ]
        normalized_hooks = [*foreign_hooks, *expected["hooks"]]
        if primary.get("matcher") != expected["matcher"] or primary.get("hooks") != normalized_hooks:
            primary["matcher"] = expected["matcher"]
            primary["hooks"] = normalized_hooks
            changed = True

        for duplicate in matches[1:]:
            kept = [
                hook
                for hook in duplicate.get("hooks", [])
                if isinstance(hook, dict) and _experience_event(hook.get("command")) != event
            ]
            if kept:
                if duplicate.get("hooks") != kept:
                    duplicate["hooks"] = kept
                    changed = True
            else:
                groups.remove(duplicate)
                changed = True
        statuses.append("updated" if changed else "already registered")

    if changed:
        _write_settings(path, settings)
    receipt.setdefault("settings_hooks", [])
    if _EXPERIENCE_RECEIPT_NAME not in receipt["settings_hooks"]:
        receipt["settings_hooks"].append(_EXPERIENCE_RECEIPT_NAME)
    if "updated" in statuses:
        result = "updated"
    elif "registered" in statuses:
        result = "registered"
    else:
        result = "already registered"
    return [f"{SETTINGS_PATH} — Claude experience hooks {result}"]


def _remove_experience_hooks(root: Path, receipt: dict[str, Any]) -> list[str]:
    """Remove only the managed Claude experience hook commands from settings."""
    from parrot.knowledge.wiki.claude_code.installer import _load_settings, _write_settings

    path = root / SETTINGS_PATH
    settings = _load_settings(path)
    receipt["settings_hooks"] = [hook for hook in receipt.get("settings_hooks", []) if hook != _EXPERIENCE_RECEIPT_NAME]
    if settings is None:
        return []
    hooks = settings.get("hooks")
    if not isinstance(hooks, dict):
        return []
    changed = False
    for hook_name, event in _EXPERIENCE_EVENTS:
        groups = hooks.get(hook_name)
        if not isinstance(groups, list):
            continue
        kept_groups: list[Any] = []
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                kept_groups.append(group)
                continue
            kept_hooks = [
                hook
                for hook in group["hooks"]
                if not isinstance(hook, dict) or _experience_event(hook.get("command")) != event
            ]
            if len(kept_hooks) != len(group["hooks"]):
                changed = True
                if kept_hooks:
                    group["hooks"] = kept_hooks
                    kept_groups.append(group)
            else:
                kept_groups.append(group)
        if kept_groups != groups:
            hooks[hook_name] = kept_groups
        if not hooks[hook_name]:
            hooks.pop(hook_name)
            changed = True
    if not hooks:
        settings.pop("hooks", None)
    if changed:
        _write_settings(path, settings)
        return [f"{SETTINGS_PATH} — Claude experience hooks removed"]
    return []


def _remove_dangerous_guard(root: Path, receipt: dict[str, Any]) -> list[str]:
    """C32: remove only our entry (matched by its command suffix) from ``.claude/settings.json``."""
    from parrot.knowledge.wiki.claude_code.installer import _load_settings, _write_settings

    path = root / SETTINGS_PATH
    receipt["settings_hooks"] = [h for h in receipt.get("settings_hooks", []) if h != "dangerous-actions"]
    settings = _load_settings(path)
    if settings is None:
        return []
    pre = _pre_tool_use(settings, path, create=False)
    if pre is None:
        return []
    changed = False
    kept: list[Any] = []
    for entry in pre:
        if isinstance(entry, dict) and isinstance(entry.get("hooks"), list):
            remaining = [
                h for h in entry["hooks"] if not (isinstance(h, dict) and _is_dangerous_command(h.get("command")))
            ]
            if len(remaining) != len(entry["hooks"]):
                changed = True
                if not remaining:
                    continue
                entry["hooks"] = remaining
        kept.append(entry)
    if not changed:
        return []
    pre[:] = kept
    if not pre:
        settings["hooks"].pop("PreToolUse", None)
        if not settings["hooks"]:
            settings.pop("hooks")
    _write_settings(path, settings)
    return [f"{SETTINGS_PATH} — dangerous-actions guard removed"]


def _dangerous_guard_report(root: Path) -> dict[str, Any]:
    """C32 status: ``{"form": "bare" | "baked" | None, "command": str | None}`` from ``.claude/settings.json``."""
    try:
        from parrot.knowledge.wiki.claude_code.installer import _load_settings

        settings = _load_settings(root / SETTINGS_PATH) or {}
        pre = _pre_tool_use(settings, root / SETTINGS_PATH, create=False) or []
    except (RuntimeError, ImportError):
        return {"form": None, "command": None}
    for entry in pre:
        for hook in entry.get("hooks", []) if isinstance(entry, dict) else []:
            command = hook.get("command") if isinstance(hook, dict) else None
            if _is_dangerous_command(command):
                return {"form": "bare" if command == DANGEROUS_HOOK_LINE else "baked", "command": command}
    return {"form": None, "command": None}


# --------------------------------------------------------------------------
# brief agy-permission-hook — Antigravity (agy) permission hook and rules (google host)
# --------------------------------------------------------------------------

#: The agy PreToolUse hook command (bare form) and the named hook that owns it in ``.agents/hooks.json``.
AGY_HOOK_LINE = "parrot sdd hooks agy-permissions --hook"
_AGY_SUFFIX = " sdd hooks agy-permissions --hook"
AGY_HOOKS_PATH = Path(".agents/hooks.json")
AGY_HOOK_NAME = "parrot-sdd-permissions"
_AGY_MATCHER = "run_command|write_file|edit_file"
_AGY_LEGACY_MATCHER = "run_command"
#: ai-parrot's own tracked hook runs this repository launcher (fails to force_ask); install keeps that form
_AGY_LAUNCHER = "scripts/sdd/agy_hook.sh"
#: agy settings files relative to the home directory: the official install, then the snap build.
_AGY_SETTINGS = (
    Path(".gemini/antigravity-cli/settings.json"),
    Path("snap/antigravity-cli/common/.gemini/antigravity-cli/settings.json"),
)


def agy_hook_command(*, portable: bool | None, root: Path | None = None) -> tuple[str, Literal["bare", "baked"]]:
    """Return the agy hook command and its form; same bare/baked rule as :func:`guard_hook_command`."""
    guard, form = guard_hook_command(portable=portable, root=root)
    if form == "bare":
        return AGY_HOOK_LINE, "bare"
    return guard.removesuffix(_GUARD_HOOK_SUFFIX) + _AGY_SUFFIX, "baked"


#: machine-local record kept next to each agy ``settings.json``: the rules parrot added there and the
#: repositories that rely on them (never committed, so it is right for this user and this machine only)
AGY_OWNERSHIP_NAME = "parrot-sdd-rules.json"


def _agy_candidates() -> list[Path]:
    return [Path.home() / relative for relative in _AGY_SETTINGS]


def agy_settings_paths() -> list[Path]:
    """The user's agy ``settings.json`` files: every one that exists, else every one whose agy directory exists.

    agy auto-approves a command only through ``permissions.allow`` rules in these files (a hook cannot), so
    the managed SDD rules have to live here rather than in the repository. An empty list means agy has not
    run for this user yet; nothing is created then.
    """
    candidates = _agy_candidates()
    existing = [path for path in candidates if path.is_file()]
    return existing or [path for path in candidates if path.parent.is_dir()]


def _ownership_path(settings_path: Path) -> Path:
    return settings_path.with_name(AGY_OWNERSHIP_NAME)


def _repo_id(root: Path) -> str:
    return str(root.resolve())


def _display_home(path: Path) -> str:
    try:
        return "~/" + path.relative_to(Path.home()).as_posix()
    except ValueError:
        return str(path)


def _read_json_object(path: Path) -> dict[str, Any] | None:
    """``{}`` for a missing file, the object for a valid one, ``None`` for anything else (never clobbered)."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_json_object(path: Path, data: dict[str, Any]) -> None:
    """Write atomically, keeping non-ASCII text and the file's permission bits.

    The temporary file is created with ``mkstemp`` (random name, ``O_EXCL``), so a pre-planted symlink can
    neither redirect the write nor be moved onto ``path``.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".parrot-tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        if path.is_file():
            os.chmod(tmp_name, path.stat().st_mode & 0o777)
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _agy_hook_entry(command: str) -> dict[str, Any]:
    """Managed PreToolUse entry for the agy permission hook (matcher _AGY_MATCHER)."""
    return {
        "PreToolUse": [{"matcher": _AGY_MATCHER, "hooks": [{"type": "command", "command": command, "timeout": 10}]}]
    }


def _agy_allow_list(settings: dict[str, Any]) -> list[Any] | None:
    """``permissions.allow`` of an agy settings object; ``[]`` when absent, ``None`` when malformed."""
    permissions = settings.get("permissions", {})
    if not isinstance(permissions, dict):
        return None
    allow = permissions.get("allow", [])
    return allow if isinstance(allow, list) else None


def _ownership(path: Path) -> dict[str, list[str]] | None:
    """The ownership record ``{"rules": [...], "repos": [...]}`` (empty when absent); None when malformed."""
    data = _read_json_object(path)
    if data is None:
        return None
    rules, repos = data.get("rules", []), data.get("repos", [])
    if not isinstance(rules, list) or not isinstance(repos, list):
        return None
    return {"rules": [r for r in rules if isinstance(r, str)], "repos": [r for r in repos if isinstance(r, str)]}


def _agy_owned_by(root: Path) -> bool:
    """Whether any agy ownership record lists this repository."""
    repo = _repo_id(root)
    for settings_path in _agy_candidates():
        owners = _ownership(_ownership_path(settings_path)) if _ownership_path(settings_path).is_file() else None
        if owners and repo in owners["repos"]:
            return True
    return False


def _hooks_file_inside(root: Path, path: Path) -> bool:
    return not path.is_symlink() and _under(Path(os.path.realpath(path)), Path(os.path.realpath(root)))


def _widen_legacy_matcher(path: Path, data: dict[str, Any]) -> None:
    """Widen our named hook's first legacy ``run_command`` group to ``_AGY_MATCHER`` in place and write the file.

    Only the matcher changes; the group's command and timeout are kept.
    """
    for group in data[AGY_HOOK_NAME]["PreToolUse"]:
        if isinstance(group, dict) and group.get("matcher") == _AGY_LEGACY_MATCHER:
            group["matcher"] = _AGY_MATCHER
            break
    _write_json_object(path, data)


#: Named agy hook owning the experience-memory capture (PostToolUse + PostInvocation); there is no pre hook.
AGY_EXPERIENCE_HOOK_NAME = "parrot-sdd-experience"
_AGY_EXPERIENCE_POST = "parrot sdd experience hook --host agy --event post"
_AGY_EXPERIENCE_POST_INVOCATION = "parrot sdd experience hook --host agy --event post-invocation"


def _agy_experience_entry() -> dict[str, Any]:
    """Fixed agy experience group: grouped PostToolUse (run_command) and a FLAT PostInvocation command list."""
    return {
        "PostToolUse": [
            {
                "matcher": "run_command",
                "hooks": [{"type": "command", "command": _AGY_EXPERIENCE_POST, "timeout": 5}],
            }
        ],
        "PostInvocation": [{"type": "command", "command": _AGY_EXPERIENCE_POST_INVOCATION, "timeout": 5}],
    }


def _install_agy_experience(root: Path) -> list[str]:
    """Idempotently merge the fixed experience group into ``.agents/hooks.json``; other groups stay untouched."""
    path = root / AGY_HOOKS_PATH
    if not _hooks_file_inside(root, path):
        return []
    data = _read_json_object(path)
    if data is None:
        return []
    expected = _agy_experience_entry()
    previous = data.get(AGY_EXPERIENCE_HOOK_NAME)
    if previous == expected:
        return [f"{AGY_HOOKS_PATH} — agy experience hooks already registered"]
    data[AGY_EXPERIENCE_HOOK_NAME] = expected
    _write_json_object(path, data)
    verb = "updated" if previous is not None else "registered"
    return [f"{AGY_HOOKS_PATH} — agy experience hooks {verb}"]


def _install_agy_hook(root: Path, receipt: dict[str, Any], *, portable: bool | None) -> tuple[bool, list[str]]:
    """Write the named agy hooks into ``.agents/hooks.json``, keeping every other named hook.

    The permission group is handled first and unchanged; the experience group is merged only once the file is
    known to be a usable repository-local JSON object.

    Returns:
        Whether the permission hook is registered afterwards, and the action lines.
    """
    registered, lines = _install_agy_permission_hook(root, receipt, portable=portable)
    return registered, [*lines, *_install_agy_experience(root)]


def _install_agy_permission_hook(
    root: Path, receipt: dict[str, Any], *, portable: bool | None
) -> tuple[bool, list[str]]:
    """Write the named agy permission hook into ``.agents/hooks.json``, keeping every other named hook."""
    path = root / AGY_HOOKS_PATH
    if not _hooks_file_inside(root, path):
        return False, [f"warning: {AGY_HOOKS_PATH} — resolves outside the repository (symlink); agy hook skipped"]
    data = _read_json_object(path)
    if data is None:
        return False, [f"warning: {AGY_HOOKS_PATH} — not a JSON object; agy hook skipped (fix the file and re-run)"]
    command, form = agy_hook_command(portable=portable, root=root)
    entry = _agy_hook_entry(command)
    previous = data.get(AGY_HOOK_NAME)
    owned = "agy-permissions" in receipt.get("settings_hooks", [])
    recorded = receipt.setdefault("settings_hooks", [])
    if "agy-permissions" not in recorded:
        recorded.append("agy-permissions")
    if previous == entry:
        return True, [f"{AGY_HOOKS_PATH} — agy permission hook already registered"]
    active = _agy_active_hook(data)
    matcher = _agy_hook_matcher(data)
    widened = f"{AGY_HOOKS_PATH} — agy permission hook matcher widened to {_AGY_MATCHER}"
    if active is not None and _AGY_LAUNCHER in active:
        if matcher == _AGY_LEGACY_MATCHER and owned:
            _widen_legacy_matcher(path, data)
            return True, [f"{widened} (repository launcher kept)"]
        return True, [f"{AGY_HOOKS_PATH} — agy permission hook already registered (repository launcher kept)"]
    if matcher == _AGY_LEGACY_MATCHER:
        if owned:
            _widen_legacy_matcher(path, data)
            return True, [widened]
        return True, [
            f"note: {AGY_HOOKS_PATH} — stale matcher 'run_command' (not owned by this install); widen it by hand"
        ]
    if matcher is not None and matcher != _AGY_MATCHER:
        return True, [f"warning: {AGY_HOOKS_PATH} — user-edited matcher '{matcher}'; keeping it"]
    data[AGY_HOOK_NAME] = entry
    _write_json_object(path, data)
    verb = "updated" if previous is not None else "registered"
    return True, [f"{AGY_HOOKS_PATH} — agy permission hook {verb} ({form})"]


def _install_agy_rules(root: Path) -> list[str]:
    """Append the missing managed rules to every agy settings file and record ownership next to it.

    The ownership record is written first, so a failed settings write never leaves an unowned rule behind; a
    rule the user already had is never recorded, so uninstall never removes it.
    """
    from parrot.sdd.scripts.agy_permissions import SDD_ALLOW_RULES  # lazy: only for the google host

    paths = agy_settings_paths()
    if not paths:
        return [
            "note: agy settings not found (run agy once, then re-run `parrot sdd install --host google`); "
            "agy rules skipped"
        ]
    repo = _repo_id(root)
    lines: list[str] = []
    for path in paths:
        shown = _display_home(path)
        settings = _read_json_object(path)
        allow = _agy_allow_list(settings) if settings is not None else None
        owner_path = _ownership_path(path)
        owners = _ownership(owner_path)
        if settings is None or allow is None or owners is None:
            lines.append(f"warning: {shown} — not a valid agy settings or ownership file; agy rules skipped")
            continue
        missing = [rule for rule in SDD_ALLOW_RULES if rule not in allow]
        owners["rules"] = sorted(set(owners["rules"]) | set(missing))
        if repo not in owners["repos"]:
            owners["repos"].append(repo)
        _write_json_object(owner_path, owners)
        if missing:
            settings.setdefault("permissions", {})["allow"] = [*allow, *missing]
            _write_json_object(path, settings)
            lines.append(f"{shown} — {len(missing)} agy rule(s) added")
        else:
            lines.append(f"{shown} — agy rules present")
    return lines


def _install_agy_permissions(root: Path, receipt: dict[str, Any], *, portable: bool | None) -> list[str]:
    """Brief agy-permission-hook: register the agy hook in the repository and the rules in the user's settings.

    The rules are broad by design and safe only together with the narrowing hook, so they are skipped when the
    hook could not be registered.
    """
    registered, lines = _install_agy_hook(root, receipt, portable=portable)
    if not registered:
        return [*lines, "warning: agy rules skipped — they are installed only together with the agy permission hook"]
    return [*lines, *_install_agy_rules(root)]


def _remove_agy_rules(root: Path) -> list[str]:
    """Release this repository's claim on the managed rules; remove them once no repository uses them."""
    repo = _repo_id(root)
    lines: list[str] = []
    for path in _agy_candidates():
        owner_path = _ownership_path(path)
        if not owner_path.is_file():
            continue
        shown = _display_home(path)
        owners = _ownership(owner_path)
        if owners is None:
            lines.append(f"warning: {_display_home(owner_path)} — not a valid ownership file; agy rules kept")
            continue
        if repo not in owners["repos"]:
            continue
        remaining = [r for r in owners["repos"] if r != repo]
        if remaining:
            owners["repos"] = remaining
            _write_json_object(owner_path, owners)
            lines.append(f"{shown} — agy rules kept (still used by {len(remaining)} other repository/ies)")
            continue
        settings = _read_json_object(path)
        allow = _agy_allow_list(settings) if settings is not None else None
        if settings is None or allow is None:
            lines.append(f"warning: {shown} — not a valid agy settings object; agy rules kept")
            continue
        owned = set(owners["rules"])
        kept = [rule for rule in allow if rule not in owned]
        if len(kept) != len(allow):
            permissions = settings["permissions"]
            if kept:
                permissions["allow"] = kept
            else:
                permissions.pop("allow")
                if not permissions:
                    settings.pop("permissions")
            _write_json_object(path, settings)
        owner_path.unlink()
        lines.append(f"{shown} — {len(allow) - len(kept)} agy rule(s) removed")
    return lines


def _remove_agy_permissions(root: Path, receipt: dict[str, Any]) -> list[str]:
    """Drop the named agy hook and this repository's claim on the managed rules.

    The receipt marker is cleared only once the hook is really gone, so a failed removal can be retried.
    """
    lines: list[str] = []
    path = root / AGY_HOOKS_PATH
    cleared = True
    if path.exists() or path.is_symlink():
        data = _read_json_object(path) if _hooks_file_inside(root, path) else None
        if data is None:
            cleared = False
            lines.append(f"warning: {AGY_HOOKS_PATH} — not a JSON object or outside the repository; agy hook kept")
        elif AGY_HOOK_NAME in data or AGY_EXPERIENCE_HOOK_NAME in data:
            data.pop(AGY_HOOK_NAME, None)
            data.pop(AGY_EXPERIENCE_HOOK_NAME, None)
            if data:
                _write_json_object(path, data)
            else:
                path.unlink()
                _prune_empty_parents(root, path)
            lines.append(f"{AGY_HOOKS_PATH} — agy permission hook removed")
    if cleared:
        receipt["settings_hooks"] = [h for h in receipt.get("settings_hooks", []) if h != "agy-permissions"]
    return [*lines, *_remove_agy_rules(root)]


def _agy_active_hook(data: dict[str, Any]) -> str | None:
    """The command of our named hook when it is wired as an active PreToolUse command hook."""
    entry = data.get(AGY_HOOK_NAME)
    groups = entry.get("PreToolUse") if isinstance(entry, dict) and entry.get("enabled", True) is not False else None
    for group in groups if isinstance(groups, list) else []:
        if not isinstance(group, dict) or group.get("matcher") not in (_AGY_LEGACY_MATCHER, _AGY_MATCHER):
            continue
        for hook in group.get("hooks", []) if isinstance(group.get("hooks"), list) else []:
            if not isinstance(hook, dict) or hook.get("type", "command") != "command":
                continue
            command = hook.get("command")
            if isinstance(command, str) and (
                command.rstrip().endswith(_AGY_SUFFIX.strip()) or _AGY_LAUNCHER in command
            ):
                return command
    return None


def _agy_hook_matcher(data: dict[str, Any]) -> str | None:
    """The matcher of the group holding our command (any matcher value), else None."""
    entry = data.get(AGY_HOOK_NAME)
    groups = entry.get("PreToolUse") if isinstance(entry, dict) and entry.get("enabled", True) is not False else None
    for group in groups if isinstance(groups, list) else []:
        if not isinstance(group, dict):
            continue
        for hook in group.get("hooks", []) if isinstance(group.get("hooks"), list) else []:
            if not isinstance(hook, dict) or hook.get("type", "command") != "command":
                continue
            command = hook.get("command")
            if isinstance(command, str) and (
                command.rstrip().endswith(_AGY_SUFFIX.strip()) or _AGY_LAUNCHER in command
            ):
                return group.get("matcher")
    return None


def _agy_permissions_report(root: Path) -> dict[str, Any]:
    """Status: the active hook's form/command and, per agy settings file, how many managed rules are missing."""
    from parrot.sdd.scripts.agy_permissions import SDD_ALLOW_RULES

    hooks_data = _read_json_object(root / AGY_HOOKS_PATH) or {}
    command = _agy_active_hook(hooks_data)
    matcher = _agy_hook_matcher(hooks_data) if command is not None else None
    settings: list[dict[str, Any]] = []
    for path in agy_settings_paths():
        allow = _agy_allow_list(_read_json_object(path) or {}) or []
        settings.append({"path": str(path), "missing_rules": sum(rule not in allow for rule in SDD_ALLOW_RULES)})
    form = None
    if command is not None:
        form = "launcher" if _AGY_LAUNCHER in command else ("bare" if command == AGY_HOOK_LINE else "baked")
    return {
        "form": form,
        "command": command,
        "matcher": matcher,
        "stale": matcher is not None and matcher != _AGY_MATCHER,
        "settings": settings,
        "missing_rules": max((s["missing_rules"] for s in settings), default=len(SDD_ALLOW_RULES)),
    }


def _rendered_payload(entry: dict[str, Any], hook: str) -> bytes:
    """Packaged bytes of ``entry`` with the guard-hook line replaced by ``hook`` (YAML single-quote escaped)."""
    payload = (_assets_root() / entry["source"]).read_bytes()
    marker = GUARD_HOOK_LINE.encode("utf-8")
    if marker not in payload or hook == GUARD_HOOK_LINE:
        return payload
    rendered = payload.replace(marker, hook.replace("'", "''").encode("utf-8"))
    gate, mark = coder_gate_hook_commands(hook)
    for bare, baked in ((CODER_GATE_HOOK_LINE, gate), (CODER_MARK_HOOK_LINE, mark)):
        rendered = rendered.replace(bare.encode("utf-8"), baked.replace("'", "''").encode("utf-8"))
    return rendered


def classify_entry(
    root: Path, entry: dict[str, Any], receipt: dict[str, Any], hook: str = GUARD_HOOK_LINE
) -> FileState:
    """C4 state of one manifest target.

    missing → not on disk; foreign → on disk, not in the receipt, not byte-identical to the
    packaged copy; edited → on disk, in the receipt, SHA differs from the record; current → SHA
    equals the record (or unrecorded but byte-identical to the packaged copy — adopted) AND equals
    the packaged copy; outdated → SHA equals the record but the packaged copy changed. The packaged copy
    is the one rendered with ``hook`` (C25).
    """
    target = root / entry["target"]
    if not target.is_file():
        return "missing"
    on_disk = _sha256(target.read_bytes())
    packaged = _sha256(_rendered_payload(entry, hook))
    recorded = receipt["files"].get(entry["target"])
    if recorded is None:
        return "current" if on_disk == packaged else "foreign"
    if on_disk != recorded:
        return "edited"
    return "current" if on_disk == packaged else "outdated"


def plan_install(
    root: Path,
    hosts: Sequence[str],
    *,
    keep_edits: bool = False,
    hook: str = GUARD_HOOK_LINE,
    base_branch: str | None = None,
    dangerous_guard: bool = True,
    sdd_coder: bool = True,
    agy_permissions: bool = True,
    regenerate_conventions: bool = False,
) -> list[PlannedAction]:
    """Pure: the ordered plan for ``install`` (assets, seeds, conventions, gitignore, ledger, config). No I/O writes.

    Raises:
        ValueError: unknown host or blocking standing-store lint findings; ``SddConfigError`` (a ``ValueError``)
            for a malformed ``sdd/config.json`` or invalid conventions destinations.
    """
    plan, _ = _plan_install(
        root,
        hosts,
        keep_edits=keep_edits,
        hook=hook,
        base_branch=base_branch,
        dangerous_guard=dangerous_guard,
        sdd_coder=sdd_coder,
        agy_permissions=agy_permissions,
        regenerate_conventions=regenerate_conventions,
    )
    return plan


def _plan_install(
    root: Path,
    hosts: Sequence[str],
    *,
    keep_edits: bool = False,
    hook: str = GUARD_HOOK_LINE,
    base_branch: str | None = None,
    dangerous_guard: bool = True,
    sdd_coder: bool = True,
    agy_permissions: bool = True,
    regenerate_conventions: bool = False,
) -> tuple[list[PlannedAction], _ProjectionPlan]:
    """Return all preview steps plus the validated conventions snapshot used by application. No I/O writes."""
    from parrot.sdd.conventions.generate import _plan_conventions

    receipt = load_receipt(root)
    plan: list[PlannedAction] = []
    for entry in _selected(load_manifest(), _validate_hosts(hosts)):
        target = entry["target"]
        if entry.get("seed", False):
            plan.append(PlannedAction(action="skip-seed" if (root / target).exists() else "seed", target=target))
            continue
        state = classify_entry(root, entry, receipt, hook)
        if state == "missing":
            plan.append(PlannedAction(action="write", target=target))
        elif state == "current":
            plan.append(PlannedAction(action="skip-current", target=target))
        elif state == "outdated":
            plan.append(PlannedAction(action="upgrade", target=target))
        elif state == "edited":
            if keep_edits:
                plan.append(PlannedAction(action="skip-edited", target=target, note="edited since parrot wrote it"))
            else:
                plan.append(PlannedAction(action="overwrite", target=target, note="edited since parrot wrote it"))
        elif keep_edits:
            plan.append(PlannedAction(action="skip-foreign", target=target, note="not recorded in the receipt"))
        else:
            plan.append(PlannedAction(action="overwrite", target=target, note="not recorded in the receipt"))
    projection = _plan_conventions(root, hosts, receipt, regenerate=regenerate_conventions)
    plan.extend(PlannedAction(**outcome.model_dump()) for outcome in projection.outcomes)
    plan.append(PlannedAction(action="gitignore", target=".gitignore"))
    plan.append(PlannedAction(action="gitattributes", target=".gitattributes"))  # rev 0.5 C23, any host
    plan.append(PlannedAction(action="ledger-hooks", target=".git/hooks"))  # rev 0.5 C23, any host
    if not (root / "sdd/tasks/.id_ledger.json").exists():
        plan.append(PlannedAction(action="ledger-seed", target="sdd/tasks/.id_ledger.json"))
    if not (root / "sdd/config.json").exists():
        plan.append(PlannedAction(action="config-seed", target="sdd/config.json"))
    plan.append(PlannedAction(action="experience-namespace", target=".parrot/wiki.json"))
    from parrot.sdd.config import load_sdd_config  # TASK-4299

    base = base_branch or load_sdd_config(root).base_branch
    plan.append(PlannedAction(action="base-branch", target=base, note=_base_branch_state(root, base)))  # C31
    if dangerous_guard and "claude" in _validate_hosts(hosts):
        plan.append(PlannedAction(action="dangerous-guard", target=SETTINGS_PATH.as_posix()))  # C32
    if "claude" in _validate_hosts(hosts):
        plan.append(PlannedAction(action="experience-hooks", target=SETTINGS_PATH.as_posix()))
    if agy_permissions and "google" in _validate_hosts(hosts):  # brief agy-permission-hook
        rules_in = ", ".join(_display_home(p) for p in agy_settings_paths())
        note = f"+ rules in {rules_in}" if rules_in else "agy settings not found: rules skipped"
        plan.append(PlannedAction(action="agy-permissions", target=AGY_HOOKS_PATH.as_posix(), note=note))
    if sdd_coder:
        plan.append(PlannedAction(action="toolkits", target=", ".join(SDD_TOOLKITS)))  # C34
    plan.append(PlannedAction(action="procedure-index", target=".parrot/procedure/procedures.json"))  # FEAT-891
    return plan, projection


# --------------------------------------------------------------------------
# base branch preflight (C31)
# --------------------------------------------------------------------------


def _git_run(root: Path, *args: str) -> subprocess.CompletedProcess[str] | None:
    """Bounded, prompt-free ``git -C root ...``; ``None`` when git is missing or the call times out."""
    try:
        return subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            timeout=20,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _git_ok(root: Path, *args: str) -> bool:
    proc = _git_run(root, *args)
    return proc is not None and proc.returncode == 0


def _git_out(root: Path, *args: str) -> str:
    proc = _git_run(root, *args)
    return proc.stdout.strip() if proc is not None and proc.returncode == 0 else ""


def _base_branch_state(root: Path, base: str) -> str:
    """Read-only probe: ``exists`` | ``create from HEAD`` | ``track origin/<base>`` | ``skip: <reason>``."""
    if not _git_ok(root, "rev-parse", "--is-inside-work-tree"):
        return "skip: not a git work tree"
    if not _git_ok(root, "rev-parse", "--verify", "-q", "HEAD"):
        return "skip: no commit yet"
    if _git_ok(root, "show-ref", "--verify", "-q", f"refs/heads/{base}"):
        return "exists"
    if _git_ok(root, "show-ref", "--verify", "-q", f"refs/remotes/origin/{base}"):
        return f"track origin/{base}"
    return "create from HEAD"


def _base_branch_step(root: Path, config: Any, *, push: bool, receipt: dict[str, Any] | None = None) -> list[str]:
    """C31: make ``config.base_branch`` exist locally when safe; warn/note about everything else (never raises)."""
    base = config.base_branch
    state = _base_branch_state(root, base)
    out: list[str] = []
    if state == "skip: not a git work tree":
        return [f"warning: {base} — base branch not prepared: {root} is not a git work tree (or git is missing)"]
    if state == "skip: no commit yet":
        return [
            f"warning: {base} — base branch not prepared: HEAD has no commit yet; commit once, then re-run "
            f"`parrot sdd install` (or `git branch {base}`)"
        ]
    if state == "exists":
        out.append(f"{base} — base branch present")
    else:
        if state.startswith("track"):
            proc = _git_run(root, "branch", "--track", base, f"origin/{base}")
            label = f"created, tracking origin/{base}"
        else:
            proc = _git_run(root, "branch", base, "HEAD")
            current = _git_out(root, "symbolic-ref", "-q", "--short", "HEAD") or _git_out(
                root, "rev-parse", "--short", "HEAD"
            )
            label = f"created from {current}"
        if proc is None or proc.returncode != 0:
            detail = (proc.stderr.strip() if proc is not None else "git unavailable") or "git branch failed"
            out.append(f"warning: {base} — could not create base branch ({detail})")
        else:
            out.append(f"{base} — {label}")
            if receipt is not None:
                receipt["base_branch_created"] = base
    if not _git_ok(root, "remote", "get-url", "origin"):
        out.append(
            f"note: no `origin` remote; SDD worktrees branch from origin/{base}: "
            f"`git remote add origin <url> && git push -u origin {base}`"
        )
    elif not _git_ok(root, "show-ref", "--verify", "-q", f"refs/remotes/origin/{base}"):
        if push:
            proc = _git_run(root, "push", "-u", "origin", base)
            if proc is not None and proc.returncode == 0:
                out.append(f"{base} — pushed to origin and tracking it")
            else:
                detail = (proc.stderr.strip() if proc is not None else "git unavailable") or "push failed"
                out.append(f"warning: {base} — push to origin failed ({detail})")
        else:
            out.append(
                f"warning: origin/{base} not found locally; SDD worktrees branch from it: "
                f"`git push -u origin {base}` (or re-run with --push-base)"
            )
    for other in (config.staging_branch, config.hotfix_base):
        if other and other != base and not _git_ok(root, "show-ref", "--verify", "-q", f"refs/heads/{other}"):
            out.append(f"note: branch {other} is configured but missing locally; create it when you need it")
    return out


def _host_installed(
    root: Path, host: str, entries: list[dict[str, Any]], receipt: dict[str, Any], *, recorded_only: bool = True
) -> bool:
    """True when ``host`` has at least one host-specific (single-host) target present on disk.

    With ``recorded_only`` the target must also be in the receipt; without it, any present target counts
    (a host installed before the receipt existed, or by hand, still shares the common assets).
    """
    return any(
        e["hosts"] == [host]
        and (not recorded_only or e["target"] in receipt["files"])
        and (root / e["target"]).is_file()
        for e in entries
    )


def _post_commit_has_wiki_block(root: Path) -> bool:
    """True when the post-commit hook carries the ``parrot-wiki`` block (the Claude/wiki integration is present)."""
    from parrot.knowledge.wiki.claude_code import assets as claude_assets
    from parrot.knowledge.wiki.claude_code.installer import _git_hook_path

    path = _git_hook_path(root, "post-commit")
    return path is not None and path.exists() and claude_assets.GIT_HOOK_BEGIN in path.read_text(encoding="utf-8")


def _any_ledger_hook_block(root: Path) -> bool:
    """True when any of the four ledger hooks carries a ``parrot-ledger`` block."""
    from parrot.knowledge.wiki.claude_code.installer import _git_hook_path

    for event in _LEDGER_HOOK_EVENTS:
        path = _git_hook_path(root, event)
        if path is not None and path.exists() and _LEDGER_HOOK_BEGIN in path.read_text(encoding="utf-8"):
            return True
    return False


def plan_uninstall(root: Path, hosts: Sequence[str], *, keep_edits: bool = False) -> list[PlannedAction]:
    """Pure: ``remove`` every present manifest target (edited/foreign included) unless ``keep_edits``, which
    removes only targets whose on-disk SHA matches the receipt; keep shared assets another installed host
    still needs; seeds and state are never planned for removal."""
    selected_hosts = _validate_hosts(hosts)
    receipt = load_receipt(root)
    entries = load_manifest()
    remaining_hosts = [
        h
        for h in SUPPORTED_HOSTS
        if h not in selected_hosts and _host_installed(root, h, entries, receipt, recorded_only=keep_edits)
    ]
    plan: list[PlannedAction] = []
    removed: set[str] = set()
    for entry in _selected(entries, selected_hosts):
        if entry.get("seed", False):
            continue
        target = entry["target"]
        state = classify_entry(root, entry, receipt)
        recorded = target in receipt["files"]
        if state == "missing":
            plan.append(PlannedAction(action="skip-missing", target=target))
            if recorded:
                removed.add(target)  # deleted by hand: nothing left to remove, so it must not pin the receipt/hooks
        elif keep_edits and state == "edited":
            plan.append(PlannedAction(action="keep-edited", target=target, note="edited since parrot wrote it"))
        elif keep_edits and (state == "foreign" or not recorded):
            plan.append(PlannedAction(action="keep-foreign", target=target, note="not recorded in the receipt"))
        elif set(entry["hosts"]) & set(remaining_hosts):
            plan.append(PlannedAction(action="keep-shared", target=target, note="still needed by another host"))
        else:
            note = {"edited": "edited since parrot wrote it"}.get(
                state, "" if recorded else "not recorded in the receipt"
            )
            plan.append(PlannedAction(action="remove", target=target, note=note))
            removed.add(target)
    if "claude" in selected_hosts and "dangerous-actions" in receipt.get("settings_hooks", []):
        plan.append(PlannedAction(action="dangerous-guard-remove", target=SETTINGS_PATH.as_posix()))  # C32
    if "claude" in selected_hosts and _EXPERIENCE_RECEIPT_NAME in receipt.get("settings_hooks", []):
        plan.append(PlannedAction(action="experience-hooks-remove", target=SETTINGS_PATH.as_posix()))
    if "google" in selected_hosts and ("agy-permissions" in receipt.get("settings_hooks", []) or _agy_owned_by(root)):
        plan.append(PlannedAction(action="agy-permissions-remove", target=AGY_HOOKS_PATH.as_posix()))
    if receipt.get("toolkits"):
        plan.append(PlannedAction(action="toolkits-remove", target=", ".join(receipt["toolkits"])))  # C34
    if set(receipt["files"]) - removed:
        return plan  # recorded files remain: the shared blocks, hooks and receipt stay
    gitignore = root / ".gitignore"
    if gitignore.is_file() and GITIGNORE_BEGIN in gitignore.read_text(encoding="utf-8"):
        plan.append(PlannedAction(action="gitignore-remove", target=".gitignore"))
    recorded_block = receipt["blocks"].get(".gitattributes")
    attributes = root / ".gitattributes"
    if recorded_block is not None and attributes.is_file():
        block = _extract_block(attributes.read_text(encoding="utf-8"), GITIGNORE_BEGIN, GITIGNORE_END)
        if block is not None:
            if _sha256(block.encode("utf-8")) == recorded_block:
                plan.append(PlannedAction(action="gitattributes-remove", target=".gitattributes"))
            else:
                plan.append(
                    PlannedAction(
                        action="keep-gitattributes", target=".gitattributes", note="block edited since install"
                    )
                )
    if receipt["ledger_hooks"]:
        if _post_commit_has_wiki_block(root):
            plan.append(
                PlannedAction(action="keep-ledger-hooks", target=".git/hooks", note="shared with parrot claude install")
            )
        else:
            plan.append(PlannedAction(action="ledger-hooks-remove", target=".git/hooks"))
    elif _any_ledger_hook_block(root):
        plan.append(PlannedAction(action="keep-ledger-hooks", target=".git/hooks", note="not installed by parrot sdd"))
    if (root / RECEIPT_PATH).exists():
        plan.append(PlannedAction(action="receipt-remove", target=RECEIPT_PATH.as_posix()))
    return plan


def _apply_asset(
    root: Path, entry: dict[str, Any], action: PlannedAction, receipt: dict[str, Any], hook: str = GUARD_HOOK_LINE
) -> str:
    """Execute one asset action; updates ``receipt["files"]`` in place; returns the action-log line."""
    target = root / entry["target"]
    if action.action in {"skip-current", "skip-seed"}:
        if action.action == "skip-current":
            receipt["files"][entry["target"]] = _sha256(target.read_bytes())  # adoption of unrecorded identical files
        return f"{entry['target']} — up to date"
    if action.action in {"skip-edited", "skip-foreign"}:
        logger.warning("sdd install: %s %s; skipped", entry["target"], action.note)
        return f"warning: {entry['target']} — {action.note}"
    # The repository is untrusted input: a symlinked target or parent directory (e.g. `.claude/agents -> /etc/x`)
    # would make the write land outside the repo. Refuse unless the fully resolved path stays under the root.
    if target.is_symlink() or not _under(Path(os.path.realpath(target)), Path(os.path.realpath(root))):
        logger.warning("sdd install: %s resolves outside the repository (symlink); skipped", entry["target"])
        return f"warning: {entry['target']} — resolves outside the repository (symlink); skipped"
    payload = _rendered_payload(entry, hook)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    if target.suffix == ".sh":
        target.chmod(0o755)  # wheels do not reliably preserve the exec bit
    if action.action != "seed":
        receipt["files"][entry["target"]] = _sha256(payload)
    verb = {
        "write": "installed",
        "upgrade": "upgraded",
        "overwrite": f"overwritten ({action.note})",
        "seed": "seeded (team-owned; never overwritten)",
    }
    return f"{entry['target']} — {verb[action.action]}"


def _apply_branch_overrides(
    root: Path, config: "SddConfig", *, base_branch: str | None, hotfix_base: str | None
) -> "SddConfig":
    """C31: validate ``--base-branch`` / ``--hotfix-base`` before anything is written.

    Each name must pass ``git check-ref-format --branch`` (skipped when git is unavailable) and the merged
    config must pass ``SddConfig`` validation (distinct lanes, no ``origin/`` prefix). With an existing
    ``sdd/config.json`` the overrides must match it — the file is the source of truth and is never rewritten.

    Raises:
        ValueError: invalid name, a conflicting existing config, or a combination ``SddConfig`` rejects.
    """
    from pydantic import ValidationError

    from parrot.sdd.config import SddConfig  # TASK-4299

    overrides = {field: value for field, value in (("base_branch", base_branch), ("hotfix_base", hotfix_base)) if value}
    for field, name in overrides.items():
        proc = _git_run(root, "check-ref-format", "--branch", name)
        if proc is not None and proc.returncode != 0:
            raise ValueError(f"invalid {field} name: {name!r}")
    if (root / "sdd/config.json").exists():
        clash = {field: getattr(config, field) for field, value in overrides.items() if getattr(config, field) != value}
        if clash:
            current = ", ".join(f"{field}={value}" for field, value in clash.items())
            raise ValueError(f"sdd/config.json already sets {current}; edit it there")
        return config
    merged = {**config.model_dump(), **overrides}
    try:
        return SddConfig.model_validate(merged)
    except ValidationError as exc:
        reason = "; ".join(err["msg"] for err in exc.errors())
        hint = ""
        if merged["base_branch"] == merged["hotfix_base"]:
            hint = " — pass --hotfix-base <branch> (the base and hotfix branches must differ)"
        raise ValueError(f"invalid SDD branch settings: {reason}{hint}") from None


def _seed_config(root: Path, seed: "SddConfig | None" = None) -> str:
    """C6: write ``sdd/config.json`` iff absent (TASK-4299; lazy import).

    ``seed`` is the already-validated config carrying the ``--base-branch`` / ``--hotfix-base`` overrides
    (C31); ``None`` writes ``default_sdd_config()``.
    """
    from parrot.sdd.config import CONFIG_PATH, default_sdd_config  # TASK-4299

    path = root / CONFIG_PATH
    if path.exists():
        return ""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text((seed or default_sdd_config()).model_dump_json(indent=2) + "\n", encoding="utf-8")
    return (
        f"{CONFIG_PATH} — seeded; edit base_branch/hotfix_base/issue_tracker/test_command for this repo and commit it"
    )


def _install_gitignore(root: Path) -> str:
    """Upsert the managed ``gitignore_block(root)`` into ``<root>/.gitignore``, creating the file when it is missing.

    The block covers the resolved SDD worktree root (when inside the repo), parrot's local state, Claude Code's
    per-user settings, navconfig's credential files and log directory, and parrot's runtime output. User lines
    around the block are kept.

    Raises:
        SddConfigError: the resolved worktree root is the repository itself.
    """
    block = gitignore_block(root)
    path = root / ".gitignore"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    updated = _upsert_marker_block(text, block, GITIGNORE_BEGIN, GITIGNORE_END)
    if updated == text:
        return ".gitignore — managed block up to date"
    path.write_text(updated, encoding="utf-8")
    return ".gitignore — managed block written"


def _install_gitattributes(root: Path, receipt: dict[str, Any]) -> str:
    """rev 0.5 C23: upsert ``GITATTRIBUTES_BLOCK`` into ``<root>/.gitattributes`` and record it in the receipt."""
    path = root / ".gitattributes"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    updated = _upsert_marker_block(text, GITATTRIBUTES_BLOCK, GITIGNORE_BEGIN, GITIGNORE_END)
    receipt.setdefault("blocks", {})[".gitattributes"] = _sha256(GITATTRIBUTES_BLOCK.encode("utf-8"))
    if updated == text:
        return ".gitattributes — ledger merge=union block up to date"
    path.write_text(updated, encoding="utf-8")
    return ".gitattributes — managed ledger merge=union block written"


def _install_procedure_index_step(root: Path, receipt: dict[str, Any]) -> list[str]:
    """FEAT-891: build the procedure plane from deployed manifests; return a one-line action.

    Skipped when ``sdd/config.json`` sets ``procedure.enabled`` to false (FEAT-899).
    Never fails the install: an error becomes the action text ``procedure index: skipped (<reason>)``.
    ``receipt`` is unused — the plane is derived state under the git-ignored ``.parrot/``.
    """
    try:
        import asyncio

        from parrot.sdd.config import load_sdd_config

        settings = load_sdd_config(root).procedure
        if settings is not None and not settings.enabled:
            return ["procedure index: skipped (procedure.enabled is false)"]

        from parrot.sdd.scripts import procedure

        counts = asyncio.run(procedure.build(root))
    except Exception as exc:  # noqa: BLE001 — a derived index must never block an install
        return [f"procedure index: skipped ({type(exc).__name__}: {exc})"]
    return [f".parrot/procedure/procedures.json — built ({counts['pages']} procedures)"]


def _install_ledger_hooks_step(root: Path, receipt: dict[str, Any]) -> list[str]:
    """rev 0.5 C23: the four FEAT-694 ledger hooks through the claude installer's own function (lazy import).

    Records in ``receipt["ledger_hooks"]`` the events whose ``parrot-ledger`` block did not exist before this
    call (PR #1746 review): uninstall removes the hooks only when this integration created them and the
    Claude/wiki integration (``parrot claude install``, which installs the same blocks) is not present.
    """
    from parrot.knowledge.wiki.claude_code import assets as claude_assets
    from parrot.knowledge.wiki.claude_code.installer import _git_hook_path, _install_ledger_hooks  # C23

    def has_block(event: str) -> bool:
        path = _git_hook_path(root, event)
        return (
            path is not None and path.exists() and claude_assets.LEDGER_HOOK_BEGIN in path.read_text(encoding="utf-8")
        )

    before = {event for event in claude_assets.LEDGER_HOOK_EVENTS if has_block(event)}
    actions = _install_ledger_hooks(root)
    created = {event for event in claude_assets.LEDGER_HOOK_EVENTS if event not in before and has_block(event)}
    receipt["ledger_hooks"] = sorted(set(receipt.get("ledger_hooks", [])) | created)
    return actions


def _install_experience_namespace(root: Path) -> list[str]:
    """Apply the planned shared-namespace registration without making installation fatal.

    Args:
        root: Repository root passed to the installer.

    Returns:
        One advisory action describing whether namespace registration changed state.
    """
    from parrot.knowledge.wiki.experience.sync import register_namespace

    try:
        registered = register_namespace(root)
        if registered:
            return [".parrot/wiki.json — experience namespace registered"]
    except Exception:
        logger.debug("sdd install: experience namespace registration skipped", exc_info=True)
        return ["warning: .parrot/wiki.json — experience namespace unavailable; skipped"]
    return [".parrot/wiki.json — experience namespace already registered or unavailable"]


def _test_command_warning(config: "SddConfig") -> str | None:
    """rev 0.5 C21: one ``warning:`` line when ``sdd/config.json`` ``test_command`` is null, else None.

    ``config`` is the one ``install_sdd_integration`` validated before any write (PR #1746 review).
    """
    if config.test_command is not None:
        return None
    return (
        "warning: sdd/config.json test_command is null — set it to the command that runs this repo's tests; "
        "the shipped test steps run it once from the repo root (C21)"
    )


_PYTHON_PROJECT_FILES: tuple[str, ...] = ("pyproject.toml", "setup.py", "setup.cfg")


def _read_pyproject(root: Path) -> dict[str, Any]:
    """``<root>/pyproject.toml`` as a dict; ``{}`` when absent or unparsable."""
    import tomllib

    try:
        with (root / "pyproject.toml").open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _pytest_pythonpath_configured(root: Path, pyproject: dict[str, Any]) -> bool:
    """True when any pytest config file under ``root`` sets ``pythonpath``."""
    import configparser

    pytest_tool = (pyproject.get("tool") or {}).get("pytest") or {}
    if isinstance(pytest_tool, dict):
        ini = pytest_tool.get("ini_options") or {}
        if (isinstance(ini, dict) and "pythonpath" in ini) or "pythonpath" in pytest_tool:
            return True
    for name, section in (("pytest.ini", "pytest"), ("tox.ini", "pytest"), ("setup.cfg", "tool:pytest")):
        path = root / name
        if not path.is_file():
            continue
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(path, encoding="utf-8")
        except (OSError, configparser.Error):
            continue
        if parser.has_option(section, "pythonpath"):
            return True
    return False


def _editable_from_root(root: Path) -> list[str]:
    """Distributions installed editable in ``<root>/.venv`` from ``root`` itself (PEP 610 ``direct_url.json``)."""
    from urllib.parse import unquote, urlparse

    venv = root / ".venv"
    if not venv.is_dir():
        return []
    try:
        mine = root.resolve()
    except (OSError, RuntimeError):
        return []
    found: list[str] = []
    for direct_url in sorted(venv.glob("lib*/python*/site-packages/*.dist-info/direct_url.json")) + sorted(
        venv.glob("Lib/site-packages/*.dist-info/direct_url.json")
    ):
        try:
            data = json.loads(direct_url.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or not (data.get("dir_info") or {}).get("editable"):
            continue
        url = urlparse(str(data.get("url", "")))
        if url.scheme != "file":
            continue
        try:
            source = Path(unquote(url.path)).resolve()
        except (OSError, RuntimeError):
            continue
        if source == mine or mine in source.parents:
            found.append(direct_url.parent.name.split("-")[0])
    return found


def worktree_test_isolation(root: Path, test_command: str | None) -> tuple[str, str] | None:
    """Why tests run inside a feature worktree (``<worktree root>/<feature>/``) may not exercise the worktree's own code, else None.

    SDD runs each task's tests in a worktree, but the shared ``.venv`` usually has the project installed
    editable from the MAIN checkout, so pytest silently imports that copy; a virtual project
    (``[tool.uv] package = false``) cannot import its own modules at all. A rootdir-relative pytest
    ``pythonpath`` fixes both. Read-only and never raises; it never edits the user's pytest config.

    Args:
        root: Repository root (the main checkout).
        test_command: ``sdd/config.json`` ``test_command`` (``None`` when unset).

    Returns:
        A ``(cause, fix)`` pair with the recommended ``pythonpath`` setting, or None when the repo is
        not a Python project, ``test_command`` does not run pytest or already sets ``PYTHONPATH``, or pytest
        already has a ``pythonpath`` setting.
    """
    try:
        if not any((root / name).is_file() for name in _PYTHON_PROJECT_FILES):
            return None
        if test_command and ("pytest" not in test_command or "PYTHONPATH" in test_command):
            return None
        pyproject = _read_pyproject(root)
        if _pytest_pythonpath_configured(root, pyproject):
            return None
        editable = _editable_from_root(root)
        virtual = ((pyproject.get("tool") or {}).get("uv") or {}).get("package") is False
    except Exception as exc:  # noqa: BLE001 — advisory only
        logger.debug("worktree test isolation check skipped: %s", exc)
        return None
    if editable:
        cause = (
            f"{', '.join(editable)} is installed editable from {root} in .venv, so pytest in a worktree "
            "imports the main checkout's code instead of the branch under test"
        )
    elif virtual:
        cause = "this is a virtual project ([tool.uv] package = false), so pytest cannot import its own modules"
    else:
        cause = "pytest has no `pythonpath` setting, so tests in a worktree may import the main checkout's code"
    layout = "src" if (root / "src").is_dir() else "."
    return cause, (
        f'add `pythonpath = ["{layout}"]` under [tool.pytest.ini_options] in pyproject.toml '
        "(rootdir-relative, so each worktree tests its own code), or set sdd/config.json test_command to a "
        "command that sets PYTHONPATH"
    )


def project_conventions_gaps(root: Path) -> tuple[str, str] | None:
    """Why this repository's SDD agents work without repository conventions, else None.

    Causes: ``.agent/rules/codebase-conventions.md`` is missing; ``sdd/CONVENTIONS.md`` is missing or its
    text equals the seed shipped at ``_assets_root() / "sdd" / "CONVENTIONS.md"`` (line endings normalized
    to ``\\n``, trailing whitespace stripped); or the selected pack metadata differs from the receipt.
    The check is read-only and returns None if the conventions files cannot be read.

    Returns:
        A ``(cause, fix)`` pair with any causes joined by ``" and "``, or None if no gap is detected.
    """
    try:
        causes: list[str] = []
        if not (root / ".agent" / "rules" / "codebase-conventions.md").is_file():
            causes.append(
                ".agent/rules/codebase-conventions.md is missing, so coding agents get a neutral block "
                "instead of this repository's rules"
            )
        conventions = root / "sdd" / "CONVENTIONS.md"
        if not conventions.is_file():
            causes.append("sdd/CONVENTIONS.md is missing")
        else:
            seed = (_assets_root() / "sdd" / "CONVENTIONS.md").read_text(encoding="utf-8")
            current = conventions.read_text(encoding="utf-8")
            if current.replace("\r\n", "\n").rstrip() == seed.replace("\r\n", "\n").rstrip():
                causes.append("sdd/CONVENTIONS.md is still the unfilled template")

        from parrot.sdd.conventions.detect import detect_stack, tracked_files
        from parrot.sdd.conventions.packs import load_packs, select_packs

        paths = tracked_files(root)
        selected = select_packs(load_packs()[0], detect_stack(root, files=paths), paths or ())
        selected_metadata = {pack.name: {"version": pack.version, "origin": pack.origin} for pack in selected}
        if selected_metadata != load_receipt(root)["packs"]:
            causes.append("the detected stack differs from the generated conventions")
    except (OSError, UnicodeError) as exc:
        logger.debug("project conventions check skipped: %s", exc)
        return None
    if not causes:
        return None
    return " and ".join(causes), (
        "write .agent/rules/codebase-conventions.md (frontmatter `trigger: always_on`) "
        "with this repository's coding rules and fill sdd/CONVENTIONS.md, then re-run the host installers to "
        "refresh the conventions block in AGENTS.md/GEMINI.md"
    )


def _seed_id_ledger(root: Path) -> str | None:
    """Create ``sdd/tasks/.id_ledger.json`` iff absent (reserve_ids reads it from git and raises when missing)."""
    from parrot.sdd.scripts.id_ledger import LEDGER_PATH, bootstrap_ledger, save_ledger  # TASK-4085

    path = root / LEDGER_PATH
    if path.exists():
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    save_ledger(path, bootstrap_ledger(root / "sdd/tasks/index", root / "sdd/specs"))
    return (
        f"{LEDGER_PATH} — seeded; warning: commit and push it to your base branch before "
        "`parrot sdd ids reserve` (it reads the ledger from git)"
    )


def _audit(root: Path, installed: list[Path]) -> list[str]:
    """codex S9: warn about tooling the installed assets need but this machine lacks."""
    try:
        findings = scan_paths(installed)
        warnings: list[str] = []
        for tool in missing_tools(findings):
            origin = next(
                (
                    f
                    for f in findings
                    if f.kind == "external-tool"
                    and any(m.group("tool") == tool for m in EXTERNAL_TOOL_RE.finditer(f.snippet))
                ),
                None,
            )
            where = ""
            if origin is not None:
                try:
                    shown = Path(origin.path).relative_to(root).as_posix()
                except ValueError:
                    shown = origin.path
                where = f" (needed by {shown}:{origin.line})"
            warnings.append(f"warning: {tool} not found{where}")
        return warnings
    except Exception as exc:  # never fail the install over an advisory scan
        logger.warning("sdd install: tooling audit failed: %s", exc)
        return []


def _main_checkout_venv(root: Path) -> Path | None:
    """``<main checkout>/.venv`` derived from ``git rev-parse --git-common-dir`` (None outside git)."""
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--git-common-dir"],
            capture_output=True,
            text=True,
            check=True,
            timeout=15,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    if not out:
        return None
    common = Path(out)
    if not common.is_absolute():
        common = root / common
    return common.resolve().parent / ".venv"


def _baked_venv_warning(root: Path) -> str | None:
    """C25: warn when the baked venv is neither ``<root>/.venv`` nor the main checkout's ``.venv``."""
    prefix = Path(sys.prefix).resolve()
    candidates = [(root / ".venv").resolve()]
    main = _main_checkout_venv(root)
    if main is not None:
        candidates.append(main.resolve())
    if prefix in candidates:
        return None
    return (
        f"warning: guard hook points at the venv {prefix}, which is not this repository's .venv; "
        "install ai-parrot there or the global launcher (then use --portable)"
    )


def install_sdd_integration(
    root: Path,
    hosts: Sequence[str] = ("claude",),
    *,
    keep_edits: bool = False,
    dry_run: bool = False,
    portable: bool | None = None,
    base_branch: str | None = None,
    push_base: bool = False,
    hotfix_base: str | None = None,
    dangerous_guard: bool = True,
    sdd_coder: bool = True,
    agy_permissions: bool = True,
    regenerate_conventions: bool = False,
) -> list[str]:
    """Deploy packaged SDD assets for ``hosts`` into ``root``, replacing older or hand-edited copies.

    Generated conventions targets are planned once (validated snapshot), previewed, and applied from that same
    snapshot after the seeds exist; they are never written through the manifest asset writer.

    Args:
        root: Target repository root (need not be a Python project).
        hosts: Any of ``SUPPORTED_HOSTS``; shared assets (templates, WORKFLOW.md) install for every host.
        keep_edits: Skip manifest targets edited since parrot wrote them or not recorded in the receipt
            (default: overwrite them — every manifest target is a parrot-owned SDD asset). Seeds are never
            overwritten either way.
        dry_run: Return the plan (``plan: <action> <target>`` lines) and write NOTHING — no asset,
            seed, gitignore, ledger, config, receipt, or directory.
        portable: ``True`` writes bare launcher commands, ``False`` writes baked paths, and ``None`` retains
            a host's existing form or follows the managed launcher for a fresh host (C25).
        base_branch: C31 — seed ``sdd/config.json`` with this base branch (when absent) and prepare it.
            Conflicts with an existing config that sets a different one.
        dangerous_guard: C32 — register the PreToolUse dangerous-actions guard in ``.claude/settings.json``
            (claude host); ``False`` skips it.
        sdd_coder: C34 — register the ``sdd-coder`` and ``bounded-source`` MCP toolkits (``.parrot/mcp-toolkits.yaml``
            plus the host MCP config) and report the usable roster; ``False`` skips all of it.
        agy_permissions: Brief agy-permission-hook (google host) — register the agy PreToolUse permission
            hook in ``.agents/hooks.json`` and merge the managed ``permissions.allow`` rules into the user's agy
            ``settings.json`` (additive; ownership is recorded per user next to that file, so uninstall removes
            only rules parrot added, once no repository uses them); ``False`` skips both.
        push_base: C31 — also ``git push -u origin <base_branch>`` when origin lacks it.
        hotfix_base: C31 — seed ``sdd/config.json`` with this hotfix branch (when absent). Needed when
            ``base_branch`` is ``main`` (the default hotfix branch): the two must differ.
        regenerate_conventions: Replace edited or hand-written conventions rule files when the render is valid
            and non-empty. It does not bypass validation or path protection.

    Returns:
        Human-readable action log; skipped conflicts and audit findings start with ``warning:``;
        dry-run lines start with ``plan:``, followed by any conventions ``warning:`` lines.

    Raises:
        ValueError: unknown host or blocking standing-store lint findings; ``SddConfigError`` (a ``ValueError``)
            for a malformed existing ``sdd/config.json`` or invalid conventions destinations. All are raised
            before anything is written.
        RuntimeError: packaged manifest missing/unsupported.
        LegacyWorktreesError: worktrees are still registered under .claude/worktrees/ (nothing is written).
    """
    from parrot.sdd.config import LegacyWorktreesError, legacy_migration_recipe, legacy_worktrees
    from parrot.sdd.conventions.generate import _apply_conventions

    legacy = legacy_worktrees(root)
    if legacy:
        header = "error: SDD worktrees still live under .claude/worktrees/ — move them first:"
        try:
            lines = legacy_migration_recipe(root, legacy)
        except ValueError as exc:
            lines = [f"cannot generate a safe migration recipe: {exc}"]
        raise LegacyWorktreesError("\n".join([header, *lines]))
    gitignore_block(root)  # a repo-root WORKTREE_BASE_PATH raises SddConfigError before anything is written
    # PR #1746 review (C21): validate an existing sdd/config.json BEFORE planning or writing anything — a
    # malformed file raises SddConfigError (a ValueError; the CLI turns it into exit 1) and the target repo
    # is left untouched, in --dry-run too. Absent → defaults (no error).
    from parrot.sdd.config import load_sdd_config  # TASK-4299

    config = load_sdd_config(root)
    seed: SddConfig | None = None
    if base_branch or hotfix_base:
        config = _apply_branch_overrides(root, config, base_branch=base_branch, hotfix_base=hotfix_base)
        if not (root / "sdd/config.json").exists():
            seed = config
    hook, form = guard_hook_command(portable=portable, root=root)
    plan, projection = _plan_install(
        root,
        hosts,
        keep_edits=keep_edits,
        hook=hook,
        base_branch=config.base_branch,
        dangerous_guard=dangerous_guard,
        sdd_coder=sdd_coder,
        agy_permissions=agy_permissions,
        regenerate_conventions=regenerate_conventions,
    )
    if dry_run:
        return [str(step) for step in plan] + projection.warnings
    receipt = load_receipt(root)
    by_target = {e["target"]: e for e in load_manifest()}
    actions: list[str] = []
    for step in plan:
        # Projection verbs belong to _apply_conventions: _apply_asset writes manifest bytes before its verb lookup.
        if step.action in {
            "generate",
            "skip-generated",
            "skip-empty",
            "skip-too-large",
            "retire-generated",
            "refresh-index",
        }:
            continue
        if step.target in by_target:
            actions.append(_apply_asset(root, by_target[step.target], step, receipt, hook))
        elif step.action == "gitignore":
            actions.append(_install_gitignore(root))
        elif step.action == "gitattributes":
            actions.append(_install_gitattributes(root, receipt))
        elif step.action == "ledger-hooks":
            actions.extend(_install_ledger_hooks_step(root, receipt))
        elif step.action == "ledger-seed":
            actions.append(_seed_id_ledger(root) or "")
        elif step.action == "config-seed":
            actions.append(_seed_config(root, seed))
        elif step.action == "experience-namespace":
            actions.extend(_install_experience_namespace(root))
        elif step.action == "base-branch":
            actions.extend(_base_branch_step(root, config, push=push_base, receipt=receipt))
        elif step.action == "dangerous-guard":
            actions.extend(_install_dangerous_guard(root, receipt, portable=portable))
        elif step.action == "experience-hooks":
            actions.extend(_install_experience_hooks(root, receipt, portable=portable))
        elif step.action == "agy-permissions":
            actions.extend(_install_agy_permissions(root, receipt, portable=portable))
        elif step.action == "toolkits":
            actions.extend(_install_toolkits_step(root, hosts, receipt, portable=portable))
        elif step.action == "procedure-index":
            actions.extend(_install_procedure_index_step(root, receipt))
    actions.extend(_apply_conventions(root, projection, receipt))
    _save_receipt(root, receipt)
    actions.append(f"{RECEIPT_PATH} — written; commit it with the installed files (it drives upgrades and uninstall)")
    actions.append(_test_command_warning(config) or "")
    isolation = worktree_test_isolation(root, config.test_command)  # TASK-5118
    actions.append(f"note: worktree tests — {'; '.join(isolation)}" if isolation else "")
    gap = project_conventions_gaps(root)
    actions.append(f"note: project conventions — {'; '.join(gap)}" if gap else "")
    if "claude" in hosts:
        actions.append(HOOK_WIRING_NOTE)
        if form == "baked":
            actions.append(
                f"note: guard hook baked to {hook.split(_GUARD_HOOK_SUFFIX)[0]}; re-run after rebuilding the venv, "
                "or install the global launcher and use --portable"
            )
            actions.append(_baked_venv_warning(root) or "")
    installed = [root / t for t in receipt["files"] if (root / t).is_file()]
    actions.extend(_audit(root, installed))
    actions.append(_stale_note(root, hosts))
    return [a for a in actions if a]


def _toolkit_hosts(hosts: Sequence[str]) -> list[Any]:
    """Map install host names to :class:`parrot.mcp.hosts.HostKind` (lazy import)."""
    from parrot.mcp.hosts import HostKind

    return [HostKind(h) for h in hosts if h in {k.value for k in HostKind}]


def _roster_report(root: Path) -> list[str]:
    """C34 — static availability of the shipped ``sdd-coder`` seats (no model call, no network).

    Returns ``note:``/``warning:`` lines; any failure becomes a single ``warning:`` line, never an exception.
    """
    try:
        import asyncio

        from parrot.flows.dev_loop.sdd_coder.models import RosterConfig
        from parrot.flows.dev_loop.sdd_coder.roster import RosterProbe
        from parrot.mcp.toolkit_config import load_toolkits_config

        section = load_toolkits_config(root).toolkits.get("sdd-coder")
        if section is None or not section.enabled:
            return []
        kwargs = section.kwargs or {}
        roster = RosterConfig(seats=kwargs["roster"])
        if kwargs.get("complexity") is not None:
            roster = roster.model_copy(update={"complexity": roster.complexity.model_validate(kwargs["complexity"])})
        results = asyncio.run(RosterProbe(smoke=None).probe(roster))
        strong = {(m.backend, m.model) for m in roster.complexity.strong_models}
        kinds = {seat.label: seat for seat in roster.seats}
        available = [r for r in results if r.available]
        unavailable = [r for r in results if not r.available]
        lines = [
            "note: sdd-coder seats available: "
            + (", ".join(r.label for r in available) or "none")
            + (
                "; unavailable: " + ", ".join(f"{r.label} ({r.reason or 'unavailable'})" for r in unavailable)
                if unavailable
                else ""
            )
        ]
        strong_mcp = [
            r
            for r in available
            if kinds[r.label].kind == "mcp" and (kinds[r.label].backend, kinds[r.label].model) in strong
        ]
        if len(strong_mcp) < 2:
            lines.append(
                "warning: fewer than two strong MCP seats are available — complex tasks will have no retry seat; "
                "configure codex/gemini/nova credentials (see issue:569e81756247)"
            )
        return lines
    except Exception as exc:  # noqa: BLE001 — a roster report must never fail the install
        return [f"warning: sdd-coder roster could not be checked ({exc})"]


def _install_toolkits_step(
    root: Path, hosts: Sequence[str], receipt: dict[str, Any], *, portable: bool | None
) -> list[str]:
    """C34 — register the SDD MCP toolkits; record in the receipt only those this run added."""
    try:
        from parrot.mcp.toolkit_install import install_toolkits

        report = install_toolkits(root, list(SDD_TOOLKITS), _toolkit_hosts(hosts), portable=portable)
    except (ValueError, OSError, ImportError) as exc:
        return [f"warning: MCP toolkits not registered ({exc})"]
    lines: list[str] = list(report.actions)
    for text in report.warnings:
        lines.append(f"{text}" if text.endswith("already installed") else f"warning: {text}")
    lines.extend(
        f"warning: toolkit host {host.value} not reconciled ({why})" for host, why in report.failed_hosts.items()
    )
    added = [a.split(" — ")[0] for a in report.actions if a.endswith(" — seeded")]
    receipt["toolkits"] = sorted(set(receipt.get("toolkits", [])) | set(added))
    lines.extend(_roster_report(root))
    return lines


def _remove_toolkits(root: Path, hosts: Sequence[str], receipt: dict[str, Any]) -> list[str]:
    """C34 — remove only the toolkits this install recorded; a user-installed one is left alone."""
    names = list(receipt.get("toolkits", []))
    if not names:
        return []
    try:
        from parrot.mcp.toolkit_install import uninstall_toolkits

        report = uninstall_toolkits(root, names, _toolkit_hosts(hosts))
    except (ValueError, OSError, ImportError) as exc:
        return [f"warning: MCP toolkits not removed ({exc})"]
    receipt["toolkits"] = []
    return [*report.actions, *(f"warning: {w}" for w in report.warnings)]


def _prune_empty_parents(root: Path, path: Path) -> None:
    """Remove now-empty directories above ``path`` up to (never including) ``root``."""
    parent = path.parent
    while parent != root and root in parent.parents:
        try:
            parent.rmdir()
        except OSError:
            break
        parent = parent.parent


def _stale_note(root: Path, hosts: Sequence[str]) -> str:
    """Report-only install note (G5): count stale files and stale MCP entries."""
    from parrot.mcp.toolkit_stale import find_stale_mcp_entries
    from parrot.sdd.stale import find_stale, is_source_checkout

    try:
        files = 0 if is_source_checkout(root) else len(find_stale(root, hosts))
    except (ValueError, OSError):
        files = 0
    try:
        entries = len(find_stale_mcp_entries(root, hosts))
    except (ValueError, OSError, RuntimeError):
        entries = 0
    if files == entries == 0:
        return ""
    entry_label = "entry" if entries == 1 else "entries"
    host_flags = "" if tuple(hosts) == ("claude",) else "".join(f" --host {host}" for host in hosts)
    return (
        f"note: {files} stale SDD file(s), {entries} stale MCP {entry_label} — review with "
        f"`parrot sdd uninstall --stalled{host_flags} --dry-run`"
    )


def plan_stale(root: Path, hosts: Sequence[str], *, keep: Sequence[str] = ()) -> list[PlannedAction]:
    """Build the pure stale-file removal plan, honoring keep globs and symlink safety."""
    from parrot.sdd.stale import find_stale

    plan: list[PlannedAction] = []
    for entry in find_stale(root, hosts):
        if entry.symlink:
            plan.append(PlannedAction(action="skip-symlink", target=entry.path, note="symlink; never followed"))
        elif any(fnmatch.fnmatch(entry.path, pattern) for pattern in keep):
            plan.append(PlannedAction(action="keep-stale", target=entry.path, note="--keep"))
        else:
            plan.append(
                PlannedAction(
                    action="stale-remove",
                    target=entry.path,
                    note=f"{entry.reason}: {entry.detail}",
                )
            )
    return plan


def remove_stale_sdd_files(
    root: Path, hosts: Sequence[str] = SUPPORTED_HOSTS, *, keep: Sequence[str] = (), dry_run: bool = False
) -> list[str]:
    """Remove stale SDD files while preserving current assets, seeds, state, and the receipt."""
    from parrot.sdd.stale import has_symlinked_ancestor, is_source_checkout

    source = is_source_checkout(root)
    plan = plan_stale(root, hosts, keep=keep)
    if dry_run:
        head = [f"note: {root} is the ai-parrot source checkout — a real run refuses to delete here"] if source else []
        return head + ([str(step) for step in plan] or ["no stale SDD files"])
    if source:
        raise RuntimeError(
            f"refusing: {root} is the ai-parrot source checkout — its sdd-* files and scripts/sdd/ are the asset "
            "sources; use --dry-run to inspect"
        )
    if not plan:
        return ["no stale SDD files"]

    receipt = load_receipt(root)
    actions: list[str] = []
    removed = 0
    receipt_changed = False
    real_root = Path(os.path.realpath(root))
    for step in plan:
        if step.action == "stale-remove":
            path = root / step.target
            parts = Path(step.target).parts
            if Path(step.target).is_absolute() or ".." in parts:
                actions.append(f"warning: {step.target} — not a plain repository path; kept")
                continue
            if path.is_symlink() or has_symlinked_ancestor(root, step.target):
                actions.append(f"warning: {step.target} — symlink; kept")
                continue
            real_parent = Path(os.path.realpath(path.parent))
            if not _under(real_parent, real_root):
                actions.append(f"warning: {step.target} — resolves outside the repository; kept")
                continue
            path.unlink(missing_ok=True)
            _prune_empty_parents(root, path)
            popped = receipt["files"].pop(step.target, None)
            receipt_changed = receipt_changed or popped is not None
            reason = step.note.split(":", 1)[0]
            actions.append(f"{step.target} — removed ({reason})")
            removed += 1
        elif step.action == "keep-stale":
            actions.append(f"{step.target} — kept (--keep)")
        elif step.action == "skip-symlink":
            actions.append(f"warning: {step.target} — symlink; kept")

    if receipt_changed and (root / RECEIPT_PATH).exists():
        _save_receipt(root, receipt)
    if removed:
        actions.append("note: commit the deletions (git add -A <paths> && git commit)")
    return actions


def uninstall_sdd_integration(
    root: Path, hosts: Sequence[str] = ("claude",), *, keep_edits: bool = False, dry_run: bool = False
) -> list[str]:
    """Remove the SDD assets for ``hosts`` — every present manifest target, including ones edited since install
    or never recorded in the receipt; with ``keep_edits`` only receipt-matching files go (others are kept and reported).

    The ``.gitignore`` block, the recorded ``.gitattributes`` block (C23) and the receipt are removed only
    when no recorded file remains; the ledger hooks are removed only when ``receipt["ledger_hooks"]`` says this
    integration created them and no ``parrot-wiki`` post-commit block shows the Claude integration shares them;
    ``sdd/tasks/.id_ledger.json``, ``sdd/config.json`` and seeds are never removed (state / team-owned).
    ``dry_run`` returns the plan and writes nothing.
    """
    plan = plan_uninstall(root, hosts, keep_edits=keep_edits)
    if dry_run:
        return [str(step) for step in plan]
    receipt = load_receipt(root)
    actions: list[str] = []
    drop_receipt = False
    for step in plan:
        if step.action == "remove":
            target = root / step.target
            target.unlink(missing_ok=True)
            _prune_empty_parents(root, target)
            receipt["files"].pop(step.target, None)
            actions.append(f"{step.target} — removed" + (f" ({step.note})" if step.note else ""))
        elif step.action in {"keep-edited", "keep-foreign"}:
            actions.append(f"warning: {step.target} — kept ({step.note})")
        elif step.action == "keep-shared":
            actions.append(f"{step.target} — kept ({step.note})")
        elif step.action == "skip-missing":
            receipt["files"].pop(step.target, None)  # forget the recorded-but-deleted asset
            continue
        elif step.action == "gitignore-remove":
            path = root / ".gitignore"
            text = path.read_text(encoding="utf-8")
            path.write_text(_remove_marker_block(text, GITIGNORE_BEGIN, GITIGNORE_END), encoding="utf-8")
            actions.append(".gitignore — managed block removed")
        elif step.action == "gitattributes-remove":
            path = root / ".gitattributes"
            text = path.read_text(encoding="utf-8")
            path.write_text(_remove_marker_block(text, GITIGNORE_BEGIN, GITIGNORE_END), encoding="utf-8")
            receipt["blocks"].pop(".gitattributes", None)
            actions.append(".gitattributes — managed block removed")
        elif step.action == "keep-gitattributes":
            actions.append(f"warning: .gitattributes — block kept ({step.note})")
        elif step.action == "ledger-hooks-remove":
            from parrot.knowledge.wiki.claude_code.installer import _uninstall_ledger_hooks

            # Only the events this integration created (the receipt); other blocks belong to someone else.
            actions.extend(_uninstall_ledger_hooks(root, receipt.get("ledger_hooks") or []))
            receipt["ledger_hooks"] = []
        elif step.action == "keep-ledger-hooks":
            actions.append(f"git ledger hooks — kept (keep-ledger-hooks: {step.note})")
        elif step.action == "dangerous-guard-remove":
            actions.extend(_remove_dangerous_guard(root, receipt))
        elif step.action == "experience-hooks-remove":
            actions.extend(_remove_experience_hooks(root, receipt))
        elif step.action == "agy-permissions-remove":
            actions.extend(_remove_agy_permissions(root, receipt))
        elif step.action == "toolkits-remove":
            actions.extend(_remove_toolkits(root, hosts, receipt))
        elif step.action == "receipt-remove":
            drop_receipt = True
    if receipt.get("base_branch_created"):
        actions.append(f"note: base branch {receipt['base_branch_created']} was created by install; it is kept")
    if drop_receipt and "agy-permissions" in receipt.get("settings_hooks", []):
        drop_receipt = False  # the agy hook could not be removed: keep the marker so a re-run can retry
        actions.append(f"warning: {RECEIPT_PATH} — kept so the agy hook removal can be retried")
    if drop_receipt:
        (root / RECEIPT_PATH).unlink(missing_ok=True)
        _prune_empty_parents(root, root / RECEIPT_PATH)
        actions.append(f"{RECEIPT_PATH} — removed")
    elif (root / RECEIPT_PATH).exists():
        _save_receipt(root, receipt)
    return actions


# --------------------------------------------------------------------------
# status (C4 / C15 / C25)
# --------------------------------------------------------------------------

_YAML_COMMAND_RE = re.compile(r"^\s*command:\s*(?P<value>.*?)\s*$")


def _yaml_scalar(value: str) -> str:
    """Decode a single-quoted / double-quoted / plain YAML scalar of the one-line shape the agents use."""
    if len(value) >= 2 and value[0] == "'" and value[-1] == "'":
        return value[1:-1].replace("''", "'")
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        return value[1:-1].replace('\\"', '"')
    return value


def _classify_hook_command(command: str) -> tuple[Literal["bare", "baked", "other"], bool]:
    """Return ``(form, resolvable)`` for one guard-hook command (C25)."""
    if command == GUARD_HOOK_LINE:
        return "bare", shutil.which("parrot") is not None
    if command.endswith(_GUARD_HOOK_SUFFIX):
        try:
            tokens = shlex.split(command[: -len(_GUARD_HOOK_SUFFIX)])
        except ValueError:
            return "other", False
        if len(tokens) == 1 and Path(tokens[0]).is_absolute() and Path(tokens[0]).name in {"parrot", "parrot.exe"}:
            return "baked", Path(tokens[0]).exists()
    return "other", False


def _guard_hook_report(root: Path) -> dict[str, Any]:
    """C25: read the ``command:`` of every ``.claude/agents/*.md`` whose frontmatter names the guard hook."""
    targets: list[str] = []
    commands: list[str] = []
    agents = root / ".claude" / "agents"
    for path in sorted(agents.glob("*.md")) if agents.is_dir() else []:
        try:
            parts = path.read_text(encoding="utf-8").split("---", 2)
        except (OSError, UnicodeDecodeError):
            continue
        if len(parts) < 3 or not any(m in parts[1] for m in _GUARD_MARKERS):
            continue
        for line in parts[1].splitlines():
            match = _YAML_COMMAND_RE.match(line)
            if match and any(m in match.group("value") for m in _GUARD_MARKERS):
                targets.append(path.relative_to(root).as_posix())
                commands.append(_yaml_scalar(match.group("value")))
                break
    if not commands:
        return {"form": None, "command": None, "targets": [], "resolvable": True}
    verdicts = [_classify_hook_command(c) for c in commands]
    forms = [v[0] for v in verdicts]
    form = "other" if "other" in forms else forms[0]
    return {
        "form": form,
        "command": commands[0],
        "targets": targets,
        "resolvable": all(v[1] for v in verdicts),
    }


def _ledger_hooks_present(root: Path) -> bool:
    """True when all four ledger hooks carry the ``parrot-ledger`` block (False when the wiki package is absent)."""
    try:
        from parrot.knowledge.wiki.claude_code.installer import _git_hook_path
    except ImportError:  # pragma: no cover
        return False
    for event in _LEDGER_HOOK_EVENTS:
        path = _git_hook_path(root, event)
        if path is None or not path.exists() or _LEDGER_HOOK_BEGIN not in path.read_text(encoding="utf-8"):
            return False
    return True


def _toolkits_report(root: Path) -> dict[str, str]:
    """C34 — declared state (``enabled``/``disabled``/``not_installed``) of the SDD MCP toolkits."""
    try:
        from parrot.mcp.toolkit_install import inventory

        rows = {row.name: row.state.value for row in inventory(root)}
    except Exception:  # noqa: BLE001 — status is informational
        rows = {}
    return {name: rows.get(name, "not_installed") for name in SDD_TOOLKITS}


def _stale_report(root: Path) -> list[dict[str, Any]]:
    """Return serializable stale-file entries, skipping source checkouts."""
    from parrot.sdd.stale import find_stale, is_source_checkout

    if is_source_checkout(root):
        return []
    try:
        return [entry.model_dump() for entry in find_stale(root)]
    except (ValueError, OSError):
        return []


def _stale_mcp_report(root: Path) -> list[dict[str, Any]]:
    """Return serializable stale MCP entries without allowing lookup failures to break status."""
    from parrot.mcp.toolkit_stale import find_stale_mcp_entries

    try:
        return [entry.model_dump() for entry in find_stale_mcp_entries(root, SUPPORTED_HOSTS)]
    except (ValueError, OSError, RuntimeError):
        return []


def sdd_status(root: Path) -> dict[str, Any]:
    """Per-host install state (C4/C15/C25):

    ``{"hosts": {h: {"current": [...], "outdated": [...], "edited": [...], "foreign": [...], "missing": [...]}},
    "seeds": {"<target>": "seed-present" | "missing"}, "config": bool, "gitignore": bool, "id_ledger": bool,
    "gitattributes": bool, "ledger_hooks": bool,  # [rev 0.5 D5]
    "guard_hook": {"form": "bare" | "baked" | "other" | None, "command": str | None, "targets": [str],
    "resolvable": bool},  # [rev 0.6 C25]
    "stale": [...], "stale_mcp": [...], "receipt_version": str | None}`` (targets are repo-relative strings).
    Import-cheap: ``parrot self
    doctor`` (TASK-4080) imports this lazily and treats ``outdated``/``edited`` as "not current". Guard-hook
    assets are compared against the rendering matching the form already on disk, so a bare or baked install
    reports ``current`` until the mode is changed by a re-install.
    """
    receipt = load_receipt(root)
    entries = load_manifest()
    guard = _guard_hook_report(root)
    hook = guard["command"] if guard["form"] in {"bare", "baked"} else guard_hook_command(portable=None, root=root)[0]
    hosts: dict[str, dict[str, list[str]]] = {}
    for host in SUPPORTED_HOSTS:
        states: dict[str, list[str]] = {"current": [], "outdated": [], "edited": [], "foreign": [], "missing": []}
        for entry in entries:
            if host in entry["hosts"] and not entry.get("seed", False):
                states[classify_entry(root, entry, receipt, hook)].append(entry["target"])
        hosts[host] = states
    seeds = {
        e["target"]: "seed-present" if (root / e["target"]).exists() else "missing"
        for e in entries
        if e.get("seed", False)
    }
    gitignore = root / ".gitignore"
    attributes = root / ".gitattributes"
    return {
        "hosts": hosts,
        "seeds": seeds,
        "config": (root / "sdd/config.json").is_file(),
        "gitignore": gitignore.is_file() and GITIGNORE_BEGIN in gitignore.read_text(encoding="utf-8"),
        "id_ledger": (root / "sdd/tasks/.id_ledger.json").is_file(),
        "gitattributes": attributes.is_file() and GITIGNORE_BEGIN in attributes.read_text(encoding="utf-8"),
        "ledger_hooks": _ledger_hooks_present(root),
        "guard_hook": guard,
        "dangerous_guard": _dangerous_guard_report(root),
        "agy_permissions": _agy_permissions_report(root),
        "toolkits": _toolkits_report(root),
        "stale": _stale_report(root),
        "stale_mcp": _stale_mcp_report(root),
        "receipt_version": receipt.get("version"),
    }
