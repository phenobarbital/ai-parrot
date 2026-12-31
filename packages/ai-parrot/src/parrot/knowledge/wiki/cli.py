"""``wikitoolkit`` — machine-first CLI over the LLM Wiki retrieval plane.

Gives agents (and humans) scoped, token-budgeted access to a codebase
knowledge base built from the current repository — fully offline: the
build path is deterministic (:mod:`parrot.knowledge.wiki.repo_scan`)
and queries run on the SQLite FTS5/BM25 plane (FEAT-260).

Exposed two ways:

- ``wikitoolkit <command>`` — standalone console script, so coding
  assistants can run ``wikitoolkit query "<question>"`` cheaply;
- ``parrot wiki <command>`` — subcommand of the main parrot CLI.

Commands:
    build        Generate/refresh the KB graph from the repository.
    upsert       Incrementally re-ingest specific/changed files.
    query        Scoped question → token-budgeted context pack.
    page         Read one wiki page (progressive disclosure).
    related      Follow typed edges from a page.
    communities  Community detection + inter-community relations (FEAT-401).
    status       Plane statistics + staleness report.
    export       Export the wiki as a human-readable markdown bundle.
"""

from __future__ import annotations

import asyncio
import errno
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stdout
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Optional, cast, get_args

import click
from pydantic import ValidationError

from parrot.knowledge.common.sql_dialects import _SQLGLOT_DIALECT_MAP

if TYPE_CHECKING:
    from parrot.knowledge.wiki.schema.service import SchemaPlaneService
    from parrot.knowledge.wiki.charter import Charter
    from parrot.knowledge.wiki.inbox.processor import InboxRuntime
from parrot.knowledge.wiki.context import (
    DEFAULT_BUDGET_TOKENS,
    pack_results,
    qualify_id,
    split_namespaced_id,
    truncate_to_tokens,
)
from parrot.knowledge.wiki.documents import (
    DocumentAcquirer,
    DocumentAcquisitionError,
    resolve_sources,
)
from parrot.knowledge.wiki.federation import (
    FederatedWikiStore,
    NamespaceSkip,
    open_namespace_store,
    resolve_namespaces,
)
from parrot.knowledge.wiki.identity import authoring_identity as _authoring_identity
from parrot.knowledge.wiki.languages import all_scanners, astgrep
from parrot.knowledge.wiki.languages.fingerprint import (
    changed_languages,
    current_fingerprint,
    load_fingerprint,
    save_fingerprint,
)
from parrot.knowledge.wiki.languages.render import structural_enabled
from parrot.knowledge.wiki.project import (
    PARROT_DIR,
    WikiConfigError,
    WikiEffectiveConfig,
    WikiNamespaceConfig,
    WikiProjectConfig,
    config_path,
    derive_env_overlay,
    find_project_root,
    find_shared_root,
    global_registry_path,
    load_effective_config,
    load_global_registry,
    load_project_config,
    is_linked_worktree,
    merge_namespaces,
    parrot_home,
    resolve_entry_base,
    save_env_overlay,
    save_global_registry,
    save_project_config,
    sqlite_policy_from_config,
    validate_namespace_name,
    wiki_write_lock,
)
from parrot.knowledge.wiki import remote_cli
from parrot.knowledge.wiki.repo_scan import (
    is_inside_wiki_bundle,
    is_wiki_relevant,
    scan_repository,
)
from parrot.knowledge.wiki.sources import SourceCollectionManager
from parrot.knowledge.wiki.store import (
    BaseWikiStore,
    SQLiteWikiStore,
    WikiStoreBusy,
    create_wiki_store,
    is_server_backend,
    wiki_backend_names,
)
from parrot.knowledge.wiki.symbols import SymbolKind, parse_sym_id
from parrot.knowledge.wiki.runtime import (
    WikiRuntimeError,
    build_ingest_runtime,
    build_novelty_scorer,
    build_triage_adapters,
    persistence_for_project,
)
from parrot.knowledge.wiki.ledger.index import ClaimHeldByOther
from parrot.knowledge.wiki.ledger.service import LedgerService, normalize_issue_id
from parrot.knowledge.wiki.ledger.shared_log import SHARED_LOG_REL_PATH, shared_log_files
from parrot.knowledge.wiki.ledger.outbox import (
    LedgerDeliveryReport,
    LedgerOutbox,
    OutboxLockedError,
    StrictLedgerReadError,
)
from parrot.knowledge.wiki.ledger.integration import IntegrationError, LedgerIntegrator
from parrot.knowledge.wiki.ledger.fix_planner import FixPlan, Lane, plan_fix_batch
from parrot.knowledge.wiki.ledger.events import IssueKind, IssueSeverity, IssueStatus
from parrot.knowledge.wiki.ledger.listing import render_issue_listing
from parrot.knowledge.wiki.schema.models import SchemaSourceConfig

_cli_logger = logging.getLogger("wikitoolkit.cli")

# Silence chatty DEBUG logging that floods build/query output when the
# root logger is set to DEBUG (e.g. by navconfig/Navigator).
logging.getLogger("aiosqlite").setLevel(logging.WARNING)
# Per-record debug messages from store (replace_source_slice) and
# sources (is_stale) are useful for troubleshooting but noisy during
# normal operation.  Default to INFO; --verbose restores DEBUG.
logging.getLogger("parrot.knowledge.wiki.store").setLevel(logging.INFO)
logging.getLogger("parrot.knowledge.wiki.sources").setLevel(logging.INFO)
# Frontmatter parsing reports malformed YAML as a one-line WARNING naming
# the file; keep its DEBUG chatter out of build output too.
logging.getLogger("parrot.knowledge.wiki.entities").setLevel(logging.INFO)

#: How long a `ns add`/`ns remove` waits for the global registry lock.
REGISTRY_LOCK_WAIT_SECONDS = 5.0

#: How long `upsert` waits for a contended store lock before skipping.
#: Long enough to outlast a peer upsert (sub-second), short enough that
#: a commit hook never stalls behind a multi-minute build.
UPSERT_LOCK_WAIT_SECONDS = 3.0


# --------------------------------------------------------------------------
# Shared helpers
# --------------------------------------------------------------------------

#: Shared `--path` option — every command resolves the repo root the same way.
path_option = click.option("--path", "path_", default=None, help="Repo root (default: auto-detect).")


#: Shared `--ns` option for the read commands (FEAT-450).
ns_option = click.option(
    "--ns",
    "ns_opt",
    default=None,
    help=(
        "Namespace to read: a name (or comma-separated names), 'all' "
        "(default when namespaces are configured), or 'local'."
    ),
)


def _declared_namespaces(
    config: WikiProjectConfig,
) -> dict[str, tuple[WikiNamespaceConfig, str]]:
    """Merge the repo and global namespace registries (repo wins).

    Args:
        config: The repo's project config.

    Returns:
        ``name -> (config, origin)`` for every declared namespace.
    """
    try:
        registry = load_global_registry()
    except WikiConfigError as exc:
        raise click.ClickException(str(exc)) from exc
    return merge_namespaces(config.namespaces, registry.namespaces)


def _selected_namespaces(ns_opt: str | None) -> set[str] | None:
    """Namespace names a ``--ns`` selector asks to resolve.

    Args:
        ns_opt: The raw ``--ns`` value.

    Returns:
        ``None`` for a broadcast (every namespace), otherwise the named
        subset — empty for ``--ns local``, which needs none opened.
    """
    if ns_opt is None or ns_opt == "all":
        return None
    return {part.strip() for part in ns_opt.split(",") if part.strip() and part.strip() != "local"}


def _unknown_namespace(ns_opt: str, known: list[str]) -> click.ClickException:
    """Build the error raised for a ``--ns`` name that is not declared."""
    listing = ", ".join(sorted(known)) or "(none declared)"
    return click.ClickException(
        f"Unknown namespace {ns_opt!r}. Known: {listing} " "(plus 'all', 'local'). Add one with `wikitoolkit ns add`."
    )


def _federate(
    root: Path,
    config: WikiProjectConfig,
    local: BaseWikiStore,
    ns_opt: str | None,
) -> BaseWikiStore:
    """Wrap the local plane in its federated namespaces, honouring ``--ns``.

    Returns the local store untouched when no namespace is declared (or
    when ``--ns local`` asked for exactly that), so a project without
    namespaces behaves as it always has.

    Args:
        root: Repository root.
        config: The repo's project config.
        local: The already-opened local plane.
        ns_opt: The ``--ns`` selector.

    Returns:
        The store the command should read from.

    Raises:
        click.ClickException: The selector names an undeclared namespace,
            or one that could not be opened.
    """
    declared = _declared_namespaces(config)
    only = _selected_namespaces(ns_opt)
    if only is not None:
        unknown = sorted(only - set(declared))
        if unknown:
            raise _unknown_namespace(", ".join(unknown), list(declared))
        if not only:
            # `--ns local` — nothing foreign to open.
            return local
    if not declared:
        return local
    handles, skipped = _run(resolve_namespaces(root, config, only=only))
    federated = FederatedWikiStore(local, config.wiki_name, handles, skipped)
    try:
        return federated.scoped(ns_opt)
    except KeyError as exc:
        name = str(exc.args[0])
        skip = next((s for s in skipped if s.name == name), None)
        if skip is not None:
            hint = f" Fix: {skip.hint}" if skip.hint else ""
            raise click.ClickException(f"Namespace {name!r} is {skip.reason}: {skip.detail}.{hint}") from exc
        raise _unknown_namespace(name, list(declared)) from exc


def _qualify_for_ns(page_id: str, ns_opt: str | None) -> str:
    """Qualify a bare page id with the single namespace ``--ns`` selected.

    Args:
        page_id: The id as typed, qualified or not.
        ns_opt: The ``--ns`` selector.

    Returns:
        ``<ns>::<page_id>`` when ``ns_opt`` names exactly one namespace
        and the id is not already qualified; the id unchanged otherwise.
    """
    if not ns_opt or ns_opt in ("all", "local") or "," in ns_opt:
        return page_id
    return qualify_id(ns_opt, page_id)


def _write_id_for_ns(page_id: str, ns_opt: str | None) -> str:
    """Strip the namespace prefix a write is already scoped to.

    A write path holds the target namespace's own store, which knows
    nothing about the ``ns::`` prefix. An id qualified with a DIFFERENT
    namespace is a mistake worth reporting rather than silently writing
    to the wrong plane.

    Args:
        page_id: Page id as typed.
        ns_opt: The ``--ns`` selector of this write.

    Returns:
        The id as the target store knows it.

    Raises:
        click.ClickException: The id names another namespace.
    """
    namespace, local_id = split_namespaced_id(page_id)
    if namespace is None:
        return page_id
    target = None if ns_opt in (None, "local") else ns_opt
    if namespace == target:
        return local_id
    raise click.ClickException(
        f"Page id {page_id!r} belongs to namespace {namespace!r} — " f"pass `--ns {namespace}` to write there."
    )


def _scoped_namespace(
    root: Path, config: WikiProjectConfig, ns_opt: str | None
) -> tuple[str, WikiNamespaceConfig, Path | None] | None:
    """The single namespace a ``--ns`` selector narrowed a read to.

    Args:
        root: Repository root.
        config: The repo's project config.
        ns_opt: The ``--ns`` selector.

    Returns:
        ``(name, config, storage_dir)`` when the selector names exactly
        one namespace, else ``None`` (broadcast, ``local``, or a subset).
    """
    if not ns_opt or ns_opt in ("all", "local") or "," in ns_opt:
        return None
    entry = _declared_namespaces(config).get(ns_opt)
    if entry is None:
        return None
    cfg, origin = entry
    storage_dir: Path | None = None
    if cfg.kind != "database":
        base = resolve_entry_base(origin, root, cfg.target)
        target = Path(cfg.target).expanduser()
        if not target.is_absolute():
            target = base / target
        if cfg.kind in ("path", "vault"):
            try:
                # The FOREIGN root's own environment/overlay applies here —
                # federation.py's actual plane-open already routes through
                # load_effective_config; this scoping lookup must agree.
                storage_dir = load_effective_config(target).config.storage_path(target)
            except WikiConfigError:
                storage_dir = None
        else:
            storage_dir = target
    return ns_opt, cfg, storage_dir


def _collect_skips(store: BaseWikiStore) -> list[NamespaceSkip]:
    """Namespaces this store could not serve (resolve-time and per-call)."""
    seen: dict[str, NamespaceSkip] = {}
    for skip in [
        *(getattr(store, "skipped", None) or []),
        *(getattr(store, "last_skipped", None) or []),
    ]:
        seen.setdefault(skip.name, skip)
    return list(seen.values())


def _echo_skips(store: BaseWikiStore, *, err: bool = False) -> None:
    """Print one trailing note per skipped namespace (never an error).

    Args:
        store: The store the command read from.
        err: Write to stderr (used when stdout carries JSON).
    """
    for skip in _collect_skips(store):
        hint = f" — {skip.hint}" if skip.hint else ""
        click.echo(f"(namespace {skip.name!r} skipped: {skip.reason}{hint})", err=err)


def _find_repo_root(path: str | None) -> Path:
    """Resolve the repo root, aborting with guidance if absent."""
    if path:
        root = Path(path).resolve()
        if not root.is_dir():
            raise click.ClickException(f"Not a directory: {root}")
        return root
    found = find_project_root()
    if found is None:
        raise click.ClickException(
            "No wiki project found (no .parrot/wiki.json or .git "
            "upwards from here). Run inside a repository or pass "
            "--path."
        )
    return found


def _resolve_project(path: str | None) -> tuple[Path, WikiProjectConfig]:
    """Resolve the repo root + the *effective* (env-merged) config.

    Routes through :func:`load_effective_config` (FEAT-461): the
    committed base ``.parrot/wiki.json`` merged with the active
    environment's overlay (``.parrot/wiki.{env}.json``), if any — so
    every caller automatically honours ``WIKI_ENV``/``ENV`` without
    knowing overlays exist. This is the right resolver for READ paths.

    Callers that also need provenance (the active env name, which
    overlay was used) — e.g. ``status`` — should call
    :func:`_resolve_project_effective` instead. Callers that WRITE the
    base config back (``build``'s ``--backend``/``--name`` persistence,
    ``ns add``) must keep using :func:`load_project_config` directly, so
    an environment/overlay value is never accidentally baked into the
    committed base.
    """
    root = _find_repo_root(path)
    try:
        effective = load_effective_config(root)
    except WikiConfigError as exc:
        raise click.ClickException(str(exc)) from exc
    return root, effective.config


def _resolve_project_effective(path: str | None) -> tuple[Path, WikiEffectiveConfig]:
    """Resolve the repo root + full effective config, with provenance.

    Same resolution as :func:`_resolve_project`, but returns the
    :class:`WikiEffectiveConfig` wrapper (active env name, overlay path
    or ``None`` for a base fallback) instead of just the merged config —
    for callers that report on the environment itself (``status``).
    """
    root = _find_repo_root(path)
    try:
        effective = load_effective_config(root)
    except WikiConfigError as exc:
        raise click.ClickException(str(exc)) from exc
    return root, effective


_NON_STRUCTURAL_SCANNERS = frozenset({"python", "luau"})
_STRUCTURAL_INSTALL_HINT = "pip install 'ai-parrot[wiki-languages]'"


def _structural_capable_languages() -> list[str]:
    """Scanner names whose symbols come only from the ast-grep seam (FEAT-609)."""
    return sorted(name for name in all_scanners() if name not in _NON_STRUCTURAL_SCANNERS)


def _structural_gap_warning(scan: Any) -> str | None:
    """One-line warning when structural-capable files were scanned without ast-grep.

    Pure: no logging, no I/O. ``None`` when the kill switch is off, ast-grep is
    available, or the scan holds no structural-capable file.
    """
    if not structural_enabled() or astgrep.is_available():
        return None
    capable = set(_structural_capable_languages())
    counts: dict[str, int] = {}
    for file_slice in scan.files:
        if file_slice.language in capable:
            counts[file_slice.language] = counts.get(file_slice.language, 0) + 1
    if not counts:
        return None
    total = sum(counts.values())
    names = ", ".join(sorted(counts))
    return (
        f"{total} {names} file(s) scanned without the structural tier: "
        f"no sym: pages for them. Install 'ai-parrot[wiki-languages]'"
    )


def _symbols_status() -> dict[str, Any]:
    """``status``'s view of the symbol plane: which languages lack their tier."""
    if not structural_enabled():
        return {"enabled": False, "disabled_for": _structural_capable_languages(), "reason": "config"}
    missing = [name for name in _structural_capable_languages() if all_scanners()[name].mode != "ast-grep"]
    return {"enabled": not missing, "disabled_for": missing, "reason": "missing-extra" if missing else None}


def _format_symbols_status(info: dict[str, Any]) -> str:
    """Render the ``Symbols`` status line."""
    if info.get("enabled"):
        return "enabled"
    if info.get("reason") == "config":
        return "disabled by configuration (structural tier switched off)"
    return f"disabled for {', '.join(info.get('disabled_for') or [])} — {_STRUCTURAL_INSTALL_HINT}"


def _require_built(root: Path, config: WikiProjectConfig) -> BaseWikiStore:
    """Open the store, aborting when the wiki was never built."""
    if not config.is_built(root):
        raise click.ClickException(f"Wiki not built yet for {root}. " "Run `wikitoolkit build` first.")
    return _open_store(root, config)


def _open_store(root: Path, config: WikiProjectConfig) -> BaseWikiStore:
    """Create the retrieval-plane store for a repo.

    Trusts ``config.backend`` as already resolved (FEAT-461): every
    caller is expected to pass a config produced by
    :func:`_resolve_project` (or otherwise precedence-resolved —
    ``--backend`` flag > environment (overlay / ``WIKI_STORE_BACKEND``)
    > base ``wiki.json``), so this function itself has no precedence
    logic of its own. This closes the single-backend limitation the
    module previously tracked as a follow-up: an env-aware overlay
    (``.parrot/wiki.{env}.json``) now lets the same repo resolve a local
    sqlite plane with no ``ENV`` set and the shared ArangoDB plane under
    ``ENV=dev``/``ENV=prod``, without editing ``wiki.json`` by hand.
    """
    storage = config.storage_path(root)
    if config.backend == "arangodb":
        from parrot.knowledge.wiki.project import resolve_arango_params

        return create_wiki_store(
            storage,
            wiki_name=config.wiki_name,
            backend="arangodb",
            arango_params=resolve_arango_params(config),
            database=config.arango_database or "",
            text_analyzer=config.arango_text_analyzer,
        )
    storage.mkdir(parents=True, exist_ok=True)
    return create_wiki_store(
        storage,
        wiki_name=config.wiki_name,
        backend=config.backend,
        sqlite_policy=sqlite_policy_from_config(config),
    )


def _checkpoint_if_sqlite(store: BaseWikiStore, label: str) -> None:
    """Fold the WAL back after a long writer; never fail the command.

    ``checkpoint()`` is concrete to :class:`SQLiteWikiStore` — the
    memory, ArangoDB and Postgres backends have no such method — so the
    call is guarded. A checkpoint is maintenance: a failure is logged
    and swallowed, never surfaced as a non-zero exit (AC-7).

    Args:
        store: The store the long writer just used.
        label: Command name, for the debug line.
    """
    if not isinstance(store, SQLiteWikiStore):
        return
    try:
        report = _run(store.checkpoint())
    except Exception:  # noqa: BLE001 - maintenance must never fail the command
        _cli_logger.debug("%s: WAL checkpoint failed", label, exc_info=True)
        return
    _cli_logger.debug("%s: WAL checkpoint %s", label, report)


def _open_sources(
    root: Path,
    config: WikiProjectConfig,
    store: Optional[BaseWikiStore] = None,
) -> SourceCollectionManager:
    """Create the source manifest manager matching the store backend.

    For the ``arangodb`` backend the ``ArangoDBWikiStore`` itself is
    handed over (not its private ``_db``), so the manager shares that one
    connection AND inherits the store's reconnect-on-a-dead-loop handling
    — grabbing the raw connection here froze whatever was cached at this
    moment, which a later ``asyncio.run(...)`` then used after its loop
    had closed. The store's ``initialize()`` is idempotent, so it no
    longer matters whether the caller connected it first.
    """
    storage = config.storage_path(root)
    if config.backend == "sqlite":
        return SourceCollectionManager(
            storage / "sources",
            db_path=storage / "wiki.db",
            busy_timeout=config.sqlite_busy_timeout,
        )
    if config.backend == "arangodb":
        return SourceCollectionManager(storage / "sources", backend="arangodb", arango_store=store)
    return SourceCollectionManager(storage / "sources", backend="json")


