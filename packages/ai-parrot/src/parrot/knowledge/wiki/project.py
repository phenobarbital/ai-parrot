"""Per-repository wiki configuration for the ``wikitoolkit`` CLI.

A repository that uses the LLM Wiki as its codebase knowledge plane
carries a small JSON config at ``.parrot/wiki.json`` (relative to the
repo root).  The config records where the retrieval plane lives and
how the repo is scanned, and is what the Claude Code integration
(``parrot claude install``) reads to find the wiki from hooks.

All helpers here are dependency-light (stdlib + pydantic) so the
PreToolUse hook can import them with minimal startup cost.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from parrot.knowledge.wiki.decisions.models import DecisionConfig
from parrot.knowledge.wiki.experience.models import ExperienceConfig
from parrot.knowledge.wiki.schema.models import SchemaPlaneConfig
from parrot.launcher import parrot_home as _launcher_parrot_home  # FEAT-633: single PARROT_HOME authority (stdlib-only)

if TYPE_CHECKING:
    # Import only for the annotation below — the real (runtime) import in
    # sqlite_policy_from_config() is deferred to avoid a module-load cycle
    # (store.py and project.py are mutually reachable).
    from parrot.knowledge.wiki.store import SQLitePragmaPolicy

try:  # POSIX only — see wiki_write_lock().
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX platform
    fcntl = None  # type: ignore[assignment]

#: Directory (relative to repo root) holding parrot project state.
PARROT_DIR = ".parrot"

#: Config filename inside :data:`PARROT_DIR`.
CONFIG_FILENAME = "wiki.json"

#: Lock filename inside the wiki storage directory, guarding writers.
LOCK_FILENAME = "wiki.lock"

#: Filename of the global (per-user) namespace registry inside ``PARROT_HOME``.
GLOBAL_REGISTRY_FILENAME = "wikis.json"

#: Separator between a namespace name and a page id (``ns::id``).
#: Mirrors :data:`parrot.knowledge.wiki.context.NS_SEPARATOR`; duplicated
#: here because ``project.py`` must stay importable on its own (hook path).
NS_SEPARATOR = "::"

#: Namespace names reserved by the routing surface (``--ns``).
RESERVED_NAMESPACE_NAMES = frozenset({"all", "local"})

#: Grammar for a namespace name. A single ``:`` is allowed (so ``legal:civil``
#: can mirror a GraphIndex namespace) but ``::`` never is — it is the id
#: separator.
_NAMESPACE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")

#: Poll interval while waiting for a contended lock.
_LOCK_POLL_SECONDS = 0.05

logger = logging.getLogger(__name__)


@contextmanager
def wiki_write_lock(store_dir: Path, timeout: float = 0.0) -> Iterator[bool]:
    """Hold the exclusive writer lock for a wiki store.

    A full ``build`` rewrites the entire store and can run for many
    minutes, while the git post-commit hook fires ``upsert --changed``
    on its own schedule. Without mutual exclusion the two write the
    same SQLite file concurrently.

    The lock lives **beside the store**, not at the repository root:
    ``storage_dir`` may be absolute, so two repositories can share one
    store and must contend on the same lock for it to mean anything.
    Pass :meth:`WikiProjectConfig.storage_path`, never the repo root.

    It is advisory: the context manager yields whether the lock was
    acquired and lets the caller decide what that means. ``build``
    refuses; ``upsert`` waits briefly (so back-to-back commits are not
    silently dropped) and then skips, because a commit hook must never
    stall behind a multi-minute build. The lock is held via ``flock``
    on an open descriptor, so the kernel releases it if the holder
    crashes — no stale lock file can wedge the wiki.

    On platforms without :mod:`fcntl` it degrades to a no-op and always
    yields ``True``: no protection, but no false blocking either.

    Args:
        store_dir: Directory holding the wiki store, created if absent.
        timeout: Seconds to keep retrying before giving up. ``0.0``
            (the default) tries exactly once.

    Yields:
        ``True`` when the lock is held by this caller, ``False`` when
        another process holds it.
    """
    store_dir.mkdir(parents=True, exist_ok=True)
    handle = open(store_dir / LOCK_FILENAME, "a+")  # noqa: SIM115 - closed below
    try:
        if fcntl is None:  # pragma: no cover - non-POSIX platform
            yield True
            return

        deadline = time.monotonic() + max(timeout, 0.0)
        acquired = False
        while True:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(_LOCK_POLL_SECONDS)

        if not acquired:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


class ClaudeIntegrationConfig(BaseModel):
    """Settings for the Claude Code integration.

    Attributes:
        nudge_cooldown_seconds: Minimum seconds between two hook
            nudges, so search-heavy turns are not spammed.
        nudge_tools: Tool names the PreToolUse nudge applies to.
    """

    nudge_cooldown_seconds: int = Field(default=60, ge=0)
    nudge_tools: list[str] = Field(default_factory=lambda: ["Grep", "Glob", "Read", "Bash"])


def validate_namespace_name(name: str) -> str:
    """Validate a federated namespace name.

    Names address a whole wiki plane on the CLI (``--ns <name>``) and
    prefix foreign page ids (``<name>::<id>``), so they must be free of
    the ``::`` separator and must not collide with the routing keywords
    ``all`` / ``local``.

    Args:
        name: Candidate namespace name.

    Returns:
        The validated name, unchanged.

    Raises:
        ValueError: When the name is empty, reserved, contains ``::``,
            or does not match ``^[A-Za-z0-9][A-Za-z0-9_.:-]*$``.
    """
    if not name:
        raise ValueError("Namespace name must not be empty")
    if name in RESERVED_NAMESPACE_NAMES:
        raise ValueError(
            f"Namespace name {name!r} is reserved " f"(reserved: {', '.join(sorted(RESERVED_NAMESPACE_NAMES))})"
        )
    if NS_SEPARATOR in name:
        raise ValueError(
            f"Namespace name {name!r} must not contain {NS_SEPARATOR!r} "
            "— it separates the namespace from the page id"
        )
    if not _NAMESPACE_NAME_RE.match(name):
        raise ValueError(f"Invalid namespace name {name!r}: must match " f"{_NAMESPACE_NAME_RE.pattern}")
    return name


class WikiNamespaceConfig(BaseModel):
    """One federated namespace: a named pointer to another wiki plane.

    Exactly one of :attr:`path`, :attr:`store`, :attr:`database` or
    :attr:`vault` must be set — that choice is the entry's :attr:`kind`
    and decides how :func:`parrot.knowledge.wiki.federation.resolve_namespaces`
    opens it.

    Relative ``path`` / ``store`` / ``vault`` values are resolved against
    the directory of the registry that declares them: the repo root for
    entries in ``.parrot/wiki.json``, and ``PARROT_HOME`` (``~/.parrot``)
    for entries in the global ``wikis.json`` — see
    :func:`resolve_entry_base`.

    Attributes:
        path: Root of another wiki project (its ``.parrot/wiki.json`` is
            loaded to find the plane).
        store: Pre-built store directory (holds ``wiki.db`` for sqlite).
        backend: Backend used for a ``store`` entry; forced to
            ``arangodb`` when :attr:`database` is set and ``backend`` was
            left at its ``sqlite``/``memory`` default. An explicit
            non-built-in value (a satellite-registered backend, FEAT-449
            M7 — see ``wiki/store.py``'s ``register_wiki_backend``)
            survives unchanged on a ``database`` entry.
        database: ArangoDB database name holding the plane.
        credentials_env: Env var prefix for ArangoDB credentials.
        vault: Obsidian vault root; resolved exactly like :attr:`path`.
        description: Human-readable purpose, shown by ``ns list`` and
            reserved for v2 intent routing.
        weight: Multiplier applied to this namespace's normalised scores
            when merging broadcast results.
    """

    model_config = ConfigDict(extra="forbid")

    path: str | None = Field(default=None, description="Another wiki project root")
    store: str | None = Field(default=None, description="Pre-built store directory")
    backend: str = Field(
        default="sqlite",
        description=(
            "Backend for a `store`/`database` entry. Built-in values: "
            "'sqlite', 'memory', 'arangodb'. Also accepts a name "
            "registered via wiki/store.py's register_wiki_backend "
            "(FEAT-449 M7). Validated against the wiki backend registry "
            "when the config is loaded; an unknown name raises a "
            "ValueError listing the registered backends."
        ),
    )
    database: str | None = Field(default=None, description="ArangoDB database name")
    credentials_env: str = Field(
        default="ARANGODB",
        description="Env var prefix for ArangoDB credentials",
    )
    vault: str | None = Field(default=None, description="Obsidian vault root")
    description: str = Field(default="", description="Shown by `wikitoolkit ns list`")
    weight: float = Field(default=1.0, ge=0.0, le=1.0)
    overlay_prefixes: list[str] = Field(
        default_factory=list,
        description=(
            "Id kinds owned by this namespace (FEAT-566 M13). Non-empty makes this an "
            "overlay namespace where bare ids with these kinds route here. Bare-id routing "
            "only works when no two overlays claim the same prefix. Examples: ['issue', 'task']"
        ),
    )

    #: Source fields, in :attr:`kind` resolution order.
    _SOURCE_FIELDS = ("path", "store", "database", "vault")

    @model_validator(mode="after")
    def _check_exactly_one_source(self) -> WikiNamespaceConfig:
        """Enforce exactly one source field and derive the backend."""
        present = [name for name in ("path", "store", "database", "vault") if getattr(self, name)]
        if len(present) != 1:
            raise ValueError(
                "Exactly one of path / store / database / vault must be set " f"(got: {', '.join(present) or 'none'})"
            )
        if self.database and ("backend" not in self.model_fields_set or self.backend in ("sqlite", "memory")):
            # A `database` entry is ArangoDB by construction — UNLESS the
            # caller explicitly named a non-built-in (satellite-registered,
            # FEAT-449 M7) backend, which survives untouched. A local kind
            # (sqlite/memory, e.g. the CLI default) cannot open a `database`
            # source, so it is coerced as well.
            object.__setattr__(self, "backend", "arangodb")
        return self

    @property
    def kind(self) -> Literal["path", "store", "database", "vault"]:
        """Which source field this entry uses."""
        for name in ("path", "store", "database", "vault"):
            if getattr(self, name):
                return name  # type: ignore[return-value]
        # Unreachable: the model validator guarantees exactly one.
        raise ValueError("Namespace entry has no source field")

    @property
    def target(self) -> str:
        """The value of the active source field (path / store / db / vault)."""
        return str(getattr(self, self.kind))


class InboxConfig(BaseModel):
    """Repository-contained inbox, archive and projection settings (FEAT-626)."""

    dir: str = Field(default="inbox", description="Inbox directory, absolute or relative to the project root.")
    archive_dir: str = Field(
        default=f"{PARROT_DIR}/archive", description="Archive directory, absolute or relative to the project root."
    )
    rejected_subdir: str = Field(default="rejected", description="Single-segment rejected folder under the archive.")
    markdown_dir: str | None = Field(
        default=None, description="Markdown projection directory; defaults to <storage_dir>/inbox."
    )
    date_format: str = Field(default="%Y-%m-%d", description="strftime format for dated archive folders.")
    stage_git: bool = Field(default=True, description="Stage archived and projected files in git.")
    max_candidates: int = Field(default=20, ge=1, le=100, description="Maximum candidates per run.")
    lock_timeout: float = Field(default=30.0, ge=0.0, description="Seconds to wait for the inbox lock.")
    stability_window: float = Field(
        default=3.0,
        ge=0.0,
        le=300.0,
        description="Seconds a candidate's size and mtime must stay unchanged before ingestion (0 disables the gate).",
    )
    stability_poll_interval: float = Field(
        default=1.5,
        gt=0.0,
        le=60.0,
        description="Seconds between the size/mtime samples that prove a candidate is stable.",
    )

    @model_validator(mode="after")
    def _validate_layout(self) -> "InboxConfig":
        """Reject empty paths and unsafe rejected subdirectory names."""
        if not self.dir.strip():
            raise ValueError("inbox.dir must not be empty")
        if not self.archive_dir.strip():
            raise ValueError("inbox.archive_dir must not be empty")
        rejected = self.rejected_subdir
        if not rejected.strip() or "/" in rejected or "\\" in rejected or ".." in rejected:
            raise ValueError("inbox.rejected_subdir must be a single path segment without separators or '..'")
        if self.stability_window > 0 and self.stability_poll_interval > self.stability_window:
            raise ValueError("inbox.stability_poll_interval must not exceed inbox.stability_window")
        return self


def validate_inbox_paths(root: Path, inbox: Path, archive: Path, markdown: Path) -> None:
    """Validate that inbox, archive and markdown paths are safe and disjoint.

    Pure path arithmetic (symlinks are resolved, nothing is created).

    Args:
        root: Repository root.
        inbox: Resolved inbox directory.
        archive: Resolved archive directory.
        markdown: Resolved markdown projection directory.

    Raises:
        WikiConfigError: When a path escapes ``root`` or two paths are equal or nested.
    """
    resolved_root = root.resolve()
    named = {"inbox": inbox.resolve(), "archive": archive.resolve(), "markdown": markdown.resolve()}
    for name, path in named.items():
        if path != resolved_root and not path.is_relative_to(resolved_root):
            raise WikiConfigError(f"inbox config: {name} path {path} escapes the repository root {resolved_root}")
        if path == resolved_root:
            raise WikiConfigError(f"inbox config: {name} path must not be the repository root")
    names = list(named)
    for i, first in enumerate(names):
        for second in names[i + 1 :]:
            a, b = named[first], named[second]
            if a == b or a.is_relative_to(b) or b.is_relative_to(a):
                raise WikiConfigError(f"inbox config: {first} ({a}) and {second} ({b}) must not be equal or nested")


class ObsidianSyncConfig(BaseModel):
    """Settings for ``wikitoolkit sync obsidian`` (wiki plane -> vault mirror).

    Declares WHAT is mirrored into the Obsidian vault and WHERE it lands:
    which page categories are synchronized and which vault folder each
    category maps onto. Lives under ``obsidian_sync`` in
    ``.parrot/wiki.json`` (and can be overridden per environment via the
    :class:`WikiEnvOverlay`).

    Attributes:
        vault_dir: Target Obsidian vault root. Falls back to the project's
            :attr:`WikiProjectConfig.vault_dir` (then to the project root
            itself when it is a vault) via ``resolve_vault_dir``.
        root_folder: Vault-relative folder all synced notes live under.
            Keeps the mirror clearly separated from hand-written notes.
        categories: Page categories to synchronize. Empty means every
            category found in the plane.
        folders: Category -> vault folder overrides. A category not named
            here defaults to its pluralized directory name (the same
            convention as the OKF export: ``entity`` -> ``entities/``).
        namespaces: Which wiki planes to mirror: ``"local"`` (the
            project's own plane, the default) and/or the names of declared
            federated namespaces. ``"all"`` expands to the local plane
            plus every declared namespace.
        prune: Also delete previously synced notes whose page no longer
            exists (or is no longer selected). Only notes carrying the
            sync marker frontmatter are ever deleted.
    """

    model_config = ConfigDict(extra="forbid")

    vault_dir: str | None = Field(
        default=None,
        description="Target vault root; defaults to the project vault_dir",
    )
    root_folder: str = Field(
        default="LLM Wiki",
        description="Vault folder that holds every synced note",
    )
    categories: list[str] = Field(
        default_factory=list,
        description="Categories to sync; empty = all",
    )
    folders: dict[str, str] = Field(
        default_factory=dict,
        description="Category -> vault folder overrides",
    )
    namespaces: list[str] = Field(
        default_factory=lambda: ["local"],
        description="Planes to sync: 'local', declared namespaces, or 'all'",
    )
    prune: bool = Field(
        default=False,
        description="Delete marker-carrying notes whose page vanished",
    )

    @field_validator("root_folder", "folders")
    @classmethod
    def _validate_folders(cls, value: Any) -> Any:
        """Reject absolute or escaping folder values at load time."""
        candidates = value.values() if isinstance(value, dict) else [value]
        for folder in candidates:
            clean = str(folder).replace("\\", "/")
            if clean.startswith("/") or ".." in clean.split("/"):
                raise ValueError(f"Obsidian sync folder {folder!r} must be vault-relative " "and must not contain '..'")
        return value

    @field_validator("namespaces")
    @classmethod
    def _validate_plane_names(cls, value: list[str]) -> list[str]:
        """Allow 'local'/'all' plus valid namespace names."""
        for name in value:
            if name in ("local", "all"):
                continue
            validate_namespace_name(name)
        return value


class GlobalWikiRegistry(BaseModel):
    """The per-user namespace registry stored at ``PARROT_HOME/wikis.json``.

    Attributes:
        version: Schema version of the registry file.
        namespaces: Namespace name -> entry.
    """

    model_config = ConfigDict(extra="forbid")

    version: int = Field(default=1, ge=1)
    namespaces: dict[str, WikiNamespaceConfig] = Field(default_factory=dict)

    @field_validator("namespaces")
    @classmethod
    def _validate_names(cls, value: dict[str, WikiNamespaceConfig]) -> dict[str, WikiNamespaceConfig]:
        for name in value:
            validate_namespace_name(name)
        return value


DEFAULT_TICKET_STATUS_MAP: dict[str, str] = {
    "To Do": "open",
    "Open": "open",
    "Backlog": "open",
    "In Progress": "in-progress",
    "Blocked": "blocked",
    "In Review": "in-review",
    "Code Review": "in-review",
    "Done": "closed",
    "Closed": "closed",
    "Resolved": "closed",
}

# Canonical ticket statuses (mirror of ``entities.STATUS_BY_TYPE["ticket"]``). Duplicated here on purpose so this
# module never imports the entities/standup packages on the startup/hook fast path.
_CANONICAL_TICKET_STATUSES: frozenset[str] = frozenset({"open", "in-progress", "blocked", "in-review", "closed"})


class StandupIdentityConfig(BaseModel):
    """Explicit non-secret wiki/Jira identity and task-assignment aliases.

    Attributes:
        wiki: Wiki identity (``human:<user>``); resolved automatically when omitted.
        jira_account_id: Jira account id used for personal ticket filtering.
        jira_display_name: Jira display name, used as a fallback match only.
        aliases: Extra ``assigned_to`` values treated as "me" in the task index.
    """

    model_config = ConfigDict(extra="forbid")

    wiki: str | None = None
    jira_account_id: str | None = None
    jira_display_name: str | None = None
    aliases: list[str] = Field(default_factory=list)


class StandupConfig(BaseModel):
    """Daily and period brief settings, safe to import on the hook fast path.

    Attributes:
        default_language: Brief language (``en`` or ``es``).
        horizon_days: Look-ahead/look-back window in days (1-90).
        timezone: IANA timezone name; ``None`` means system local.
        week_start: First day of the week for period briefs.
        out_dir: Output directory for brief files; ``None`` uses the default.
        me: Personal identity used to filter briefs.
        ticket_status_map: Raw Jira status name to canonical ticket status.
        project_map: Jira key / SDD slug to project page id or label.
        stale_ticket_days: Days after which an untouched ticket is stale.
        stale_decision_days: Days after which a proposed decision is stale.
        llm_env: Environment variable naming the lightweight summarisation model.
    """

    model_config = ConfigDict(extra="forbid")

    default_language: Literal["en", "es"] = "en"
    horizon_days: int = Field(default=7, ge=1, le=90)
    timezone: str | None = None
    week_start: Literal["monday", "sunday"] = "monday"
    out_dir: str | None = None
    me: StandupIdentityConfig = Field(default_factory=StandupIdentityConfig)
    ticket_status_map: dict[str, str] = Field(default_factory=lambda: dict(DEFAULT_TICKET_STATUS_MAP))
    project_map: dict[str, str] = Field(default_factory=dict)
    stale_ticket_days: int = 10
    stale_decision_days: int = 14
    llm_env: str = "WIKI_LIGHTWEIGHT_MODEL"

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, value: str | None) -> str | None:
        """Reject names that are not valid IANA timezones."""
        if value is not None:
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
                raise ValueError(f"Invalid IANA timezone {value!r}") from exc
        return value

    @field_validator("ticket_status_map")
    @classmethod
    def _validate_ticket_status_map(cls, value: dict[str, str]) -> dict[str, str]:
        """Require every mapped value to be a canonical ticket status."""
        bad = sorted({v for v in value.values() if v not in _CANONICAL_TICKET_STATUSES})
        if bad:
            raise ValueError(
                f"Non-canonical ticket status value(s) {bad}; allowed: {sorted(_CANONICAL_TICKET_STATUSES)}"
            )
        return value


class WikiRemoteConfig(BaseModel):
    """Remote wikitoolkit MCP server this repository proxies to (FEAT-569).

    Attributes:
        url: Absolute ``http(s)`` URL of ONE wiki mount, e.g.
            ``https://wiki.example.com/mcp/parrot`` (trailing slash stripped).
        token_env: Environment variable holding the bearer token.
        timeout: Per-call timeout in seconds.
        actor: Explicit ``X-Wiki-Actor`` value; ``None`` derives it from the
            local identity at call time.
        verify_tls: Whether the client verifies the server certificate.
    """

    url: str
    token_env: str = Field(default="WIKITOOLKIT_TOKEN", min_length=1)
    timeout: float = Field(default=30.0, ge=1.0, le=600.0)
    actor: str | None = None
    verify_tls: bool = True

    @field_validator("url")
    @classmethod
    def _absolute_http_url(cls, value: str) -> str:
        """Require an absolute ``http://`` / ``https://`` URL."""
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"remote.url must be an absolute http(s) URL, got {value!r}")
        return value.rstrip("/")


def _check_backend_name(value: str | None) -> str | None:
    """Validate a backend name against the wiki backend registry (``None`` passes through)."""
    if value is None:
        return None
    from parrot.knowledge.wiki.store import wiki_backend_names  # lazy: avoid import cycle

    names = wiki_backend_names()
    if value not in names:
        raise ValueError(f"Unknown wiki storage backend {value!r} — expected one of {', '.join(map(repr, names))}")
    return value


class WikiProjectConfig(BaseModel):
    """Repository-level wiki configuration (``.parrot/wiki.json``).

    Attributes:
        wiki_name: Wiki identifier; defaults to the repo directory name.
        storage_dir: Wiki storage directory, relative to the repo root.
        glossary_source: Tracked Markdown term directory, relative to the
            project root.
        backend: Retrieval-plane backend (``sqlite``, ``memory``, or
            ``arangodb``).
        include_suffixes: File suffixes scanned into the wiki; empty
            means the scanner defaults.
        exclude_dirs: Extra directory names pruned during scans.
        body_max_chars: Cap on stored page body length.
        max_file_kb: Files larger than this many KiB are skipped.
        claude: Claude Code integration settings.
        sync_graph: When ``True``, authoring commands (``remember`` /
            ``link``) also mirror their writes into the project's
            GraphIndex plane (``.parrot/graph/``) as audited commits.
        remote: Remote wikitoolkit MCP server configuration.
        arango_database: ArangoDB database name for the ``arangodb``
            backend; defaults to ``wiki_{wiki_name}`` when omitted.
        arango_credentials_env: Env var prefix used to resolve ArangoDB
            credentials (e.g. ``ARANGODB`` -> ``ARANGODB_HOST``,
            ``ARANGODB_PASSWORD``, ...).
        arango_text_analyzer: ArangoSearch text analyzer used for the
            pages view's full-text search (e.g. ``"text_en"``).
        namespaces: Federated namespaces declared by this repository,
            keyed by namespace name. Merged with the global registry
            (repo entries win) by :func:`merge_namespaces`. Written only
            by ``wikitoolkit ns add``.
        obsidian_sync: Settings for ``wikitoolkit sync obsidian`` —
            which categories are mirrored into the Obsidian vault and
            which folder each category maps onto.
        decisions: ADR decision-plane settings (FEAT-578): discovery
            globs, inventory bound, and the opt-in candidate-generation
            budget. Generation is disabled by default.
        schema_plane: SQL schema plane settings (FEAT-600); read from and
            written to the ``"schema"`` key of ``wiki.json``.
        standup: Daily/period brief settings (FEAT-627).
    """

    model_config = ConfigDict(validate_by_name=True, validate_by_alias=True, serialize_by_alias=True)

    wiki_name: str = Field(default="codebase")
    storage_dir: str = Field(default=f"{PARROT_DIR}/wiki")
    glossary_source: str = Field(default="wiki/glossary")
    backend: str = Field(default="sqlite")
    include_suffixes: list[str] = Field(default_factory=list)
    exclude_dirs: list[str] = Field(default_factory=list)
    body_max_chars: int = Field(default=16_000, ge=1_000)
    max_file_kb: int = Field(default=512, ge=1)
    claude: ClaudeIntegrationConfig = Field(default_factory=ClaudeIntegrationConfig)
    sync_graph: bool = Field(default=False)
    remote: WikiRemoteConfig | None = Field(
        default=None,
        description="Proxy every tool-backed command to this remote wikitoolkit MCP server (FEAT-569).",
    )
    arango_database: str | None = Field(
        default=None,
        description="ArangoDB database name; defaults to wiki_{wiki_name}",
    )
    arango_credentials_env: str = Field(
        default="ARANGODB",
        description=("Env var prefix for credentials (e.g. ARANGODB -> " "ARANGODB_HOST, ARANGODB_PASSWORD)"),
    )
    arango_text_analyzer: str = Field(
        default="text_en",
        description="ArangoSearch text analyzer for FTS",
    )
    vault_dir: str | None = Field(
        default=None,
        description=(
            "Obsidian vault directory served by the wiki MCP server; "
            "absolute, or relative to the project root. When omitted, the "
            "project root itself is used if it is a vault (.obsidian/)."
        ),
    )
    namespaces: dict[str, WikiNamespaceConfig] = Field(
        default_factory=dict,
        description=(
            "Federated namespaces declared by this repo, keyed by name. "
            "Repo entries override same-named global registry entries."
        ),
    )
    obsidian_sync: ObsidianSyncConfig | None = Field(
        default=None,
        description=(
            "Settings for `wikitoolkit sync obsidian`: which categories "
            "sync into the vault and which folder each one maps onto."
        ),
    )
    symbol_depth: int = Field(
        default=2,
        ge=1,
        le=6,
        description=(
            "Maximum symbol nesting depth persisted as sym: pages "
            "(FEAT-498) — 1 = top-level declarations only, 2 = top-level "
            "plus direct members."
        ),
    )
    structural_backend: bool = Field(
        default=True,
        description=(
            "Kill switch for the optional ast-grep structural extraction "
            "seam (FEAT-498). When False, scanners always use their "
            "tree-sitter/heuristic tiers even if ast-grep-py is installed."
        ),
    )
    decisions: DecisionConfig = Field(
        default_factory=DecisionConfig,
        description=(
            "ADR decision-plane settings (FEAT-578): discovery globs, "
            "inventory bound, and the opt-in candidate-generation budget. "
            "Generation is disabled by default."
        ),
    )
    # Serialized as ``"schema"`` in ``wiki.json``; the attribute is named
    # ``schema_plane`` because ``schema`` shadows ``BaseModel.schema``.
    schema_plane: SchemaPlaneConfig = Field(
        default_factory=SchemaPlaneConfig,
        alias="schema",
        description="SQL schema plane settings (FEAT-600): declared sources (env NAMES only), staleness policy.",
    )
    standup: StandupConfig = Field(
        default_factory=StandupConfig,
        description="Daily/period standup brief settings (FEAT-627).",
    )
    experience: ExperienceConfig = Field(
        default_factory=ExperienceConfig,
        description="Experience-memory thresholds and hook runtime bounds (FEAT-887).",
    )
    sqlite_busy_timeout: float = Field(
        default=15.0,
        ge=1.0,
        le=120.0,
        description=(
            "Seconds a SQLite connection waits for the writer lock before "
            "giving up (FEAT-557). Bounds the wait for every wiki reader "
            "and writer on this plane; an exhausted wait surfaces as a "
            "typed WikiStoreBusy rather than 'database is locked'."
        ),
    )
    sqlite_performance_pragmas: bool = Field(
        default=False,
        description=(
            "Opt-in memory-oriented SQLite pragmas (mmap_size, cache_size, "
            "temp_store) (FEAT-557). Off by default so that N concurrent "
            "agents do not each map excessive memory. The safe pragmas "
            "(busy_timeout, synchronous=NORMAL, 64 MiB journal_size_limit) "
            "are always applied and are not gated by this flag."
        ),
    )
    inbox: InboxConfig = Field(
        default_factory=InboxConfig,
        description="Inbox autonomous-ingestion settings (FEAT-626).",
    )

    @field_validator("namespaces")
    @classmethod
    def _validate_namespace_names(cls, value: dict[str, WikiNamespaceConfig]) -> dict[str, WikiNamespaceConfig]:
        """Reject reserved/invalid namespace names at load time."""
        for name in value:
            validate_namespace_name(name)
        return value

    def graph_path(self, root: Path) -> Path:
        """Directory of the project's GraphIndex plane (``.parrot/graph``)."""
        return root / PARROT_DIR / "graph"

    def ledger_path(self, root: Path) -> Path:
        """Directory of the shared SDD work ledger (``.parrot/ledger``, FEAT-566).

        Args:
            root: Shared root (main checkout), not necessarily a linked
                worktree's own root — see ``find_shared_root``.

        Returns:
            ``<root>/.parrot/ledger``.
        """
        return root / PARROT_DIR / "ledger"

    def glossary_path(self, root: Path) -> Path:
        """Directory of the repository glossary plane (``.parrot/glossary``, FEAT-917).

        Args:
            root: Shared root (main checkout).

        Returns:
            ``<root>/.parrot/glossary``.
        """
        return root / PARROT_DIR / "glossary"

    def schema_path(self, root: Path) -> Path:
        """Directory of the shared SQL schema plane (``.parrot/schema``, FEAT-600).

        Args:
            root: Shared root (main checkout) — see ``find_shared_root``.

        Returns:
            ``<root>/.parrot/schema``.
        """
        return root / PARROT_DIR / "schema"

    def storage_path(self, root: Path) -> Path:
        """Resolve the wiki storage directory against the repo root."""
        storage = Path(self.storage_dir)
        return storage if storage.is_absolute() else root / storage

    def db_path(self, root: Path) -> Path:
        """Path of the SQLite retrieval plane (sqlite backend)."""
        return self.storage_path(root) / "wiki.db"

    def inbox_path(self, root: Path) -> Path:
        """Resolve inbox.dir against the repository root."""
        path = Path(self.inbox.dir)
        return path if path.is_absolute() else root / path

    def archive_path(self, root: Path) -> Path:
        """Resolve inbox.archive_dir against the repository root."""
        path = Path(self.inbox.archive_dir)
        return path if path.is_absolute() else root / path

    def inbox_markdown_path(self, root: Path) -> Path:
        """Resolve the explicit projection path, or ``storage_path(root)/inbox`` when unset."""
        if self.inbox.markdown_dir is None:
            return self.storage_path(root) / "inbox"
        path = Path(self.inbox.markdown_dir)
        return path if path.is_absolute() else root / path

    @field_validator("backend")
    @classmethod
    def _validate_backend(cls, value: str) -> str:
        """Check ``backend`` against the wiki backend registry."""
        return _check_backend_name(value)  # type: ignore[return-value]

    def is_built(self, root: Path) -> bool:
        """Whether the retrieval plane exists for this repo.

        Driven by the registered backend's ``kind``: an optional
        ``is_built`` hook (lazy ``"module:attr"`` path, called as
        ``hook(config, root)``) wins; ``server`` backends are hosted
        remotely so there is no local artifact to probe (their store's
        idempotent ``initialize()`` creates the plane on first use);
        ``local`` backends probe the sqlite file or the markdown bundle.
        """
        from parrot.knowledge.wiki.store import wiki_backend_spec  # lazy: avoid import cycle

        spec = wiki_backend_spec(self.backend)
        if spec.is_built:
            import importlib

            module_name, _, attr = spec.is_built.partition(":")
            hook = getattr(importlib.import_module(module_name), attr)
            return bool(hook(self, root))
        if spec.kind == "server":
            return True
        if self.backend == "sqlite":
            return self.db_path(root).exists()
        return (self.storage_path(root) / "pages").exists()


def _navconfig() -> Any | None:
    """Return navconfig's ``config``, importing it for its side effect.

    ``navconfig`` is what copies ``env/.env`` into ``os.environ``: a
    process that never imports it sees none of those values. Reading
    ``os.environ`` alone was therefore silently wrong outside the CLI —
    a wiki configured against a remote ArangoDB resolved to
    ``127.0.0.1:8529`` in any script that imported this module without
    (transitively) importing navconfig, and the resulting connection
    error named the loopback address, not the missing loader.

    Kept a lazy, tolerant import: this module is deliberately
    dependency-light so the Claude Code PreToolUse hook can import it
    cheaply, and navconfig is not needed to read ``wiki.json``.

    Returns:
        navconfig's ``config`` object, or ``None`` when navconfig is not
        importable (callers then fall back to their own defaults).
    """
    try:
        from navconfig import config as nav_config
    except Exception:  # noqa: BLE001 — a broken env file must not break the hook
        # Deliberately broad: navconfig raises more than ImportError when
        # its env files are missing or malformed, and this module is on the
        # PreToolUse hook's import path.
        logger.debug("navconfig unavailable; reading os.environ only")
        return None
    return nav_config


def resolve_setting(
    key: str,
    *,
    default: Any = None,
    explicit: Any = None,
    project_defaults: Mapping[str, Any] | None = None,
) -> Any:
    """Resolve a setting from explicit, environment, navconfig, project, and default values.

    ``None`` means that a source does not provide the setting. Falsey values
    such as ``False``, ``0``, and ``""`` are preserved. navconfig remains an
    optional, lazy dependency; failures there are handled by :func:`_navconfig`.

    Args:
        key: Setting name to resolve.
        default: Value returned when no source provides ``key``.
        explicit: Explicit caller-supplied value.
        project_defaults: Optional defaults already read by the caller.

    Returns:
        The first non-``None`` value in precedence order.
    """
    if explicit is not None:
        return explicit
    if key in os.environ:
        return os.environ[key]
    nav_config = _navconfig()
    if nav_config is not None:
        value = nav_config.get(key)
        if value is not None:
            return value
    if project_defaults is not None and project_defaults.get(key) is not None:
        return project_defaults[key]
    return default


def _env_credential(key: str, default: Any) -> Any:
    """Resolve one credential key through :func:`resolve_setting`.

    ``os.environ`` wins so an explicit ``export`` (or a test's
    ``monkeypatch.setenv`` / ``delenv``) always overrides what the env
    files say. navconfig is consulted second — importing it is also what
    makes ``env/.env`` reach ``os.environ`` in the first place.

    Args:
        key: Full variable name, e.g. ``"ARANGODB_HOST"``.
        default: Returned when neither source has the key.

    Returns:
        The resolved value, or ``default``.
    """
    return resolve_setting(key, default=default)


def resolve_arango_params(config: WikiProjectConfig) -> dict[str, Any]:
    """Resolve ArangoDB connection params from the environment.

    Credentials are never hardcoded in ``wiki.json`` — only the env var
    prefix (:attr:`WikiProjectConfig.arango_credentials_env`, default
    ``"ARANGODB"``) and the database name are configurable there. This
    mirrors the established ``ARANGODB_*`` convention used elsewhere in
    the codebase (e.g. ``graphindex/loader.py``).

    Each variable resolves through :func:`_env_credential`:
    ``os.environ`` first, then navconfig (which is what loads
    ``env/.env``), then the built-in default. The host is required so a
    missing setting never silently selects loopback.

    Args:
        config: Project config carrying the ArangoDB backend settings.

    Returns:
        Connection params dict for ``AsyncDB("arangodb", params=...)``:
        ``host``, ``port``, ``protocol``, ``username``, ``password``,
        ``database``. Types are normalised regardless of source — every
        field a ``str`` except the ``int`` port.
    """
    prefix = config.arango_credentials_env
    host = _env_credential(f"{prefix}_HOST", None)
    if host is None:
        raise ValueError(f"Missing required ArangoDB setting: {prefix}_HOST")
    return {
        "host": str(host),
        "port": int(_env_credential(f"{prefix}_PORT", 8529)),
        "protocol": str(_env_credential(f"{prefix}_PROTOCOL", "http")),
        "username": str(_env_credential(f"{prefix}_USERNAME", "root")),
        "password": str(_env_credential(f"{prefix}_PASSWORD", "")),
        "database": config.arango_database or f"wiki_{config.wiki_name}",
    }


def resolve_vault_dir(
    root: Path,
    config: WikiProjectConfig,
    override: str | Path | None = None,
) -> Path | None:
    """Resolve the Obsidian vault directory for a wiki project.

    Precedence: explicit ``override`` > ``config.vault_dir`` (resolved
    against ``root`` when relative) > ``root`` itself when it is a vault
    (contains an ``.obsidian/`` directory).

    Args:
        root: Project root directory.
        config: Project configuration.
        override: Optional per-call vault path (e.g. a tool argument).

    Returns:
        The resolved, existing vault directory, or ``None`` when no vault
        is configured/detected (a configured-but-missing directory is
        logged and treated as absent).
    """
    from parrot.knowledge.wiki.vault_scan import is_obsidian_vault

    candidate: Path | None = None
    if override:
        candidate = Path(override).expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
    elif config.vault_dir:
        candidate = Path(config.vault_dir).expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
    elif is_obsidian_vault(root):
        candidate = root

    if candidate is None:
        return None
    candidate = candidate.resolve()
    if not candidate.is_dir():
        logger.warning("Configured Obsidian vault directory does not exist: %s", candidate)
        return None
    return candidate


def sqlite_policy_from_config(config: "WikiProjectConfig") -> "SQLitePragmaPolicy":
    """Build the SQLite connection policy a config asks for.

    The single mapping from persisted settings to the connection policy;
    every construction site that holds a config uses this rather than
    building a policy inline.

    Args:
        config: The project's wiki config.

    Returns:
        A validated policy carrying the configured timeout and pragma
        opt-in.
    """
    from parrot.knowledge.wiki.store import SQLitePragmaPolicy

    return SQLitePragmaPolicy(
        busy_timeout_s=config.sqlite_busy_timeout,
        performance_pragmas=config.sqlite_performance_pragmas,
    )


def config_path(root: Path) -> Path:
    """Return the config file path for a repo root."""
    return root / PARROT_DIR / CONFIG_FILENAME


def _is_temp_root(candidate: Path) -> bool:
    """True when ``candidate`` is the system temp directory itself.

    The upward walks in :func:`find_project_root` and :func:`find_shared_root` stop
    there: a stray ``/tmp/.git`` (or ``/tmp/.parrot``) left by an unrelated process
    must never turn every ``tmp_path``-based test — or any scratch checkout under the
    temp dir — into a child of a ``/tmp`` "project" (issue:1270bc83b087). Projects
    *below* the temp dir are unaffected; only the temp dir itself is excluded — not
    its ancestors, which may legitimately contain project checkouts (e.g.
    ``TMPDIR=/home/u/tmp`` must not stop the walk at ``/home/u``).

    Args:
        candidate: A resolved directory from the upward walk.

    Returns:
        Whether the walk must stop at ``candidate`` without inspecting it.
    """
    try:
        temp_root = Path(tempfile.gettempdir()).resolve()
    except (OSError, RuntimeError):
        return False
    return candidate == temp_root


def find_project_root(start: Path | None = None) -> Path | None:
    """Walk upwards from ``start`` to the nearest configured repo root.

    A directory is a wiki project root when it contains
    ``.parrot/wiki.json``; as a fallback, the nearest ``.git`` root is
    returned so ``wikitoolkit build`` can bootstrap a fresh repo. The walk
    never inspects the system temp directory or its ancestors
    (:func:`_is_temp_root`).

    Args:
        start: Directory to start from (defaults to CWD).

    Returns:
        The project root, or ``None`` when neither marker is found.
    """
    current = (start or Path.cwd()).resolve()
    git_root: Path | None = None
    for candidate in (current, *current.parents):
        if _is_temp_root(candidate):
            break
        if config_path(candidate).exists():
            return candidate
        if git_root is None and (candidate / ".git").exists():
            git_root = candidate
    return git_root


class WikiConfigError(ValueError):
    """Raised when an existing ``.parrot/wiki.json`` cannot be used."""


def load_project_config(root: Path) -> WikiProjectConfig:
    """Load the repo's wiki config.

    Args:
        root: Repository root.

    Returns:
        Parsed config; defaults (with ``wiki_name`` set to the repo
        directory name) when no config file exists.

    Raises:
        WikiConfigError: When a config file exists but is invalid —
            silently substituting defaults would let the next
            ``save_project_config`` clobber the user's settings.
    """
    path = config_path(root)
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return WikiProjectConfig.model_validate(data)
        except (OSError, ValueError) as exc:
            raise WikiConfigError(f"Invalid wiki config at {path} — fix or remove it: {exc}") from exc
    return WikiProjectConfig(wiki_name=root.name or "codebase")


def save_project_config(root: Path, config: WikiProjectConfig) -> Path:
    """Persist the wiki config to ``.parrot/wiki.json``.

    Args:
        root: Repository root.
        config: Config to write.

    Returns:
        The path written.
    """
    path = config_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(config.model_dump(mode="json"), indent=2) + "\n",
        encoding="utf-8",
    )
    return path


class WikiEnvOverlay(BaseModel):
    """A partial :class:`WikiProjectConfig` layered per-environment.

    Every field is optional: only the settings the overlay wants to
    override are set, and everything else falls back to the committed
    base ``.parrot/wiki.json`` (see :func:`load_effective_config`).

    Deliberately carries **no** credential/host/port/password fields —
    those always resolve via navconfig from ``env/{ENV}/.env``
    (:func:`resolve_arango_params`). ``extra="forbid"`` makes an
    accidental (or malicious) secret-like key in an overlay file a hard
    load-time failure instead of a silent pass-through.

    Attributes:
        backend: Retrieval-plane backend for this environment.
        storage_dir: Wiki storage directory override.
        arango_database: ArangoDB database name override.
        arango_credentials_env: Env var prefix override.
        arango_text_analyzer: ArangoSearch text analyzer override.
        namespaces: Namespace overrides, merged per-key over the base
            (see :func:`load_effective_config`) rather than replacing
            the whole mapping.
        vault_dir: Obsidian vault directory override.
        obsidian_sync: Obsidian sync settings override (replaced
            wholesale, like every non-namespace overlay field).
        sync_graph: GraphIndex mirroring override.
        body_max_chars: Page body length cap override.
        max_file_kb: Scanned file size cap override.
        include_suffixes: Scanned file suffixes override.
        exclude_dirs: Extra pruned directory names override.
        claude: Claude Code integration settings override.
        remote: Remote wikitoolkit MCP server configuration override.
        standup: Standup settings override (replaced wholesale).
    """

    model_config = ConfigDict(extra="forbid")

    backend: str | None = None
    storage_dir: str | None = None
    arango_database: str | None = None
    arango_credentials_env: str | None = None
    arango_text_analyzer: str | None = None
    namespaces: dict[str, WikiNamespaceConfig] | None = None
    vault_dir: str | None = None
    obsidian_sync: ObsidianSyncConfig | None = None
    sync_graph: bool | None = None
    body_max_chars: int | None = Field(default=None, ge=1_000)
    max_file_kb: int | None = Field(default=None, ge=1)
    include_suffixes: list[str] | None = None
    exclude_dirs: list[str] | None = None
    claude: ClaudeIntegrationConfig | None = None
    remote: WikiRemoteConfig | None = None
    standup: StandupConfig | None = None
    inbox: InboxConfig | None = None

    @field_validator("backend")
    @classmethod
    def _validate_backend(cls, value: str | None) -> str | None:
        """Check ``backend`` against the wiki backend registry."""
        return _check_backend_name(value)

    @field_validator("namespaces")
    @classmethod
    def _validate_namespace_names(
        cls, value: dict[str, WikiNamespaceConfig] | None
    ) -> dict[str, WikiNamespaceConfig] | None:
        """Reject reserved/invalid namespace names at load time."""
        if value is not None:
            for name in value:
                validate_namespace_name(name)
        return value