def _normalize_scores(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Min-max normalise raw FTS scores into [0, 1] for packing."""
    if not rows:
        return rows
    scores = [float(r.get("score", 0.0)) for r in rows]
    lo, hi = min(scores), max(scores)
    span = hi - lo
    for row, score in zip(rows, scores, strict=True):
        row["score"] = 1.0 if span <= 0 else (score - lo) / span
    return rows


def _run(coro: Any) -> Any:
    """Run an async store operation from a sync click command."""
    return asyncio.run(coro)


def _env_setting(name: str) -> str | None:
    """Read a wiki env setting (``WIKI_STORE`` / ``WIKI_STORE_BACKEND``).

    Resolved through ``resolve_setting`` with the spec'd precedence
    (FEAT-540 M4): process environment first, then navconfig (so values in
    ``.env`` are still honoured when the variable is not exported), then
    ``None``. Note this is environment-first, unlike the legacy
    ``parrot llmwiki`` navconfig-first lookup.
    """
    from parrot.knowledge.wiki.project import resolve_setting

    value = resolve_setting(name)
    return value or None


def _resolve_read_store(
    path_: str | None,
    store_opt: str | None,
    backend_opt: str | None,
    ns_opt: str | None = None,
) -> BaseWikiStore:
    """Open a store for a read command (``query`` / ``page`` / ``related``).

    With ``--store`` the CLI reads an arbitrary pre-built wiki store
    directly — e.g. the rich ``docs/parrot`` bundle produced by
    ``scripts/build_llm_wiki.py`` — instead of the project's own
    ``.parrot/wiki`` plane. Otherwise the project config resolves the
    plane exactly as ``build`` writes it.

    Resolution precedence (an *explicit* target always wins over the
    ambient env, so a ``--path``-scoped invocation is never silently
    redirected by ``WIKI_STORE``)::

        --store  >  --path project  >  WIKI_STORE env  >  auto-detected project

    An explicit ``--backend arangodb`` always resolves via the project
    config (ArangoDB is server-hosted — there is no local ``--store``
    directory to point at) and connects eagerly here, so an unreachable
    server fails with a clear message before any query is attempted.

    Whichever branch resolves the *local* plane, its declared namespaces
    are then federated on top (FEAT-450) and narrowed by ``ns_opt``.
    ``--store`` is the one exception: it targets one specific pre-built
    store, so it never federates.
    """
    if backend_opt == "arangodb":
        root, config = _resolve_project(path_)
        config.backend = "arangodb"  # --backend flag wins over environment/base
        store = _open_store(root, config)
        try:
            _run(store.initialize())
        except Exception as exc:  # surfaced as a clear CLI error
            raise click.ClickException(
                f"Could not connect to ArangoDB for wiki {config.wiki_name!r}: " f"{exc}"
            ) from exc
        return _federate(root, config, store, ns_opt)
    store_override = store_opt
    if not store_override and not path_:
        # Only consult the env when neither an explicit store nor an
        # explicit project path was given.
        store_override = _env_setting("WIKI_STORE")
    if store_override:
        backend = backend_opt or _env_setting("WIKI_STORE_BACKEND") or "sqlite"
        storage_dir = Path(store_override).expanduser()
        if not storage_dir.is_dir():
            raise click.ClickException(f"No wiki store directory: {storage_dir}")
        if backend == "sqlite" and not (storage_dir / "wiki.db").exists():
            raise click.ClickException(
                f"No wiki database at {storage_dir / 'wiki.db'}. Build it " "first, or point --store at the right root."
            )
        if ns_opt not in (None, "local"):
            raise click.ClickException(
                "--store targets one pre-built store and never federates; " "drop --store to read namespaces."
            )
        return create_wiki_store(storage_dir, backend=backend)
    root, config = _resolve_project(path_)
    if backend_opt:
        config.backend = backend_opt  # type: ignore[assignment]  # flag wins over environment/base
    else:
        env_backend = _env_setting("WIKI_STORE_BACKEND")
        if env_backend:
            config.backend = env_backend  # type: ignore[assignment]
    return _federate(root, config, _require_built(root, config), ns_opt)


#: Shared `--store`/`--backend` options for the read commands.
def _store_options(func: Any) -> Any:
    """Attach ``--store`` and ``--backend`` to a read command."""
    func = click.option(
        "--backend",
        "backend_opt",
        type=_BackendChoice(),
        default=None,
        help="Backend for --store (default: sqlite / WIKI_STORE_BACKEND).",
    )(func)
    func = click.option(
        "--store",
        "store_opt",
        default=None,
        help="Read a pre-built wiki store directly (e.g. docs/parrot); "
        "defaults to WIKI_STORE env or the project's own plane.",
    )(func)
    return func


class _BackendChoice(click.ParamType):
    """Validate a backend name against the live wiki backend registry."""

    name = "backend"

    def convert(
        self,
        value: object,
        param: click.Parameter | None,
        ctx: click.Context | None,
    ) -> str:
        """Validate one command-line backend value.

        Args:
            value: Raw command-line value.
            param: Click parameter receiving the value.
            ctx: Current Click context.

        Returns:
            The validated backend name.
        """
        backend = str(value)
        names = wiki_backend_names()
        if backend in names:
            return backend
        self.fail(f"{backend!r} is not one of {', '.join(names)}", param, ctx)
        raise AssertionError("click.ParamType.fail always raises")


def _render_results_table(rows: list[dict[str, Any]], question: str, show_body: bool) -> None:
    """Pretty-print ranked results as a Rich table (+ optional body panel).

    Human-facing counterpart to the machine-first context pack — ported
    from the legacy ``parrot llmwiki`` renderer so ``wiki query --table``
    keeps the same at-a-glance output.
    """
    from rich.console import Console
    from rich.markdown import Markdown
    from rich.panel import Panel
    from rich.table import Table

    console = Console()
    table = Table(title=f"LLM Wiki · {question!r}", title_justify="left")
    table.add_column("#", justify="right", style="dim")
    table.add_column("Score", justify="right", style="cyan")
    table.add_column("Category", style="magenta")
    table.add_column("Title", style="bold")
    table.add_column("Summary")
    for idx, row in enumerate(rows, start=1):
        score = row.get("score")
        score_str = f"{score:.3f}" if isinstance(score, (int, float)) else "-"
        summary = (row.get("summary") or "").strip().replace("\n", " ")
        if len(summary) > 140:
            summary = summary[:137] + "..."
        table.add_row(
            str(idx),
            score_str,
            str(row.get("category", "")),
            str(row.get("title", "")),
            summary,
        )
    console.print(table)
    if show_body and rows:
        top = rows[0]
        body = (top.get("body") or "").strip()
        if body:
            console.print(
                Panel(
                    Markdown(body),
                    title=f"{top.get('title', '')} · {top.get('concept_id', '')}",
                    border_style="green",
                )
            )


# --------------------------------------------------------------------------
# Build / upsert pipeline
# --------------------------------------------------------------------------


def _owning_rel_path(concept_id: str) -> str | None:
    """Rel path of the file a symbol-plane edge's ``src`` concept belongs to.

    FEAT-498: ``defines`` edges are sourced at ``file:<rel>``; every
    other symbol edge (``contains``/``calls``/``extends``/``implements``)
    is sourced at ``sym:<rel>#<qualname>[~n]`` — both resolve to the same
    rel path the edge should travel with in ``replace_source_slice``.

    Args:
        concept_id: A ``file:`` or ``sym:`` concept id.

    Returns:
        The rel path, or ``None`` for any other id shape.
    """
    if concept_id.startswith("file:"):
        return concept_id[len("file:") :]
    if concept_id.startswith("sym:"):
        try:
            rel_path, _qualname, _ordinal = parse_sym_id(concept_id)
        except ValueError:
            return None
        return rel_path
    return None


async def _ingest_files(
    store: BaseWikiStore,
    sources: SourceCollectionManager,
    root: Path,
    scan: Any,
    force: bool = False,
    force_rel_paths: set[str] | None = None,
) -> dict[str, Any]:
    """Ingest scanned file slices into the plane (incremental).

    Unchanged files (same hash + mtime as the manifest) are skipped
    unless ``force`` is set; changed/new files replace their previous
    slice atomically so re-builds never accumulate duplicates (and
    ``replace_source_slice`` preserves incoming edges to stable
    concept ids). On a fresh, empty plane the per-slice path is
    skipped in favour of one bulk ``upsert_pages``/``add_edges`` write.

    Sync manifest I/O (hashing, SQLite writes) is offloaded via
    ``asyncio.to_thread`` so the event loop is never blocked.

    Args:
        force_rel_paths: FEAT-532 TASK-2909 — rel_paths that must be
            written regardless of hash/mtime staleness, because
            something OTHER than the file's own bytes changed (a Roblox
            DataModel mapping, the active API generation, the renderer
            schema, or the configured namespace). ``None`` (the default)
            preserves the exact pre-existing staleness rule for every
            other caller.
    """
    written = 0
    unchanged = 0
    written_rel_paths: set[str] = set()
    force_rel_paths = force_rel_paths or set()
    edges_by_src: dict[str, list[tuple[str, str, str]]] = {}
    for edge in scan.import_edges:
        edges_by_src.setdefault(edge[0], []).append(edge)

    # FEAT-498: sym: pages + defines/contains/calls/extends/implements
    # edges, grouped by the rel_path that "owns" them, so each file's
    # slice carries its own symbols atomically. An edge's src concept
    # (file:<rel> for `defines`, sym:<rel>#... for everything else) is
    # always inside the same file the ref/symbol was extracted from.
    sym_records_by_rel: dict[str, list[Any]] = {}
    for sym_record in scan.symbol_records:
        sym_records_by_rel.setdefault(sym_record.node_id or "", []).append(sym_record)
    symbol_edges_by_rel: dict[str, list[tuple[str, str, str, str]]] = {}
    for edge in scan.symbol_edges:
        rel = _owning_rel_path(edge[0])
        if rel is not None:
            symbol_edges_by_rel.setdefault(rel, []).append(edge)

    stats = await store.stats()
    fresh = int(stats.get("pages", 0)) == 0
    bulk_records = []
    bulk_edges: list[tuple[str, ...]] = []

    # The manifest is read and written in BATCHES, not per file. The
    # per-file API costs one round trip per call — invisible on a local
    # sqlite manifest, dominant on a server-hosted one: registering a new
    # file took ~5 round trips (find_by_uri, add_source's own lookup +
    # write, mark_ingested's read + write), ~0.5s/file measured against a
    # remote ArangoDB, i.e. ~80 minutes for a 9k-file corpus.
    paths = [(root / fs.rel_path).resolve() for fs in scan.files]
    known = await asyncio.to_thread(sources.find_entries_by_uris, [str(path) for path in paths])

    # Staleness is decided from the entries just read (same rule, no extra
    # read per file), so only the files that will actually be re-ingested
    # get registered.
    pending: list[tuple[Any, Path]] = []
    for file_slice, abs_path in zip(scan.files, paths, strict=True):
        entry = known.get(str(abs_path))
        must_force = force or file_slice.rel_path in force_rel_paths
        if entry is not None and not must_force and not sources.entry_is_stale(entry):
            unchanged += 1
            continue
        pending.append((file_slice, abs_path))

    # `known` is handed over so the registration does not repeat the read
    # the loop above already did.
    registered = await asyncio.to_thread(sources.add_sources, [path for _, path in pending], known)
    id_by_uri = {entry.source_uri: entry.source_id for entry in registered}

    ingested_pages: dict[str, list[str]] = {}
    for file_slice, abs_path in pending:
        source_id = id_by_uri[str(abs_path)]
        file_slice.record.source_id = source_id
        slice_edges = edges_by_src.get(file_slice.record.concept_id, [])
        # FEAT-532 TASK-2909: a Luau file's resolved external (Roblox
        # API) reference edges travel with its own source-owned slice,
        # same as any other outgoing edge — kept as a SEPARATE carrier
        # at the model layer (repo_scan.py's FileSlice.external_edges,
        # never merged into scan.import_edges) but written through the
        # exact same replace_source_slice/add_edges call so a later
        # re-ingest of this source correctly prunes an edge whose API
        # use was removed (the store has no notion of "edge origin").
        if file_slice.external_edges:
            slice_edges = [*slice_edges, *file_slice.external_edges]

        # FEAT-498: this file's sym: records + defines/contains/calls/
        # extends/implements edges travel in the SAME replace_source_slice
        # call as the file: page (atomic per source) — never upserted
        # separately on the per-slice path.
        sym_records = sym_records_by_rel.get(file_slice.rel_path, [])
        for sym_record in sym_records:
            sym_record.source_id = source_id
        symbol_edges = symbol_edges_by_rel.get(file_slice.rel_path, [])

        if fresh:
            bulk_records.append(file_slice.record)
            bulk_records.extend(sym_records)
            bulk_edges.extend(slice_edges)
            bulk_edges.extend(symbol_edges)
        else:
            # Incremental path: each slice is replaced atomically, so it
            # stays one call per changed file — a re-build touches a
            # handful of files, not the whole corpus.
            # FEAT-498: symbol_edges are 4-tuples (with provenance);
            # BaseWikiStore.replace_source_slice's declared type is
            # 3-tuples only even though every backend's own edge-insert
            # helper already accepts a 4th provenance element (mirrors
            # add_edges) — a type-annotation gap, not a runtime one.
            combined_edges = cast("list[tuple[str, str, str]]", [*slice_edges, *symbol_edges])
            await store.replace_source_slice(source_id, [file_slice.record, *sym_records], combined_edges)
        if file_slice.symbols:
            await store.upsert_symbols(file_slice.symbols, source_id=source_id)
        ingested_pages.setdefault(source_id, []).append(file_slice.record.concept_id)
        written += 1
        written_rel_paths.add(file_slice.rel_path)

    if bulk_records:
        await store.upsert_pages(bulk_records)
    if bulk_edges:
        await store.add_edges(bulk_edges)
    if ingested_pages:
        await asyncio.to_thread(sources.mark_ingested_many, ingested_pages)
    return {"written": written, "unchanged": unchanged, "written_rel_paths": written_rel_paths}


async def _refresh_adr_plane(
    store: BaseWikiStore, root: Path, config: WikiProjectConfig, paths: list[str] | None = None
) -> None:
    """Refresh the ADR decision plane after ordinary ingestion (FEAT-578).

    A no-op when the feature is disabled or no ADR source exists. NEVER
    generates candidates and never invokes a model — an ordinary build stays
    fully offline (AC5).
    """
    if not config.decisions.enabled:
        return
    from parrot.knowledge.wiki.decisions.ingest import refresh_decisions

    try:
        result = await refresh_decisions(store, root, config.decisions, paths)
    except Exception as exc:  # noqa: BLE001 — a build must not fail on the ADR plane
        _cli_logger.warning("ADR refresh skipped: %s", exc)
        return
    if result.created or result.updated or result.unchanged or result.missing or result.unresolved:
        _cli_logger.info(
            "ADR refresh: %d created, %d updated, %d unchanged, %d missing, %d unresolved",
            result.created,
            result.updated,
            result.unchanged,
            result.missing,
            result.unresolved,
        )
    for diagnostic in result.diagnostics:
        _cli_logger.warning("ADR refresh diagnostic: %s: %s", diagnostic.code, diagnostic.message)


# --------------------------------------------------------------------------
# Roblox scan enrichment integration (FEAT-532 TASK-2909)
# --------------------------------------------------------------------------


async def _discovered_paths_for_mapping(root: Path, scan: Any, sources: SourceCollectionManager) -> frozenset[str]:
    """Best-available "every file in this project" set for DataModel mapping.

    A Roblox sourcemap/project-file mapping needs the FULL repository
    file list to resolve correctly (spec: "Partial targets resolve
    through full mapping") — a partial ``upsert`` scan only carries the
    handful of files it touched. Rather than paying for a second full
    filesystem walk on every incremental upsert, this unions the
    CURRENT scan's files with every rel_path already known to the
    source manifest from a previous full ``build`` — cheap (one
    manifest read, no re-scanning) and correct for the common case
    (a full build has already registered the rest of the project).
    A repository that has NEVER had a full build and is only ever
    touched via partial ``upsert`` calls will see a mapping limited to
    whatever has been upserted so far — a documented limitation, not a
    silent correctness gap (TASK-2898's resolver already degrades any
    genuinely unresolvable target to "not found" rather than guessing).
    """
    from_scan = {fs.rel_path for fs in scan.files}
    known_sources = await asyncio.to_thread(sources.list_sources)
    from_manifest = await asyncio.to_thread(_resolve_manifest_rel_paths, root, known_sources)
    return frozenset(from_scan | from_manifest)


def _resolve_manifest_rel_paths(root: Path, known_sources: Any) -> set[str]:
    """Blocking helper: resolve each manifest source URI relative to ``root``.

    Isolated from ``_discovered_paths_for_mapping`` so the filesystem-bound
    ``Path.resolve()`` calls run once via ``asyncio.to_thread`` instead of
    blocking the event loop directly inside an ``async def``.
    """
    resolved_root = root.resolve()
    from_manifest: set[str] = set()
    for entry in known_sources:
        try:
            rel = Path(entry.source_uri).resolve().relative_to(resolved_root).as_posix()
        except ValueError:
            continue
        from_manifest.add(rel)
    return from_manifest


async def _load_active_roblox_catalog() -> Any | None:
    """The currently-published Roblox API generation's catalog, or ``None``.

    Reconstructed from a read-only, already-published generation's OWN
    SQLite plane (never a new query surface, never a network request) —
    ``RobloxApiCatalog`` itself is an in-memory render artifact
    (TASK-2901) that publication (TASK-2902) never persisted as a
    standalone file, so this is the one honest source of truth for "what
    classes/enums does the active generation have" outside a fresh render.
    """
    from parrot.knowledge.wiki.roblox import generations as roblox_generations
    from parrot.knowledge.wiki.roblox.models import RobloxApiCatalog
    from parrot.knowledge.wiki.store import SQLiteWikiStore

    pointer = roblox_generations.read_active_pointer()
    if pointer is None or not roblox_generations.generation_is_valid(pointer.generation_id):
        return None
    gen_dir = roblox_generations.generation_dir_for(pointer.generation_id)
    generation_store = SQLiteWikiStore(gen_dir / "wiki.db", read_only=True)
    class_pages = await generation_store.list_pages(category="roblox-class", limit=1_000_000)
    enum_pages = await generation_store.list_pages(category="roblox-enum", limit=1_000_000)
    # Derive the raw API name from the concept_id (`class/<Name>` / `enum/<Name>`),
    # never from `title` — enum pages render their title as "<Name> (Enum)"
    # (render.py's `_render_enum_body` display convention), which would silently
    # never match a raw extracted reference name (e.g. "Material") if used as
    # the catalog key here.
    classes = {str(p["concept_id"]).removeprefix("class/"): str(p["concept_id"]) for p in class_pages}
    enums = {str(p["concept_id"]).removeprefix("enum/"): str(p["concept_id"]) for p in enum_pages}
    return RobloxApiCatalog(generation_id=pointer.generation_id, classes=classes, enums=enums)


async def _apply_roblox_enrichment(
    root: Path,
    scan: Any,
    storage_dir: Path,
    sources: SourceCollectionManager,
) -> tuple[Any, set[str], dict[str, Any]]:
    """Attach Roblox DataModel/API enrichment to this scan's Luau files.

    A cheap no-op (returns ``scan`` unchanged) when the scan carries no
    Luau files at all — every non-Roblox project pays nothing for this.

    Returns:
        ``(enriched_scan, force_rel_paths, enrichment_by_path)`` —
        ``force_rel_paths`` names files whose enrichment CONTEXT
        (mapping/catalog/renderer schema/namespace) changed since the
        last recorded fingerprint, which ``_ingest_files`` must write
        even when the file's own bytes are unchanged;
        ``enrichment_by_path`` is TASK-2907's full per-file record, kept
        so the caller can persist updated fingerprints ONLY after the
        corresponding writes actually succeed (never before).
    """
    if not any(fs.language == "luau" for fs in scan.files):
        return scan, set(), {}

    from parrot.knowledge.wiki.roblox import enrichment_state as roblox_enrichment_state
    from parrot.knowledge.wiki.roblox.enrichment import DEFAULT_ROBLOX_NAMESPACE, enrich_repo_scan
    from parrot.knowledge.wiki.roblox.ingest import RENDERER_SCHEMA_VERSION
    from parrot.knowledge.wiki.roblox.project import build_instance_index

    discovered = await _discovered_paths_for_mapping(root, scan, sources)
    instance_index = build_instance_index(root, discovered)
    catalog = await _load_active_roblox_catalog()

    enriched_scan, enrichment_by_path = enrich_repo_scan(
        scan,
        instance_index=instance_index,
        catalog=catalog,
        namespace=DEFAULT_ROBLOX_NAMESPACE,
        renderer_schema_version=RENDERER_SCHEMA_VERSION,
    )

    stored = roblox_enrichment_state.load_state(storage_dir)
    candidates = {rel: record.dependency_digest for rel, record in enrichment_by_path.items()}
    force_rel_paths = roblox_enrichment_state.files_needing_enrichment(candidates, stored)
    return enriched_scan, force_rel_paths, enrichment_by_path


def _record_roblox_enrichment_success(
    storage_dir: Path,
    enrichment_by_path: dict[str, Any],
    written_rel_paths: set[str],
) -> None:
    """Persist updated fingerprints — ONLY for rel_paths this run actually
    wrote successfully (spec: "Atomically record fingerprints only after
    the corresponding source-slice writes succeed"). Called after
    ``_ingest_files`` returns without raising; a raised exception means
    this is never reached, so a failed write leaves the previous
    (stale-but-retryable) fingerprint in place for the next run to retry.
    """
    if not enrichment_by_path:
        return
    from parrot.knowledge.wiki.roblox import enrichment_state as roblox_enrichment_state

    stored = roblox_enrichment_state.load_state(storage_dir)
    for rel in written_rel_paths:
        record = enrichment_by_path.get(rel)
        if record is not None:
            stored[rel] = record.dependency_digest
    roblox_enrichment_state.save_state(storage_dir, stored)


async def _prune_removed(
    store: BaseWikiStore,
    sources: SourceCollectionManager,
    root: Path,
    scan: Any,
    *,
    scope: str = "plane",
) -> int:
    """Drop pages/sources no longer in scan scope.

    Covers deleted files as well as files that fell out of scope
    (newly ignored directories, changed suffix filters).

    A plane is not always one corpus (FEAT-450, D4.4): a vault can be
    ingested into the repo's plane. Two invariants keep the corpora from
    deleting each other, and they hold in BOTH scopes:

    * a source outside ``root`` is not this scan's to remove;
    * a page whose source is still registered is not stale, whatever the
      scan produced.

    On top of that, ``scope`` decides how aggressive the leftover sweep
    is:

    - ``"plane"`` (``build``) — sweep every sourceless ``file:``/``dir:``
      page the scan did not produce. The plane is this corpus plus
      whatever other corpora registered sources, and only the former is
      swept.
    - ``"root"`` (``VaultIngestTool``) — sweep only the ``dir:`` pages
      this run's removals could have emptied.

    Args:
        store: The plane being pruned.
        sources: Source manifest for that plane.
        root: Directory the scan covered.
        scan: The fresh scan result.
        scope: ``"plane"`` (default) or ``"root"``.

    Returns:
        Number of sources and pages removed.
    """
    expected_files = {fs.record.concept_id for fs in scan.files}
    expected_dirs = {r.concept_id for r in scan.dir_records}
    resolved_root = await asyncio.to_thread(root.resolve)
    expected_uris = await asyncio.to_thread(lambda: {str((root / fs.rel_path).resolve()) for fs in scan.files})
    root_prefix = str(resolved_root) + os.sep
    removed = 0

    #: `dir:` ids that this run's removals could have emptied.
    emptied_dirs: set[str] = set()
    live_source_ids: set[str] = set()

    for entry in await asyncio.to_thread(sources.list_sources):
        if entry.source_uri in expected_uris:
            live_source_ids.add(entry.source_id)
            continue
        if not entry.source_uri.startswith(root_prefix):
            # Another corpus sharing this plane — not ours to prune.
            live_source_ids.add(entry.source_id)
            continue
        for parent in PurePosixPath(Path(entry.source_uri).relative_to(resolved_root).as_posix()).parents:
            emptied_dirs.add(f"dir:{parent if str(parent) != '.' else '.'}")
        await store.replace_source_slice(entry.source_id, [], [])
        await asyncio.to_thread(sources.remove_source, entry.source_id)
        removed += 1

    stubs = await store.list_pages(limit=1_000_000)
    surviving = {str(stub.get("concept_id", "")) for stub in stubs}

    if scope == "plane":
        # Sourceless leftovers of THIS corpus: a page still backed by a
        # registered source belongs to someone (possibly another corpus)
        # and is never swept here.
        for stub in stubs:
            cid = str(stub.get("concept_id", ""))
            if stub.get("source_id") in live_source_ids:
                continue
            if cid.startswith("file:") and cid not in expected_files:
                if await store.delete_page(cid):
                    surviving.discard(cid)
                    removed += 1
        candidates = {cid for cid in surviving if cid.startswith("dir:") and cid not in expected_dirs}
    else:
        candidates = {cid for cid in surviving if cid in emptied_dirs and cid not in expected_dirs}

    # Deepest first, against a survivor set that shrinks as we go, so a
    # parent emptied by its own children going away is caught in ONE pass.
    for cid in sorted(candidates, key=lambda c: c.count("/"), reverse=True):
        prefix = cid[len("dir:") :]
        if prefix in ("", "."):
            continue
        covered = f"{prefix}/"
        if any(other != cid and other.split(":", 1)[-1].startswith(covered) for other in surviving):
            continue
        if await store.delete_page(cid):
            surviving.discard(cid)
            removed += 1
    return removed


# --------------------------------------------------------------------------
# Post-build: OKF export + graph.html
# --------------------------------------------------------------------------

_CATEGORY_TO_NODE_KIND: dict[str, str] = {
    "module": "WIKI_PAGE",
    "document": "DOCUMENT",
    "config": "DOCUMENT",
    "overview": "DOCUMENT",
    "summary": "WIKI_PAGE",
    "entity": "SYMBOL",
    "concept": "SYMBOL",
}

_REL_TO_EDGE_KIND: dict[str, str] = {
    "contains": "CONTAINS",
    "defines": "DEFINES",
    "references": "REFERENCES",
    "extends": "EXTENDS",
    "mentions": "MENTIONS",
    "explains": "EXPLAINS",
}


async def _export_okf(
    store: BaseWikiStore,
    output_dir: Path,
    wiki_name: str,
) -> dict[str, Any]:
    """Export the OKF markdown bundle and return a report dict."""
    from parrot.knowledge.wiki.export import export_okf_bundle

    report = await export_okf_bundle(store, output_dir, wiki_name=wiki_name)
    return {
        "files_written": report.files_written,
        "index_generated": report.index_generated,
    }


async def _load_graphindex_nodes_edges(
    store: BaseWikiStore,
    graph_kinds: frozenset[str],
) -> tuple[list[Any], list[Any]]:
    """Reconstruct ``UniversalNode``/``UniversalEdge`` lists from the wiki
    store's pages + typed edges, filtered to ``graph_kinds`` categories.

    Shared by the ``build`` graph.html export and the on-demand
    ``communities`` CLI command (FEAT-401) — both need the same
    wiki-page → GraphIndex-schema adaptation. Returns ``([], [])`` when
    no pages match ``graph_kinds``.
    """
    from parrot.knowledge.graphindex.schema import (
        EdgeKind,
        NodeKind,
        UniversalEdge,
        UniversalNode,
    )

    pages = await store.dump_pages()
    edges = await store.dump_edges()

    kind_pages = [p for p in pages if p.get("category", "") in graph_kinds]
    if not kind_pages:
        return [], []

    node_ids = {p["concept_id"] for p in kind_pages}

    nodes: list[UniversalNode] = []
    for p in kind_pages:
        nk_name = _CATEGORY_TO_NODE_KIND.get(p.get("category", ""), "WIKI_PAGE")
        nodes.append(
            UniversalNode(
                node_id=p["concept_id"],
                kind=NodeKind[nk_name],
                title=p.get("title", ""),
                source_uri=p.get("source_id", "") or p.get("concept_id", ""),
                summary=p.get("summary"),
                domain_tags={"category": p.get("category", "")},
            )
        )

    graph_edges: list[UniversalEdge] = []
    for e in edges:
        src, dst = e.get("src", ""), e.get("dst", "")
        if src in node_ids and dst in node_ids:
            ek_name = _REL_TO_EDGE_KIND.get(e.get("rel", ""), "REFERENCES")
            graph_edges.append(
                UniversalEdge(
                    source_id=src,
                    target_id=dst,
                    kind=EdgeKind[ek_name],
                )
            )

    return nodes, graph_edges


async def _export_graph_html(
    store: BaseWikiStore,
    output_dir: Path,
    wiki_name: str,
    graph_kinds: frozenset[str],
) -> dict[str, Any]:
    """Build the interactive graph.html from the wiki store contents."""
    try:
        from parrot.knowledge.graphindex.assemble import GraphAssembler
        from parrot.knowledge.graphindex.export_html import export_graph
    except ImportError as exc:
        _cli_logger.warning("graph export unavailable: %s", exc)
        return {"exported": False, "reason": str(exc)}

    nodes, graph_edges = await _load_graphindex_nodes_edges(store, graph_kinds)
    if not nodes:
        return {"nodes": 0, "edges": 0, "exported": False}

    assembler = GraphAssembler(tenant_id=wiki_name)
    assembler.add_nodes(nodes)
    assembler.add_edges(graph_edges)

    communities = None
    analytics = None
    inter_community = None
    try:
        from parrot.knowledge.graphindex.communities import detect_communities

        communities = detect_communities(
            graph=assembler.graph,
            nodes=nodes,
            write_back_to_nodes=True,
        )
    except Exception as exc:  # noqa: BLE001
        _cli_logger.warning("community detection skipped: %s", exc)
    try:
        from parrot.knowledge.graphindex.analytics import compute_analytics

        analytics = compute_analytics(assembler.graph, nodes, graph_edges)
    except Exception as exc:  # noqa: BLE001
        _cli_logger.warning("analytics skipped: %s", exc)
    if communities is not None:
        # FEAT-401: same treatment as GraphIndexBuilder Stage 6 — the
        # report/export "provides the full picture on build" (spec §8),
        # so the wiki's own build → graph.html path gets it too, not
        # just the on-demand `communities --inter` CLI command.
        try:
            from parrot.knowledge.graphindex.inter_community import (
                compute_inter_community_graph,
            )

            inter_community = compute_inter_community_graph(
                assembler.graph,
                communities,
            )
        except Exception as exc:  # noqa: BLE001
            _cli_logger.warning("inter-community relations skipped: %s", exc)

    try:
        html_path, json_path = export_graph(
            assembler.graph,
            output_dir,
            communities=communities,
            analytics=analytics,
            inter_community=inter_community,
            title=f"{wiki_name} — Knowledge Map",
        )
    except Exception as exc:  # noqa: BLE001
        _cli_logger.error("graph export failed: %s", exc)
        return {"nodes": len(nodes), "edges": len(graph_edges), "exported": False}

    result: dict[str, Any] = {
        "nodes": len(nodes),
        "edges": len(graph_edges),
        "exported": True,
        "html": str(html_path.name),
        "json": str(json_path.name),
    }
    if communities:
        result["communities"] = len(communities.communities)
        result["modularity"] = round(communities.modularity, 4)
    return result


def _write_build_stats(
    output_dir: Path,
    wiki_name: str,
    store_stats: dict[str, Any],
    okf_report: dict[str, Any] | None,
    graph_stats: dict[str, Any] | None,
) -> None:
    """Write wiki_stats.json and README.md into the output directory."""
    from datetime import datetime

    stats: dict[str, Any] = {
        "wiki_name": wiki_name,
        "generated_at": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
        "pages": store_stats.get("pages", 0),
        "edges": store_stats.get("edges", 0),
        "categories": store_stats.get("categories", {}),
        "okf": okf_report,
        "graph": graph_stats,
        "languages": {name: s.mode for name, s in all_scanners().items()},
    }
    (output_dir / "wiki_stats.json").write_text(
        json.dumps(stats, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    lines = [
        f"# {wiki_name} — LLM Wiki",
        "",
        "> Machine-first knowledge base compiled from this repository by "
        "`parrot wiki build`, using the AI-Parrot `parrot.knowledge.wiki` "
        "retrieval plane (FEAT-260).",
        "",
        "## What's here",
        "",
        "| Artefact | Purpose |",
        "| --- | --- |",
        "| `wiki.db` | SQLite retrieval plane (FTS5/BM25 + typed edges). |",
    ]
    if okf_report and okf_report.get("files_written"):
        lines.append(
            "| `index.md` + category folders | OKF v0.1 markdown bundle "
            "— the human-browsable projection of every page. |"
        )
    if graph_stats and graph_stats.get("exported"):
        lines.append("| `graph.html` | Interactive, offline knowledge-graph map " "(open in a browser). |")
        lines.append("| `graph.json` | Serialized graph (nodes, edges, communities). |")
    lines.append("| `wiki_stats.json` | Full build report. |")
    lines += [
        "",
        "## Contents",
        "",
        f"- **{stats['pages']}** pages, **{stats['edges']}** edges",
    ]
    cats = stats.get("categories", {})
    if cats:
        lines += ["", "### Pages by category", ""]
        lines += [f"- `{k}`: {v}" for k, v in sorted(cats.items())]
    if graph_stats and graph_stats.get("exported"):
        lines += [
            "",
            "### Knowledge map",
            "",
            f"- [`graph.html`](./graph.html) — {graph_stats['nodes']} nodes, "
            f"{graph_stats['edges']} edges"
            + (
                f", {graph_stats.get('communities', 0)} communities " f"(modularity {graph_stats.get('modularity')})"
                if graph_stats.get("communities")
                else ""
            ),
        ]
    lines += [
        "",
        "## Querying",
        "",
        "```bash",
        'wikitoolkit query "your question" --path .',
        "```",
        "",
        f"_Generated {stats['generated_at']}._",
        "",
    ]
    (output_dir / "README.md").write_text("\n".join(lines), encoding="utf-8")


# --------------------------------------------------------------------------
# CLI group
# --------------------------------------------------------------------------


@click.group(name="wiki")
@click.option(
    "-v",
    "--verbose",
    is_flag=True,
    default=False,
    help="Lower wiki loggers to DEBUG (shows per-record store/source messages).",
)
@click.pass_context
def wiki(ctx: click.Context, verbose: bool) -> None:
    """LLM Wiki — codebase knowledge base for agents (FEAT-260).

    Build a machine-first knowledge graph of the current repository
    and query it with scoped, token-budgeted questions instead of
    grepping raw files.
    """
    if verbose:
        logging.getLogger("parrot.knowledge.wiki.store").setLevel(logging.DEBUG)
        logging.getLogger("parrot.knowledge.wiki.sources").setLevel(logging.DEBUG)


class _LazyMemoryGroup(click.Group):
    """`memory` command that imports parrot.memory only when it is actually used."""

    def __init__(self) -> None:
        """Initialize the static command metadata and an unresolved command cache."""
        super().__init__(name="memory", help="Operate on one explicitly configured agent-memory store.")
        self._resolved: click.Group | None = None

    def _real(self) -> click.Group:
        """Import and cache the real memory group on its first invocation."""
        if self._resolved is None:
            from parrot.memory.dynamics.cli import register_memory_commands

            holder = click.Group("memory-holder")
            register_memory_commands(holder)
            command = holder.commands["memory"]
            if not isinstance(command, click.Group):
                raise TypeError("memory command must be a Click group")
            self._resolved = command
        return self._resolved

    def make_context(
        self,
        info_name: str | None,
        args: list[str],
        parent: click.Context | None = None,
        **extra: Any,
    ) -> click.Context:
        """Delegate parsing to the real group after the `memory` command is selected."""
        return self._real().make_context(info_name, args, parent=parent, **extra)

    def invoke(self, ctx: click.Context) -> Any:
        """Delegate invocation to the real group after lazy context construction."""
        return self._real().invoke(ctx)


wiki.add_command(_LazyMemoryGroup())


@wiki.command()
@click.option(
    "--config",
    "config_path",
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="server.yaml",
)
@click.option("--host", default=None, help="Bind address (default: server.yaml host).")
@click.option("--port", default=None, type=int, help="Bind port (default: server.yaml port).")
@click.option(
    "--ssl-cert",
    "ssl_cert",
    default=None,
    type=click.Path(path_type=Path),
    help="TLS certificate (or terminate TLS at a reverse proxy).",
)
@click.option("--ssl-key", "ssl_key", default=None, type=click.Path(path_type=Path), help="TLS private key.")
def serve(config_path: Path, host: str | None, port: int | None, ssl_cert: Path | None, ssl_key: Path | None) -> None:
    """Serve one or more wikis as MCP Streamable HTTP at <base_path>/<wiki> (FEAT-569).

    Runs ONE process; sessions are in-memory. Put a reverse proxy in front for
    TLS and high availability. Requires `pip install 'ai-parrot[wikitoolkit-server]'`.
    """
    from parrot.knowledge.wiki.serve import WikiServerConfig, run_server

    config = WikiServerConfig.from_yaml(config_path)
    if ssl_cert or ssl_key:
        config = config.model_copy(update={"ssl_cert_path": ssl_cert, "ssl_key_path": ssl_key})
    _run(run_server(config, host=host, port=port))


@wiki.command()
def mcp() -> None:
    """Start wikitoolkit as a local MCP stdio server (FEAT-403).

    Exposes the six wiki tools (wiki_query, wiki_page, wiki_related,
    wiki_remember, wiki_note, wiki_status) as native MCP tools, giving
    them equal standing with Grep/Read at tool-selection time. Must be
    run inside a repository with a built wiki (`wikitoolkit build`).
    """
    from parrot.knowledge.wiki.mcp_server import main as mcp_main

    mcp_main()


@wiki.command()
@path_option
@click.option("--name", default=None, help="Wiki name (default: repo directory name).")
@click.option(
    "--backend",
    type=_BackendChoice(),
    default=None,
    help="Retrieval-plane backend (default: sqlite).",
)
@click.option("--force", is_flag=True, help="Re-ingest every file, ignoring staleness.")
@click.option("--no-git", is_flag=True, help="Do not use git for file discovery.")
@click.option("--quiet", "-q", is_flag=True, help="Only print the final summary line.")
@click.option(
    "--no-export",
    is_flag=True,
    help="Skip OKF markdown bundle export.",
)
@click.option(
    "--no-graph",
    is_flag=True,
    help="Skip graph.html / graph.json generation.",
)
@click.option(
    "--graph-kinds",
    default="module,document,overview",
    show_default=True,
    help="Comma list of page categories included in graph.html.",
)
@click.option(
    "--vault/--no-vault",
    "vault_mode",
    default=None,
    help=(
        "Treat the path as an Obsidian vault (notes/wikilinks/tags scan) "
        "instead of a source repository. Default: auto-detect via the "
        ".obsidian/ directory."
    ),
)
@click.option(
    "--no-push",
    "no_push",
    is_flag=True,
    help="Remote mode: scan locally but do not push to the remote server.",
)
@click.option(
    "--storage-dir",
    "storage_dir",
    default=None,
    help=(
        "Absolute directory for the wiki plane. Overrides the repo's "
        "storage_dir for THIS RUN ONLY and is never persisted."
    ),
)
@remote_cli.remote_aware(proxied=True)
def build(
    path_: str | None,
    name: str | None,
    backend: str | None,
    force: bool,
    no_git: bool,
    quiet: bool,
    no_export: bool,
    no_graph: bool,
    graph_kinds: str,
    vault_mode: bool | None,
    no_push: bool,
    storage_dir: str | None,
) -> None:
    """Generate (or refresh) the KB graph from the current repository.

    Deterministic and offline: scans source files (respecting
    .gitignore), extracts summaries/API outlines, and writes pages +
    typed edges into the wiki retrieval plane.

    By default also produces an OKF markdown bundle (index.md +
    per-page files), an interactive graph.html / graph.json knowledge
    map, a wiki_stats.json build report, and a README.md entry point.
    """
    root, effective = _resolve_project_effective(path_)
    config = effective.config
    # `build` persists explicit --name/--backend overrides to the BASE
    # config (never the environment-merged one) — an environment/overlay
    # value must never leak into the committed .parrot/wiki.json.
    base_config = load_project_config(root)
    if storage_dir is not None:
        if not Path(storage_dir).is_absolute():
            raise click.ClickException("--storage-dir must be an absolute path")
        config.storage_dir = storage_dir
    push_files: list[str] | None = None
    with wiki_write_lock(config.storage_path(root)) as _acquired:
        if not _acquired:
            click.echo(
                "Another wiki writer is in progress (build or upsert) — "
                "refusing to run two writers against the same store. Wait "
                "for it to finish, then retry."
            )
            raise SystemExit(1)
        if name:
            config.wiki_name = name
            base_config.wiki_name = name
        if backend:
            config.backend = backend  # type: ignore[assignment]
            base_config.backend = backend  # type: ignore[assignment]
        else:
            # One precedence rule (closes cli.py:352's former TODO):
            # --backend flag > environment (WIKI_STORE_BACKEND / overlay)
            # > base wiki.json. `config.backend` already carries the
            # overlay's value (or the base's, when no overlay applies);
            # WIKI_STORE_BACKEND — long honoured by the read/write store
            # resolvers but ignored here — now applies too, still below
            # an explicit flag and never persisted to the base config.
            env_backend = _env_setting("WIKI_STORE_BACKEND")
            if env_backend:
                config.backend = env_backend  # type: ignore[assignment]

        from parrot.knowledge.wiki.vault_scan import (
            is_obsidian_vault,
            scan_vault,
        )

        vault_stats = None
        if vault_mode is None:
            vault_mode = is_obsidian_vault(root)
        if vault_mode:
            if not quiet:
                click.echo(f"Scanning Obsidian vault {root} ...")
            scan, vault_stats = scan_vault(
                root,
                body_max_chars=config.body_max_chars,
                max_file_bytes=config.max_file_kb * 1024,
            )
        else:
            if not quiet:
                click.echo(f"Scanning {root} ...")
            scan = scan_repository(
                root,
                suffixes=config.include_suffixes or None,
                exclude_dirs=config.exclude_dirs,
                body_max_chars=config.body_max_chars,
                max_file_bytes=config.max_file_kb * 1024,
                use_git=not no_git,
            )

        gap_warning = _structural_gap_warning(scan)
        if gap_warning:
            # One channel only: the logger's stderr handler already prints it.
            _cli_logger.warning(gap_warning)

        output_dir = config.storage_path(root)

        async def _pipeline() -> dict[str, Any]:
            store = _open_store(root, config)
            if is_server_backend(config.backend):
                await store.initialize()
            sources = _open_sources(root, config, store=store)
            # FEAT-532 TASK-2909: attach Roblox DataModel/API enrichment
            # BEFORE ingestion, so external reference edges travel with
            # their owning source slice in the same call as any other
            # edge. A no-op (same `scan` object back) when this scan has
            # no Luau files at all.
            enriched_scan, force_rel_paths, enrichment_by_path = await _apply_roblox_enrichment(
                root, scan, output_dir, sources
            )
            # FEAT-609 M2: re-ingest every file of a language whose extractor changed
            # (ast-grep installed/removed, rule file edited) — per-file staleness cannot see it.
            fp_now = current_fingerprint()
            changed = changed_languages(await load_fingerprint(store), fp_now)
            if changed:
                force_rel_paths = set(force_rel_paths) | {
                    f.rel_path for f in enriched_scan.files if f.language in changed
                }
            counts = await _ingest_files(
                store, sources, root, enriched_scan, force=force, force_rel_paths=force_rel_paths
            )
            await store.upsert_pages(enriched_scan.dir_records)
            await store.add_edges(enriched_scan.dir_edges)
            counts["removed"] = await _prune_removed(store, sources, root, enriched_scan)
            counts["stats"] = await store.stats()
            # Fingerprints are recorded only now — after every write above
            # has succeeded — so a failure anywhere leaves the previous,
            # retryable fingerprint in place for the next run.
            _record_roblox_enrichment_success(output_dir, enrichment_by_path, counts["written_rel_paths"])
            await save_fingerprint(store, fp_now)

            okf_report: dict[str, Any] | None = None
            if not no_export:
                okf_report = await _export_okf(
                    store,
                    output_dir,
                    config.wiki_name,
                )
                # Exclude the export output from future scans.
                try:
                    export_rel = output_dir.resolve().relative_to(root).as_posix()
                except ValueError:
                    export_rel = None
                if export_rel and export_rel not in config.exclude_dirs:
                    config.exclude_dirs.append(export_rel)
                if export_rel and export_rel not in base_config.exclude_dirs:
                    base_config.exclude_dirs.append(export_rel)
            counts["okf"] = okf_report

            graph_stats: dict[str, Any] | None = None
            if not no_graph:
                kinds = frozenset(k.strip() for k in graph_kinds.split(",") if k.strip())
                graph_stats = await _export_graph_html(
                    store,
                    output_dir,
                    config.wiki_name,
                    kinds,
                )
            counts["graph"] = graph_stats

            return counts

        try:
            counts = _run(_pipeline())
        except Exception as exc:  # surfaced as a clear CLI error
            if is_server_backend(config.backend):
                raise click.ClickException(
                    f"Could not connect to {config.backend} for wiki " f"{config.wiki_name!r}: {exc}"
                ) from exc
            raise
        if storage_dir is None:
            save_project_config(root, base_config)

        if storage_dir is None and effective.overlay_path is None:
            # Auto-generate the missing overlay for the active env, derived
            # from the (persisted) BASE config — so it stays consistent
            # with whatever `--name`/`--backend` just committed to
            # wiki.json — but NEVER from an ephemeral, non-persisted
            # override such as WIKI_STORE_BACKEND (spec §7 Known Risks:
            # "avoid freezing a one-off flag into the overlay"). Never
            # clobbers an existing overlay (this branch only runs when
            # none exists).
            overlay = derive_env_overlay(base_config, effective.env)
            overlay_file = save_env_overlay(root, effective.env, overlay)
            click.echo(
                f"Generated wiki environment overlay for env "
                f"{effective.env!r} at {overlay_file} "
                f"(backend={overlay.backend!r})"
            )

        stats = counts["stats"]

        # Write wiki_stats.json + README.md.
        _write_build_stats(
            output_dir,
            config.wiki_name,
            stats,
            counts.get("okf"),
            counts.get("graph"),
        )

        # Fold the WAL back now, still inside the writer lock — `store`
        # itself is local to `_pipeline()` above, so a fresh handle is
        # opened here (SQLite only — `_checkpoint_if_sqlite` guards on
        # `SQLiteWikiStore`, and re-opening an ArangoDB store here would
        # cost an unnecessary connection for no benefit). The
        # schema/migration probe on the fresh handle is a cheap
        # read-first no-op since the plane is already current.
        if config.backend == "sqlite":
            _checkpoint_if_sqlite(_open_store(root, config), "build")

        click.echo(
            f"Wiki '{config.wiki_name}' built at "
            f"{output_dir} — "
            f"{counts['written']} ingested, {counts['unchanged']} unchanged, "
            f"{counts['removed']} removed; "
            f"{stats.get('pages', 0)} pages, {stats.get('edges', 0)} edges."
        )
        if vault_stats is not None:
            click.echo(
                f"Vault: {vault_stats.notes} notes, {vault_stats.tags} tags, "
                f"{vault_stats.wikilink_edges} wikilink edges, "
                f"{vault_stats.embed_edges} embed edges, "
                f"{len(vault_stats.unresolved_links)} unresolved links."
            )
        okf = counts.get("okf")
        if okf and not quiet:
            click.echo(f"OKF bundle: {okf['files_written']} files exported.")
        graph = counts.get("graph")
        if graph and graph.get("exported") and not quiet:
            click.echo(f"Graph: {graph['nodes']} nodes, {graph['edges']} edges " f"→ {graph['html']}")
        if scan.skipped and not quiet:
            click.echo(f"Skipped {len(scan.skipped)} binary/oversized files.")
            if len(scan.skipped) <= 10:
                for path in scan.skipped:
                    click.echo(f"  - {path}")

        # FEAT-578: refresh the ADR decision plane LAST — after ordinary
        # ingestion, export/graph generation and deletion handling above.
        _run(_refresh_adr_plane(_open_store(root, config), root, config))

        # FEAT-917: mirror the tracked glossary term files into the repository plane. The plane is the main
        # checkout's, so only a build there syncs it: a worktree's files would remove the main checkout's terms.
        glossary_source = root / config.glossary_source
        # Git drops the emptied directory once the last term file is deleted, so a missing source still syncs
        # (and removes file-backed terms) when a plane exists; a repository that never had one is left alone.
        sync_glossary = glossary_source.is_dir() or config.glossary_path(root).is_dir()
        if sync_glossary and _glossary_in_linked_worktree(root):
            if not quiet:
                click.echo(f"Glossary sync skipped: {config.glossary_source} syncs from the main checkout only.")
        elif sync_glossary:
            try:
                from parrot.knowledge.wiki.glossary.markdown import sync_from_source
                from parrot.knowledge.wiki.glossary.service import GlossaryService

                upserted, removed, errors = _run(sync_from_source(GlossaryService.from_root(root), glossary_source))
                if not quiet and (upserted or removed or errors):
                    click.echo(
                        f"Glossary: {upserted} term(s) updated, {removed} removed from {config.glossary_source}."
                    )
                for error in errors:
                    click.echo(f"  - {error}", err=True)
            except Exception as exc:  # noqa: BLE001 — the glossary must never fail a build
                click.echo(f"Glossary sync skipped: {exc}", err=True)

        push_files = [f.rel_path for f in getattr(scan, "files", [])]

    _push_after_local(root, config, push_files, (), no_push)


def _push_after_local(
    root: Path,
    config: WikiProjectConfig,
    rel_paths: list[str] | None,
    deleted: list[str] | tuple[str, ...],
    no_push: bool,
    *,
    quiet: bool = False,
) -> None:
    """Remote mode only: push what the local run wrote (additive, scan semantics untouched)."""
    remote = click.get_current_context().obj.get("remote")
    if remote is None or no_push or rel_paths is None:
        return
    client = remote_cli.remote_client(remote)
    report = remote_cli._run_push(client, _open_store(root, config), rel_paths, deleted)
    if not quiet:
        remote_cli.echo_push_report(report, remote.url)


def _push_ingested_sources(
    root: Path,
    config: WikiProjectConfig,
    sources: SourceCollectionManager,
    uris: list[str],
    no_push: bool,
) -> None:
    """Remote mode only: push the document slices an `ingest` run produced."""
    remote = click.get_current_context().obj.get("remote")
    if remote is None or no_push:
        return
    local_sources: dict[str, str] = {}
    for uri in uris:
        resolved = str(Path(uri).resolve())
        source_id = sources.find_by_uri(resolved) or sources.find_by_uri(uri)
        if source_id:
            try:
                label = Path(resolved).relative_to(root).as_posix()
            except ValueError:
                label = resolved
            local_sources[f"doc:{label}"] = source_id
    client = remote_cli.remote_client(remote)
    report = remote_cli._run_push(client, _open_store(root, config), [], (), local_sources=local_sources)
    remote_cli.echo_push_report(report, remote.url)


def _changed_files_from_git(root: Path) -> list[str]:
    """Relative paths touched by the last commit (post-commit hook).

    Uses ``-z`` so paths with spaces/unicode are not C-quoted,
    ``--root`` so the very first commit of a repository also reports
    its files, and ``-m --first-parent`` so **merge commits** report the
    files they bring in relative to the first parent. Without the latter,
    a plain ``diff-tree HEAD`` emits the (usually empty) combined diff for
    a merge, so every file a ``git merge`` introduces would silently stay
    stale in the wiki until the next full ``wikitoolkit build``.
    """
    try:
        proc = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "diff-tree",
                "--no-commit-id",
                "--name-only",
                "-z",
                "-r",
                "-m",
                "--first-parent",
                "--root",
                "HEAD",
            ],
            capture_output=True,
            timeout=30,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    out = proc.stdout.decode("utf-8", errors="replace")
    # `-m` can repeat a path across parent sections; dedupe while
    # preserving first-seen order.
    seen: set[str] = set()
    result: list[str] = []
    for p in out.split("\0"):
        if p and p not in seen:
            seen.add(p)
            result.append(p)
    return result


@wiki.command()
@click.argument("paths", nargs=-1)
@path_option
@click.option(
    "--changed",
    is_flag=True,
    help="Upsert the files touched by the last git commit.",
)
@click.option("--quiet", "-q", is_flag=True, help="Suppress output (for git hooks).")
@click.option(
    "--no-push",
    "no_push",
    is_flag=True,
    help="Remote mode: scan locally but do not push to the remote server.",
)
@remote_cli.remote_aware(proxied=True)
def upsert(
    paths: tuple[str, ...],
    path_: str | None,
    changed: bool,
    quiet: bool,
    no_push: bool,
) -> None:
    """Incrementally re-ingest specific files (or last-commit changes).

    Used by the git post-commit hook installed via
    `parrot claude install` to keep the wiki fresh. Deleted files have
    their pages removed. Directory overview pages are refreshed by the
    next full `wikitoolkit build`.
    """
    root, config = _resolve_project(path_)
    push_plan: tuple[list[str], list[str]] | None = None
    # Wait out a peer upsert (sub-second) rather than dropping the
    # commit's files; give up quickly if a multi-minute build holds it.
    with wiki_write_lock(config.storage_path(root), timeout=UPSERT_LOCK_WAIT_SECONDS) as _acquired:
        if not _acquired:
            if not quiet:
                click.echo(
                    "Another wiki writer is in progress (likely a full "
                    "build) — skipping this upsert; the build will cover "
                    "these files."
                )
            return
        if not config.is_built(root):
            if not quiet:
                click.echo("Wiki not built yet — run `wikitoolkit build` first.")
            return

        rel_paths = list(paths)
        if changed:
            rel_paths.extend(_changed_files_from_git(root))
        if not rel_paths:
            if not quiet:
                click.echo("Nothing to upsert (no paths given).")
            return

        normalized: list[str] = []
        for rel in rel_paths:
            p = Path(rel)
            if p.is_absolute():
                try:
                    rel = p.resolve().relative_to(root).as_posix()
                except ValueError:
                    continue
            rel = PurePosixPath(rel).as_posix()
            # Same selection filter as full discovery — the two paths must
            # never disagree about what belongs in the wiki. The bundle
            # guardrail is checked per path (ancestor walk) rather than by
            # discovering every bundle in the repo, so a docs-only commit
            # keeps its O(1) fast path.
            if is_wiki_relevant(
                rel,
                suffixes=config.include_suffixes or None,
                exclude_dirs=config.exclude_dirs,
            ) and not is_inside_wiki_bundle(root, rel):
                normalized.append(rel)

        existing = [rel for rel in normalized if (root / rel).is_file()]
        deleted = [rel for rel in normalized if not (root / rel).is_file()]
        if not existing and not deleted:
            if not quiet:
                click.echo("No wiki-relevant files in the given set.")
            return

        scan = scan_repository(
            root,
            suffixes=config.include_suffixes or None,
            exclude_dirs=config.exclude_dirs,
            body_max_chars=config.body_max_chars,
            max_file_bytes=config.max_file_kb * 1024,
            rel_paths=existing,
        )

        async def _pipeline() -> dict[str, Any]:
            store = _open_store(root, config)
            if is_server_backend(config.backend):
                await store.initialize()
            sources = _open_sources(root, config, store=store)
            # FEAT-532 TASK-2909: same enrichment pass as `build` — a
            # no-op when this partial scan has no Luau files. `force=True`
            # below already forces every file IN this scan regardless of
            # staleness, so `force_rel_paths` is redundant here but kept
            # for consistency; it matters only for `build`'s full scans.
            storage_dir = config.storage_path(root)
            enriched_scan, force_rel_paths, enrichment_by_path = await _apply_roblox_enrichment(
                root, scan, storage_dir, sources
            )
            counts = await _ingest_files(
                store, sources, root, enriched_scan, force=True, force_rel_paths=force_rel_paths
            )
            removed = 0
            for rel in deleted:
                uri = str((root / rel).resolve())
                source_id = await asyncio.to_thread(sources.find_by_uri, uri)
                if source_id:
                    await store.replace_source_slice(source_id, [], [])
                    await asyncio.to_thread(sources.remove_source, source_id)
                    removed += 1
            counts["removed"] = removed
            _record_roblox_enrichment_success(storage_dir, enrichment_by_path, counts["written_rel_paths"])
            return counts

        try:
            counts = _run(_pipeline())
        except WikiStoreBusy:
            # Same non-failing skip as the file-lock-busy branch above:
            # another writer holds the SQLite writer lock, so this
            # upsert steps aside and the next build/upsert covers it.
            if not quiet:
                click.echo(
                    "The wiki plane is busy (a build or another agent holds "
                    "the SQLite writer lock) — skipping this upsert; the "
                    "next build will cover these files."
                )
            return
        except Exception as exc:  # surfaced as a clear CLI error
            if is_server_backend(config.backend):
                raise click.ClickException(
                    f"Could not connect to {config.backend} for wiki " f"{config.wiki_name!r}: {exc}"
                ) from exc
            raise
        if not quiet:
            click.echo(f"Upserted {counts['written']} page(s), " f"removed {counts['removed']}.")

        # FEAT-578: refresh the ADR decision plane LAST — after ordinary
        # ingestion and deletion handling above.
        _run(_refresh_adr_plane(_open_store(root, config), root, config))
        push_plan = (existing, deleted)

    if push_plan is not None:
        _push_after_local(root, config, push_plan[0], push_plan[1], no_push, quiet=quiet)


@wiki.command()
@click.argument("question")
@path_option
@click.option("--top-k", "-n", default=12, show_default=True, help="Max results to rank.")
@click.option(
    "--budget",
    default=DEFAULT_BUDGET_TOKENS,
    show_default=True,
    help="Token budget for the packed context.",
)
@click.option("--category", default=None, help="Filter by page category.")
@_store_options
@ns_option
@click.option(
    "--table",
    "as_table",
    is_flag=True,
    help="Render a human-facing Rich table instead of the context pack.",
)
@click.option(
    "--body",
    "-b",
    "show_body",
    is_flag=True,
    help="Also fetch/render the full body of the top-ranked page.",
)
@click.option("--json", "as_json", is_flag=True, help="Emit raw JSON results.")
@remote_cli.remote_aware(proxied=True, tool="wiki_query")
def query(
    question: str,
    path_: str | None,
    top_k: int,
    budget: int,
    category: str | None,
    store_opt: str | None,
    backend_opt: str | None,
    ns_opt: str | None,
    as_table: bool,
    show_body: bool,
    as_json: bool,
) -> None:
    """Scoped question against the codebase KB (lexical BM25 search).

    Returns a token-budgeted context pack of page stubs (or a
    human-facing Rich table with `--table`). Point `--store` at any
    pre-built wiki (e.g. `docs/parrot`) to query it directly. Follow up
    with `wikitoolkit page <id>` to read a full page, or
    `wikitoolkit related <id>` to walk the graph.
    """
    remote = click.get_current_context().obj.get("remote")
    if remote is not None:
        if as_table:
            remote_cli.refuse_remote("query --table", "remote mode prints tool text; use --json for raw results")
        arguments = {
            "question": question,
            "budget_tokens": budget,
            "namespace": ns_opt,
            "include_symbols": False,
        }
        if as_json:
            click.echo(json.dumps(remote_cli.call_remote(remote, "wiki_query", arguments), indent=2, default=str))
        else:
            click.echo(remote_cli.call_remote_text(remote, "wiki_query", arguments))
        return
    store = _resolve_read_store(path_, store_opt, backend_opt, ns_opt)
    rows = _run(store.search_fts(question, category=category, limit=top_k))
    if not isinstance(store, FederatedWikiStore):
        # A federated store already normalised each namespace and applied
        # its weight; a second global min-max here would undo that.
        rows = _normalize_scores(rows)

    # Hydrate the top hit's body once, for --body across every renderer.
    if show_body and rows:
        top = _run(store.get_page(rows[0]["concept_id"], include_body=True))
        if top:
            rows[0] = {**rows[0], **top}

    if as_json:
        click.echo(json.dumps(rows, indent=2, default=str))
        _echo_skips(store, err=True)
        return

    # FEAT-917: glossary definitions for terms in the question, before the ranked pages.
    preamble = ""
    if not as_table and store_opt is None:
        from parrot.knowledge.wiki.glossary.bank import find_repo_plane_dir
        from parrot.knowledge.wiki.glossary.operations import glossary_preamble
        from parrot.knowledge.wiki.glossary.render import estimate_tokens as _glossary_tokens

        start = Path(path_) if path_ else Path.cwd()
        preamble = glossary_preamble(find_repo_plane_dir(start), question, budget_tokens=budget)
        if preamble:
            click.echo(f"{preamble}\n")
            budget = max(budget - _glossary_tokens(preamble), 1)

    if not rows:
        click.echo(
            f"No wiki results for {question!r}. The wiki may be stale — "
            "try `wikitoolkit build`, or fall back to code search."
        )
        _echo_skips(store)
        return
    if as_table:
        _render_results_table(rows, question, show_body=show_body)
        _echo_skips(store)
        return
    packed = pack_results(rows, budget_tokens=budget)
    click.echo(f"# Wiki results for: {question}\n")
    click.echo(packed.text)
    click.echo(f"\n({packed.results_packed}/{packed.total_available} results, " f"~{packed.tokens_used} tokens)")
    if show_body and rows[0].get("body"):
        click.echo(f"\n## {rows[0].get('title')}\n{rows[0]['body']}")
    _echo_skips(store)
    click.echo("Next: `wikitoolkit page <id>` for a full page · " "`wikitoolkit related <id>` for linked pages.")


@wiki.command()
@click.argument("page_id")
@path_option
@click.option(
    "--max-tokens",
    default=None,
    type=int,
    help="Truncate the body to roughly this many tokens.",
)
@_store_options
@ns_option
@click.option("--json", "as_json", is_flag=True, help="Emit raw JSON.")
@remote_cli.remote_aware(proxied=True, tool="wiki_page")
def page(
    page_id: str,
    path_: str | None,
    max_tokens: int | None,
    store_opt: str | None,
    backend_opt: str | None,
    ns_opt: str | None,
    as_json: bool,
) -> None:
    """Read one wiki page in full (progressive disclosure).

    PAGE_ID may carry a namespace prefix (``other::file:a.py``); with
    ``--ns <name>`` a bare id is resolved inside that namespace.
    """
    remote = click.get_current_context().obj.get("remote")
    if remote is not None:
        arguments = {"page_id": page_id, "namespace": ns_opt}
        if as_json:
            click.echo(json.dumps(remote_cli.call_remote(remote, "wiki_page", arguments), indent=2, default=str))
        else:
            click.echo(remote_cli.call_remote_text(remote, "wiki_page", arguments))
        return
    store = _resolve_read_store(path_, store_opt, backend_opt, ns_opt)
    page_id = _qualify_for_ns(page_id, ns_opt)
    data = _run(store.get_page(page_id, include_body=True))
    if data is None:
        raise click.ClickException(f"Page {page_id!r} not found. " f'Search first: wikitoolkit query "..."')
    if as_json:
        click.echo(json.dumps(data, indent=2, default=str))
        return
    body = str(data.get("body") or "")
    truncated = False
    if max_tokens is not None:
        body, truncated = truncate_to_tokens(body, max_tokens)
    click.echo(f"# {data.get('title')}  [{data.get('concept_id')}]")
    click.echo(f"category: {data.get('category')}")
    if data.get("summary"):
        click.echo(f"summary: {data.get('summary')}\n")
    click.echo(body)
    if truncated:
        click.echo("\n[... body truncated — re-run without --max-tokens]")


@wiki.command()
@click.argument("page_id")
@path_option
@click.option("--rel", default=None, help="Filter by edge relation (e.g. contains).")
@click.option(
    "--direction",
    type=click.Choice(["out", "in", "both"]),
    default="both",
    show_default=True,
)
@_store_options
@ns_option
@click.option("--json", "as_json", is_flag=True, help="Emit raw JSON.")
@remote_cli.remote_aware(proxied=True, tool="wiki_related")
def related(
    page_id: str,
    path_: str | None,
    rel: str | None,
    direction: str,
    store_opt: str | None,
    backend_opt: str | None,
    ns_opt: str | None,
    as_json: bool,
) -> None:
    """List pages linked to PAGE_ID by typed edges.

    PAGE_ID may carry a namespace prefix (``other::dir:pkg``); with
    ``--ns <name>`` a bare id is resolved inside that namespace.
    """
    remote = click.get_current_context().obj.get("remote")
    if remote is not None:
        arguments = {"page_id": page_id, "namespace": ns_opt}
        if as_json:
            click.echo(json.dumps(remote_cli.call_remote(remote, "wiki_related", arguments), indent=2, default=str))
        else:
            click.echo(remote_cli.call_remote_text(remote, "wiki_related", arguments))
        return
    store = _resolve_read_store(path_, store_opt, backend_opt, ns_opt)
    page_id = _qualify_for_ns(page_id, ns_opt)
    rows = _run(store.neighbors(page_id, rel=rel, direction=direction))
    if as_json:
        click.echo(json.dumps(rows, indent=2, default=str))
        return
    if not rows:
        click.echo(f"No edges from {page_id!r}.")
        return
    for row in rows:
        arrow = "→" if row.get("direction") == "out" else "←"
        click.echo(f"{arrow} [{row.get('concept_id')}] " f"({row.get('rel')}) {row.get('title', '')}")


def _probe_backend_reachable(root: Path, config: WikiProjectConfig) -> bool | None:
    """Bounded reachability probe for the primary plane.

    Args:
        root: Repository root.
        config: The (already effective) config to probe.

    Returns:
        ``None`` for local backends (sqlite/memory — no network hop, so
        reachability is not a meaningful question); ``True``/``False``
        for ``arangodb`` after a timeout-bounded connect probe. Mirrors
        :func:`parrot.knowledge.wiki.federation._open_arango`'s
        probe-then-close discipline: never keep a probe connection
        alive on this throwaway CLI event loop.
    """
    if config.backend != "arangodb":
        return None
    from parrot.knowledge.wiki.federation import DEFAULT_ARANGO_TIMEOUT

    async def _probe() -> bool:
        store = _open_store(root, config)
        try:
            await asyncio.wait_for(store.initialize(), timeout=DEFAULT_ARANGO_TIMEOUT)
            return True
        except Exception:  # noqa: BLE001 — reachability probe, not a hard failure
            return False
        finally:
            close = getattr(store, "close", None)
            if close is not None:
                try:
                    await close()
                except Exception:
                    _cli_logger.debug(
                        "Ignoring error closing probe connection for %r",
                        config.wiki_name,
                        exc_info=True,
                    )

    return _run(_probe())


@wiki.command("lint")
@path_option
@ns_option
@click.option("--rules", default=None, help="Comma-separated rule ids or packs (plane,export,adr,memory,llm).")
@click.option("--skip", multiple=True, help="Rule id to skip (repeatable).")
@click.option("--fix", is_flag=True, help="Apply safe, idempotent fixes (never deletes).")
@click.option("--llm", is_flag=True, help="Run the opt-in LLM contradiction pass.")
@click.option("--llm-model", default=None, help="LLM spec; else WIKI_LINT_LLM / WIKI_EXTRACT_LLM.")
@click.option("--llm-max-pairs", default=50, show_default=True, type=int)
@click.option("--report", "report_fmt", type=click.Choice(["json", "md"]), default="md", show_default=True)
@click.option("--output", default=None, help="Report directory (default: <storage>/lint).")
@click.option("--export-dir", default=None, help="OKF export directory to lint (default: none; export rules skip).")
@click.option("--ledger/--no-ledger", default=True, show_default=True)
@click.option(
    "--notes/--no-notes", default=False, show_default=True, help="Append notes to subject pages (writes to the store)."
)
@click.option("--fail-on", type=click.Choice(["error", "warning", "none"]), default="error", show_default=True)
@click.option("--json", "as_json", is_flag=True, help="Emit the report as JSON.")
def lint(
    path_: str | None,
    ns_opt: str | None,
    rules: str | None,
    skip: tuple[str, ...],
    fix: bool,
    llm: bool,
    llm_model: str | None,
    llm_max_pairs: int,
    report_fmt: str,
    output: str | None,
    export_dir: str | None,
    ledger: bool,
    notes: bool,
    fail_on: str,
    as_json: bool,
) -> None:
    """Lint the wiki graph, export, memories and ADRs; --fix applies safe fixes."""
    from parrot.knowledge.lint import LintOptions, LintRunner
    from parrot.knowledge.lint.routing import FindingRouter

    root, effective = _resolve_project_effective(path_)
    config = effective.config
    if not config.is_built(root):
        raise click.ClickException(f"Wiki not built for {root} — run `wikitoolkit build`.")
    store = _open_store(root, config)
    if is_server_backend(config.backend):
        try:
            _run(store.initialize())
        except Exception as exc:
            raise click.ClickException(
                f"Could not connect to {config.backend} for wiki {config.wiki_name!r}: " f"{exc}"
            ) from exc
    sources = _open_sources(root, config, store=store)
    read_store = _federate(root, config, store, ns_opt)
    report_dir = Path(output) if output is not None else config.storage_path(root) / "lint"
    if not report_dir.is_absolute():
        report_dir = root / report_dir
    options = LintOptions(
        rules=[r.strip() for r in rules.split(",") if r.strip()] if rules else None,
        skip=[s.strip() for s in skip if s.strip()],
        fix=fix,
        llm=llm,
        llm_model=llm_model,
        llm_max_pairs=llm_max_pairs,
        ledger=ledger,
        notes=notes,
        fail_on=None if fail_on == "none" else fail_on,
        export_dir=(root / export_dir) if export_dir else None,
        report_dir=report_dir,
    )
    router = FindingRouter(read_store, report_dir=report_dir, ledger=LedgerService.from_root(root) if ledger else None)
    report = _run(
        LintRunner(
            read_store,
            root=root,
            config=config,
            router=router,
            extras={"sources": sources},
        ).run(options)
    )
    if as_json:
        click.echo(report.model_dump_json())
    elif report_fmt == "json":
        click.echo(report.model_dump_json(indent=2))
    else:
        click.echo(
            f"Lint: {len(report.findings)} findings, {len(report.fixed)} fixed "
            f"(errors: {report.counts.get('error', 0)}, warnings: {report.counts.get('warning', 0)})."
        )
        for finding in report.findings[:20]:
            click.echo(
                f"  [{finding.severity}] {finding.rule_id}: {', '.join(finding.subjects) or '-'} — {finding.message}"
            )
        if len(report.findings) > 20:
            click.echo(f"  … {len(report.findings) - 20} more (see report files or --json).")
    click.get_current_context().exit(LintRunner.exit_code(report, None if fail_on == "none" else fail_on))


@wiki.command()
@path_option
@ns_option
@click.option("--json", "as_json", is_flag=True, help="Emit raw JSON.")
@remote_cli.remote_aware(proxied=True, tool="wiki_status")
def status(path_: str | None, ns_opt: str | None, as_json: bool) -> None:
    """Show wiki plane statistics, namespaces, and source staleness."""
    remote = click.get_current_context().obj.get("remote")
    if remote is not None:
        if as_json:
            click.echo(json.dumps(remote_cli.call_remote(remote, "wiki_status", {}), indent=2, default=str))
        else:
            click.echo(f"Mode      : remote ({remote.url})")
            click.echo(remote_cli.call_remote_text(remote, "wiki_status", {}))
        return
    root, effective = _resolve_project_effective(path_)
    config = effective.config
    overlay_label = str(effective.overlay_path) if effective.overlay_path else "base (no overlay)"
    reachable = _probe_backend_reachable(root, config)
    if not as_json:
        click.echo(f"Env       : {effective.env} ({overlay_label})")
        if reachable is not None:
            click.echo(f"Reachable : {'yes' if reachable else 'no'}")
    if not config.is_built(root):
        click.echo(f"Wiki not built for {root} — run `wikitoolkit build`.")
        return
    store = _open_store(root, config)
    if is_server_backend(config.backend):
        try:
            _run(store.initialize())
        except Exception as exc:  # surfaced as a clear CLI error
            raise click.ClickException(
                f"Could not connect to {config.backend} for wiki {config.wiki_name!r}: " f"{exc}"
            ) from exc
    # Source staleness is a property of the LOCAL plane — the manager
    # must see the real store, not the federation wrapping it.
    sources = _open_sources(root, config, store=store)
    read_store = _federate(root, config, store, ns_opt)
    stats = _run(read_store.stats())
    namespaces = stats.pop("namespaces", None)
    ns_skipped = stats.pop("skipped", None)
    stats.pop("local", None)
    # `--ns <name>` reports THAT plane's counters, so the header must
    # name it too — otherwise a foreign page count sits under the local
    # project's identity. Source staleness is a local-manifest concept
    # and is simply absent for a namespace.
    scoped_to = _scoped_namespace(root, config, ns_opt)
    entries = [] if scoped_to else sources.list_sources()
    stale = [e.source_id for e in entries if sources.is_stale(e.source_id)]
    payload: dict[str, Any] = {
        "root": str(root),
        "wiki_name": config.wiki_name,
        "backend": config.backend,
        "storage_dir": str(config.storage_path(root)),
        "env": effective.env,
        "overlay": overlay_label,
        "reachable": reachable,
        "stats": stats,
        "sources": len(entries),
        "stale_sources": len(stale),
        "languages": {name: s.mode for name, s in all_scanners().items()},
        # FEAT-498: same per-language mode mapping as "languages" above,
        # named for the structural symbol plane specifically — additive,
        # "languages" itself is unchanged for backward compatibility.
        "structural": {name: s.mode for name, s in all_scanners().items()},
        "symbols": _symbols_status(),
    }
    if scoped_to is not None:
        name, handle_cfg, storage_dir = scoped_to
        payload["namespace"] = name
        payload["wiki_name"] = name
        payload["backend"] = handle_cfg.backend
        payload["storage_dir"] = str(storage_dir) if storage_dir else None
        payload["sources"] = None
        payload["stale_sources"] = None
    if namespaces is not None:
        payload["namespaces"] = namespaces
        payload["skipped"] = ns_skipped or []
    # FEAT-532 TASK-2908: the federated Roblox API plane's stored
    # download timestamp + recorded Studio/creator-docs versions — a
    # pure local-manifest read (`get_roblox_status()`), never an API/CDN
    # probe. Machine-wide (parrot_home()-scoped), so this is included
    # regardless of which project/namespace `status` is otherwise
    # reporting on.
    from parrot.knowledge.wiki.roblox.ingest import get_roblox_status

    # FEAT-557: effective SQLite connection policy. Additive — every key
    # already in `payload` is unchanged. Read from the LOCAL store, not
    # from `read_store`, which may be a federated span.
    if isinstance(store, SQLiteWikiStore):
        payload["sqlite"] = _run(store.sqlite_settings())
        # The `sqlite3` CLI is never required by wikitoolkit itself (the
        # store talks to the DB through Python's stdlib `sqlite3` module
        # only) — this is purely a convenience hint for a human/agent who
        # wants to inspect `.parrot/wiki.db` or `.parrot/ledger/ledger.db`
        # directly instead of going through `wikitoolkit`/MCP tools.
        payload["sqlite_cli"] = shutil.which("sqlite3") is not None

    payload["roblox_api"] = get_roblox_status()
    if as_json:
        click.echo(json.dumps(payload, indent=2, default=str))
        return
    click.echo(f"Wiki      : {payload['wiki_name']} ({payload['backend']})")
    if scoped_to is None:
        click.echo(f"Root      : {root}")
    else:
        click.echo(f"Namespace : {scoped_to[0]} (of {root})")
    click.echo(f"Storage   : {payload['storage_dir']}")
    click.echo(
        f"Plane     : {stats.get('pages', 0)} pages, "
        f"{stats.get('edges', 0)} edges, "
        f"{stats.get('symbols', 0)} symbols, "
        f"~{stats.get('total_tokens', 0)} tokens"
    )
    if getattr(read_store, "supports_attrs", False):
        click.echo(f"Attrs     : {stats.get('attrs_pages', 0)} pages indexed")
    else:
        click.echo("Attrs     : unsupported")
    click.echo(f"Categories: {stats.get('categories', {})}")
    click.echo(f"Languages : {payload['languages']}")
    click.echo(f"Structural: {payload['structural']}")
    click.echo(f"Symbols   : {_format_symbols_status(payload['symbols'])}")
    if scoped_to is None:
        click.echo(f"Sources   : {len(entries)} tracked, {len(stale)} stale")
    if namespaces:
        click.echo("\nNamespaces:")
        header = f"  {'name':<16} {'kind':<9} {'backend':<9} {'origin':<7} {'pages':>7}  status"
        click.echo(header)
        for name in sorted(namespaces):
            block = namespaces[name]
            pages = block.get("pages")
            click.echo(
                f"  {name:<16} {block.get('kind', ''):<9} "
                f"{block.get('backend', ''):<9} {block.get('origin', ''):<7} "
                f"{'-' if pages is None else pages:>7}  {block.get('status', '')}"
            )
    for skip in ns_skipped or []:
        hint = f" — {skip.get('hint')}" if skip.get("hint") else ""
        click.echo(f"  {skip['name']:<16} {skip['reason']}{hint}")
    if stale:
        click.echo("Run `wikitoolkit build` to refresh stale sources.")

    # FEAT-557: render SQLite diagnostics block
    sqlite_info = payload.get("sqlite")
    if sqlite_info is not None:
        click.echo(
            f"\nSQLite     : journal={sqlite_info['journal_mode']}, "
            f"timeout={sqlite_info['busy_timeout_ms']}ms, "
            f"sync={sqlite_info['synchronous']}, "
            f"journal_limit={sqlite_info['journal_size_limit']}"
        )
        if sqlite_info["performance_pragmas"]:
            click.echo("           : performance pragmas ENABLED")
        else:
            click.echo("           : performance pragmas disabled")
        if not payload.get("sqlite_cli"):
            click.echo(
                "           : sqlite3 CLI not found on PATH — optional, only needed to "
                "inspect the .db files directly (e.g. `apt install sqlite3`)"
            )

    roblox_api = payload.get("roblox_api")
    if roblox_api is None:
        click.echo("\nRoblox API : not downloaded — run `wikitoolkit ingest roblox-api --refresh`.")
    else:
        click.echo(
            f"\nRoblox API : Studio {roblox_api['studio_version']}, "
            f"creator-docs {roblox_api['creator_docs_commit'][:12]}, "
            f"downloaded {roblox_api['downloaded_at']} "
            f"({roblox_api['class_count']} classes, {roblox_api['enum_count']} enums)"
        )


# --------------------------------------------------------------------------
# Structural symbol plane (FEAT-498)
# --------------------------------------------------------------------------


def _structural_tool(name: str, path_: str | None, ns_opt: str | None = None) -> Any:
    """Open the named structural tool (``wiki_symbol_lookup``/etc.) for one call.

    Reuses :func:`create_structural_tools` so the CLI's human-readable
    output is byte-identical to the MCP tools' own text rendering — the
    only difference is ``--json`` prints the Pydantic dict directly
    instead of going through an MCP client.

    Imported lazily: ``structural.service`` imports ``_ingest_files``/
    ``_open_sources`` from this module (TASK-2749), so a module-level
    import here would be circular.
    """
    from parrot.knowledge.wiki.structural.tools import create_structural_tools

    root, config = _resolve_project(path_)
    store = _federate(root, config, _require_built(root, config), ns_opt)
    tools = {tool.name: tool for tool in create_structural_tools(store, root, config)}
    return tools[name]


def _echo_structural_result(result: Any, as_json: bool) -> None:
    """Print a structural tool's ``ToolResult`` — text by default, dict for ``--json``."""
    payload = dict(result.result)
    text = payload.pop("text", "")
    if as_json:
        click.echo(json.dumps(payload, indent=2, default=str))
        return
    click.echo(text)


# FEAT-578: the ADR decision plane. Its commands live in decisions/cli.py to
# keep this module's size in check. Registration is lazy (FEAT-584 /
# TASK-3569): `decisions.cli` (and the service/store/structural chain it
# pulls in) is only imported once an `adr` subcommand is actually resolved,
# so the `claude-hook` fast path — and every other `wikitoolkit` invocation
# that never touches ADRs — no longer pays that import cost.
from parrot.knowledge.wiki.lazy_commands import LazyAdrGroup, LazyGroup  # noqa: E402  (bottom import breaks a cycle)

wiki.add_command(
    LazyAdrGroup(
        name="adr",
        help="Architectural decisions: ingest ADRs, look them up, and review candidates.",
    )
)
wiki.add_command(
    LazyGroup(
        name="standup",
        import_path="parrot.knowledge.wiki.standup.cli",
        attr="standup",
        help="Render a daily or period brief.",
    )
)
wiki.add_command(
    LazyGroup(
        name="standing",
        import_path="parrot.memory.standing.cli",
        attr="standing",
        help="Standing notes: index and lint.",
    )
)
wiki.add_command(
    LazyGroup(
        name="entity",
        import_path="parrot.knowledge.wiki.entity_cli",
        attr="entity",
        help="Manage typed wiki entities.",
    )
)
wiki.add_command(
    LazyGroup(
        name="spec",
        import_path="parrot.knowledge.wiki.decisions.spec_cli",
        attr="spec",
        help="Decision audit for SDD specs: governing decisions and consequences.",
    )
)
wiki.add_command(
    LazyGroup(
        name="decisions",
        import_path="parrot.knowledge.wiki.decisions.spec_cli",
        attr="decisions",
        help="Publish approved decision batches into the decision plane.",
    )
)
wiki.add_command(
    LazyGroup(
        name="glossary",
        import_path="parrot.knowledge.wiki.glossary.cli",
        attr="glossary",
        help="Manage the glossary of internal terms.",
    )
)


@wiki.group(name="symbols")
def symbols() -> None:
    """Query the codebase's structural symbol plane (FEAT-498)."""


@symbols.command("lookup")
@path_option
@ns_option
@click.argument("query")
@click.option("--kind", default=None, help="Exact symbol kind filter (e.g. function, class).")
@click.option("--language", default=None, help="Exact scanner-name filter (e.g. python).")
@click.option("--path-prefix", "path_prefix", default=None, help="rel_path must start with this prefix.")
@click.option("--limit", default=20, type=int, help="Maximum results.")
@click.option("--json", "as_json", is_flag=True, help="Emit the raw Pydantic dict as JSON.")
@remote_cli.remote_aware(proxied=True, tool="wiki_symbol_lookup")
def symbols_lookup(
    path_: str | None,
    ns_opt: str | None,
    query: str,
    kind: str | None,
    language: str | None,
    path_prefix: str | None,
    limit: int,
    as_json: bool,
) -> None:
    """Find a symbol (function/class/method) by name or qualname."""
    remote = click.get_current_context().obj.get("remote")
    if remote is not None:
        arguments = {
            "query": query,
            "kind": kind,
            "language": language,
            "path_prefix": path_prefix,
            "limit": limit,
            "namespace": ns_opt,
        }
        if as_json:
            click.echo(
                json.dumps(remote_cli.call_remote(remote, "wiki_symbol_lookup", arguments), indent=2, default=str)
            )
        else:
            click.echo(remote_cli.call_remote_text(remote, "wiki_symbol_lookup", arguments))
        return
    tool = _structural_tool("wiki_symbol_lookup", path_, ns_opt)
    kind_enum = SymbolKind(kind) if kind else None
    result = _run(tool._execute(query=query, kind=kind_enum, language=language, path_prefix=path_prefix, limit=limit))
    _echo_structural_result(result, as_json)


@symbols.command("outline")
@path_option
@ns_option
@click.argument("target")
@click.option("--depth", default=2, type=int, help="Maximum symbol nesting depth.")
@click.option("--source", "include_source", is_flag=True, help="Include a capped source excerpt (sym: targets only).")
@click.option("--json", "as_json", is_flag=True, help="Emit the raw Pydantic dict as JSON.")
@remote_cli.remote_aware(proxied=True, tool="wiki_code_outline")
def symbols_outline(
    path_: str | None,
    ns_opt: str | None,
    target: str,
    depth: int,
    include_source: bool,
    as_json: bool,
) -> None:
    """Get the symbol outline of a file: file:<rel>, sym:<rel>#<q>, or a relative path."""
    remote = click.get_current_context().obj.get("remote")
    if remote is not None:
        arguments = {"target": target, "depth": depth, "include_source": include_source, "namespace": ns_opt}
        if as_json:
            click.echo(
                json.dumps(remote_cli.call_remote(remote, "wiki_code_outline", arguments), indent=2, default=str)
            )
        else:
            click.echo(remote_cli.call_remote_text(remote, "wiki_code_outline", arguments))
        return
    tool = _structural_tool("wiki_code_outline", path_, ns_opt)
    result = _run(tool._execute(target=target, depth=depth, include_source=include_source))
    _echo_structural_result(result, as_json)


@symbols.command("blast")
@path_option
@ns_option
@click.argument("symbol")
@click.option(
    "--rel",
    "relations",
    multiple=True,
    help="Edge relation to follow (repeatable); default: calls, extends, implements, uses.",
)
@click.option("--depth", default=2, type=int, help="Maximum BFS depth.")
@click.option(
    "--inferred/--no-inferred",
    "include_inferred",
    default=True,
    help="Follow provenance='inferred' edges (globally-unique-name resolutions).",
)
@click.option(
    "--tests/--no-tests",
    "include_tests",
    default=True,
    help="Include symbols under a tests/ path.",
)
@click.option("--json", "as_json", is_flag=True, help="Emit the raw Pydantic dict as JSON.")
@remote_cli.remote_aware(proxied=True, tool="wiki_blast_radius")
def symbols_blast(
    path_: str | None,
    ns_opt: str | None,
    symbol: str,
    relations: tuple[str, ...],
    depth: int,
    include_inferred: bool,
    include_tests: bool,
    as_json: bool,
) -> None:
    """Find every symbol that transitively depends on (calls/extends/implements) SYMBOL."""
    remote = click.get_current_context().obj.get("remote")
    if remote is not None:
        arguments = {
            "symbol": symbol,
            "relations": list(relations) or None,
            "depth": depth,
            "include_inferred": include_inferred,
            "include_tests": include_tests,
            "namespace": ns_opt,
        }
        if as_json:
            click.echo(
                json.dumps(remote_cli.call_remote(remote, "wiki_blast_radius", arguments), indent=2, default=str)
            )
        else:
            click.echo(remote_cli.call_remote_text(remote, "wiki_blast_radius", arguments))
        return
    tool = _structural_tool("wiki_blast_radius", path_, ns_opt)
    result = _run(
        tool._execute(
            symbol=symbol,
            relations=list(relations) or None,
            depth=depth,
            include_inferred=include_inferred,
            include_tests=include_tests,
        )
    )
    _echo_structural_result(result, as_json)


# --------------------------------------------------------------------------
# Namespace registry (FEAT-450)
# --------------------------------------------------------------------------


def _namespace_source(
    src_project: str | None,
    src_store: str | None,
    src_database: str | None,
    src_vault: str | None,
) -> None:
    """Validate that exactly one namespace source flag was given.

    Raises:
        click.ClickException: When zero or several sources were given.
    """
    given = [
        flag
        for flag, value in (
            ("--project", src_project),
            ("--store", src_store),
            ("--database", src_database),
            ("--vault", src_vault),
        )
        if value
    ]
    if len(given) != 1:
        raise click.ClickException(
            "Give exactly one of --project / --store / --database / --vault " f"(got: {', '.join(given) or 'none'})."
        )


@contextmanager
def _global_registry_lock() -> Iterator[None]:
    """Serialise read-modify-write cycles on ``PARROT_HOME/wikis.json``.

    ``save_global_registry`` replaces the file atomically, which prevents
    a torn write but not a lost update: two concurrent ``ns add --global``
    calls would both read the original registry and the later
    ``os.replace`` would drop the earlier entry. Reuse the wiki writer
    lock, held across load + mutate + save.

    Yields:
        ``None``, with the lock held (advisory; a lock that cannot be
        taken is logged and the write proceeds, matching
        :func:`wiki_write_lock`).
    """
    home = parrot_home()
    home.mkdir(parents=True, exist_ok=True)
    with wiki_write_lock(home, timeout=REGISTRY_LOCK_WAIT_SECONDS) as acquired:
        if not acquired:
            _cli_logger.warning("Could not take the %s lock; writing anyway.", home)
        yield


def _stored_namespace_path(value: str | None, root: Path, is_global: bool) -> str | None:
    """Normalise a user-typed namespace path into its stored form.

    Args:
        value: The raw ``--project`` / ``--store`` / ``--vault`` value.
        root: Repository root (the base a repo entry is read back from).
        is_global: Whether the entry goes to the per-user registry.

    Returns:
        ``None`` when ``value`` is falsy; an absolute path for a global
        entry; a repo-root-relative path for a repo entry (so a checked-in
        ``wiki.json`` stays portable across clones).
    """
    if not value:
        return value
    target = Path(value).expanduser()
    if not target.is_absolute():
        target = Path.cwd() / target
    target = Path(os.path.normpath(target))
    if is_global:
        return str(target)
    return os.path.relpath(target, root.resolve())


def _namespace_built(cfg: WikiNamespaceConfig, base_dir: Path) -> bool | None:
    """Whether a declared namespace already has a plane on disk.

    Args:
        cfg: The namespace declaration.
        base_dir: Directory its relative paths resolve against.

    Returns:
        ``True``/``False`` for on-disk kinds, ``None`` for ArangoDB
        (server-hosted — there is no local artifact to probe).
    """
    if cfg.kind == "database":
        return None
    target = Path(cfg.target).expanduser()
    if not target.is_absolute():
        target = base_dir / target
    if cfg.kind in ("path", "vault"):
        try:
            # Same reasoning as `_scoped_namespace` above: the foreign
            # project's own environment/overlay decides its plane.
            foreign = load_effective_config(target).config
        except WikiConfigError:
            return False
        return foreign.is_built(target)
    if cfg.backend == "memory":
        return (target / "pages").exists()
    # Check for generation-published plane (experience store)
    from parrot.knowledge.wiki.experience.index import published_generation_dir

    if published_generation_dir(target) is not None:
        return True
    return (target / "wiki.db").exists()


@wiki.group(name="ns")
def ns() -> None:
    """Manage federated wiki namespaces (other wikis this one can read)."""


@ns.command("list")
@path_option
@click.option("--json", "as_json", is_flag=True, help="Emit raw JSON.")
@remote_cli.remote_aware(proxied=False)
def ns_list(path_: str | None, as_json: bool) -> None:
    """List the namespaces visible from this project (repo + global)."""
    root, config = _resolve_project(path_)
    declared = _declared_namespaces(config)
    rows = []
    for name in sorted(declared):
        cfg, origin = declared[name]
        base_dir = resolve_entry_base(origin, root, None if cfg.kind == "database" else cfg.target)
        built = _namespace_built(cfg, base_dir)
        rows.append(
            {
                "name": name,
                "kind": cfg.kind,
                "backend": cfg.backend,
                "origin": origin,
                "target": cfg.target,
                "weight": cfg.weight,
                "description": cfg.description,
                "built": built,
            }
        )
    if as_json:
        click.echo(json.dumps(rows, indent=2, default=str))
        return
    if not rows:
        click.echo("No namespaces declared. Add one with " "`wikitoolkit ns add <name> --project <dir>`.")
        return
    click.echo(f"{'name':<16} {'kind':<9} {'backend':<9} {'origin':<7} " f"{'built':<6} target")
    for row in rows:
        built = "n/a" if row["built"] is None else ("yes" if row["built"] else "no")
        click.echo(
            f"{row['name']:<16} {row['kind']:<9} {row['backend']:<9} " f"{row['origin']:<7} {built:<6} {row['target']}"
        )
        if row["description"]:
            click.echo(f"{'':<16} {row['description']}")


@ns.command("add")
@click.argument("name")
@path_option
@click.option(
    "--project",
    "src_project",
    default=None,
    help="Root of another wiki project (kind: path).",
)
@click.option(
    "--store",
    "src_store",
    default=None,
    help="Pre-built store directory (kind: store).",
)
@click.option(
    "--backend",
    "backend_opt",
    default=None,
    help=(
        "Backend of a --store directory ('sqlite' or 'memory', default: "
        "sqlite) OR of a --database entry ('arangodb', the default, or a "
        "satellite-registered backend name — e.g. 'ontology_legal', "
        "FEAT-449 M7 — see register_wiki_backend in wiki/store.py). Not "
        "validated against the registry here; an unknown name surfaces "
        "as a ValueError when the namespace is actually opened."
    ),
)
@click.option(
    "--database",
    "src_database",
    default=None,
    help="ArangoDB (or a registered extra backend's) database holding the plane (kind: database).",
)
@click.option(
    "--credentials-env",
    default="ARANGODB",
    show_default=True,
    help="Env var prefix for --database credentials.",
)
@click.option(
    "--vault",
    "src_vault",
    default=None,
    help="Obsidian vault root (kind: vault; requires .obsidian/).",
)
@click.option("--description", default="", help="What this namespace holds.")
@click.option(
    "--weight",
    default=1.0,
    show_default=True,
    type=float,
    help="Score multiplier when merging this namespace (0.0-1.0).",
)
@click.option(
    "--global",
    "is_global",
    is_flag=True,
    help="Write to the per-user registry (PARROT_HOME/wikis.json) " "instead of this repo's wiki.json.",
)
@remote_cli.remote_aware(proxied=False)
def ns_add(
    name: str,
    path_: str | None,
    src_project: str | None,
    src_store: str | None,
    backend_opt: str | None,
    src_database: str | None,
    credentials_env: str,
    src_vault: str | None,
    description: str,
    weight: float,
    is_global: bool,
) -> None:
    """Register NAME as a namespace this wiki can read.

    This is the only writer of namespace entries — neither ``build`` nor
    any other command ever self-registers a wiki.
    """
    try:
        validate_namespace_name(name)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    _namespace_source(src_project, src_store, src_database, src_vault)
    if src_store and backend_opt not in (None, "sqlite", "memory"):
        raise click.ClickException(
            f"--backend {backend_opt!r} is not valid for --store — a "
            "pre-built store directory only supports 'sqlite' or 'memory'. "
            "Registered extra backends (e.g. 'ontology_legal') are only "
            "valid for --database entries."
        )

    # `ns add` (non-global) mutates and re-persists the BASE config, so it
    # must resolve the raw base — never the environment-merged one, or an
    # active overlay's values would get baked permanently into wiki.json.
    root = _find_repo_root(path_)
    try:
        config = load_project_config(root)
    except WikiConfigError as exc:
        raise click.ClickException(str(exc)) from exc
    base_dir = parrot_home() if is_global else root

    # A path typed at the shell is relative to the CALLER's cwd, but a
    # stored entry is read back relative to its registry's directory
    # (repo root / PARROT_HOME). Resolve it here so the two can never
    # disagree: repo entries keep a portable repo-relative form
    # (`../asyncdb`), global entries are stored absolute.
    src_project = _stored_namespace_path(src_project, root, is_global)
    src_store = _stored_namespace_path(src_store, root, is_global)
    src_vault = _stored_namespace_path(src_vault, root, is_global)

    if src_vault:
        vault_dir = Path(src_vault).expanduser()
        if not vault_dir.is_absolute():
            vault_dir = base_dir / vault_dir
        # Inline probe — importing vault_scan here would drag the
        # Obsidian interfaces into every `ns add`.
        if not (vault_dir / ".obsidian").is_dir():
            raise click.ClickException(
                f"{vault_dir} is not an Obsidian vault (no .obsidian/ "
                "directory). Use --project for a plain wiki project."
            )

    try:
        entry = WikiNamespaceConfig(
            path=src_project,
            store=src_store,
            backend=backend_opt or "sqlite",
            database=src_database,
            credentials_env=credentials_env,
            vault=src_vault,
            description=description,
            weight=weight,
        )
    except ValidationError as exc:
        raise click.ClickException(f"Invalid namespace entry: {exc}") from exc

    if is_global:
        with _global_registry_lock():
            registry = load_global_registry()
            if name in registry.namespaces:
                raise click.ClickException(
                    f"Namespace {name!r} already exists in the global "
                    f"registry ({global_registry_path()}). Remove it first."
                )
            registry.namespaces[name] = entry
            written = save_global_registry(registry)
    else:
        if name in config.namespaces:
            raise click.ClickException(f"Namespace {name!r} already exists in {config_path(root)}. " "Remove it first.")
        config.namespaces[name] = entry
        written = save_project_config(root, config)
        if name in load_global_registry().namespaces:
            click.echo(f"Note: this repo entry shadows the global namespace {name!r}.")

    click.echo(f"Added namespace {name!r} ({entry.kind}) → {written}")
    built = _namespace_built(entry, base_dir)
    if built is False:
        target = Path(entry.target).expanduser()
        if not target.is_absolute():
            target = base_dir / target
        flag = "--store" if entry.kind == "store" else "--path"
        click.echo(f"Namespace {name!r} has no plane yet — build it with " f"`wikitoolkit build {flag} {target}`.")


@ns.command("remove")
@click.argument("name")
@path_option
@click.option(
    "--global",
    "is_global",
    is_flag=True,
    help="Remove from the per-user registry instead of this repo.",
)
@remote_cli.remote_aware(proxied=False)
def ns_remove(name: str, path_: str | None, is_global: bool) -> None:
    """Remove namespace NAME from this repo (or the global registry)."""
    if is_global:
        with _global_registry_lock():
            registry = load_global_registry()
            if name not in registry.namespaces:
                raise click.ClickException(f"No namespace {name!r} in {global_registry_path()}.")
            del registry.namespaces[name]
            written = save_global_registry(registry)
    else:
        root, config = _resolve_project(path_)
        if name not in config.namespaces:
            raise click.ClickException(f"No namespace {name!r} in {config_path(root)}.")
        del config.namespaces[name]
        written = save_project_config(root, config)
    click.echo(f"Removed namespace {name!r} from {written}")


# --------------------------------------------------------------------------
# Ledger commands (FEAT-566 — SDD Work Ledger)
# --------------------------------------------------------------------------

_SPEC_PARENT_RE = re.compile(r"^spec:(FEAT-\d+)$")


def _load_ledger_snapshot(root: Path) -> list[dict[str, Any]]:
    """Open rows from the committed ``sdd/ledger/issues.jsonl`` — the busy-index fallback for plan-fix."""
    path = root / "sdd" / "ledger" / "issues.jsonl"
    rows: list[dict[str, Any]] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("status") == "open":
            rows.append(row)
    return rows


def _spec_parent_ids(rows: list[dict[str, Any]]) -> set[str]:
    """``FEAT-<NNN>`` ids from rows whose ``discovered_from`` is ``spec:FEAT-<NNN>`` (other forms yield nothing)."""
    return {m.group(1) for row in rows if (m := _SPEC_PARENT_RE.match(str(row.get("discovered_from") or "")))}


def _dedupe_slugs(plan: FixPlan, specs_dir: Path) -> None:
    """Suffix colliding ``suggested_slug`` values with ``-2``, ``-3``… in group order (deterministic, I/O lives here)."""
    try:
        seen = {p.name[: -len(".spec.md")] for p in specs_dir.glob("*.spec.md")} if specs_dir.exists() else set()
    except OSError:
        return
    for group in plan.groups:
        base = group.suggested_slug
        slug = base
        n = 2
        while slug in seen:
            slug = f"{base}-{n}"
            n += 1
        group.suggested_slug = slug
        seen.add(slug)


@wiki.group(name="usage")
def usage() -> None:
    """Per-spec token and cost reporting."""


@usage.command("report")
@click.option("--feat", "feat_id", required=True, help="Feature id, e.g. FEAT-783.")
@click.option("--by", type=click.Choice(["task", "model", "seat"]), default="task")
@click.option("--format", "fmt", type=click.Choice(["markdown", "json"]), default="markdown")
@click.option(
    "--root", type=click.Path(path_type=Path), default=None, help="Durable usage root (default: main checkout)."
)
def usage_report(feat_id: str, by: str, fmt: str, root: Path | None) -> None:
    """Render tokens and cost for one feature."""
    from parrot.flows.dev_loop.usage_report import UsageReport, render_usage_markdown
    from parrot.knowledge.wiki.usage_operations import UsageReportInput, op_usage_report

    result = _run(op_usage_report(UsageReportInput(feat_id=feat_id, by=by), root=root))
    if result.is_error:
        raise click.ClickException(result.text)
    data = result.data or {}
    if fmt == "json":
        click.echo(json.dumps(data, indent=2))
        return
    click.echo(render_usage_markdown(UsageReport.model_validate(data)))


@wiki.group(name="ledger")
def ledger() -> None:
    """Manage the SDD work ledger, discovered work, and spec graph."""


@ledger.command("open")
@click.option("--kind", type=click.Choice(["bug", "tech_debt", "feature_gap", "vulnerability", "lint"]), default="bug")
@click.option("--severity", type=click.Choice(["critical", "major", "minor", "low"]), default="minor")
@click.option("--discovered-from", required=True, help="Source: spec:<FEAT-ID>, task:<TASK-ID>, review:<TASK-ID>")
@click.option("--about", multiple=True, help="Symbol/file IDs affected by this issue.")
@click.option("--title", required=True, help="Issue title.")
@click.option("--body", required=True, help="Issue description.")
@remote_cli.remote_aware(proxied=True, tool="ledger_open")
def ledger_open(
    kind: str,
    severity: str,
    discovered_from: str,
    about: tuple[str, ...],
    title: str,
    body: str,
) -> None:
    """Open a new issue in the ledger."""
    remote = click.get_current_context().obj.get("remote")
    if remote is not None:
        arguments = {
            "title": title,
            "body": body,
            "kind": kind,
            "severity": severity,
            "discovered_from": discovered_from,
            "about": list(about) or None,
        }
        click.echo(remote_cli.call_remote_text(remote, "ledger_open", arguments))
        return
    try:
        service = LedgerService.from_root()
        issue_id = _run(
            service.open_issue(
                title=title,
                body=body,
                kind=cast(IssueKind, kind),
                severity=severity,
                discovered_from=discovered_from,
                about=list(about),
                actor="agent:cli",
            )
        )
        click.echo(f"Opened {issue_id}")
    except WikiStoreBusy as exc:
        click.echo(f"Ledger index is busy ({exc.operation}); issue queued (index_pending)")
    except OSError as exc:
        if exc.errno != errno.EROFS:
            raise
        click.echo(f"Ledger unavailable; NOT filed: shared ledger is read-only ({exc})")


@ledger.command("ready")
@click.option("--kind", type=click.Choice(["bug", "tech_debt", "feature_gap", "vulnerability", "lint"]), default=None)
@remote_cli.remote_aware(proxied=True, tool="ledger_ready")
def ledger_ready(kind: str | None) -> None:
    """List unclaimed, open issues."""
    remote = click.get_current_context().obj.get("remote")
    if remote is not None:
        click.echo(remote_cli.call_remote_text(remote, "ledger_ready", {"kind": kind}))
        return
    service = LedgerService.from_root()
    try:
        kind_enum = cast(IssueKind, kind) if kind else None
        issues = _run(service.ready_work(kind=kind_enum))
        for issue in issues:
            click.echo(f"{issue['issue_id']} [{issue['severity']}] {issue['title']} " f"({issue['kind']})")
        if not issues:
            click.echo("No ready issues.")
    except WikiStoreBusy as exc:
        click.echo(f"Ledger index is busy ({exc.operation}); no ready issues available (index_pending)")


@ledger.command("list")
@click.option(
    "--status",
    "statuses",
    multiple=True,
    type=click.Choice(["open", "claimed", "closed", "superseded", "all"]),
    help="Repeatable; default open+claimed.",
)
@click.option("--kind", type=click.Choice(["bug", "tech_debt", "feature_gap", "vulnerability", "lint"]), default=None)
@click.option("--severity", type=click.Choice(["critical", "major", "minor", "low"]), default=None)
@click.option("--about", "about_prefix", default=None, help="Keep issues whose about starts with this prefix.")
@click.option("--json", "as_json", is_flag=True, help="Emit raw JSON.")
@remote_cli.remote_aware(proxied=True, tool="ledger_list")
def ledger_list(
    statuses: tuple[str, ...], kind: str | None, severity: str | None, about_prefix: str | None, as_json: bool
) -> None:
    """List ledger issues with full issue, group, and feature identifiers."""
    want_all = "all" in statuses
    explicit = [status for status in statuses if status != "all"]
    remote = click.get_current_context().obj.get("remote")
    if remote is not None:
        arguments = {
            "statuses": explicit or None,
            "all_statuses": want_all,
            "kind": kind,
            "severity": severity,
            "about_prefix": about_prefix,
        }
        if as_json:
            click.echo(json.dumps(remote_cli.call_remote(remote, "ledger_list", arguments), indent=2, default=str))
        else:
            click.echo(remote_cli.call_remote_text(remote, "ledger_list", arguments))
        return
    service = LedgerService.from_root()
    try:
        resolved = get_args(IssueStatus) if want_all else (tuple(explicit) or ("open", "claimed"))
        issues = _run(
            service.list_issues(
                resolved,
                kind=cast(IssueKind, kind) if kind else None,
                severity=cast(IssueSeverity, severity) if severity else None,
                about_prefix=about_prefix,
            )
        )
    except WikiStoreBusy as exc:
        click.echo(f"Ledger index is busy ({exc.operation}); no issues available (index_pending)")
        return
    if as_json:
        click.echo(json.dumps({"issues": issues}, indent=2, default=str))
        return
    click.echo(render_issue_listing(issues))


@ledger.command("show")
@click.argument("issue_id")
@click.option("--json", "as_json", is_flag=True, help="Emit raw JSON.")
@click.option("--no-history", is_flag=True, help="Omit the event history.")
@remote_cli.remote_aware(proxied=True, tool="ledger_show")
def ledger_show(issue_id: str, as_json: bool, no_history: bool) -> None:
    """Show one ledger issue in full: state, body and event history."""
    remote = click.get_current_context().obj.get("remote")
    if remote is not None:
        arguments = {"issue_id": issue_id, "include_history": not no_history}
        if as_json:
            click.echo(json.dumps(remote_cli.call_remote(remote, "ledger_show", arguments), indent=2, default=str))
        else:
            click.echo(remote_cli.call_remote_text(remote, "ledger_show", arguments))
        return
    service = LedgerService.from_root()
    try:
        issue = _run(service.get_issue(issue_id))
        if issue is None:
            raise click.ClickException(f"Issue {normalize_issue_id(issue_id)} not found")
        history = [] if no_history else _run(service.issue_history(issue_id))
    except WikiStoreBusy as exc:
        click.echo(f"Ledger index is busy ({exc.operation}); issue unavailable (index_pending)")
        return
    if as_json:
        payload: dict[str, Any] = {"issue": issue}
        if not no_history:
            payload["history"] = history
        click.echo(json.dumps(payload, indent=2, default=str))
        return
    header_fields = (
        ("id", issue.get("issue_id")),
        ("title", issue.get("title")),
        ("status", issue.get("status")),
        ("kind", issue.get("kind")),
        ("severity", issue.get("severity")),
        ("acknowledged", issue.get("acknowledged")),
        ("discovered_from", issue.get("discovered_from")),
        ("about", ", ".join(issue.get("about") or [])),
        ("claimed_by", issue.get("claimed_by")),
        ("closed_by", issue.get("closed_by")),
        ("closed_reason", issue.get("closed_reason")),
        ("resolved_by", issue.get("resolved_by")),
    )
    for key, value in header_fields:
        if value is None or value == "" or value is False:
            continue
        click.echo(f"{key}: {value}")
    click.echo()
    click.echo(str(issue.get("body") or ""), nl=False)
    if not no_history:
        click.echo()
        click.echo("History:")
        for event in history:
            click.echo(f"{event['ts']} {event['actor']} {event['kind']}", nl=False)
            payload = event.get("payload") or {}
            detail = next(
                (payload[key] for key in ("reason", "claimed_by", "unclaimed_by", "resolved_by") if payload.get(key)),
                None,
            )
            if detail is not None:
                click.echo(f" {detail}", nl=False)
            click.echo()


@ledger.command("claim")
@click.argument("issue_id")
@click.option("--actor", default="agent:cli", help="Actor claiming the issue.")
@remote_cli.remote_aware(proxied=True, tool="ledger_claim")
def ledger_claim(issue_id: str, actor: str) -> None:
    """Claim an issue for work."""
    remote = click.get_current_context().obj.get("remote")
    if remote is not None:
        click.echo(
            remote_cli.call_remote_text(remote, "ledger_claim", {"issue_id": issue_id, "actor": actor}, by=actor)
        )
        return
    service = LedgerService.from_root()
    try:
        success = _run(service.claim(issue_id, actor))
        if success:
            click.echo(f"Claimed {issue_id}")
        else:
            click.echo(f"Could not claim {issue_id} (already claimed or closed)")
            raise SystemExit(1)
    except WikiStoreBusy as exc:
        click.echo(f"Ledger index is busy ({exc.operation}); cannot claim")
        raise SystemExit(2) from exc


@ledger.command("acknowledge")
@click.argument("issue_id")
@click.option("--reason", required=True, help="Reason for acknowledgement.")
@click.option("--actor", required=True, help="Must be human:<name>.")
@remote_cli.remote_aware(proxied=False)
def ledger_acknowledge(issue_id: str, reason: str, actor: str) -> None:
    """Acknowledge a critical issue (human-only)."""
    service = LedgerService.from_root()
    success = _run(service.acknowledge(issue_id, reason, actor))
    if success:
        click.echo(f"Acknowledged {issue_id}")
    else:
        click.echo(f"Cannot acknowledge: actor {actor!r} is not human (must be human:<name>)")
        raise SystemExit(1)


@ledger.command("close")
@click.argument("issue_id")
@click.option("--reason", required=True, help="Reason for closing.")
@click.option("--actor", default="agent:cli", help="Actor closing the issue.")
@click.option("--resolved-by", default=None, help="Evidence ref: commit:<sha> or task:TASK-<NNN>.")
@click.option(
    "--force",
    is_flag=True,
    help="Close even when another actor holds the claim (deliberate hand-off, e.g. /sdd-done).",
)
@remote_cli.remote_aware(proxied=True, tool="ledger_close")
def ledger_close(issue_id: str, reason: str, actor: str, resolved_by: str | None, force: bool) -> None:
    """Close an issue. A claimed issue closes only for its claimant unless --force."""
    remote = click.get_current_context().obj.get("remote")
    if remote is not None:
        if force:
            click.echo("--force is not supported with a remote ledger; close it locally", err=True)
            raise SystemExit(1)
        arguments = {"issue_id": issue_id, "reason": reason, "resolved_by": resolved_by, "actor": actor}
        click.echo(remote_cli.call_remote_text(remote, "ledger_close", arguments, by=actor))
        return
    service = LedgerService.from_root()
    try:
        success = _run(service.close_issue(issue_id, reason, actor, resolved_by=resolved_by, force=force))
        if success:
            click.echo(f"Closed {issue_id}")
        else:
            click.echo(f"Could not close {issue_id}")
            raise SystemExit(1)
    except ClaimHeldByOther as exc:
        click.echo(f"Could not close {issue_id}: claimed by {exc.claimed_by} (pass --force to override)", err=True)
        raise SystemExit(1) from exc
    except WikiStoreBusy as exc:
        click.echo(f"Ledger index is busy ({exc.operation}); issue queued (index_pending)")


@ledger.command("plan-fix")
@click.option("--kind", type=click.Choice(["bug", "tech_debt", "feature_gap", "vulnerability", "lint"]), default=None)
@click.option("--severity", type=click.Choice(["critical", "major", "minor", "low"]), default=None)
@click.option("--lane", type=click.Choice(["fast", "sdd"]), default=None, help="Force the lane for every group.")
@click.option("--json", "as_json", is_flag=True, help="Emit the FixPlan as JSON (stdout only).")
def ledger_plan_fix(kind: str | None, severity: str | None, lane: str | None, as_json: bool) -> None:
    """Plan a fix batch: severity-ordered, file-grouped, lane-labelled (FEAT-572)."""
    service = LedgerService.from_root()
    try:
        rows = _run(service.ready_work(kind=cast(IssueKind, kind) if kind else None))
    except WikiStoreBusy as exc:
        click.echo(f"Ledger index is busy ({exc.operation}); planning from committed snapshot", err=True)
        rows = _load_ledger_snapshot(service.shared_root)
    parents = _spec_parent_ids(rows)
    try:
        status = _run(service.feature_index_status(parents)) if parents else {}
    except OSError as exc:
        click.echo(f"Index directory unreadable ({exc}); parents reported as not open", err=True)
        status = {}
    try:
        plan = plan_fix_batch(
            rows,
            kind=cast(IssueKind, kind) if kind else None,
            severity=cast(IssueSeverity, severity) if severity else None,
            lane_override=cast(Lane, lane) if lane else None,
            parent_index_status=status,
        )
    except ValueError as exc:  # S7: --lane fast on a critical/vulnerability group
        click.echo(f"Refused: {exc}", err=True)
        raise SystemExit(1) from exc
    _dedupe_slugs(plan, service.shared_root / "sdd" / "specs")
    if as_json:
        click.echo(plan.model_dump_json(indent=2))
        return
    if not plan.groups:
        click.echo("No ready issues.")
        return
    for group in plan.groups:
        click.echo(
            f"{group.group_id} [{group.max_severity}] lane={group.lane} "
            f"slug={group.suggested_slug} ({group.lane_reason})"
        )
        for issue in group.issues:
            click.echo(f"  {issue.issue_id} [{issue.severity}] {issue.title} ({issue.kind})")


@ledger.command("unclaim")
@click.argument("issue_id")
@click.option("--reason", required=True, help="Why the claim is being released.")
@click.option("--actor", default="agent:cli", help="Actor releasing the claim.")
@click.option("--force", is_flag=True, help="Release a claim held by another actor (e.g. a stale claim).")
def ledger_unclaim(issue_id: str, reason: str, actor: str, force: bool) -> None:
    """Release a claim so the issue returns to `ledger ready`. Only the claimant may release it unless --force."""
    service = LedgerService.from_root()
    try:
        if _run(service.unclaim(issue_id, reason, actor, force=force)):
            click.echo(f"Unclaimed {issue_id}")
        else:
            click.echo(f"Could not unclaim {issue_id} (not claimed or unknown)")
            raise SystemExit(1)
    except ClaimHeldByOther as exc:
        click.echo(f"Could not unclaim {issue_id}: claimed by {exc.claimed_by} (pass --force to override)", err=True)
        raise SystemExit(1) from exc
    except WikiStoreBusy as exc:
        click.echo(f"Ledger index is busy ({exc.operation}); cannot unclaim")
        raise SystemExit(2) from exc


@ledger.command("retract-feedback")
@click.argument("feedback_ids", nargs=-1, required=True)
@click.option("--reason", required=True, help="Why the recorded correction is wrong (kept in the audit trail).")
@click.option("--actor", default="agent:cli", help="Actor withdrawing the correction, e.g. human:jesus.")
def ledger_retract_feedback(feedback_ids: tuple[str, ...], reason: str, actor: str) -> None:
    """Withdraw misattributed coder feedback (`coder-feedback:<digest>` ids) from model lessons."""
    from parrot.knowledge.wiki.ledger.coder_feedback import CoderFeedbackStore

    store = CoderFeedbackStore.from_root(Path.cwd())
    missing = 0
    for feedback_id in feedback_ids:
        if _run(store.retract(feedback_id, reason, actor)):
            click.echo(f"Retracted {feedback_id}")
        else:
            click.echo(f"Could not retract {feedback_id} (unknown or already retracted)")
            missing += 1
    if missing:
        raise SystemExit(1)


@ledger.command("context")
@click.argument("file_paths", nargs=-1, required=True)
@click.option("--max-tokens", default=3000, help="Token budget for context.")
@remote_cli.remote_aware(proxied=True, tool="ledger_context")
def ledger_context(file_paths: tuple[str, ...], max_tokens: int) -> None:
    """Get context for file paths: open issues touching them."""
    remote = click.get_current_context().obj.get("remote")
    if remote is not None:
        click.echo(
            remote_cli.call_remote_text(
                remote,
                "ledger_context",
                {"file_paths": list(file_paths), "max_tokens": max_tokens},
            )
        )
        return
    service = LedgerService.from_root()
    context = _run(service.get_context(list(file_paths), max_tokens=max_tokens))
    if context:
        click.echo(context)
    else:
        click.echo("(no relevant open issues)")


@ledger.command("blockers")
@click.argument("feature_id")
@remote_cli.remote_aware(proxied=False)
def ledger_blockers(feature_id: str) -> None:
    """List unacknowledged critical issues blocking a feature merge."""
    service = LedgerService.from_root()
    issues = _run(service.merge_blockers(feature_id))
    if issues:
        for issue in issues:
            click.echo(
                f"{issue['issue_id']} [{issue['severity']}] {issue['title']} "
                f"(discovered from {issue['discovered_from']})"
            )
        raise SystemExit(1)
    click.echo("No blocking issues.")


@ledger.command("export")
@click.option("--dest", default="sdd/ledger/issues.jsonl", help="Export destination.")
@click.option(
    "--no-reconcile",
    is_flag=True,
    default=False,
    help="Rebuild from this machine's ledger only; drops issues it has never seen (destructive).",
)
@remote_cli.remote_aware(proxied=False)
def ledger_export(dest: str, no_reconcile: bool) -> None:
    """Export the ledger snapshot."""
    service = LedgerService.from_root()
    dest_path = Path(dest)
    changed = _run(service.export_snapshot(dest_path, reconcile=not no_reconcile))
    if changed:
        click.echo(f"Exported {dest_path} (changed)")
    else:
        click.echo(f"Exported {dest_path} (unchanged)")


def _git_toplevel(cwd: Path) -> Path:
    """Return Git's top-level directory, or a shared-root/current-directory fallback."""
    result = subprocess.run(
        ["git", "-C", str(cwd), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0 and result.stdout.strip():
        return Path(result.stdout.strip())
    return find_shared_root(cwd) or cwd


@ledger.command("export-log")
@click.option("--repo-root", default=None, help="Checkout whose sdd/ledger/ is written; default: git toplevel of cwd")
@click.option("--stage", is_flag=True, default=False, help="git add the file when it changed")
@click.option("--quiet", is_flag=True, default=False)
@remote_cli.remote_aware(proxied=False)
def ledger_export_log(repo_root: str | None, stage: bool, quiet: bool) -> None:
    """Append shareable events to the committed log for explicit diagnostics only."""
    if stage:
        click.echo(
            "export-log --stage is obsolete (FEAT-758): ledger events no longer travel in feature commits. "
            "Re-run `parrot claude install` to upgrade the hooks; /sdd-done delivers events with "
            "`wikitoolkit ledger outbox prepare|integrate`.",
            err=True,
        )
        raise SystemExit(4)
    root = Path(repo_root) if repo_root else _git_toplevel(Path.cwd())
    try:
        report = _run(LedgerService.from_root().export_shared_log(root))
    except OSError as exc:
        raise click.ClickException(str(exc)) from exc
    if not quiet:
        if report.added:
            click.echo(f"Exported {report.dest} (+{report.added} events)")
        else:
            click.echo(f"Exported {report.dest} (unchanged)")


_OUTBOX_EXIT = {"delivered": 0, "already_delivered": 0, "pending": 2, "conflict": 3, "unsupported": 4}
# Recovery guidance for the delivery error codes whose cause is not the network.
_DELIVERY_HINTS = {
    "sandbox-host-only": "ledger delivery pushes to the remote, a host-only act: run it from a host shell, "
    "never from an SDD worker sandbox.",
    "push-guarded": "the delivery checkout still carries the sandbox push guard (remote.origin.pushurl=no_push) "
    "from the shared git config or the primary checkout's config.worktree. On the host, "
    "`git -C {repo_root} config --show-origin --get-all remote.origin.pushurl` shows where it is set.",
}


@ledger.group("jira")
@remote_cli.remote_aware(proxied=True)
def ledger_jira() -> None:
    """Sync ledger issue groups to Jira: one Epic per feature, one Task per issue (FEAT-986)."""


def _ledger_jira_local_service() -> LedgerService:
    """Return the local ledger, refusing a remote one."""
    if click.get_current_context().obj.get("remote") is not None:
        raise click.ClickException("ledger jira is not supported with a remote ledger")
    return LedgerService.from_root()


def _render_jira_push(report: Any) -> str:
    """Render a PushReport as one line per outcome plus a totals line."""
    if not report.outcomes:
        return "Nothing to do."

    outcome_names = (
        "created",
        "linked-existing",
        "finished",
        "would-create",
        "would-finish",
        "skipped",
        "error",
    )
    counts = Counter(outcome.outcome for outcome in report.outcomes)
    lines = [f"new-epic  {group}  (unless Jira already has it)" for group in report.epics_to_create]
    lines += [
        (
            f"{outcome.outcome}  {outcome.issue_id}  {outcome.group}  " f"{outcome.jira_key or '-'}  {outcome.detail}"
        ).rstrip()
        for outcome in report.outcomes
    ]
    totals = ", ".join(f"{name} {counts[name]}" for name in outcome_names)
    dry_run_suffix = ", dry run" if report.dry_run else ""
    lines.append(f"Totals: {totals} (project {report.project}{dry_run_suffix})")
    return "\n".join(lines)


def _jira_feature_arg(raw: str) -> str:
    """Normalize known Jira feature filter spellings while preserving unknown values."""
    value = raw.strip()
    match = re.fullmatch(r"feat-(\d+)", value, flags=re.IGNORECASE)
    if match is not None:
        return f"FEAT-{match.group(1)}"
    if value.casefold() == "unassigned":
        return "unassigned"
    return raw


@ledger_jira.command("push")
@click.option("--feature", "features", multiple=True, help="FEAT-<NNN> or 'unassigned'; repeatable.")
@click.option("--issue", "issue_ids", multiple=True, help="Ledger issue id; repeatable.")
@click.option("--close-only", is_flag=True, help="Only finish Tasks of closed issues; create nothing.")
@click.option("--dry-run", is_flag=True, help="Show the plan; call neither Jira nor the ledger.")
@click.option("--json", "as_json", is_flag=True, help="Print the report as JSON.")
@click.option("--actor", default="agent:ledger-jira", show_default=True)
def ledger_jira_push(
    features: tuple[str, ...], issue_ids: tuple[str, ...], close_only: bool, dry_run: bool, as_json: bool, actor: str
) -> None:
    """Create missing Epics/Tasks and finish the Tasks of closed issues."""
    from parrot.knowledge.wiki.ledger.jira_export import JiraSyncUnavailable, PushReport, build_writer, plan_sync, push
    from parrot.sdd.config import SddConfigError, load_sdd_config

    service = _ledger_jira_local_service()
    try:
        settings = load_sdd_config().jira
    except SddConfigError as exc:
        raise click.ClickException(str(exc)) from exc
    if settings is None:
        raise click.ClickException('sdd/config.json has no "jira" block (FEAT-986); add {"jira": {"project": "<KEY>"}}')
    wanted_features = tuple(_jira_feature_arg(feature) for feature in features)
    wanted_issues = [normalize_issue_id(issue_id) for issue_id in issue_ids]
    unknown = [issue_id for issue_id in wanted_issues if _run(service.get_issue(issue_id)) is None]
    if unknown:
        raise click.ClickException(f"unknown ledger issue id(s): {', '.join(unknown)}")
    rows = _run(service.list_issues(("open", "claimed", "closed", "superseded")))
    pending = any(
        action.action != "none"
        for action in plan_sync(rows, features=wanted_features, issue_ids=wanted_issues, close_only=close_only)
    )
    if not pending:
        report = PushReport(project=settings.project, dry_run=dry_run)
    else:
        try:
            writer = None if dry_run else build_writer(settings)
        except JiraSyncUnavailable as exc:
            raise click.ClickException(str(exc)) from exc
        report = _run(
            push(
                service,
                writer,
                settings,
                features=wanted_features,
                issue_ids=wanted_issues,
                close_only=close_only,
                dry_run=dry_run,
                actor=actor,
            )
        )
    click.echo(report.model_dump_json(indent=2) if as_json else _render_jira_push(report))
    if any(outcome.outcome == "error" for outcome in report.outcomes):
        raise SystemExit(1)


@ledger_jira.command("status")
@click.option("--feature", "features", multiple=True, help="FEAT-<NNN> or 'unassigned'; repeatable.")
@click.option("--json", "as_json", is_flag=True, help="Print the counts as JSON.")
def ledger_jira_status(features: tuple[str, ...], as_json: bool) -> None:
    """Per group: linked, unlinked and pending-finish issue counts. Makes no Jira call."""
    from parrot.knowledge.wiki.ledger.jira_export import plan_sync

    service = _ledger_jira_local_service()
    rows = _run(service.list_issues(("open", "claimed", "closed", "superseded")))
    groups: dict[str, dict[str, int]] = {}
    for action in plan_sync(rows, features=tuple(_jira_feature_arg(feature) for feature in features)):
        counts = groups.setdefault(action.group, {"linked": 0, "unlinked": 0, "pending_finish": 0})
        counts["linked"] += int(action.jira_key is not None)
        counts["unlinked"] += int(action.action == "create")
        counts["pending_finish"] += int(action.action == "finish")
    groups = {group: counts for group, counts in sorted(groups.items()) if any(counts.values())}

    if as_json:
        click.echo(json.dumps({"groups": groups}, indent=2))
        return

    lines = [
        (
            f"{group}  linked {counts['linked']}  unlinked {counts['unlinked']}  "
            f"pending-finish {counts['pending_finish']}"
        )
        for group, counts in groups.items()
    ]
    totals = {
        name: sum(counts[name] for counts in groups.values()) for name in ("linked", "unlinked", "pending_finish")
    }
    lines.append(
        f"Totals: linked {totals['linked']}, unlinked {totals['unlinked']}, "
        f"pending-finish {totals['pending_finish']}"
    )
    click.echo("\n".join(lines))


@ledger.group("outbox")
def ledger_outbox() -> None:
    """Local-only durable delivery of ledger events to origin/dev (FEAT-758)."""


def _outbox_source(repo_root: str, ledger_dir: str | None) -> Path | None:
    """Resolve the local journal directory, or ``None`` for a remote-only ledger."""
    if ledger_dir:
        return Path(ledger_dir).resolve()
    if click.get_current_context().obj.get("remote") is not None:
        return None
    return Path(LedgerService.from_root(Path(repo_root)).log.path).parent


def _outbox_branch(repo_root: str) -> str:
    """Resolve the ledger delivery branch from ``sdd/config.json`` (``ledger_branch``, else ``base_branch``)."""
    from parrot.sdd.config import SddConfigError, ledger_destination, load_sdd_config

    try:
        return ledger_destination(load_sdd_config(Path(repo_root)))
    except SddConfigError as exc:
        raise click.ClickException(str(exc)) from exc


def _unsupported(json_output: bool, reason: str) -> None:
    """Emit an unsupported-source result and exit with the documented code."""
    payload = {"status": "unsupported", "error_code": reason}
    if json_output:
        click.echo(json.dumps(payload))
    else:
        click.echo(f"Unsupported ledger outbox source: {reason}", err=True)
    raise SystemExit(4)


def _emit_delivery_reports(reports: list[LedgerDeliveryReport], json_output: bool, repo_root: str) -> None:
    """Render typed integration reports with durable recovery guidance."""
    if json_output:
        click.echo(json.dumps([report.model_dump(mode="json") for report in reports]))
        return
    for report in reports:
        click.echo(
            f"{report.batch_id}: {report.status} (added={report.added}, remaining={report.remaining}, "
            f"attempts={report.attempts})"
        )
        if report.error_code:
            click.echo(f"  error: {report.error_code}")
            if report.error_code in _DELIVERY_HINTS:
                click.echo(f"  hint: {_DELIVERY_HINTS[report.error_code].format(repo_root=repo_root)}")
        for conflict in report.conflicts:
            click.echo(f"  conflict: {conflict.event_id} on {conflict.subject} ({conflict.reason})")
        if report.skipped:
            # report.skipped holds every event set aside: redundant closes and redundant unclaims.
            click.echo(f"  skipped redundant event(s): {', '.join(report.skipped)}")
        if report.recovery_path:
            click.echo(f"  recovery path: {report.recovery_path}")
        if _OUTBOX_EXIT[report.status] != 0:
            click.echo(
                "  retry: wikitoolkit ledger outbox integrate " f"--repo-root {repo_root} --batch-id {report.batch_id}"
            )


@ledger_outbox.command("prepare")
@click.option("--repo-root", required=True)
@click.option("--ledger-dir", default=None)
@click.option("--json", "json_output", is_flag=True, default=False)
@remote_cli.remote_aware(proxied=True)
def ledger_outbox_prepare(repo_root: str, ledger_dir: str | None, json_output: bool) -> None:
    """Resolve local source, capture a batch, and report its durable location."""
    source = _outbox_source(repo_root, ledger_dir)
    if source is None:
        _unsupported(json_output, "remote-only-ledger")
    outbox = LedgerOutbox(source, branch=_outbox_branch(repo_root))
    integrator = LedgerIntegrator(Path(repo_root), outbox)
    try:
        source_ref = subprocess.run(
            ["git", "-C", repo_root, "rev-parse", "--abbrev-ref", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        source_head = subprocess.run(
            ["git", "-C", repo_root, "rev-parse", "HEAD"], check=True, capture_output=True, text=True
        ).stdout.strip()
        known = _run(integrator.remote_event_ids())
        batch = _run(
            outbox.prepare(repo_root=Path(repo_root), source_ref=source_ref, source_head=source_head, known_ids=known)
        )
    except OutboxLockedError:
        click.echo(
            json.dumps({"status": "pending", "error_code": "outbox-locked"}) if json_output else "Outbox is locked."
        )
        raise SystemExit(2) from None
    except StrictLedgerReadError as exc:
        click.echo(
            json.dumps({"status": "conflict", "error_code": "invalid-content"}) if json_output else str(exc),
            err=not json_output,
        )
        raise SystemExit(3) from exc
    except (OSError, subprocess.CalledProcessError) as exc:
        click.echo(
            json.dumps({"status": "pending", "error_code": "prepare-failed"}) if json_output else str(exc),
            err=not json_output,
        )
        raise SystemExit(2) from exc
    except IntegrationError as exc:
        click.echo(
            json.dumps({"status": "pending", "error_code": "remote-unavailable"}) if json_output else str(exc),
            err=not json_output,
        )
        raise SystemExit(2) from exc
    if batch is None:
        payload = {"status": "no-op"}
        click.echo(json.dumps(payload) if json_output else "Nothing to prepare.")
        return
    path = outbox.pending_dir / batch.batch_id
    payload = {"status": "prepared", "batch": batch.model_dump(mode="json"), "path": str(path)}
    click.echo(json.dumps(payload) if json_output else f"Prepared {batch.batch_id} at {path}")


@ledger_outbox.command("status")
@click.option("--repo-root", required=True)
@click.option("--ledger-dir", default=None)
@click.option("--json", "json_output", is_flag=True, default=False)
@remote_cli.remote_aware(proxied=True)
def ledger_outbox_status(repo_root: str, ledger_dir: str | None, json_output: bool) -> None:
    """Show sealed/unsealed pending delivery without acknowledgement or pushes."""
    source = _outbox_source(repo_root, ledger_dir)
    if source is None:
        _unsupported(json_output, "remote-only-ledger")
    outbox = LedgerOutbox(source, branch=_outbox_branch(repo_root))
    integrator = LedgerIntegrator(Path(repo_root), outbox)
    remote_fresh = True
    try:
        known = _run(integrator.remote_event_ids())
    except (IntegrationError, OSError):
        known = set()
        remote_fresh = False
    try:
        payload: dict[str, Any] = _run(outbox.status(known_ids=known))
        batches = _run(outbox.pending())
        payload["batches"] = [batch.model_dump(mode="json") for batch in batches]
        payload["remote_fresh"] = remote_fresh
        try:
            payload["contaminated_paths"] = _run(integrator.check_feature_diff("HEAD"))
        except (IntegrationError, OSError):
            payload["contaminated_paths"] = []
            payload["remote_fresh"] = False
    except StrictLedgerReadError as exc:
        click.echo(
            json.dumps({"status": "conflict", "error_code": "invalid-content"}) if json_output else str(exc),
            err=not json_output,
        )
        raise SystemExit(3) from exc
    except OSError as exc:
        click.echo(
            json.dumps({"status": "pending", "error_code": "status-failed"}) if json_output else str(exc),
            err=not json_output,
        )
        raise SystemExit(2) from exc
    if json_output:
        click.echo(json.dumps(payload))
    else:
        click.echo(
            f"Pending: {payload['pending_batches']} batches, {payload['pending_events']} events; "
            f"unsealed: {payload['unsealed_events']} (remote fresh: {payload['remote_fresh']})"
        )
        if payload["contaminated_paths"]:
            click.echo("Legacy canonical ledger changes: " + ", ".join(payload["contaminated_paths"]), err=True)
    if payload["contaminated_paths"]:
        raise SystemExit(4)


@ledger_outbox.command("integrate")
@click.option("--repo-root", required=True)
@click.option("--ledger-dir", default=None)
@click.option("--batch-id", default=None)
@click.option("--json", "json_output", is_flag=True, default=False)
@remote_cli.remote_aware(proxied=True)
def ledger_outbox_integrate(repo_root: str, ledger_dir: str | None, batch_id: str | None, json_output: bool) -> None:
    """Deliver pending batches and map typed outcomes to documented exit codes."""
    source = _outbox_source(repo_root, ledger_dir)
    if source is None:
        _unsupported(json_output, "remote-only-ledger")
    outbox = LedgerOutbox(source, branch=_outbox_branch(repo_root))
    try:
        batches = _run(outbox.pending())
    except StrictLedgerReadError as exc:
        click.echo(json.dumps([]) if json_output else str(exc), err=not json_output)
        raise SystemExit(3) from exc
    except OSError as exc:
        click.echo(json.dumps([]) if json_output else str(exc), err=not json_output)
        raise SystemExit(2) from exc
    if batch_id:
        batches = [batch for batch in batches if batch.batch_id == batch_id]
        if not batches:
            try:
                receipt = _run(outbox.receipt_for(batch_id))
            except ValueError:  # malformed id (or a symlinked receipt) — report it as unknown
                receipt = None
            if receipt is not None:
                # Already acknowledged: a retry of a delivered batch is a success, not a conflict.
                report = LedgerDeliveryReport(
                    status="already_delivered",
                    batch_id=batch_id,
                    attempts=0,
                    remote_head=receipt.remote_head,
                    commit_sha=None,
                    added=0,
                    remaining=0,
                    skipped=receipt.skipped_event_ids,
                )
                _emit_delivery_reports([report], json_output, repo_root)
                return
            report = LedgerDeliveryReport(
                status="conflict",
                batch_id=batch_id,
                attempts=0,
                remote_head=None,
                commit_sha=None,
                added=0,
                remaining=0,
                error_code="unknown-batch",
            )
            _emit_delivery_reports([report], json_output, repo_root)
            raise SystemExit(3)
    if not batches:
        click.echo(json.dumps([]) if json_output else "Nothing to integrate.")
        return
    integrator = LedgerIntegrator(Path(repo_root), outbox)
    reports: list[LedgerDeliveryReport] = []
    for batch in batches:
        report = _run(integrator.integrate(batch))
        reports.append(report)
        # A conflicting batch needs review but must not hold later batches back; a batch that
        # depends on one of its events reports its own missing-predecessor conflict. A pending
        # report (I/O, lock, push) would hit every later batch too, so stop there.
        if report.status == "pending":
            break
    _emit_delivery_reports(reports, json_output, repo_root)
    exit_code = max(_OUTBOX_EXIT[report.status] for report in reports)
    if exit_code:
        raise SystemExit(exit_code)


@ledger.command("import-log")
@click.option("--repo-root", default=None)
@click.option("--force", is_flag=True, default=False, help="Ignore the marker fast path")
@click.option("--quiet", is_flag=True, default=False)
@remote_cli.remote_aware(proxied=False)
def ledger_import_log(repo_root: str | None, force: bool, quiet: bool) -> None:
    """Append committed ledger events unknown to this machine and sync the index."""
    root = Path(repo_root) if repo_root else _git_toplevel(Path.cwd())
    try:
        report = _run(LedgerService.from_root().import_shared_log(root, force=force))
    except OSError as exc:
        raise click.ClickException(str(exc)) from exc
    if not quiet:
        if report.fast_path or report.added == 0:
            click.echo("Shared ledger log (up to date)")
        else:
            click.echo(f"Imported +{report.added} events ({report.skipped_known} known)")
    for conflict in report.claim_conflicts:
        click.echo(
            f"⚠️ claim conflict on {conflict.issue_id}: local {conflict.local_claimed_by} "
            f"vs committed {conflict.foreign_claimed_by} ({conflict.foreign_event_id})"
        )
    if report.index_busy:
        raise SystemExit(2)


@ledger.command("rotate-log")
@click.option("--repo-root", default=None)
@click.option("--older-than-days", default=30, show_default=True, type=click.IntRange(min=1))
@click.option("--now", default=None, help="ISO-8601 UTC override of 'now' (tests / reproducible runs)")
@click.option("--stage", is_flag=True, default=False, help="git add current + touched archives when anything moved")
@click.option("--quiet", is_flag=True, default=False)
@remote_cli.remote_aware(proxied=False)
def ledger_rotate_log(repo_root: str | None, older_than_days: int, now: str | None, stage: bool, quiet: bool) -> None:
    """Move terminal events older than N days from sdd/ledger/events.jsonl to sdd/ledger/archive/."""
    root = Path(repo_root) if repo_root else _git_toplevel(Path.cwd())
    try:
        parsed_now = datetime.fromisoformat(now) if now else None
        report = _run(
            LedgerService.from_root().rotate_shared_log(root, older_than_days=older_than_days, now=parsed_now)
        )
        if stage and report.moved > 0:
            staged_paths = [
                str(SHARED_LOG_REL_PATH),
                *(str(path.relative_to(root)) for path in report.archives_touched),
            ]
            try:
                subprocess.run(
                    ["git", "-C", str(root), "add", "--", *staged_paths],
                    check=True,
                    capture_output=True,
                    text=True,
                )
            except subprocess.CalledProcessError as exc:
                click.echo(f"git add failed: {exc.stderr.strip()}", err=True)
                raise SystemExit(1) from exc
    except (OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    if not quiet:
        if report.moved > 0:
            click.echo(f"Rotated {report.moved} events into {len(report.archives_touched)} archive file(s)")
        else:
            click.echo("(nothing to rotate)")


@ledger.command("sync")
@remote_cli.remote_aware(proxied=False)
def ledger_sync() -> None:
    """Sync the ledger index from the event log."""
    service = LedgerService.from_root()
    try:
        _run(service.index.sync())
        click.echo("Ledger index synced")
    except WikiStoreBusy as exc:
        # Module 2 SS2.2: sync/rebuild/ingest-sdd/compact all exit 2 on busy
        # (unlike open/close's soft index_pending success) — the cursor is
        # unchanged, the whole batch rolled back, nothing to report as done.
        click.echo(f"Ledger index is busy ({exc.operation}); sync failed")
        raise SystemExit(2) from exc


@ledger.command("rebuild")
@remote_cli.remote_aware(proxied=False)
def ledger_rebuild() -> None:
    """Rebuild the ledger index from scratch and checkpoint.

    `spec:`/`task:` pages and edges from `ledger ingest-sdd` are not
    event-sourced (Module 7 writes directly into ledger.db, with no
    corresponding events.jsonl entries), so a plain replay-from-log
    rebuild would silently and permanently wipe the SDD spec/task graph.
    Re-running SDD ingestion right after the event replay restores it —
    ingestion is idempotent (upsert semantics), so this is safe to run
    even when nothing in sdd/ actually changed.
    """
    # Imported lazily: SDD ingestion is only needed by the ledger commands,
    # so a problem in it must never break every other ``wikitoolkit`` command.
    from parrot.knowledge.wiki.ledger.sdd_ingest import SDDGraphIngest

    service = LedgerService.from_root()
    try:
        _run(service.index.rebuild())
        _run(SDDGraphIngest(service.store, service.shared_root).ingest_all())
        try:
            _run(service.store.checkpoint(truncate=True))
        except WikiStoreBusy:
            _cli_logger.warning("Could not checkpoint after rebuild: index busy")
        click.echo("Ledger index rebuilt (SDD spec/task graph re-ingested)")
    except WikiStoreBusy as exc:
        click.echo(f"Ledger index is busy ({exc.operation}); rebuild failed")
        raise SystemExit(2) from exc


@ledger.command("ingest-sdd")
@remote_cli.remote_aware(proxied=False)
def ledger_ingest_sdd() -> None:
    """Ingest SDD specs and task indexes into the ledger."""
    from parrot.knowledge.wiki.ledger.sdd_ingest import SDDGraphIngest

    service = LedgerService.from_root()
    try:
        ingester = SDDGraphIngest(service.store, service.shared_root)
        stats = _run(ingester.ingest_all())
        try:
            _run(service.store.checkpoint(truncate=True))
        except WikiStoreBusy:
            _cli_logger.warning("Could not checkpoint after ingest: index busy")
        click.echo(
            f"SDD artifacts ingested: {stats['specs']} specs, " f"{stats['tasks']} tasks, {stats['edges']} edges"
        )
    except WikiStoreBusy as exc:
        click.echo(f"Ledger index is busy ({exc.operation}); ingest failed")
        raise SystemExit(2) from exc


@ledger.command("compact")
@click.option("--older-than", default=30, help="Days: events older than this can be compacted.")
@remote_cli.remote_aware(proxied=False)
def ledger_compact(older_than: int) -> None:
    """Compact the ledger index (index-only; manual only)."""
    service = LedgerService.from_root()
    try:
        folded = _run(service.compact(older_than_days=older_than))
    except WikiStoreBusy as exc:
        click.echo(f"Ledger index is busy ({exc.operation}); compact failed")
        raise SystemExit(2) from exc
    click.echo(f"Compacted: {folded} issue(s) folded (events.jsonl untouched)")


@ledger.command("audit")
@remote_cli.remote_aware(proxied=False)
def ledger_audit() -> None:
    """Print ledger audit: log size, event counts, and index stats."""
    service = LedgerService.from_root()
    audit = _run(service.audit())

    click.echo(f"Log size: {audit['log_size_bytes']} bytes")
    click.echo(f"Total events: {audit['total_events']}")
    shared = audit.get("shared_log")
    if shared:
        archive_count = max(0, len(shared_log_files(service.shared_root)) - int(shared["exists"]))
        click.echo(
            f"Shared log: {shared['path']} (+{archive_count} archives) · "
            f"local-only events: {shared['local_only_events']} · "
            f"committed-unknown events: {shared['committed_unknown_events']} · marker: {shared['marker']}"
        )
        if shared.get("claim_conflicts"):
            click.echo(f"  claim conflicts: {shared['claim_conflicts']}")
    if audit.get("event_counts"):
        click.echo("Event counts by kind:")
        for kind, count in sorted(audit["event_counts"].items()):
            click.echo(f"  {kind}: {count}")
    click.echo(f"Cursor offset: {audit['cursor_offset']}")
    if not audit.get("cursor_valid", True):
        click.echo(
            f"Cursor: INVALID ({audit.get('cursor_error')}); the next locked sync rebuilds the index from the log"
        )
    click.echo(f"Cursor lag: {audit['cursor_lag_events']} events")
    click.echo(f"Broken edges: {audit['broken_edges']}")
    if sqlite_info := audit.get("sqlite"):
        click.echo(f"SQLite: journal={sqlite_info['journal_mode']}, " f"timeout={sqlite_info['busy_timeout_ms']}ms")


# --------------------------------------------------------------------------
# SQL schema-plane commands (FEAT-600)
# --------------------------------------------------------------------------


def _refuse_in_linked_worktree(root: Path) -> None:
    """Refuse schema-plane writes from a linked worktree."""
    if is_linked_worktree(root / ".git"):
        raise click.UsageError("wikitoolkit schema write verbs must run from the main checkout, not a linked worktree.")


def _glossary_in_linked_worktree(root: Path) -> bool:
    """Whether ``root`` lies in a linked worktree, where ``build`` leaves the shared glossary plane alone."""
    from parrot.knowledge.wiki.glossary.service import in_linked_worktree

    return in_linked_worktree(root.resolve())


def _schema_service() -> "SchemaPlaneService":
    """Create the schema-plane service only when a schema command needs it."""
    from parrot.knowledge.wiki.schema.service import SchemaPlaneService

    return SchemaPlaneService.from_root()


#: Reflog subjects of operations whose changes span ``ORIG_HEAD..HEAD`` (the post-merge hook's case).
_MERGE_REFLOG_PREFIXES: tuple[str, ...] = ("merge", "pull", "commit (merge)")


def _git_changed_files(root: Path, diff_range: str | None) -> list[str]:
    """Return the paths changed by the operation that last moved ``HEAD``.

    The post-commit and post-merge hooks share one block, so the range is
    inferred: after a merge or pull it is ``ORIG_HEAD..HEAD``; after anything
    else (a plain commit) it is the last commit's own changes. ``ORIG_HEAD``
    is only set by merge/reset/rebase/pull, so diffing it after a plain
    commit would scan a stale range, or fail when it does not exist.

    Args:
        root: Repository root.
        diff_range: Explicit ``git diff`` range (e.g. ``HEAD~3..HEAD``); ``None`` infers it.

    Raises:
        click.ClickException: git could not report the changed files.
    """
    try:
        if diff_range:
            cmd = ["git", "-C", str(root), "diff", "--name-only", diff_range]
        else:
            reflog = subprocess.run(
                ["git", "-C", str(root), "reflog", "-1", "--format=%gs", "HEAD"],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            subject = reflog.stdout.strip() if reflog.returncode == 0 else ""
            if subject.startswith(_MERGE_REFLOG_PREFIXES):
                cmd = ["git", "-C", str(root), "diff", "--name-only", "ORIG_HEAD", "HEAD"]
            else:
                # --root also lists the files of a repository's first commit.
                cmd = ["git", "-C", str(root), "diff-tree", "--no-commit-id", "--name-only", "-r", "--root", "HEAD"]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise click.ClickException(f"Could not determine changed DDL files: {exc}") from exc
    return proc.stdout.splitlines()


def _changed_ddl_paths(root: Path, origin: str, diff_range: str | None = None) -> list[Path]:
    """Return configured DDL files touched by the last ``HEAD`` move (or ``diff_range``)."""
    config = load_effective_config(root).config
    source = config.schema_plane.sources.get(origin)
    if source is None:
        raise click.UsageError(f"Unknown schema source {origin!r}.")
    if not source.ddl_paths:
        return []
    changed = _git_changed_files(root, diff_range)
    return [
        root / path
        for path in changed
        if any(
            PurePosixPath(path).match(pattern) or path.startswith(f"{pattern.rstrip('/')}/")
            for pattern in source.ddl_paths
        )
        and (root / path).is_file()
    ]


@wiki.group(name="schema")
def schema() -> None:
    """Manage the SQL schema plane (sources, sync, DDL ingest, diff, lookup)."""


@schema.command("sources")
def schema_sources() -> None:
    """List declared sources without exposing DSN values."""
    for source in _run(_schema_service().sources()):
        click.echo(f"{source.alias}\t{source.dialect}\t{','.join(source.allowed_schemas)}\t${source.dsn_env}")


@schema.command("add-source")
@click.argument("alias", required=False)
@click.option("--dialect", required=True, type=click.Choice(sorted(_SQLGLOT_DIALECT_MAP)))
@click.option("--dsn-env", required=True, help="Environment variable NAME holding the DSN (never the value).")
@click.option("--schemas", default="public", help="Comma-separated allowed schemas.")
@click.option("--tables", default=None, help="Comma-separated schema.table allowlist.")
def schema_add_source(alias: str | None, dialect: str, dsn_env: str, schemas: str, tables: str | None) -> None:
    """Declare a source in ``.parrot/wiki.json`` under ``schema.sources``."""
    _refuse_in_linked_worktree(Path.cwd())
    root = find_shared_root(Path.cwd()) or Path.cwd().resolve()
    config = load_project_config(root)
    alias = alias or dialect
    if alias in config.schema_plane.sources:
        raise click.ClickException(
            f"Schema source alias {alias!r} already exists; existing aliases: {', '.join(config.schema_plane.sources)}"
        )
    config.schema_plane.sources[alias] = SchemaSourceConfig(
        alias=alias,
        dialect=dialect,
        dsn_env=dsn_env,
        allowed_schemas=[schema_name.strip() for schema_name in schemas.split(",") if schema_name.strip()],
        tables=[table.strip() for table in tables.split(",") if table.strip()] if tables else None,
    )
    written = save_project_config(root, config)
    click.echo(f"Added schema source {alias!r} to {written}")


@schema.command("sync")
@click.argument("origin")
@click.option("--tables", default=None)
@click.option("--changed", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
def schema_sync(origin: str, tables: str | None, changed: bool, as_json: bool) -> None:
    """Introspect ORIGIN and write its table pages."""
    _refuse_in_linked_worktree(Path.cwd())
    report = _run(_schema_service().sync(origin, tables=tables.split(",") if tables else None, changed_only=changed))
    if as_json:
        click.echo(report.model_dump_json())
    else:
        click.echo(
            f"created {len(report.created)} updated {len(report.updated)} unchanged {len(report.unchanged)} "
            f"removed {len(report.removed)} failed {len(report.failed)}"
        )


@schema.command("ingest-ddl")
@click.argument("paths", nargs=-1, type=click.Path(exists=True, path_type=Path))
@click.option("--origin", default=None, help="Source alias; omit with --changed to scan every declared source.")
@click.option(
    "--dialect",
    default=None,
    type=click.Choice(sorted(_SQLGLOT_DIALECT_MAP)),
    help="SQL dialect; defaults to the source's configured dialect.",
)
@click.option("--changed", is_flag=True)
@click.option(
    "--range",
    "diff_range",
    default=None,
    help="git range scanned by --changed (e.g. HEAD~3..HEAD); default: inferred from the last HEAD move.",
)
@click.option("--json", "as_json", is_flag=True)
@click.option("--quiet", is_flag=True)
def schema_ingest_ddl(
    paths: tuple[Path, ...],
    origin: str | None,
    dialect: str | None,
    changed: bool,
    diff_range: str | None,
    as_json: bool,
    quiet: bool,
) -> None:
    """Fold SQL files into the schema plane without requiring a database.

    With ``--changed`` and neither PATHS nor ``--origin`` (the post-commit /
    post-merge hook's invocation), every declared ``schema.sources`` entry is
    scanned for DDL files touched by the last ``HEAD`` move, each ingested
    with its own dialect. ``--range`` names the scanned range explicitly.
    """
    if diff_range and not changed:
        raise click.UsageError("--range requires --changed.")
    _refuse_in_linked_worktree(Path.cwd())
    root = find_shared_root(Path.cwd()) or Path.cwd().resolve()
    sources = load_effective_config(root).config.schema_plane.sources
    if origin is None:
        if paths or not changed:
            raise click.UsageError("--origin is required unless --changed is given without PATHS.")
        if dialect is not None:
            raise click.UsageError("--dialect requires --origin.")
        origins = list(sources)
    else:
        if origin not in sources and dialect is None:
            raise click.UsageError(f"Unknown schema source {origin!r}; pass --dialect or declare it with add-source.")
        origins = [origin]
    files = [file for path in paths for file in (path.rglob("*.sql") if path.is_dir() else [path])]
    for alias in origins:
        alias_files = files
        if not alias_files and changed:
            alias_files = _changed_ddl_paths(root, alias, diff_range)
            if not alias_files:
                continue
        alias_dialect = dialect or sources[alias].dialect
        report = _run(
            _schema_service().ingest_ddl(
                alias_files, origin=alias, dialect=alias_dialect, changed_only=changed, root=root
            )
        )
        if quiet:
            continue
        if as_json:
            click.echo(report.model_dump_json())
        else:
            prefix = f"{alias}: " if len(origins) > 1 else ""
            click.echo(
                f"{prefix}created {len(report.created)} updated {len(report.updated)} "
                f"parse_errors {len(report.parse_errors)}"
            )


@schema.command("diff")
@click.argument("origin")
@click.option("--ledger", "to_ledger", is_flag=True, help="File each divergence as a tech_debt ledger issue.")
def schema_diff(origin: str, to_ledger: bool) -> None:
    """Report live-vs-DDL divergence for ORIGIN without resolving it."""
    if to_ledger:
        _refuse_in_linked_worktree(Path.cwd())
    rows = _run(_schema_service().diff(origin))
    for row in rows:
        click.echo(f"{row['table_id']}\t{row['field']}\tlive={row['live']}\tddl={row['ddl']}")
    if to_ledger and rows:
        service = LedgerService.from_root()
        for row in rows:
            _run(
                service.open_issue(
                    title=f"Schema divergence: {row['table_id']} {row['field']}",
                    body=f"Live value: {row['live']}\nDDL value: {row['ddl']}",
                    kind="tech_debt",
                    severity="minor",
                    discovered_from=f"schema-diff:{origin}",
                    about=[row["table_id"]],
                )
            )


@schema.command("lookup")
@click.argument("ref")
@click.option("--json", "as_json", is_flag=True)
def schema_lookup(ref: str, as_json: bool) -> None:
    """Show a table page for REF."""
    result = _run(_schema_service().lookup(ref))
    if isinstance(result, list):
        raise click.UsageError("ambiguous reference; candidates: " + ", ".join(result))
    click.echo(result.model_dump_json(indent=2) if as_json else result.ddl)


@wiki.command()
@path_option
@click.option(
    "--graph-kinds",
    default="module,document,overview",
    show_default=True,
    help="Comma list of page categories included in the community graph.",
)
@click.option(
    "--inter",
    "show_inter",
    is_flag=True,
    help="Also compute and print inter-community relations (FEAT-401).",
)
@click.option("--json", "as_json", is_flag=True, help="Emit raw JSON.")
@remote_cli.remote_aware(proxied=False)
def communities(
    path_: str | None,
    graph_kinds: str,
    show_inter: bool,
    as_json: bool,
) -> None:
    """Show detected communities, or inter-community relations with --inter.

    Runs Leiden (falling back to Louvain, FEAT-401) community detection
    on demand from the current wiki store contents — no need to re-run
    `wikitoolkit build` or regenerate graph.html. With `--inter`, also
    computes the inter-community meta-graph (which community pairs are
    connected, coupling ratios, edge direction) for cross-subsystem
    questions like "how do the auth and payment areas relate?". Output
    is token-budgeted for LLM-agent consumption.
    """
    root, config = _resolve_project(path_)
    if not config.is_built(root):
        click.echo(f"Wiki not built for {root} — run `wikitoolkit build`.")
        return
    store = _open_store(root, config)

    kinds = frozenset(k.strip() for k in graph_kinds.split(",") if k.strip())
    nodes, graph_edges = _run(_load_graphindex_nodes_edges(store, kinds))
    if not nodes:
        click.echo(
            "No pages found for --graph-kinds="
            f"{graph_kinds!r}. Run `wikitoolkit build` first, or widen "
            "--graph-kinds."
        )
        return

    from parrot.knowledge.graphindex.assemble import GraphAssembler
    from parrot.knowledge.graphindex.communities import detect_communities

    assembler = GraphAssembler(tenant_id=config.wiki_name)
    assembler.add_nodes(nodes)
    assembler.add_edges(graph_edges)
    communities_result = detect_communities(
        assembler.graph,
        nodes,
        write_back_to_nodes=False,
    )

    if not show_inter:
        if as_json:
            click.echo(
                json.dumps(
                    communities_result.model_dump(mode="json"),
                    indent=2,
                )
            )
            return
        click.echo(
            f"# Communities ({len(communities_result.communities)}, "
            f"algorithm={communities_result.algorithm}, "
            f"modularity={communities_result.modularity:.4f})\n"
        )
        if not communities_result.communities:
            click.echo("(no communities detected)")
            return
        for c in communities_result.communities:
            click.echo(f"| `{c.community_id}` | {c.label or '(unlabeled)'} | {c.size} members |")
        return

    from parrot.knowledge.graphindex.inter_community import (
        compute_inter_community_graph,
    )

    inter = compute_inter_community_graph(assembler.graph, communities_result)

    if as_json:
        click.echo(json.dumps(inter.model_dump(mode="json"), indent=2))
        return

    click.echo(
        f"Inter-Community Relations (density: {inter.density:.1%}, "
        f"{inter.connected_pairs}/{inter.total_possible_pairs} pairs)\n"
    )
    if not inter.relations:
        click.echo("(no cross-community edges detected)")
        return
    for rel in inter.relations:
        arrow = "→" if rel.directed_edge_count >= rel.reverse_edge_count else "←"
        src = rel.source_label or rel.source_community_id
        tgt = rel.target_label or rel.target_community_id
        click.echo(
            f"| {src} {arrow} {tgt} | {rel.directed_edge_count}→, "
            f"{rel.reverse_edge_count}← | coupling: {rel.coupling_ratio:.2f} |"
        )


@wiki.command()
@path_option
@click.option(
    "--output",
    "-o",
    default="docs/wiki",
    show_default=True,
    help="Output directory for the markdown bundle (relative to root).",
)
@remote_cli.remote_aware(proxied=False)
def export(path_: str | None, output: str) -> None:
    """Export the wiki as a human-readable markdown bundle.

    Writes one markdown file per page (YAML frontmatter + body) plus a
    root index.md — the `--wiki` action of the /parrotwiki command.
    """
    from parrot.knowledge.wiki.export import export_okf_bundle

    root, config = _resolve_project(path_)
    store = _require_built(root, config)
    out_dir = Path(output)
    if not out_dir.is_absolute():
        out_dir = root / out_dir
    report = _run(export_okf_bundle(store, out_dir, wiki_name=config.wiki_name))
    # Exclude the export output from future scans, or the next build
    # would ingest the wiki's own exported markdown back into itself.
    try:
        export_rel = out_dir.resolve().relative_to(root).as_posix()
    except ValueError:
        export_rel = None
    if export_rel and export_rel not in config.exclude_dirs:
        config.exclude_dirs.append(export_rel)
        save_project_config(root, config)
    click.echo(
        f"Exported {report.files_written} pages to {out_dir} " f"(index: {'yes' if report.index_generated else 'no'})."
    )


# --------------------------------------------------------------------------
# Authoring / persistent-memory commands ("save things in the brain")
# --------------------------------------------------------------------------


def _authoring_run_id() -> str | None:
    """Session/run identifier from the ambient environment, if any."""
    import os

    for env_name in ("CLAUDE_SESSION_ID", "PARROT_RUN_ID"):
        value = os.environ.get(env_name)
        if value:
            return value
    return None


def _resolve_write_store(
    path_: str | None,
    store_opt: str | None,
    backend_opt: str | None,
    ns_opt: str | None = None,
) -> tuple[BaseWikiStore, Path | None, Path | None, WikiProjectConfig | None]:
    """Open a store for an authoring command, creating the plane lazily.

    Same precedence as ``_resolve_read_store`` (``--store`` > ``--path``
    project > ``WIKI_STORE`` env > auto-detected project), but a wiki
    that was never built is initialised on first write instead of
    aborting — remembering something must work from a blank slate.

    A write targets exactly ONE plane (spec U2): with ``--ns <name>``
    that namespace is opened read-write directly, bypassing the
    federation entirely. ``--ns all`` is rejected — there is no such
    thing as a broadcast write.

    Returns:
        ``(store, storage_dir, root, config)`` — ``root``/``config`` are
        ``None`` for ``--store`` and ``--ns`` targets (no local project
        context), and ``storage_dir`` is ``None`` for a server-hosted
        namespace.

    Raises:
        click.ClickException: On ``--ns all``, several ``--ns`` names,
            ``--store`` combined with ``--ns``, an undeclared namespace,
            or a namespace that cannot be opened.
    """
    if ns_opt not in (None, "local"):
        if store_opt:
            raise click.ClickException("--store and --ns target different planes; use one of them.")
        if ns_opt == "all" or "," in ns_opt:
            raise click.ClickException(
                "A write targets exactly one namespace — " f"`--ns {ns_opt}` is not a write target."
            )
        root, config = _resolve_project(path_)
        declared = _declared_namespaces(config)
        entry = declared.get(ns_opt)
        if entry is None:
            raise _unknown_namespace(ns_opt, list(declared))
        cfg, origin = entry
        try:
            store, storage_dir = _run(
                open_namespace_store(
                    ns_opt,
                    cfg,
                    base_dir=resolve_entry_base(origin, root, None if cfg.kind == "database" else cfg.target),
                    read_only=False,
                )
            )
        except Exception as exc:  # surfaced as a clear CLI error
            raise click.ClickException(f"Could not open namespace {ns_opt!r} for writing: {exc}") from exc
        return store, storage_dir, None, None

    store_override = store_opt
    if not store_override and not path_:
        store_override = _env_setting("WIKI_STORE")
    if store_override:
        backend = backend_opt or _env_setting("WIKI_STORE_BACKEND") or "sqlite"
        storage_dir = Path(store_override).expanduser()
        storage_dir.mkdir(parents=True, exist_ok=True)
        return create_wiki_store(storage_dir, backend=backend), storage_dir, None, None
    root, config = _resolve_project(path_)
    if backend_opt:
        config.backend = backend_opt  # type: ignore[assignment]
    else:
        env_backend = _env_setting("WIKI_STORE_BACKEND")
        if env_backend:
            config.backend = env_backend  # type: ignore[assignment]
    return _open_store(root, config), config.storage_path(root), root, config


def _sync_memory_to_graph(
    root: Path,
    config: WikiProjectConfig,
    store: BaseWikiStore,
    page_id: str,
    title: str,
    text: str,
    links: list[tuple[str, str]],
    asserted_by: str,
    run_id: str | None,
) -> str | None:
    """Mirror a remembered fact into the project's GraphIndex plane.

    Publishes one audited commit containing a ``CONCEPT`` node for the
    memory (plus stub nodes for linked wiki pages so no edge dangles)
    into ``.parrot/graph/``. GraphIndex imports stay inside this
    function so the wiki CLI works without the graphindex extra.

    Returns:
        The commit id, or ``None`` when sync failed/unavailable.
    """
    try:
        from parrot.knowledge.graphindex.factory import make_stub_tenant_context
        from parrot.knowledge.graphindex.publish import GraphPublisher
        from parrot.knowledge.graphindex.schema import (
            EdgeKind,
            GraphUpdate,
            NodeKind,
            Provenance,
            UniversalEdge,
            UniversalNode,
        )
    except ImportError as exc:
        click.echo(f"[graph sync skipped: graphindex unavailable — {exc}]")
        return None

    persistence = None
    try:
        ctx = make_stub_tenant_context(config.wiki_name)
        persistence = _run(persistence_for_project(config, root))
        publisher = GraphPublisher(persistence, ctx)

        nodes = [
            UniversalNode(
                node_id=page_id,
                kind=NodeKind.CONCEPT,
                title=title,
                source_uri=f"wiki://{config.wiki_name}/{page_id}",
                summary=text[:300],
                provenance=Provenance.ASSERTED,
            )
        ]
        edges = []
        for target_id, rel in links:
            target = _run(store.get_page(target_id, include_body=False))
            if target is None:
                continue
            nodes.append(
                UniversalNode(
                    node_id=target_id,
                    kind=NodeKind.CONCEPT,
                    title=str(target.get("title") or target_id),
                    source_uri=f"wiki://{config.wiki_name}/{target_id}",
                    summary=str(target.get("summary") or "")[:300],
                )
            )
            try:
                kind = EdgeKind(rel)
            except ValueError:
                kind = EdgeKind.REFERENCES
            edges.append(UniversalEdge(source_id=page_id, target_id=target_id, kind=kind))
        receipt = _run(
            publisher.publish(
                GraphUpdate(
                    nodes=nodes,
                    edges=edges,
                    agent_id=asserted_by.split(":", 1)[-1],
                    run_id=run_id,
                    asserted_by=asserted_by,
                    source=f"wiki://{config.wiki_name}/{page_id}",
                    op="remember",
                )
            )
        )
        return receipt.commit_id
    except Exception as exc:  # noqa: BLE001 — sync must never block the save
        click.echo(f"[graph sync failed: {exc}]")
        return None
    finally:
        if persistence is not None:
            _run(persistence.close())


def _extract_into_graph(
    root: Path,
    config: WikiProjectConfig,
    text: str,
    source_uri: str,
    asserted_by: str,
    run_id: str | None,
) -> dict[str, Any] | None:
    """Run LLM entity/relation extraction into the project graph plane.

    Requires a ``WIKI_EXTRACT_LLM`` provider spec (env / .env, e.g.
    ``anthropic:claude-haiku-4-5``). All heavyweight imports are lazy;
    every failure degrades to ``None`` so the plain remember always
    succeeds.

    Returns:
        Extraction summary dict, or ``None`` when unavailable/failed.
    """
    spec = _env_setting("WIKI_EXTRACT_LLM")
    if not spec and not _env_setting("PARROT_NO_AUTO_LLM"):
        try:
            from parrot.clients.detection import detect_coding_agent_llm

            detected = detect_coding_agent_llm()
        except Exception as exc:  # noqa: BLE001 — detection is best-effort
            click.echo(f"[coding-agent CLI auto-detection failed: {exc}]")
            detected = None
        if detected:
            click.echo(
                f"[auto-selected {detected} for WIKI_EXTRACT_LLM — a coding-agent CLI "
                "session was detected. Set WIKI_EXTRACT_LLM to override, or "
                "PARROT_NO_AUTO_LLM=1 to disable auto-detection.]"
            )
            spec = detected
    if not spec:
        click.echo("[extract skipped: set WIKI_EXTRACT_LLM (e.g." " 'anthropic:claude-haiku-4-5') to enable]")
        return None
    persistence = None
    try:
        from parrot.clients.factory import LLMFactory
        from parrot.knowledge.graphindex.extractors.llm import LLMGraphExtractor
        from parrot.knowledge.graphindex.factory import make_stub_tenant_context
        from parrot.knowledge.graphindex.publish import GraphPublisher

        client = LLMFactory.create(spec, model_args={"temperature": 0.0})
        ctx = make_stub_tenant_context(config.wiki_name)
        persistence = _run(persistence_for_project(config, root))
        publisher = GraphPublisher(persistence, ctx)
        extractor = LLMGraphExtractor(client, publisher)
        result = _run(
            extractor.extract_and_publish(
                text,
                source_uri=source_uri,
                agent_id=asserted_by.split(":", 1)[-1],
                run_id=run_id,
            )
        )
        return {
            "entities": len(result.extracted.entities),
            "relations": len(result.extracted.relations),
            "nodes_written": len(result.update.nodes),
            "commit_id": result.receipt.commit_id,
        }
    except Exception as exc:  # noqa: BLE001 — extraction is best-effort
        click.echo(f"[extract failed: {exc}]")
        return None
    finally:
        if persistence is not None:
            _run(persistence.close())


@wiki.command()
@click.argument("text")
@path_option
@_store_options
@click.option("--title", default=None, help="Short title (default: first line).")
@click.option(
    "--category",
    default="note",
    help="Memory category: note | decision | lesson | concept.",
)
@click.option(
    "--link",
    "links",
    multiple=True,
    help="Existing page id to link the memory to (repeatable).",
)
@click.option("--rel", default="references", help="Relation for --link edges.")
@ns_option
@click.option("--source", "source_uri", default=None, help="Citation URI.")
@click.option("--by", default=None, help="Identity asserting this memory.")
@click.option(
    "--extract",
    "extract_",
    is_flag=True,
    help="Also run LLM entity/relation extraction over the text into the"
    " project graph (requires sync_graph and a WIKI_EXTRACT_LLM provider"
    " spec, e.g. 'anthropic:claude-haiku-4-5'; degrades to a plain"
    " remember when unavailable).",
)
@click.option("--json", "as_json", is_flag=True, help="Emit raw JSON.")
@click.option("--type", "type_", default=None, help="Entity type (project, meeting, ticket, ...).")
@click.option("--project", default=None, help="Owning project (entity attribute).")
@click.option("--status", default=None, help="Entity status valid for --type.")
@click.option("--date", "date_", default=None, help="ISO date (entity attribute).")
@click.option("--due", default=None, help="ISO due date (entity attribute).")
@click.option("--owner", default=None, help="Owner identity (entity attribute).")
@remote_cli.remote_aware(proxied=True, tool="wiki_remember")
def remember(
    text: str,
    path_: str | None,
    store_opt: str | None,
    backend_opt: str | None,
    title: str | None,
    category: str,
    links: tuple[str, ...],
    rel: str,
    ns_opt: str | None,
    source_uri: str | None,
    by: str | None,
    extract_: bool,
    as_json: bool,
    type_: str | None = None,
    project: str | None = None,
    status: str | None = None,
    date_: str | None = None,
    due: str | None = None,
    owner: str | None = None,
) -> None:
    """Save a fact, decision, or lesson into the wiki (persistent memory).

    The page id is a deterministic hash of title+category, so
    re-remembering the same thing updates the existing memory instead of
    duplicating it. With ``sync_graph`` enabled in ``.parrot/wiki.json``
    the memory is also mirrored into the project's knowledge graph as an
    audited commit.
    """
    import hashlib

    remote = click.get_current_context().obj.get("remote")
    if remote is not None:
        arguments = {
            "fact": text,
            "category": category,
            "title": title,
            "link_page_id": links[0] if links else None,
            "rel": rel,
        }
        if as_json:
            click.echo(
                json.dumps(remote_cli.call_remote(remote, "wiki_remember", arguments, by=by), indent=2, default=str)
            )
        else:
            click.echo(remote_cli.call_remote_text(remote, "wiki_remember", arguments, by=by))
        return
    store, storage_dir, root, config = _resolve_write_store(path_, store_opt, backend_opt, ns_opt)
    asserted_by = _authoring_identity(by)
    run_id = _authoring_run_id()

    resolved_title = (title or text.strip().splitlines()[0][:80]).strip()
    if not resolved_title:
        raise click.ClickException("Cannot remember empty text.")
    page_id = "mem-" + hashlib.sha1(f"{resolved_title}::{category}".encode()).hexdigest()[:12]

    from parrot.knowledge.wiki.store import WikiPageRecord, estimate_tokens

    existing = _run(store.get_page(page_id, include_body=False))

    from parrot.knowledge.wiki.tools import _reject_managed_page

    managed = _reject_managed_page(existing, page_id)
    if managed:
        click.echo(managed, err=True)
        raise SystemExit(2)

    body = text if not source_uri else f"{text}\n\n> Source: {source_uri}"
    entity_values = {
        "type": type_,
        "project": project,
        "status": status,
        "date": date_,
        "due": due,
        "owner": owner,
    }
    attrs_rows: dict[str, str] = {}
    if any(value is not None for value in entity_values.values()):
        from parrot.knowledge.wiki.entities import EntityValidationError, normalize_frontmatter

        try:
            attrs_rows = normalize_frontmatter(
                {key: value for key, value in entity_values.items() if value is not None},
                source="memory",
                strict=True,
            ).to_rows()
        except EntityValidationError as exc:
            click.echo(f"{exc.code}: {exc}", err=True)
            raise SystemExit(2) from exc
    _run(
        store.upsert_pages(
            [
                WikiPageRecord(
                    concept_id=page_id,
                    node_id=page_id,
                    title=resolved_title,
                    category=category,
                    summary=text[:300],
                    body=body,
                    token_count=estimate_tokens(body),
                    origin="memory",
                    asserted_by=asserted_by,
                    attrs=attrs_rows,
                )
            ]
        )
    )

    linked: list[tuple[str, str]] = []
    skipped_links: list[str] = []
    for target in (_write_id_for_ns(link, ns_opt) for link in links):
        page = _run(store.get_page(target, include_body=False))
        if page is None:
            skipped_links.append(target)
            continue
        _run(store.add_edges([(page_id, page["concept_id"], rel, "asserted")]))
        linked.append((page["concept_id"], rel))

    from parrot.knowledge.wiki.bookkeeper import WikiBookkeeper

    if storage_dir is not None:
        WikiBookkeeper().log_operation(
            storage_dir,
            "REMEMBER",
            f"page_id: {page_id}, title: {resolved_title!r}, "
            f"category: {category}, by: {asserted_by}" + (f", run: {run_id}" if run_id else ""),
        )

    commit_id: str | None = None
    if root is not None and config is not None and config.sync_graph:
        commit_id = _sync_memory_to_graph(
            root,
            config,
            store,
            page_id,
            resolved_title,
            text,
            linked,
            asserted_by,
            run_id,
        )

    extraction: dict[str, Any] | None = None
    if extract_ and root is not None and config is not None:
        extraction = _extract_into_graph(
            root,
            config,
            text,
            source_uri or f"wiki://{config.wiki_name}/{page_id}",
            asserted_by,
            run_id,
        )

    result = {
        "page_id": page_id,
        "title": resolved_title,
        "category": category,
        "status": "updated" if existing else "created",
        "asserted_by": asserted_by,
        "linked": [t for t, _ in linked],
        "skipped_links": skipped_links,
    }
    if commit_id:
        result["graph_commit"] = commit_id
    if extraction:
        result["extraction"] = extraction
    if as_json:
        click.echo(json.dumps(result, indent=2))
        return
    click.echo(f"{'Updated' if existing else 'Saved'} memory {page_id} " f"({category}): {resolved_title!r}")
    for target, rel_name in linked:
        click.echo(f"  linked → {target} ({rel_name})")
    for target in skipped_links:
        click.echo(f"  [skipped link: no page {target!r}]")
    if commit_id:
        click.echo(f"  graph commit: {commit_id}")
    if extraction:
        click.echo(
            f"  extracted: {extraction.get('entities', 0)} entities,"
            f" {extraction.get('relations', 0)} relations"
            f" (commit {extraction.get('commit_id', '?')})"
        )


@wiki.command()
@click.argument("page_id")
@click.argument("text")
@path_option
@_store_options
@ns_option
@click.option("--by", default=None, help="Identity asserting this note.")
@click.option("--json", "as_json", is_flag=True, help="Emit raw JSON.")
@remote_cli.remote_aware(proxied=True, tool="wiki_note")
def note(
    page_id: str,
    text: str,
    path_: str | None,
    store_opt: str | None,
    backend_opt: str | None,
    ns_opt: str | None,
    by: str | None,
    as_json: bool,
) -> None:
    """Append an attributed note to an existing wiki page.

    With ``--ns <name>`` the note is written into that namespace's own
    plane; PAGE_ID may be given qualified (``name::file:a.py``).
    """
    from datetime import datetime

    remote = click.get_current_context().obj.get("remote")
    if remote is not None:
        arguments = {"page_id": page_id, "text": text}
        if as_json:
            click.echo(json.dumps(remote_cli.call_remote(remote, "wiki_note", arguments, by=by), indent=2, default=str))
        else:
            click.echo(remote_cli.call_remote_text(remote, "wiki_note", arguments, by=by))
        return
    store, storage_dir, _root, _config = _resolve_write_store(path_, store_opt, backend_opt, ns_opt)
    page_id = _write_id_for_ns(page_id, ns_opt)
    page = _run(store.get_page(page_id, include_body=True))
    if page is None:
        raise click.ClickException(f'Page {page_id!r} not found. Search first: wikitoolkit query "..."')

    from parrot.knowledge.wiki.tools import _reject_managed_page

    managed = _reject_managed_page(page, page_id)
    if managed:
        click.echo(managed, err=True)
        raise SystemExit(2)

    asserted_by = _authoring_identity(by)
    stamp = datetime.now(tz=UTC).strftime("%Y-%m-%d")
    body = str(page.get("body") or "")
    body += f"\n\n> **Note ({stamp}, {asserted_by}):** {text}"

    from parrot.knowledge.wiki.store import WikiPageRecord, estimate_tokens

    _run(
        store.upsert_pages(
            [
                WikiPageRecord(
                    concept_id=page["concept_id"],
                    node_id=page.get("node_id"),
                    title=page.get("title") or page["concept_id"],
                    category=page.get("category") or "concept",
                    summary=page.get("summary") or "",
                    body=body,
                    source_id=page.get("source_id"),
                    token_count=estimate_tokens(body),
                    origin=page.get("origin") or "ingest",
                    asserted_by=asserted_by,
                )
            ]
        )
    )
    from parrot.knowledge.wiki.bookkeeper import WikiBookkeeper

    if storage_dir is not None:
        WikiBookkeeper().log_operation(
            storage_dir,
            "NOTE",
            f"page_id: {page['concept_id']}, by: {asserted_by}",
        )
    result = {"page_id": page["concept_id"], "status": "noted", "by": asserted_by}
    if as_json:
        click.echo(json.dumps(result, indent=2))
    else:
        click.echo(f"Noted on {page['concept_id']} (by {asserted_by}).")


@wiki.command()
@click.argument("src")
@click.argument("dst")
@path_option
@_store_options
@click.option("--rel", default="references", help="Edge relation.")
@ns_option
@click.option("--by", default=None, help="Identity asserting this link.")
@click.option("--json", "as_json", is_flag=True, help="Emit raw JSON.")
@remote_cli.remote_aware(proxied=False)
def link(
    src: str,
    dst: str,
    path_: str | None,
    store_opt: str | None,
    backend_opt: str | None,
    rel: str,
    ns_opt: str | None,
    by: str | None,
    as_json: bool,
) -> None:
    """Connect two existing wiki pages with an asserted, typed edge.

    Both pages must live in the same plane — there are no
    cross-namespace edges. With ``--ns <name>`` the edge is written into
    that namespace; ids may be given qualified with that same name.
    """
    store, storage_dir, _root, _config = _resolve_write_store(path_, store_opt, backend_opt, ns_opt)
    pages = {}
    for label, cid in (
        ("src", _write_id_for_ns(src, ns_opt)),
        ("dst", _write_id_for_ns(dst, ns_opt)),
    ):
        page = _run(store.get_page(cid, include_body=False))
        if page is None:
            raise click.ClickException(f"{label} page {cid!r} not found.")
        pages[label] = page["concept_id"]
    asserted_by = _authoring_identity(by)
    _run(store.add_edges([(pages["src"], pages["dst"], rel, "asserted")]))

    from parrot.knowledge.wiki.bookkeeper import WikiBookkeeper

    if storage_dir is not None:
        WikiBookkeeper().log_operation(
            storage_dir,
            "LINK",
            f"{pages['src']} -{rel}-> {pages['dst']}, by: {asserted_by}",
        )
    result = {
        "src": pages["src"],
        "dst": pages["dst"],
        "rel": rel,
        "status": "linked",
        "by": asserted_by,
    }
    if as_json:
        click.echo(json.dumps(result, indent=2))
    else:
        click.echo(f"Linked {pages['src']} -{rel}-> {pages['dst']}.")


@wiki.command()
@path_option
@_store_options
@click.option("--category", default=None, help="Filter by category.")
@click.option("--limit", default=50, type=int, help="Maximum rows.")
@click.option("--json", "as_json", is_flag=True, help="Emit raw JSON.")
@remote_cli.remote_aware(proxied=False)
def memories(
    path_: str | None,
    store_opt: str | None,
    backend_opt: str | None,
    category: str | None,
    limit: int,
    as_json: bool,
) -> None:
    """List saved memories and agent-authored pages (newest first)."""
    store, _storage_dir, _root, _config = _resolve_write_store(path_, store_opt, backend_opt)
    rows = _run(store.list_pages(category=category, limit=limit, origin=["memory", "authored"]))
    if as_json:
        click.echo(json.dumps(rows, indent=2, default=str))
        return
    if not rows:
        click.echo('No memories saved yet. Save one: wikitoolkit remember "..."')
        return
    for row in rows:
        click.echo(
            f"{row['concept_id']}  [{row.get('category')}]"
            f"  {row.get('title')!r}"
            f"  — {row.get('asserted_by') or '?'} @ {row.get('updated_at')}"
        )


@wiki.command()
@path_option
@_store_options
@click.option("--limit", default=30, type=int, help="Maximum entries per plane.")
@click.option("--json", "as_json", is_flag=True, help="Emit raw JSON.")
@remote_cli.remote_aware(proxied=False)
def audit(
    path_: str | None,
    store_opt: str | None,
    backend_opt: str | None,
    limit: int,
    as_json: bool,
) -> None:
    """Show the wiki operation log and graph write commits (audit trail)."""
    _store, storage_dir, root, config = _resolve_write_store(path_, store_opt, backend_opt)
    from parrot.knowledge.wiki.bookkeeper import WikiBookkeeper

    log_text = WikiBookkeeper().read_log(storage_dir, last_n=limit)

    graph_commits: list[dict[str, Any]] = []
    if root is not None and config is not None:
        graph_db = config.graph_path(root) / f"{config.wiki_name}.db"
        if graph_db.exists():
            persistence = None
            try:
                from parrot.knowledge.graphindex.factory import (
                    make_stub_tenant_context,
                )

                persistence = _run(persistence_for_project(config, root))
                ctx = make_stub_tenant_context(config.wiki_name)
                graph_commits = _run(persistence.list_commits(ctx, limit=limit))
            except Exception as exc:  # noqa: BLE001
                click.echo(f"[graph audit unavailable: {exc}]")
            finally:
                if persistence is not None:
                    _run(persistence.close())

    if as_json:
        click.echo(
            json.dumps(
                {"log": log_text.splitlines(), "graph_commits": graph_commits},
                indent=2,
                default=str,
            )
        )
        return
    click.echo("## Wiki operation log")
    click.echo(log_text or "(empty)")
    if graph_commits:
        click.echo("\n## Graph write commits")
        for c in graph_commits:
            reverted = " [REVERTED]" if c.get("reverted_at") else ""
            click.echo(f"{c['commit_id']}  {c['op']}  by {c['asserted_by']}" f"  @ {c['committed_at']}{reverted}")


@wiki.command()
@click.argument("claim")
@path_option
@click.option("--json", "as_json", is_flag=True, help="Emit raw JSON.")
@remote_cli.remote_aware(proxied=False)
def ground(
    claim: str,
    path_: str | None,
    as_json: bool,
) -> None:
    """Check a claim against the project knowledge graph (grounding).

    Requires the project graph plane (``.parrot/graph/``) created by
    ``remember`` with ``sync_graph`` enabled or by ``--extract``.
    Returns cited edge-level evidence, or a structured revise
    instruction listing the missing evidence.
    """
    root, config = _resolve_project(path_)
    graph_db = config.graph_path(root) / f"{config.wiki_name}.db"
    if not graph_db.exists():
        raise click.ClickException(
            f"No graph plane at {graph_db}. Save graph-synced knowledge"
            " first (enable sync_graph in .parrot/wiki.json, then"
            " `wikitoolkit remember ...`)."
        )
    try:
        from parrot.knowledge.graphindex.assemble import GraphAssembler
        from parrot.knowledge.graphindex.factory import (
            HashingGraphEmbedder,
            make_stub_tenant_context,
        )
        from parrot.knowledge.graphindex.grounding import GroundingEvaluator
        from parrot.knowledge.graphindex.retriever import GraphExpandedRetriever
    except ImportError as exc:
        raise click.ClickException(f"graphindex unavailable: {exc}") from exc

    async def _ground() -> dict[str, Any]:
        persistence = await persistence_for_project(config, root)
        try:
            ctx = make_stub_tenant_context(config.wiki_name)
            nodes, edges = await persistence.load_graph(ctx)
        finally:
            await persistence.close()
        assembler = GraphAssembler(tenant_id=config.wiki_name)
        for node in nodes:
            assembler.add_node(node)
        for edge in edges:
            assembler.add_edge(edge)
        embedder = HashingGraphEmbedder()
        if nodes:
            await embedder.embed_nodes(nodes)
        retriever = GraphExpandedRetriever(graph=assembler.graph, nodes=nodes, embedder=embedder)
        result = await GroundingEvaluator(retriever).ground_claim(claim)
        return result.model_dump()

    data = _run(_ground())
    if as_json:
        click.echo(json.dumps(data, indent=2))
        return
    click.echo(f"Decision: {data['decision'].upper()}")
    click.echo(f"Reason:   {data['reason']}")
    if data.get("supported_paths"):
        click.echo("Evidence paths (stable edge ids):")
        for path in data["supported_paths"]:
            click.echo(f"  - {' ; '.join(path)}")
    if data.get("contradictions"):
        click.echo(f"Contradictions: {', '.join(data['contradictions'])}")
    for needed in data.get("required_evidence", []):
        click.echo(f"Required: {needed}")


# --------------------------------------------------------------------------
# Sync (FEAT-461) — push/pull authored knowledge with a shared plane.
# --------------------------------------------------------------------------


@wiki.group(name="sync")
def sync() -> None:
    """Push/pull authored knowledge (memories, notes) with a shared plane.

    The local identity used to attribute writes and filter `pull` is
    always ``human:<local-user>`` in v1 — there is no override flag yet.

    `sync obsidian` is the third direction: a one-way mirror of wiki
    planes into an Obsidian vault, configured by page category/folder.
    """


@sync.command("push")
@path_option
@click.option(
    "--env",
    "target_env",
    default="dev",
    show_default=True,
    help="Target environment whose effective config names the shared plane.",
)
@click.option("--dry-run", is_flag=True, help="Compute and print the report; apply nothing.")
@remote_cli.remote_aware(proxied=True)
def sync_push_cmd(path_: str | None, target_env: str, dry_run: bool) -> None:
    """Push local memories/notes/asserted edges to the ENV plane.

    Every local memory page moves — push never filters by authorship.
    In remote mode the pages travel through ``wiki_sync_push`` and ``--env`` is ignored.
    """
    from parrot.knowledge.wiki.sync import SyncError, default_local_identity, sync_push

    remote = click.get_current_context().obj.get("remote")
    if remote is not None:
        root, config = _resolve_project(path_)
        local = _require_built(root, config)
        client = remote_cli.remote_client(remote)
        if dry_run:
            click.echo("DRY RUN — nothing applied (remote mode sends nothing)")
            return
        if target_env != "dev":
            click.echo("Note: --env is ignored in remote mode.")
        result = _run(remote_cli.sync_push_remote(client, local))
        click.echo(
            f"pushed: created={result.get('created', 0)} updated={result.get('updated', 0)} "
            f"skipped-older={result.get('skipped_older', 0)}"
            + (f" rejected={len(result['rejected'])}" if result.get("rejected") else "")
        )
        return

    root, _config = _resolve_project(path_)
    try:
        report = _run(
            sync_push(
                root,
                target_env=target_env,
                dry_run=dry_run,
                local_identity=default_local_identity(),
            )
        )
    except SyncError as exc:
        raise click.ClickException(str(exc)) from exc
    if report.dry_run:
        click.echo("DRY RUN — nothing applied")
    click.echo(f"pushed: created={report.created} updated={report.updated} " f"skipped-older={report.skipped_older}")


@sync.command("pull")
@path_option
@click.option(
    "--env",
    "target_env",
    default="dev",
    show_default=True,
    help="Target environment whose effective config names the shared plane.",
)
@click.option("--dry-run", is_flag=True, help="Compute and print the report; apply nothing.")
@click.option(
    "--all",
    "include_own",
    is_flag=True,
    help=(
        "Include records authored by the local identity (human:<user>) too "
        "— default excludes them so your own memories stay authoritative."
    ),
)
@remote_cli.remote_aware(proxied=True)
def sync_pull_cmd(path_: str | None, target_env: str, dry_run: bool, include_own: bool) -> None:
    """Pull memories/notes/asserted edges from the ENV plane.

    By default, records authored by the local identity (``human:<user>``)
    are excluded (``--all`` switches to pure last-write-wins).
    In remote mode the pages come through ``wiki_sync_pull`` and ``--env`` is ignored.
    """
    from parrot.knowledge.wiki.sync import SyncError, default_local_identity, sync_pull

    remote = click.get_current_context().obj.get("remote")
    if remote is not None:
        root, config = _resolve_project(path_)
        local = _require_built(root, config)
        client = remote_cli.remote_client(remote)
        report = _run(
            remote_cli.sync_pull_remote(
                client, local, wiki_name=config.wiki_name, include_own=include_own, dry_run=dry_run
            )
        )
        if report.dry_run:
            click.echo("DRY RUN — nothing applied")
        click.echo(
            f"pulled: created={report.created} updated={report.updated} "
            f"skipped-older={report.skipped_older} skipped-own={report.skipped_own}"
        )
        return

    root, _config = _resolve_project(path_)
    try:
        report = _run(
            sync_pull(
                root,
                target_env=target_env,
                include_own=include_own,
                dry_run=dry_run,
                local_identity=default_local_identity(),
            )
        )
    except SyncError as exc:
        raise click.ClickException(str(exc)) from exc
    if report.dry_run:
        click.echo("DRY RUN — nothing applied")
    click.echo(
        f"pulled: created={report.created} updated={report.updated} "
        f"skipped-older={report.skipped_older} skipped-own={report.skipped_own}"
    )


@sync.command("obsidian")
@path_option
@click.option(
    "--vault",
    "vault_opt",
    default=None,
    help="Obsidian vault root to sync into (default: obsidian_sync.vault_dir, then the project vault_dir).",
)
@click.option(
    "--ns",
    "ns_opt",
    default=None,
    help=(
        "Comma-separated planes to sync: 'local', declared namespace "
        "names, or 'all' (default: obsidian_sync.namespaces, else 'local')."
    ),
)
@click.option(
    "--category",
    "category_opt",
    multiple=True,
    help="Sync only these page categories (repeatable; overrides obsidian_sync.categories).",
)
@click.option(
    "--prune/--no-prune",
    "prune_opt",
    default=None,
    help=(
        "Also delete previously synced notes whose page vanished or is no "
        "longer selected. Only notes carrying the wiki_sync frontmatter "
        "marker are ever deleted (default: obsidian_sync.prune)."
    ),
)
@click.option("--dry-run", is_flag=True, help="Compute and print the report; write nothing.")
@click.option("--verbose", "-v", "verbose_", is_flag=True, help="Print one line per note.")
@remote_cli.remote_aware(proxied=False)
def sync_obsidian_cmd(
    path_: str | None,
    vault_opt: str | None,
    ns_opt: str | None,
    category_opt: tuple[str, ...],
    prune_opt: bool | None,
    dry_run: bool,
    verbose_: bool,
) -> None:
    """Mirror wiki planes into an Obsidian vault as markdown notes.

    Which categories sync and which vault folder each one maps onto is
    driven by the ``obsidian_sync`` section of ``.parrot/wiki.json``
    (categories/folders/root_folder/namespaces); flags override per run.
    One-way wiki -> vault: notes land under the configured root folder
    with a ``wiki_sync`` frontmatter marker, and edges between synced
    pages become ``[[wikilinks]]`` in a Related section.
    """
    from parrot.knowledge.wiki.obsidian_sync import ObsidianSyncError, sync_obsidian

    root, _config = _resolve_project(path_)
    namespaces = [part.strip() for part in ns_opt.split(",") if part.strip()] if ns_opt else None
    try:
        report = _run(
            sync_obsidian(
                root,
                vault=vault_opt,
                namespaces=namespaces,
                categories=list(category_opt) or None,
                prune=prune_opt,
                dry_run=dry_run,
            )
        )
    except ObsidianSyncError as exc:
        raise click.ClickException(str(exc)) from exc
    if report.dry_run:
        click.echo("DRY RUN — nothing applied")
    planes = ",".join(report.namespaces) or "(none)"
    click.echo(
        f"synced {planes} -> {report.vault}: created={report.created} "
        f"updated={report.updated} unchanged={report.unchanged} pruned={report.pruned}"
    )
    for line in report.skipped_namespaces:
        click.echo(f"(namespace skipped: {line})")
    if verbose_:
        for line in report.details:
            click.echo(line)


# --------------------------------------------------------------------------
# Supervised ingestion (FEAT-402) — charter-driven triage + HITL manifest
# review. Alongside (not inside) `build`: the deterministic, offline,
# no-LLM `build`/`_ingest_files` path above is untouched (spec §1
# Non-Goals). ALL triage/manifest/router logic lives in charter.py /
# review.py / triage.py / ingest.py — this section only wires those
# modules together and handles CLI argument parsing (hot-file discipline).
# --------------------------------------------------------------------------


def _resolve_charter_path(root: Path, charter_opt: str | None) -> Path:
    """Resolve the charter YAML path: ``--charter``, else the project default.

    Args:
        root: Repository root.
        charter_opt: The raw ``--charter`` CLI value, or ``None``.

    Returns:
        The resolved charter file path.

    Raises:
        click.ClickException: If neither an explicit path nor the
            default ``<root>/.parrot/charter.yaml`` exists.
    """
    if charter_opt:
        path = Path(charter_opt)
        if not path.exists():
            raise click.ClickException(f"No charter found at {path}.")
        return path
    default_path = root / PARROT_DIR / "charter.yaml"
    if default_path.exists():
        return default_path
    raise click.ClickException("No editorial charter found. Pass --charter <path>, or place one " f"at {default_path}.")


def _resolve_model_id(cli_value: str | None, env_name: str) -> str:
    """Resolve a model spec from a CLI flag, else an env var, else error.

    Args:
        cli_value: The raw CLI flag value, or ``None``.
        env_name: Environment variable name to fall back to.

    Returns:
        A ``"provider:model"`` (or ``"provider"``) spec string.

    Raises:
        click.ClickException: If neither is set.
    """
    value = cli_value or _env_setting(env_name)
    if not value:
        raise click.ClickException(
            f"No model configured — pass the flag or set ${env_name} "
            "(format: 'provider:model', e.g. 'groq:llama-3.3-70b-versatile')."
        )
    return value


def _build_triage_adapters(lightweight_model: str, model: str) -> tuple[Any, Any, str, bool]:
    """Construct the lightweight/heavy ``PageIndexLLMAdapter`` pair.

    A narrow, deliberately monkeypatchable seam: tests replace this
    function wholesale to inject stub adapters instead of constructing
    real LLM clients (``LLMFactory.create``).

    Args:
        lightweight_model: Stage-1 triage model spec.
        model: Stage-2 (gray-zone escalation) model spec, also reused
            for real page-content generation (``PageIndexToolkit``).

    Returns:
        ``(lightweight_adapter, heavy_adapter, lightweight_model_id,
        same_provider)``. ``same_provider`` is ``True`` when both specs
        resolve to the same provider — see the ``ingest`` command for why
        this matters: ``PageIndexToolkit`` builds its own internal
        lightweight adapter by pairing the *heavy* adapter's client with
        the lightweight model id, so mixing providers there would send
        one provider's client a model id meant for a different provider.
    """
    return build_triage_adapters(lightweight_model, model)


def _resolve_ingest_model_ids(lightweight_model_opt: str | None, model_opt: str | None) -> tuple[str, str]:
    """Resolve the supervised-ingest model pair with legacy auto-detection."""
    lightweight_model_value = lightweight_model_opt or _env_setting("WIKI_LIGHTWEIGHT_MODEL")
    model_value = model_opt or _env_setting("WIKI_MODEL")
    if not lightweight_model_value and not model_value and not _env_setting("PARROT_NO_AUTO_LLM"):
        try:
            from parrot.clients.detection import detect_coding_agent_llm

            detected = detect_coding_agent_llm()
        except Exception as exc:  # noqa: BLE001 — detection is best-effort
            click.echo(f"[coding-agent CLI auto-detection failed: {exc}]")
            detected = None
        if detected:
            click.echo(
                f"[auto-selected {detected} for WIKI_MODEL/WIKI_LIGHTWEIGHT_MODEL — a "
                "coding-agent CLI session was detected. Set WIKI_MODEL / WIKI_LIGHTWEIGHT_MODEL "
                "to override, or PARROT_NO_AUTO_LLM=1 to disable auto-detection.]"
            )
            lightweight_model_value = detected
            model_value = detected
    return (
        _resolve_model_id(lightweight_model_value, "WIKI_LIGHTWEIGHT_MODEL"),
        _resolve_model_id(model_value, "WIKI_MODEL"),
    )


def _build_novelty_scorer(root: Path, config: WikiProjectConfig, store: BaseWikiStore) -> Any:
    """Construct a NoveltyScorer: grounding-backed when the graph DB
    exists (mirrors the ``ground`` command's wiring above), else a
    ``WikiCombinedSearch`` similarity-proxy fallback.

    Args:
        root: Repository root.
        config: The project's ``WikiProjectConfig``.
        store: The open retrieval-plane store, used by the search-proxy
            fallback.

    Returns:
        A configured ``NoveltyScorer``.
    """
    return _run(build_novelty_scorer(root, config, store))


def _build_ingest_runtime(
    root: Path,
    config: WikiProjectConfig,
    store: BaseWikiStore,
    sources: SourceCollectionManager,
    charter: "Charter",
    charter_path: Path,
    *,
    lightweight_model_opt: str | None,
    model_opt: str | None,
    fetch_timeout: float = 30.0,
) -> "InboxRuntime":
    """Build the shared supervised-ingestion services for one inbox run.

    Args:
        root: Repository root.
        config: Resolved project configuration.
        store: Open retrieval-plane store.
        sources: Source manifest manager matching ``store``.
        charter: Parsed editorial charter.
        charter_path: Source path for ``charter``.
        lightweight_model_opt: Optional stage-one model override.
        model_opt: Optional stage-two model override.
        fetch_timeout: URL acquisition timeout in seconds.

    Returns:
        Service bindings consumed by :class:`InboxProcessor`.

    Raises:
        click.ClickException: If neither model can be resolved or an LLM
            client cannot be constructed.
    """
    lightweight_model, model = _resolve_ingest_model_ids(lightweight_model_opt, model_opt)
    try:
        adapters = _build_triage_adapters(lightweight_model, model)
    except Exception as exc:
        raise click.ClickException(f"Could not build LLM client(s) for {lightweight_model!r}/{model!r}: {exc}") from exc
    novelty_scorer = _build_novelty_scorer(root, config, store)
    try:
        return build_ingest_runtime(
            root,
            config,
            store,
            sources,
            charter,
            charter_path,
            lightweight_model=lightweight_model,
            model=model,
            novelty_scorer=novelty_scorer,
            adapters=adapters,
            fetch_timeout=fetch_timeout,
        )
    except WikiRuntimeError as exc:
        raise click.ClickException(str(exc)) from exc


def _print_triage_summary(entries: list[Any], skipped: list[str] | None = None) -> None:
    """Print a rich admit/archive/discard summary table.

    Args:
        entries: Triaged manifest entries.
        skipped: FEAT-451 — source URIs that could not be decoded/
            extracted and were skipped before triage. Adds a "skipped"
            row when non-empty.
    """
    from rich.console import Console
    from rich.table import Table

    counts = Counter(e.proposed_action for e in entries)
    table = Table(title="Supervised Ingestion — Triage Summary")
    table.add_column("Proposed action", style="bold")
    table.add_column("Count", justify="right", style="cyan")
    for action in ("admit", "archive", "discard"):
        table.add_row(action, str(counts.get(action, 0)))
    if skipped:
        table.add_row("skipped (undecodable)", str(len(skipped)))
    Console().print(table)


#: Document-ingest option defaults, keyed by the same parameter names
#: ``ingest()`` receives them as. Used only to detect an EXPLICITLY
#: passed, and therefore incompatible, document-ingest flag alongside
#: the reserved ``SOURCE=roblox-api`` — a caller's untouched Click
#: default is never treated as a conflict (FEAT-532 TASK-2908).
_ROBLOX_API_INCOMPATIBLE_FLAG_DEFAULTS: dict[str, Any] = {
    "charter_opt": None,
    "dry_run": False,
    "review_opt": None,
    "interactive_flag": False,
    "auto_flag": False,
    "extract_flag": False,
    "lightweight_model_opt": None,
    "model_opt": None,
    "audit_rate": 0.1,
    "manifest_opt": None,
    "recursive": True,
    "fetch_timeout": 30.0,
}

#: CLI flag spelling for each of the parameters above, for a readable
#: UsageError — not derivable by naive suffix-stripping (e.g. ``recursive``
#: defaults ``True``, so its EXPLICIT/conflicting form is ``--no-recursive``).
_ROBLOX_API_INCOMPATIBLE_FLAG_NAMES: dict[str, str] = {
    "charter_opt": "--charter",
    "dry_run": "--dry-run",
    "review_opt": "--review",
    "interactive_flag": "--interactive",
    "auto_flag": "--auto",
    "extract_flag": "--extract",
    "lightweight_model_opt": "--lightweight-model",
    "model_opt": "--model",
    "audit_rate": "--audit-rate",
    "manifest_opt": "--manifest",
    "recursive": "--no-recursive",
    "fetch_timeout": "--fetch-timeout",
}


def _dispatch_roblox_api_ingest(
    *,
    refresh: bool,
    charter_opt: str | None,
    dry_run: bool,
    review_opt: Path | None,
    interactive_flag: bool,
    auto_flag: bool,
    extract_flag: bool,
    lightweight_model_opt: str | None,
    model_opt: str | None,
    audit_rate: float,
    manifest_opt: Path | None,
    recursive: bool,
    fetch_timeout: float,
) -> None:
    """Dispatch ``wikitoolkit ingest roblox-api [--refresh]`` (FEAT-532 TASK-2908).

    Called from ``ingest()`` before any document-mode validation or
    LLM/document import — this function's own imports are the first
    roblox-specific imports on this path. Rejects only an EXPLICITLY
    passed (non-default) document-ingest flag; an untouched Click
    default is never a conflict.

    Without ``--refresh``, this makes zero network requests: it reads
    the last published generation, or raises a
    :class:`click.ClickException` naming the exact ``--refresh`` command
    to run (spec §8: "First acquisition therefore requires --refresh").
    """
    from parrot.knowledge.wiki.roblox.ingest import RobloxApiNotIngestedError, ingest_roblox_api

    observed = {
        "charter_opt": charter_opt,
        "dry_run": dry_run,
        "review_opt": review_opt,
        "interactive_flag": interactive_flag,
        "auto_flag": auto_flag,
        "extract_flag": extract_flag,
        "lightweight_model_opt": lightweight_model_opt,
        "model_opt": model_opt,
        "audit_rate": audit_rate,
        "manifest_opt": manifest_opt,
        "recursive": recursive,
        "fetch_timeout": fetch_timeout,
    }
    conflicts = [
        _ROBLOX_API_INCOMPATIBLE_FLAG_NAMES[name]
        for name, value in observed.items()
        if value != _ROBLOX_API_INCOMPATIBLE_FLAG_DEFAULTS[name]
    ]
    if conflicts:
        raise click.UsageError(
            "SOURCE 'roblox-api' does not use document-ingest options; " f"remove: {', '.join(sorted(conflicts))}"
        )

    try:
        result = _run(ingest_roblox_api(refresh=refresh))
    except RobloxApiNotIngestedError as exc:
        raise click.ClickException(str(exc)) from exc

    click.echo(f"Roblox API plane : {result.generation_dir}")
    click.echo(f"Studio version   : {result.manifest.studio_version}")
    click.echo(f"creator-docs SHA : {result.manifest.creator_docs_commit}")
    click.echo(f"Downloaded at    : {result.manifest.downloaded_at}")
    click.echo(f"Classes / Enums  : {result.manifest.class_count} / {result.manifest.enum_count}")
    click.echo(f"Reused / Published: {result.reused} / {result.published}")
    for diagnostic in result.diagnostics:
        click.echo(f"  {diagnostic}")


@wiki.command()
@click.argument("source")
@path_option
@click.option(
    "--charter",
    "charter_opt",
    default=None,
    help="Path to the editorial charter YAML " "(default: <repo>/.parrot/charter.yaml).",
)
@click.option(
    "--dry-run",
    "dry_run",
    is_flag=True,
    help="Triage all docs, emit a manifest, ingest nothing.",
)
@click.option(
    "--review",
    "review_opt",
    default=None,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Apply human-edited decisions from a manifest.jsonl.",
)
@click.option(
    "--interactive",
    "interactive_flag",
    is_flag=True,
    help="Prompt per-document before applying (questionary).",
)
@click.option(
    "--auto",
    "auto_flag",
    is_flag=True,
    help="Charter thresholds decide automatically; flags a stratified audit sample.",
)
@click.option(
    "--extract",
    "extract_flag",
    is_flag=True,
    help="EXPERIMENTAL: include extracted claims in the manifest. Off by" " default — v1 admission is document-level.",
)
@click.option(
    "--lightweight-model",
    "lightweight_model_opt",
    default=None,
    help="Stage-1 triage model ('provider:model'). Falls back to $WIKI_LIGHTWEIGHT_MODEL.",
)
@click.option(
    "--model",
    "model_opt",
    default=None,
    help="Stage-2 escalation / page-generation model ('provider:model')." " Falls back to $WIKI_MODEL.",
)
@click.option(
    "--audit-rate",
    "audit_rate",
    default=0.1,
    show_default=True,
    help="Fraction of --auto decisions flagged for stratified audit review.",
)
@click.option(
    "--manifest",
    "manifest_opt",
    default=None,
    type=click.Path(path_type=Path),
    help="Manifest output path (default: <storage_dir>/ingest-manifest.jsonl).",
)
@click.option(
    "--recursive/--no-recursive",
    "recursive",
    default=True,
    show_default=True,
    help="When SOURCE is a directory, walk it recursively.",
)
@click.option(
    "--fetch-timeout",
    "fetch_timeout",
    default=30.0,
    show_default=True,
    help="Timeout (seconds) for a URL SOURCE fetch.",
)
@click.option(
    "--refresh",
    "refresh_flag",
    is_flag=True,
    help=(
        "Only meaningful for the reserved SOURCE 'roblox-api': fetch the "
        "current Studio API dump + creator-docs and (re)publish the "
        "federated Roblox API plane. This is the ONLY thing that ever "
        "makes network requests for that plane — without --refresh, "
        "'roblox-api' is a pure offline read of the last published "
        "generation. Ignored for every other SOURCE."
    ),
)
@click.option(
    "--no-push",
    "no_push",
    is_flag=True,
    help="Remote mode: scan locally but do not push to the remote server.",
)
@remote_cli.remote_aware(proxied=True)
def ingest(
    source: str,
    path_: str | None,
    charter_opt: str | None,
    dry_run: bool,
    review_opt: Path | None,
    interactive_flag: bool,
    auto_flag: bool,
    extract_flag: bool,
    lightweight_model_opt: str | None,
    model_opt: str | None,
    audit_rate: float,
    manifest_opt: Path | None,
    recursive: bool,
    fetch_timeout: float,
    refresh_flag: bool,
    no_push: bool,
) -> None:
    """Supervised (charter-driven) ingestion of a document corpus.

    Unlike ``build`` (deterministic, offline, no-LLM), ``ingest`` triages
    each document in SOURCE against an editorial charter before it
    becomes a wiki page: free heuristics reject duplicates/oversized
    files, a lightweight model scores the rest, and only gray-zone
    documents escalate to a heavier model. Exactly one mode is required.

    SOURCE accepts a directory (recursive walk by default — see
    ``--recursive``/``--no-recursive``), a single document path, or an
    ``http(s)://`` URL. PDF, DOCX, PPTX, XLSX, HTML, and EPUB are
    extracted through the optional ``ai-parrot-loaders`` package;
    plain-text/Markdown formats need no extra dependency. A document
    that cannot be decoded is skipped, counted, and reported — never
    triaged, and never charged an LLM call.

    \b
    --dry-run      Triage everything, write a manifest, ingest nothing.
    --review PATH  Apply decisions from a hand-edited manifest.
    --interactive  Prompt per-document (before any async work starts).
    --auto         Thresholds decide; flags a stratified audit sample.

    \b
    SOURCE 'roblox-api' (FEAT-532) is reserved: it dispatches to the
    federated Roblox API plane instead of document ingestion, entirely
    before any document-mode validation or LLM import below. A literal
    local path spelled './roblox-api' is unaffected — bare 'roblox-api'
    is the only form this dispatch claims.
    """
    if source == "roblox-api":
        _dispatch_roblox_api_ingest(
            refresh=refresh_flag,
            charter_opt=charter_opt,
            dry_run=dry_run,
            review_opt=review_opt,
            interactive_flag=interactive_flag,
            auto_flag=auto_flag,
            extract_flag=extract_flag,
            lightweight_model_opt=lightweight_model_opt,
            model_opt=model_opt,
            audit_rate=audit_rate,
            manifest_opt=manifest_opt,
            recursive=recursive,
            fetch_timeout=fetch_timeout,
        )
        return

    from parrot.knowledge.pageindex.toolkit import PageIndexToolkit
    from parrot.knowledge.wiki.bookkeeper import WikiBookkeeper
    from parrot.knowledge.wiki.charter import (
        TriageExample,
        append_example,
        load_charter,
    )
    from parrot.knowledge.wiki.ingest import WikiIngestOrchestrator
    from parrot.knowledge.wiki.models import WikiConfig
    from parrot.knowledge.wiki.review import (
        ManifestReader,
        ManifestRunHeader,
        ManifestWriter,
        stratified_sample,
    )

    modes_selected = sum([dry_run, review_opt is not None, interactive_flag, auto_flag])
    if modes_selected == 0:
        raise click.UsageError("Pick exactly one mode: --dry-run, --review, --interactive, or --auto.")
    if modes_selected > 1:
        raise click.UsageError("--dry-run / --review / --interactive / --auto are mutually exclusive.")
    mode = (
        "dry-run" if dry_run else "review" if review_opt is not None else "interactive" if interactive_flag else "auto"
    )

    root, config = _resolve_project(path_)
    store = _open_store(root, config)
    sources = _open_sources(root, config, store=store)
    bookkeeper = WikiBookkeeper()
    wiki_dir = config.storage_path(root)
    manifest_path = manifest_opt or (wiki_dir / "ingest-manifest.jsonl")

    def _log_triage(entry: Any) -> None:
        details = (
            f"source: {entry.source_uri}, composite: {entry.composite:.4f}, "
            f"proposed_action: {entry.proposed_action}"
        )
        bookkeeper.log_operation(wiki_dir, "TRIAGE", details)

    def _report_skipped(skipped: list[str]) -> None:
        """Echo the skip count; list the paths too under -v/--verbose."""
        if not skipped:
            return
        click.echo(f"Skipped {len(skipped)} undecodable document(s).")
        verbose = click.get_current_context().find_root().params.get("verbose")
        if verbose:
            for uri in skipped:
                click.echo(f"  skipped: {uri}")

    if mode == "review":
        lightweight_model, model = _resolve_ingest_model_ids(lightweight_model_opt, model_opt)
        try:
            _, heavy_adapter, light_model_id, same_provider = _build_triage_adapters(lightweight_model, model)
        except Exception as exc:
            raise click.ClickException(
                f"Could not build LLM client(s) for {lightweight_model!r}/{model!r}: {exc}"
            ) from exc
        pi_toolkit = PageIndexToolkit(
            heavy_adapter,
            storage_dir=wiki_dir / "pageindex",
            lightweight_model=light_model_id if same_provider else None,
        )
        orch = WikiIngestOrchestrator(
            pi_toolkit,
            None,
            sources,
            bookkeeper,
            store=store,
            sync_graph=config.sync_graph,
        )

    async def _triage_all(
        refs: list[Any], router: Any, acquirer: DocumentAcquirer
    ) -> tuple[list[Any], dict[str, Any], list[str]]:
        """Acquire + triage every resolved source.

        A document that cannot be decoded/extracted is skipped (logged,
        counted) rather than triaged as mojibake — never charged an LLM
        call (spec §1). The acquired document is kept alongside its
        triage entry (keyed by the SAME ``str(Path(...))`` identity
        ``router.triage`` uses for ``source_uri``) so ``--interactive``/
        ``--auto`` can pass it into ``orch.ingest(acquired=...)`` and
        avoid a second extraction pass.
        """
        entries = []
        acquired_by_uri: dict[str, Any] = {}
        skipped: list[str] = []
        for ref in refs:
            try:
                acquired = await acquirer.acquire(ref)
            except DocumentAcquisitionError as exc:
                _cli_logger.warning("Skipping %s: %s", ref.uri, exc)
                skipped.append(ref.uri)
                continue
            doc_path = Path(ref.uri)
            entry = await router.triage(doc_path, acquired.text)
            if not extract_flag:
                entry.claims = []
            entries.append(entry)
            acquired_by_uri[str(doc_path)] = acquired
            await asyncio.to_thread(_log_triage, entry)
        return entries, acquired_by_uri, skipped

    async def _apply_all(
        entries: list[Any],
        wiki_config: WikiConfig,
        charter_version: str | None,
        acquired_by_uri: dict[str, Any] | None = None,
    ) -> None:
        for entry in entries:
            if entry.decision is None:
                continue
            await orch.ingest(
                entry.source_uri,
                wiki_config,
                triage=entry,
                charter_version=charter_version,
                acquired=(acquired_by_uri or {}).get(entry.source_uri),
            )

    # ---- --review: apply pre-computed decisions, no re-triage ----------
    if mode == "review":
        header, entries = ManifestReader(review_opt).read()
        applied = [e for e in entries if e.decision is not None]

        charter_for_examples = None
        try:
            charter_for_examples = load_charter(_resolve_charter_path(root, charter_opt))
        except click.ClickException:
            charter_for_examples = None
        if charter_for_examples is not None and charter_for_examples.examples_file:
            for entry in applied:
                if entry.decision_source == "human":
                    append_example(
                        charter_for_examples,
                        TriageExample(
                            summary=entry.briefing,
                            why=f"human decision: {entry.decision}",
                            destination=entry.decision,
                        ),
                    )

        wiki_config = WikiConfig(
            wiki_name=config.wiki_name,
            storage_dir=wiki_dir,
            sync_graph=config.sync_graph,
            storage_backend=config.backend,
        )
        _run(_apply_all(applied, wiki_config, header.charter_version))
        _checkpoint_if_sqlite(store, "ingest")
        _push_ingested_sources(root, config, sources, [e.source_uri for e in applied], no_push)
        click.echo(f"Applied {len(applied)} decision(s) from {review_opt}.")
        return

    # ---- --dry-run / --interactive / --auto: triage first --------------
    try:
        charter_path = _resolve_charter_path(root, charter_opt)
        charter = load_charter(charter_path)
    except click.ClickException:
        lightweight_model, model = _resolve_ingest_model_ids(lightweight_model_opt, model_opt)
        try:
            _build_triage_adapters(lightweight_model, model)
        except Exception as exc:
            raise click.ClickException(
                f"Could not build LLM client(s) for {lightweight_model!r}/{model!r}: {exc}"
            ) from exc
        raise
    runtime = _build_ingest_runtime(
        root,
        config,
        store,
        sources,
        charter,
        charter_path,
        lightweight_model_opt=lightweight_model_opt,
        model_opt=model_opt,
        fetch_timeout=fetch_timeout,
    )
    bookkeeper = runtime.bookkeeper
    orch = runtime.orchestrator
    router = runtime.router
    wiki_config = runtime.wiki_config
    novelty_scorer = router.novelty_scorer
    refs = resolve_sources(source, recursive=recursive)
    acquirer = runtime.acquirer
    entries, acquired_by_uri, skipped = _run(_triage_all(refs, router, acquirer))

    if mode == "dry-run":
        header = ManifestRunHeader(
            charter_sha256=charter.fingerprint,
            charter_version=charter.version,
            mode="dry-run",
            novelty_backend=novelty_scorer.backend,
            counts=dict(Counter(e.proposed_action for e in entries)),
            created_at=datetime.now(UTC).isoformat(),
        )
        ManifestWriter(manifest_path).write(header, entries)
        click.echo(f"Triaged {len(entries)} document(s), skipped {len(skipped)}." f" Manifest: {manifest_path}")
        _print_triage_summary(entries, skipped)
        _report_skipped(skipped)
        return

    if mode == "interactive":
        # ALL prompting happens here — synchronous, blocking, BEFORE the
        # async apply pipeline below starts (questionary is blocking;
        # spec §7 risk: never call it inside async code).
        import questionary

        from parrot.utils.tty import restore_stdin_blocking

        for entry in entries:
            click.echo(f"\n{entry.source_uri}")
            click.echo(f"  briefing: {entry.briefing}")
            click.echo(
                f"  scores: density={entry.scores.density:.2f} "
                f"novelty={entry.scores.novelty:.2f} "
                f"durability={entry.scores.durability:.2f}"
            )
            click.echo(f"  composite: {entry.composite:.4f}  proposed: {entry.proposed_action}")
            with restore_stdin_blocking():
                choice = questionary.select(
                    "Decision:",
                    choices=["admit", "archive", "discard"],
                    default=entry.proposed_action,
                ).ask()
            entry.decision = choice or entry.proposed_action
            entry.decision_source = "human"
            if entry.decision != entry.proposed_action and charter.examples_file:
                append_example(
                    charter,
                    TriageExample(
                        summary=entry.briefing,
                        why=f"human override: {entry.decision}",
                        destination=entry.decision,
                    ),
                )

        header = ManifestRunHeader(
            charter_sha256=charter.fingerprint,
            charter_version=charter.version,
            mode="interactive",
            novelty_backend=novelty_scorer.backend,
            counts=dict(Counter(e.decision for e in entries)),
            created_at=datetime.now(UTC).isoformat(),
        )
        ManifestWriter(manifest_path).write(header, entries)
        _run(_apply_all(entries, wiki_config, charter.version, acquired_by_uri))
        _checkpoint_if_sqlite(store, "ingest")
        _push_ingested_sources(root, config, sources, [e.source_uri for e in entries], no_push)
        click.echo(
            f"Applied {len(entries)} interactive decision(s)," f" skipped {len(skipped)}. Manifest: {manifest_path}"
        )
        _report_skipped(skipped)
        return

    # ---- --auto ----------------------------------------------------------
    for entry in entries:
        entry.decision = entry.proposed_action
        entry.decision_source = "auto"
    sample_size = max(1, round(len(entries) * audit_rate)) if entries else 0
    if sample_size:
        stratified_sample(
            entries,
            charter.thresholds,
            sample_size,
            near_fraction=charter.calibration.near_fraction,
            uniform_fraction=charter.calibration.uniform_fraction,
        )
    header = ManifestRunHeader(
        charter_sha256=charter.fingerprint,
        charter_version=charter.version,
        mode="auto",
        novelty_backend=novelty_scorer.backend,
        counts=dict(Counter(e.decision for e in entries)),
        created_at=datetime.now(UTC).isoformat(),
    )
    ManifestWriter(manifest_path).write(header, entries)
    _run(_apply_all(entries, wiki_config, charter.version, acquired_by_uri))
    _checkpoint_if_sqlite(store, "ingest")
    _push_ingested_sources(root, config, sources, [e.source_uri for e in entries], no_push)
    audited = [e for e in entries if e.audit_sample]
    click.echo(
        f"Applied {len(entries)} auto decision(s), skipped {len(skipped)}."
        f" Audit sample: {len(audited)} flagged for human review"
        f" ({audit_rate:.0%} of batch). Manifest: {manifest_path}"
    )
    click.echo(
        "agreement_rate(): computable once the audit sample's `decision` "
        f"fields are filled in via a follow-up `--review` pass over {manifest_path}."
    )
    _report_skipped(skipped)


@wiki.command()
@click.option("--path", "path_", type=click.Path(file_okay=False, path_type=str), default=None)
@click.option("--dry-run", is_flag=True)
@click.option("--limit", type=click.IntRange(min=0), default=None)
@click.option("--charter", "charter_opt", default=None)
@click.option("--lightweight-model", "lightweight_model_opt", default=None)
@click.option("--model", "model_opt", default=None)
@click.option("--archive/--no-archive", default=True)
@click.option("--force", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.option("--watch", is_flag=True, help="Observe the inbox directory and ingest continuously until interrupted.")
def inbox(
    path_: str | None,
    dry_run: bool,
    limit: int | None,
    charter_opt: str | None,
    lightweight_model_opt: str | None,
    model_opt: str | None,
    archive: bool,
    force: bool,
    as_json: bool,
    watch: bool,
) -> None:
    """Ingest every safe document from the configured inbox directory.

    The processor, rather than the CLI, owns the whole-run write lock.
    """
    if watch and (limit is not None or dry_run):
        raise click.UsageError("--watch cannot be combined with --limit or --dry-run")

    from parrot.knowledge.wiki.charter import load_charter
    from parrot.knowledge.wiki.inbox.processor import InboxLockBusy, InboxProcessor
    from parrot.knowledge.wiki.project import validate_inbox_paths

    try:
        root, config = _resolve_project(path_)
        inbox_dir = config.inbox_path(root)
        if not inbox_dir.is_dir():
            raise click.UsageError(f"Inbox directory does not exist: {inbox_dir}")
        validate_inbox_paths(root, inbox_dir, config.archive_path(root), config.inbox_markdown_path(root))
        charter_path = _resolve_charter_path(root, charter_opt)
        charter = load_charter(charter_path)
    except WikiConfigError as exc:
        raise click.UsageError(str(exc)) from exc

    store = _open_store(root, config)
    sources = _open_sources(root, config, store=store)
    if as_json:
        with redirect_stdout(sys.stderr):
            runtime = _build_ingest_runtime(
                root,
                config,
                store,
                sources,
                charter,
                charter_path,
                lightweight_model_opt=lightweight_model_opt,
                model_opt=model_opt,
            )
    else:
        runtime = _build_ingest_runtime(
            root,
            config,
            store,
            sources,
            charter,
            charter_path,
            lightweight_model_opt=lightweight_model_opt,
            model_opt=model_opt,
        )
    if watch:
        from parrot.knowledge.wiki.inbox.watcher import InboxWatcher, WatcherUnavailable

        watcher = InboxWatcher(runtime, force=force, archive=archive)
        try:
            _run(watcher.run_forever())
        except WatcherUnavailable as exc:
            raise click.UsageError(str(exc)) from exc
        except KeyboardInterrupt:
            pass
        if as_json:
            click.echo(watcher.stats.model_dump_json())
        else:
            stats = watcher.stats
            click.echo(
                "Watcher: "
                f"events={stats.events_seen} runs={stats.runs_started} "
                f"documents={stats.documents_processed} lock_retries={stats.lock_busy_retries}"
            )
        return

    try:
        report = _run(InboxProcessor(runtime).run(dry_run=dry_run, limit=limit, force=force, archive=archive))
    except WikiConfigError as exc:
        raise click.UsageError(str(exc)) from exc
    except InboxLockBusy as exc:
        if not as_json:
            click.echo(str(exc), err=True)
        raise click.exceptions.Exit(3) from exc

    if as_json:
        click.echo(report.model_dump_json())
    else:
        counts = ", ".join(f"{status}={count}" for status, count in sorted(report.counts.items())) or "empty=0"
        click.echo(f"Inbox: {counts}")
    if report.failed:
        raise click.exceptions.Exit(1)


@wiki.command(name="ingest-jira")
@click.option(
    "--jql",
    default=None,
    help="JQL scope (default: JIRA_WIKI_JQL, or `project = <JIRA_DEFAULT_PROJECT>`).",
)
@click.option(
    "--project",
    "project_key",
    default=None,
    help="Shorthand for `project = <KEY>`.",
)
@click.option(
    "--since",
    default=None,
    help="Override the stored watermark (ISO-8601).",
)
@click.option(
    "--issues-dir",
    "issues_dir_opt",
    default=None,
    type=click.Path(file_okay=False),
    help="Output directory (default: JIRA_WIKI_ISSUES_DIR or ${PARROT_HOME}/wikis/issues).",
)
@click.option(
    "--build/--no-build",
    "do_build",
    default=True,
    show_default=True,
    help="Build the plane after emitting (FEAT-454, G10).",
)
@click.option(
    "--enrich",
    is_flag=True,
    help="Opt-in LLM summary for thin descriptions — not implemented in v1.",
)
@click.option(
    "--force",
    is_flag=True,
    help="Re-render every issue in scope, ignoring the stored watermark.",
)
@click.option(
    "--backfill",
    is_flag=True,
    help=(
        "One-shot full load of the scope. A preset: implies --force, raises "
        "the default concurrency, prints progress, and FAILS the run (leaving "
        "the watermark untouched) if the fetch came up short of Jira's own "
        "count for the scope."
    ),
)
@click.option(
    "--concurrency",
    "concurrency_opt",
    default=None,
    type=click.IntRange(1, 64),  # == jira_sync.MAX_SWEEP_CONCURRENCY
    help=(
        "Issues fetched concurrently (default: JIRA_WIKI_CONCURRENCY, else 8; "
        "16 under --backfill). 1 sweeps strictly sequentially."
    ),
)
@click.option(
    "--progress-every",
    "progress_every_opt",
    default=None,
    type=click.IntRange(0, 100000),
    help="Print a progress line every N issues (0 disables; default 100 under --backfill).",
)
@click.option(
    "--dry-run",
    "dry_run",
    is_flag=True,
    help="Report what would change; write nothing at all.",
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    help="Emit the SweepReport as JSON.",
)
@click.option("--quiet", "-q", is_flag=True, help="Only print the final summary line.")
@remote_cli.remote_aware(proxied=False)
def ingest_jira(
    jql: str | None,
    project_key: str | None,
    since: str | None,
    issues_dir_opt: str | None,
    do_build: bool,
    enrich: bool,
    force: bool,
    backfill: bool,
    concurrency_opt: int | None,
    progress_every_opt: int | None,
    dry_run: bool,
    as_json: bool,
    quiet: bool,
) -> None:
    """Extract Jira tickets into the `issues` markdown corpus and build it.

    Deterministic and zero-LLM by default (FEAT-454): every frontmatter
    field is a Jira field or a pure function of one, so two runs over
    unchanged tickets produce byte-identical documents and write nothing.

    Scope is JQL; each run fetches only issues updated since the last
    successful watermark, so a daily cron stays cheap. Content below the
    `<!-- jira-sync:end -->` marker in any document is preserved forever.
    Builds the plane by default so it can never silently lag the files
    (G10) — pass ``--no-build`` to emit documents only.

    Each issue costs two round trips (its share of a search page plus its
    own remote-links call), so the sweep resolves ``--concurrency`` issues
    at a time. For the initial load of a scope use ``--backfill``, which
    presets that for a one-shot run and refuses to record a watermark over
    a corpus that came up short.

    Register the corpus once as a namespace (see the runbook):

        wikitoolkit ns add issues --store <issues-dir>/.parrot/wiki --global
    """
    if enrich:
        raise click.ClickException("--enrich is not implemented in v1 (zero-LLM default path only).")
    if jql and project_key:
        raise click.UsageError("--jql and --project are mutually exclusive.")

    # Lazy imports: `wikitoolkit --help` must never pay for `jira`
    # (mirrors `build`'s vault_scan import at cli.py:1118-1121).
    from parrot.interfaces.jira import JiraAuthError, JiraDependencyError, JiraInterface
    from parrot.knowledge.wiki.jira_sync import (
        BACKFILL_SWEEP_CONCURRENCY,
        DEFAULT_SWEEP_CONCURRENCY,
        MAX_SWEEP_CONCURRENCY,
        resolve_issues_dir,
        sweep_jira_issues,
    )

    if jql:
        effective_jql = jql
    elif project_key:
        effective_jql = f"project = {project_key}"
    else:
        env_jql = _env_setting("JIRA_WIKI_JQL")
        if env_jql:
            effective_jql = env_jql
        else:
            default_project = _env_setting("JIRA_DEFAULT_PROJECT")
            if default_project:
                effective_jql = f"project = {default_project}"
            else:
                raise click.ClickException(
                    "No JQL scope resolved. Provide --jql, or --project, or "
                    "set JIRA_WIKI_JQL (or JIRA_DEFAULT_PROJECT) in the environment."
                )

    since_dt: datetime | None = None
    if since is not None:
        try:
            since_dt = datetime.fromisoformat(since)
        except ValueError as exc:
            raise click.ClickException(f"--since must be ISO-8601 (got {since!r}): {exc}") from exc

    issues_dir = resolve_issues_dir(issues_dir_opt or _env_setting("JIRA_WIKI_ISSUES_DIR"))

    # --backfill is a preset, not a separate code path: an explicit
    # --concurrency / --progress-every still wins over what it presets.
    env_concurrency = _env_setting("JIRA_WIKI_CONCURRENCY")
    if concurrency_opt is not None:
        concurrency = concurrency_opt
    elif env_concurrency:
        try:
            concurrency = int(env_concurrency)
        except ValueError as exc:
            raise click.ClickException(
                f"JIRA_WIKI_CONCURRENCY must be an integer (got {env_concurrency!r}): {exc}"
            ) from exc
        # The env var must clear the same bar as --concurrency: the sweep's
        # resident-task bound is `concurrency * 2`.
        if not 1 <= concurrency <= MAX_SWEEP_CONCURRENCY:
            raise click.ClickException(
                f"JIRA_WIKI_CONCURRENCY must be between 1 and {MAX_SWEEP_CONCURRENCY} (got {concurrency})."
            )
    elif backfill:
        concurrency = BACKFILL_SWEEP_CONCURRENCY
    else:
        concurrency = DEFAULT_SWEEP_CONCURRENCY

    if progress_every_opt is not None:
        progress_every = progress_every_opt
    elif backfill and not quiet and not as_json:
        progress_every = 100
    else:
        progress_every = 0

    def _progress(count: int) -> None:
        click.echo(f"  ... {count} issue(s) swept", err=True)

    interface = JiraInterface()

    try:
        report = _run(
            sweep_jira_issues(
                interface,
                issues_dir,
                jql=effective_jql,
                since=since_dt,
                force=force or backfill,
                dry_run=dry_run,
                concurrency=concurrency,
                enforce_scope_count=backfill,
                progress=_progress if progress_every else None,
                progress_every=progress_every,
            )
        )
    except JiraDependencyError as exc:
        raise click.ClickException(str(exc)) from exc
    except JiraAuthError as exc:
        raise click.ClickException(str(exc)) from exc

    namespace_name = _env_setting("JIRA_WIKI_NAMESPACE") or "issues"

    if do_build and not dry_run:
        # vault_mode=True EXPLICITLY: the issues dir has no .obsidian/, and
        # build's own auto-detect (cli.py:1124-1125) would pick repository
        # mode and scan the markdown as source code. no_git=True: the
        # corpus is not a git repo. no_export/no_graph default ON to keep
        # a cron cheap — an operator can run `build` by hand for the extras.
        build.callback(
            path_=str(issues_dir),
            name=namespace_name,
            backend=None,
            force=force or backfill,
            no_git=True,
            quiet=quiet,
            no_export=True,
            no_graph=True,
            graph_kinds="module,document,overview",
            vault_mode=True,
        )

    if as_json:
        click.echo(report.model_dump_json(indent=2))
    elif quiet:
        click.echo(
            f"Jira sweep: {report.fetched} fetched, {report.written} written, "
            f"{report.unchanged} unchanged, {report.orphaned} orphaned, "
            f"{len(report.errors)} error(s)."
        )
    else:
        click.echo(f"Jira sweep against {issues_dir}:")
        click.echo(f"  fetched:      {report.fetched}")
        click.echo(f"  written:      {report.written}")
        click.echo(f"  unchanged:    {report.unchanged}")
        click.echo(f"  orphaned:     {report.orphaned}")
        click.echo(f"  entity notes: {report.entity_notes}")
        if report.approx_scope_count is not None:
            click.echo(f"  scope size (Jira's approximate count): ~{report.approx_scope_count}")
        click.echo(f"  watermark advanced: {report.watermark_advanced}")
        for warning in report.warnings:
            click.echo(f"  WARNING: {warning}")
        if report.unresolved_link_keys:
            click.echo(
                f"  WARNING: {len(report.unresolved_link_keys)} relation(s) point "
                "outside the current JQL scope and were dropped as unresolved "
                "wikilinks — widen the JQL to include them: "
                f"{', '.join(report.unresolved_link_keys[:10])}"
                + ("..." if len(report.unresolved_link_keys) > 10 else "")
            )
        if report.errors:
            click.echo(f"  ERRORS: {len(report.errors)}")
            for err in report.errors:
                click.echo(f"    - {err}")

    if report.errors:
        raise SystemExit(1)


@wiki.command(name="claude-hook", hidden=True)
def claude_hook() -> None:
    """Claude Code PreToolUse hook runtime (reads stdin JSON).

    Configured by `parrot claude install` in .claude/settings.json;
    emits a non-blocking nudge toward `wikitoolkit query` before
    search-style tool calls. Always exits 0.
    """

    from parrot.knowledge.wiki.claude_code.hook import run_pre_tool_use_hook

    sys.exit(run_pre_tool_use_hook())


@wiki.command(name="glossary-hook", hidden=True)
@click.option("--host", type=click.Choice(["claude", "codex", "agy"]), required=True, help="Coding host.")
def glossary_hook(host: str) -> None:
    """Coding-host prompt hook runtime: inject glossary definitions (reads stdin JSON). Always exits 0."""
    from parrot.knowledge.wiki.glossary.hook import run_prompt_hook

    sys.exit(run_prompt_hook(host))


def main() -> None:
    """Console-script entry point for ``wikitoolkit``."""
    from parrot.knowledge.graphindex.protocols import ProviderNotAvailable

    try:
        wiki()
    except ProviderNotAvailable as exc:
        click.echo(str(exc), err=True)
        sys.exit(2)


if __name__ == "__main__":
    main()


# --------------------------------------------------------------------------
# Coding-agent integration commands (codex / claude / gemini)
# --------------------------------------------------------------------------


def _register_agent_command(name: str) -> None:
    """Create a ``wiki <agent> install|hook`` subcommand dynamically."""
    from parrot.knowledge.wiki import coding_agents

    @wiki.command(name)
    @click.option(
        "--path",
        type=click.Path(file_okay=False, path_type=Path),
        default=Path.cwd,
    )
    @click.argument("action", type=click.Choice(["install", "hook"]))
    def command(path: Path, action: str) -> None:
        """Install wiki integration or run its lifecycle hook."""
        if action == "hook":
            raise click.exceptions.Exit(coding_agents.hook(name))
        for item in coding_agents.install(name, path):
            click.echo(f"  ✓ {item}")


for _agent_name in ("codex", "claude", "gemini", "google"):
    _register_agent_command(_agent_name)