class WikiEffectiveConfig(BaseModel):
    """The config actually in effect, with provenance.

    Attributes:
        config: The merged result — base :class:`WikiProjectConfig`
            with the active environment's overlay applied, if any.
        env: The resolved environment name (see :func:`resolve_wiki_env`).
        overlay_path: The overlay file that was merged in, or ``None``
            when no overlay exists for ``env`` and ``config`` is the
            base config unchanged.
    """

    model_config = ConfigDict(extra="forbid")

    config: WikiProjectConfig
    env: str
    overlay_path: Path | None = None


def resolve_wiki_env(env: str | None = None) -> str:
    """Resolve the active wiki environment name.

    Precedence: explicit ``env`` argument > ``WIKI_ENV`` > ``ENV`` >
    ``"local"``. Environment variables are read on *every* call (never
    cached at import time — the same discipline as :func:`parrot_home`)
    so tests can ``monkeypatch.setenv``/``delenv`` freely.

    ``WIKI_ENV`` is the escape hatch for when the wiki plane and the
    navconfig credential environment must differ; unset, plane
    selection defaults to ``"local"`` even though navconfig's own
    convention treats no ``ENV`` as ``dev`` — deliberate divergence
    (plane selection is not credential selection).

    Args:
        env: Explicit override, taking precedence over both env vars.

    Returns:
        The resolved environment name.

    Raises:
        WikiConfigError: When the resolved name does not match the
            namespace charset rule (``^[A-Za-z0-9][A-Za-z0-9_.:-]*$``)
            used elsewhere for safe, filename-embeddable identifiers.
    """
    value = env or os.environ.get("WIKI_ENV") or os.environ.get("ENV") or "local"
    if not _NAMESPACE_NAME_RE.match(value):
        raise WikiConfigError(f"Invalid wiki environment name {value!r}: must match " f"{_NAMESPACE_NAME_RE.pattern}")
    return value


def overlay_path(root: Path, env: str) -> Path:
    """Return the per-environment overlay config path for a repo root."""
    return root / PARROT_DIR / f"wiki.{env}.json"


REMOTE_URL_ENV = "WIKITOOLKIT_REMOTE_URL"


def resolve_remote(config: WikiProjectConfig) -> WikiRemoteConfig | None:
    """Return the effective remote for this repository, or ``None`` for local mode.

    Precedence: ``WIKITOOLKIT_REMOTE_URL`` (overrides only the URL; the other
    fields come from ``config.remote`` when set, else defaults) > ``config.remote`` > ``None``.

    Args:
        config: The already-merged effective project config.

    Returns:
        The remote to proxy to, or ``None`` when the CLI/MCP must stay local.
    """
    override = os.environ.get(REMOTE_URL_ENV, "").strip()
    if override:
        base = config.remote.model_dump() if config.remote is not None else {}
        return WikiRemoteConfig(**{**base, "url": override})
    return config.remote


def load_effective_config(root: Path, env: str | None = None) -> WikiEffectiveConfig:
    """Load the base config, merged with the active environment's overlay.

    The base ``.parrot/wiki.json`` is loaded via :func:`load_project_config`
    unchanged. If ``root/.parrot/wiki.{env}.json`` exists, it is parsed as
    a :class:`WikiEnvOverlay` and shallow-merged on top: every set overlay
    field overrides the base field of the same name, except ``namespaces``
    which is merged per-key (overlay entries win; base entries the overlay
    does not name survive).

    A missing overlay is not an error — it means "use the base
    unchanged" and is reported via ``overlay_path=None``.

    Args:
        root: Repository root.
        env: Explicit environment override; defaults to
            :func:`resolve_wiki_env`'s resolution.

    Returns:
        The merged effective config with provenance.

    Raises:
        WikiConfigError: When the overlay file exists but is invalid
            JSON or fails the :class:`WikiEnvOverlay` schema — naming
            the overlay file. A typo must never silently retarget an
            environment at the wrong plane.
    """
    resolved_env = resolve_wiki_env(env)
    base = load_project_config(root)
    path = overlay_path(root, resolved_env)
    if not path.exists():
        return WikiEffectiveConfig(config=base, env=resolved_env, overlay_path=None)

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        overlay = WikiEnvOverlay.model_validate(data)
    except (OSError, ValueError) as exc:
        raise WikiConfigError(f"Invalid wiki overlay at {path} — fix or remove it: {exc}") from exc

    # Built from the overlay's own (already-validated) attribute values —
    # NOT `overlay.model_dump()` — because `model_copy(update=...)` never
    # re-validates: a dumped nested model (e.g. `claude`) would land on
    # `merged` as a plain dict instead of a `ClaudeIntegrationConfig`.
    updates = {
        name: value
        for name in overlay.__class__.model_fields
        if name != "namespaces" and (value := getattr(overlay, name)) is not None
    }
    merged = base.model_copy(update=updates)
    if overlay.namespaces is not None:
        merged_namespaces = dict(merged.namespaces)
        merged_namespaces.update(overlay.namespaces)
        merged = merged.model_copy(update={"namespaces": merged_namespaces})

    return WikiEffectiveConfig(config=merged, env=resolved_env, overlay_path=path)


def derive_env_overlay(base: WikiProjectConfig, env: str) -> WikiEnvOverlay:
    """Derive the overlay template auto-generated by ``wikitoolkit build``.

    ``"local"`` gets a sqlite plane — the no-VPN default. Every other
    environment mirrors the base's ArangoDB settings verbatim, including
    the *same* database name: separation between environments comes from
    per-``ENV`` server/credentials (:func:`resolve_arango_params`), never
    from a suffixed database name.

    Args:
        base: The committed base config to derive from.
        env: Target environment name.

    Returns:
        The overlay to write (via :func:`save_env_overlay`).
    """
    if env == "local":
        return WikiEnvOverlay(backend="sqlite")
    return WikiEnvOverlay(
        backend=base.backend,
        arango_database=base.arango_database,
        arango_credentials_env=base.arango_credentials_env,
        arango_text_analyzer=base.arango_text_analyzer,
    )


def save_env_overlay(root: Path, env: str, overlay: WikiEnvOverlay) -> Path:
    """Persist a per-environment overlay atomically.

    Same tmp-file + ``os.replace`` pattern as :func:`save_global_registry`
    so a crash mid-write can never leave a truncated overlay behind.

    Args:
        root: Repository root.
        env: Environment name the overlay applies to.
        overlay: Overlay to write.

    Returns:
        The path written.
    """
    target = overlay_path(root, env)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(overlay.model_dump(exclude_none=True, mode="json"), indent=2) + "\n"
    handle, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=f".wiki.{env}-", suffix=".json")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(payload)
        os.replace(tmp_path, target)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return target


def parrot_home() -> Path:
    """Directory holding per-user parrot state (``~/.parrot``).

    Honours the ``PARROT_HOME`` environment variable so tests (and users
    with an unusual home layout) can relocate the global registry. The
    value is read on every call — never cached at import time — so a
    ``monkeypatch.setenv`` in a test is always seen.

    Delegates to :func:`parrot.launcher.parrot_home` (FEAT-633).

    Returns:
        The expanded, absolute parrot home directory.
    """
    return _launcher_parrot_home()


def global_registry_path() -> Path:
    """Path of the global namespace registry (``PARROT_HOME/wikis.json``)."""
    return parrot_home() / GLOBAL_REGISTRY_FILENAME


def load_global_registry(path: Path | None = None) -> GlobalWikiRegistry:
    """Load the per-user namespace registry.

    Args:
        path: Registry file; defaults to :func:`global_registry_path`.

    Returns:
        The parsed registry, or an empty one when the file does not
        exist (the common case — the file is created only by
        ``wikitoolkit ns add --global``).

    Raises:
        WikiConfigError: When the file exists but is not valid JSON or
            does not match the schema. Substituting an empty registry
            would silently drop the user's namespaces on the next save.
    """
    target = path or global_registry_path()
    if not target.exists():
        return GlobalWikiRegistry()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return GlobalWikiRegistry.model_validate(data)
    except (OSError, ValueError) as exc:
        raise WikiConfigError(f"Invalid global wiki registry at {target} — fix or remove it: {exc}") from exc


def save_global_registry(registry: GlobalWikiRegistry, path: Path | None = None) -> Path:
    """Persist the per-user namespace registry atomically.

    The file may name private ArangoDB databases and paths outside the
    repo, so it is written ``0o600``. The write goes to a temp file in
    the same directory and is then ``os.replace``-d into place, so a
    crash mid-write can never leave a truncated registry behind.

    Args:
        registry: Registry to write.
        path: Destination; defaults to :func:`global_registry_path`.

    Returns:
        The path written.
    """
    target = path or global_registry_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(registry.model_dump(mode="json"), indent=2) + "\n"
    handle, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=".wikis-", suffix=".json")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(payload)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, target)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return target


def merge_namespaces(
    repo: dict[str, WikiNamespaceConfig],
    global_: dict[str, WikiNamespaceConfig],
) -> dict[str, tuple[WikiNamespaceConfig, str]]:
    """Merge repo and global namespace declarations.

    A repository is the more specific context, so a name declared in
    both registries resolves to the repo entry (spec G2).

    Args:
        repo: Namespaces from ``.parrot/wiki.json``.
        global_: Namespaces from ``PARROT_HOME/wikis.json``.

    Returns:
        Mapping ``name -> (config, origin)`` where ``origin`` is
        ``"repo"`` or ``"global"``.
    """
    merged: dict[str, tuple[WikiNamespaceConfig, str]] = {name: (cfg, "global") for name, cfg in global_.items()}
    merged.update({name: (cfg, "repo") for name, cfg in repo.items()})
    return merged


def resolve_entry_base(origin: str, root: Path, target: str | None = None) -> Path:
    """Directory a namespace entry's relative paths resolve against.

    A repo entry normally resolves against ``root``. Parrot's local state (``.parrot/``) lives only in
    the primary checkout, so when ``root`` is a linked worktree and a relative ``target`` is missing
    under it but present under the primary checkout, the primary checkout is the base. That lets a
    committed ``.parrot/wiki.json`` carry a machine-independent entry such as
    ``{"store": ".parrot/experience"}``.

    Args:
        origin: ``"repo"`` or ``"global"`` (as returned by
            :func:`merge_namespaces`).
        root: The repository root, used for ``"repo"`` entries.
        target: The entry's path/store/vault value, when the caller has one.

    Returns:
        The repo root (or the primary checkout, see above) for repo entries, :func:`parrot_home` for
        global ones.
    """
    if origin != "repo":
        return parrot_home()
    if not target:
        return root
    try:
        relative = Path(target).expanduser()
        if relative.is_absolute() or (root / relative).exists() or not is_linked_worktree(root / ".git"):
            return root
        shared_root = find_shared_root(root)
        if shared_root is not None and shared_root != root and (shared_root / relative).exists():
            return shared_root
    except (OSError, RuntimeError):
        return root
    return root


def resolve_git_common_dir(git_dir: Path) -> Path:
    """Resolve the common directory for a Git repository or worktree.

    For a main checkout, returns the .git directory itself.
    For a linked worktree, follows the commondir file to the shared .git directory.

    Args:
        git_dir: Path to the .git directory (may be a file in worktrees).

    Returns:
        Path to the common Git directory containing the objects and refs.
    """
    if not git_dir.exists():
        raise FileNotFoundError(f"Git directory does not exist: {git_dir}")

    if git_dir.is_file():
        # This is a linked worktree - the file contains "gitdir: <path>"
        # We need to extract the actual git directory path
        content = git_dir.read_text(encoding="utf-8").strip()
        if content.startswith("gitdir:"):
            gitdir_path = content[7:].strip()  # Remove "gitdir:" prefix
            if gitdir_path.startswith("/"):
                # Absolute path
                actual_git_dir = Path(gitdir_path)
            else:
                # Relative path from the worktree directory
                actual_git_dir = git_dir.parent / gitdir_path
        else:
            # Assume the file directly contains the git directory path
            actual_git_dir = Path(content)

        # Now read the commondir file from the actual git directory
        commondir_file = actual_git_dir / "commondir"
        if commondir_file.exists():
            commondir_content = commondir_file.read_text(encoding="utf-8").strip()
            if commondir_content.startswith("/"):
                # Absolute path
                return Path(commondir_content)
            else:
                # Relative path from the actual git directory
                return (actual_git_dir / commondir_content).resolve()
        else:
            # No commondir file, return the actual git directory
            return actual_git_dir
    else:
        # Regular repository or main checkout
        return git_dir


def is_linked_worktree(git_dir: Path) -> bool:
    """Check if a .git path belongs to a linked worktree.

    Args:
        git_dir: Path to the .git directory or file.

    Returns:
        True if this is a linked worktree, False otherwise.
    """
    return git_dir.is_file() and git_dir.exists()


def find_shared_root(start: Path | None = None) -> Path | None:
    """Find the shared root directory for parrot state, tolerating failures.

    Walks upward from start to find the Git root, then resolves to the
    main checkout's .git directory even in linked worktrees. The walk never
    inspects the system temp directory or its ancestors (:func:`_is_temp_root`),
    so a stray ``/tmp/.git`` cannot become everyone's shared ledger root.

    Args:
        start: Directory to start from (defaults to CWD).

    Returns:
        The shared root directory, or None if no Git repository is found.
    """
    try:
        current = (start or Path.cwd()).resolve()
        git_root: Path | None = None

        # First, find the nearest git root
        for candidate in (current, *current.parents):
            if _is_temp_root(candidate):
                break
            git_path = candidate / ".git"
            if git_path.exists():
                git_root = candidate
                break

        if git_root is None:
            return None

        # Resolve the common git directory
        git_dir = git_root / ".git"
        try:
            common_dir = resolve_git_common_dir(git_dir)
            # Return the parent of the .git directory as the shared root
            return common_dir.parent
        except (FileNotFoundError, OSError):
            # Fallback to the git root if we can't resolve the common dir
            return git_root

    except Exception:
        # Tolerate all failures and return None
        return None
