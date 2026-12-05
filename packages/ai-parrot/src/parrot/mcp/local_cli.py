"""`parrot mcp-local` — serve an ``AbstractToolkit`` as a local stdio MCP server.

FEAT-485. Top-level lazy Click command registered in
``parrot.cli._lazy_commands["mcp-local"]``. The ``parrot mcp`` group is
owned by ai-parrot-server's ``parrot.mcp.cli`` module (merged PEP 420
namespace) — core cannot attach a subcommand to it, hence a sibling
top-level command instead (precedent: ``mcp-serve`` for agentd).

stdout is reserved for the JSON-RPC channel once the serve loop starts, so
all logging is redirected to stderr before the toolkit is resolved, and the
heavy imports (``toolkit_server`` -> toolkit classes) happen inside the
command function rather than at module import time.
"""

import asyncio
import contextlib
import logging
import os
import signal
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import click

if TYPE_CHECKING:
    from parrot.mcp.local_server import StdioMCPServer

logger = logging.getLogger(__name__)


async def _serve_with_shutdown(server: "StdioMCPServer") -> None:
    """Run `server.start()`, handling SIGTERM without hanging the process.

    `StdioMCPServer.start()` reads stdin via
    `loop.run_in_executor(None, sys.stdin.readline)`. Once that blocking
    read is in flight, its task cannot be cancelled — a
    `concurrent.futures.Future` refuses cancellation once it is already
    running — so a SIGTERM handler that merely cancels the running task
    (or relies on `asyncio.run()`'s own teardown, which joins the default
    executor) would hang the process for as long as the MCP host keeps
    stdin open (FEAT-580 M4). `loop.add_signal_handler` instead delivers
    the signal through the loop's self-pipe, which the loop can service
    even while that read is still pending, so this shutdown path never
    waits on it: on SIGTERM it restores the prior handler, drives the
    server's own bounded `stop()` (which releases any owned toolkit
    resources), and then forces the process to exit directly with
    `os._exit()` — which also reaps the still-blocked reader thread,
    covering the actual process exit path a graceful `asyncio.run()`
    teardown cannot.

    Args:
        server: The server whose `start()` should run, and whose `stop()`
            releases owned resources on shutdown.
    """
    loop = asyncio.get_running_loop()
    prior_handler = signal.getsignal(signal.SIGTERM)
    installed = False

    def _restore_handler() -> None:
        nonlocal installed
        if not installed:
            return
        installed = False
        with contextlib.suppress(NotImplementedError, RuntimeError):
            loop.remove_signal_handler(signal.SIGTERM)
        with contextlib.suppress(ValueError, OSError):
            signal.signal(signal.SIGTERM, prior_handler)

    async def _on_sigterm() -> None:
        # Restore first: whether or not the bounded stop() below succeeds,
        # a second SIGTERM must fall through to the platform's default
        # disposition rather than re-entering this handler.
        _restore_handler()
        try:
            await server.stop()
        except Exception:  # noqa: BLE001 -- best-effort; we exit regardless
            logger.exception("Error while shutting down mcp-local on SIGTERM")
        finally:
            # `os._exit(0)` is indistinguishable from a crash in the host's log.
            # One line separates "we were signalled" from "our stdin closed".
            logger.info("mcp-local received SIGTERM; exiting immediately")
            os._exit(0)

    def _sigterm_callback() -> None:
        asyncio.ensure_future(_on_sigterm())

    try:
        loop.add_signal_handler(signal.SIGTERM, _sigterm_callback)
        installed = True
    except NotImplementedError:
        # Event loops without POSIX signal support (e.g. Windows'
        # ProactorEventLoop) fall back to default SIGTERM handling.
        pass

    try:
        await server.start()
    finally:
        _restore_handler()


def _configure_stderr_logging() -> None:
    """Route root logging to stderr only, at WARNING — stdout is the JSON-RPC channel.

    navconfig configures logging once, when ``navconfig.logging`` is first imported: its ``dictConfig``
    resets the root logger to navconfig's own level (DEBUG whenever navconfig's ``DEBUG`` is true) and
    handlers. Left to the deferred ``parrot`` import in :func:`mcp_local`, that reset would run after
    this one and stream every DEBUG record to stderr and navconfig's log files (issue:54f11dcd290d).
    So navconfig's logging is loaded first and the root logger is reset after it. stdout is redirected
    meanwhile, because navconfig prints on import and binds its console handlers to ``sys.stdout``.
    """
    with contextlib.redirect_stdout(sys.stderr), contextlib.suppress(ImportError):
        import navconfig.logging  # noqa: F401  -- run navconfig's one-time dictConfig before the reset below
    root_logger = logging.getLogger()
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    root_logger.addHandler(handler)
    root_logger.setLevel(logging.WARNING)


#: Files that mark a project root for the walk in ``_project_root_for``: the host configs a portable entry is
#: written into (``.mcp.json``, ``.codex/config.toml``) and the git work tree marker.
_PROJECT_MARKERS: tuple[str, ...] = (".mcp.json", ".codex/config.toml", ".git")


def _project_root_for(cwd: Path, relative: Path) -> Path:
    """Return the ancestor of ``cwd`` that holds ``relative``, never walking past the nearest project marker.

    Claude Code finds a project ``.mcp.json`` by walking up from the directory it was launched in, but starts
    its stdio servers in that launch directory. So a portable entry's relative ``--config`` must be looked up
    the same way (FEAT-633 S3). The walk checks ``cwd`` and its ancestors and stops at the first one carrying a
    project marker (``_PROJECT_MARKERS``). Portable entries only live in those host configs, so the project
    that registered the server is always that boundary. A config further up (e.g. a dotfiles repo in ``$HOME``)
    is never used. ``cwd`` is returned unchanged when no ancestor up to the boundary holds ``relative``, when
    there is no boundary at all, or when ``relative`` climbs with ``..``.

    Args:
        cwd: The process working directory.
        relative: The relative toolkit config path to look for.

    Returns:
        The directory to treat as the project root.
    """
    if ".." in relative.parts:
        return cwd
    try:
        current = cwd.resolve()
        chain = (current, *current.parents)
        boundary = next((p for p in chain if any((p / m).exists() for m in _PROJECT_MARKERS)), None)
        if boundary is None:
            return cwd
        for candidate in chain[: chain.index(boundary) + 1]:
            if (candidate / relative).is_file():
                return candidate
    except OSError:
        return cwd
    return cwd


#: Default portable toolkit config, relative to the project root.
_DEFAULT_TOOLKIT_CONFIG = Path(".parrot") / "mcp-toolkits.yaml"


def _linked_worktree_config(root: Path, relative: Path) -> Path | None:
    """Return ``relative`` from the main checkout when ``root`` lies in a linked git worktree.

    ``parrot sdd launch worker`` starts Claude Code inside a feature worktree, so the stdio servers of the
    main checkout's portable ``.mcp.json`` start there too. ``_project_root_for`` stops at the worktree's own
    ``.git`` marker, but ``.parrot/mcp-toolkits.yaml`` is gitignored and lives only in the main checkout. A
    linked worktree's ``.git`` is a file (``gitdir: <common>/worktrees/<name>``) and that gitdir holds a
    ``commondir`` pointer, so the main work tree is the parent of the common git dir. No ``git`` subprocess is
    needed. The caller keeps ``root`` (the worktree) as the project root; only the config file is borrowed.

    Args:
        root: The resolved project root (the worktree, or a directory inside it).
        relative: The relative toolkit config path that was not found under ``root``.

    Returns:
        The main checkout's config file when it exists, else ``None``.
    """
    try:
        current = root.resolve()
        git_entry = next((p / ".git" for p in (current, *current.parents) if (p / ".git").exists()), None)
        if git_entry is None or not git_entry.is_file():
            return None
        text = git_entry.read_text(encoding="utf-8").strip()
        if not text.startswith("gitdir:"):
            return None
        gitdir = Path(text[len("gitdir:") :].strip())
        if not gitdir.is_absolute():
            gitdir = git_entry.parent / gitdir
        gitdir = gitdir.resolve()
        commondir_file = gitdir / "commondir"
        common = (
            (gitdir / commondir_file.read_text(encoding="utf-8").strip()).resolve()
            if commondir_file.is_file()
            else gitdir
        )
        candidate = common.parent / relative
        if candidate.is_file():
            return candidate
    except (OSError, ValueError):
        return None
    return None


def _resolve_root_and_config(cwd: Path, config_path: Path | None, pinned: str | None) -> tuple[Path, Path | None]:
    """Resolve the project root and the toolkit config file for ``parrot mcp-local``.

    ``$PARROT_PROJECT`` (``pinned``) wins outright. Otherwise a relative config is looked up with
    ``_project_root_for`` and, when the resulting root is a linked git worktree that lacks the file, borrowed
    from the main checkout via ``_linked_worktree_config`` — the root stays the worktree.

    Args:
        cwd: The process working directory.
        config_path: The ``--config`` value, or ``None`` for the default path.
        pinned: The ``PARROT_PROJECT`` environment value, or ``None``.

    Returns:
        ``(root, config_path)`` — ``config_path`` is ``None`` only when no explicit ``--config`` was given and
        no worktree fallback applied, so ``load_toolkits_config`` resolves its default under ``root``.
    """
    if pinned:
        root = Path(pinned)
        if config_path is not None and not config_path.is_absolute():
            config_path = root / config_path
        return root, config_path
    relative = config_path if config_path is not None else _DEFAULT_TOOLKIT_CONFIG
    if relative.is_absolute():
        return cwd, config_path
    root = _project_root_for(cwd, relative)
    if config_path is not None:
        config_path = root / config_path
    if not (root / relative).is_file():
        shared = _linked_worktree_config(root, relative)
        if shared is not None:
            config_path = shared
    return root, config_path


def _print_toolkit_list(root: Path, config_path: Path | None = None) -> None:
    """Print resolvable toolkit names, enabled state, and class path.

    Every name comes from a section declared in
    ``.parrot/mcp-toolkits.yaml`` — nothing resolves implicitly (FEAT-570).
    Deliberately does NOT import any toolkit class — only the config
    models (dotted-path strings) are loaded, keeping ``--list`` fast and
    side-effect free.

    Args:
        root: Project root to resolve ``.parrot/mcp-toolkits.yaml`` from.
        config_path: Optional explicit config file (``--config`` override).
    """
    from parrot.mcp.toolkit_config import load_toolkits_config

    cfg = load_toolkits_config(root, config_path=config_path)
    if not cfg.toolkits:
        click.echo("No toolkits resolvable.")
        return

    for name in sorted(cfg.toolkits):
        section = cfg.toolkits[name]
        state = "enabled" if section.enabled else "disabled"
        click.echo(f"{name}\t{state}\t{section.class_path}")


@click.command("mcp-local")
@click.argument("name", required=False, default=None)
@click.option(
    "--config",
    "config_path",
    default=None,
    type=click.Path(path_type=Path),
    help="Override .parrot/mcp-toolkits.yaml path.",
)
@click.option(
    "--include",
    "include",
    multiple=True,
    help="Whitelist a tool name for exposure (repeatable). Wins over --exclude.",
)
@click.option(
    "--exclude",
    "exclude",
    multiple=True,
    help="Blacklist a tool name from exposure (repeatable).",
)
@click.option(
    "--list",
    "list_toolkits",
    is_flag=True,
    default=False,
    help="List resolvable toolkit names (sections declared in .parrot/mcp-toolkits.yaml) and exit.",
)
@click.option(
    "--login-file",
    "login_file",
    default=None,
    type=click.Path(path_type=Path),
    envvar="PARROT_LOGIN_FILE",
    help="parrot login file to bind the Navigator principal (default ~/.parrot/login.json).",
)
def mcp_local(
    name: str | None,
    config_path: Path | None,
    include: tuple[str, ...],
    exclude: tuple[str, ...],
    list_toolkits: bool,
    login_file: Path | None,
) -> None:
    """Serve NAME as a local stdio MCP server.

    The project root is ``$PARROT_PROJECT`` when set, else the current working directory or its nearest
    ancestor (up to the nearest project marker) that holds the config — the MCP host (Claude Code,
    Codex, ...) starts this process in the directory it was launched from, which may be a subdirectory
    of the project, and ``.parrot/mcp-toolkits.yaml`` is resolved relative to the root. The process then
    changes into the root, as a baked entry's ``cwd`` would.

    \b
    Examples:
      parrot mcp-local memory
      parrot mcp-local scraping --include scrape_url --include list_plans
      parrot mcp-local --list
    """
    root, config_path = _resolve_root_and_config(Path.cwd(), config_path, os.environ.get("PARROT_PROJECT"))

    if list_toolkits:
        _print_toolkit_list(root, config_path)
        return

    if not name:
        click.echo("Error: NAME is required unless --list is given.", err=True)
        sys.exit(2)

    _configure_stderr_logging()

    # Heavy import (pulls in toolkit_config + eventually toolkit classes)
    # deferred to here so `parrot --help` / module import stay fast and
    # cannot pollute stdout.
    with contextlib.redirect_stdout(sys.stderr):
        try:
            from parrot.mcp.toolkit_server import create_toolkit_mcp_server
        finally:
            # Configuration imports can chdir to the installed application.
            # Project-local toolkit modules must still resolve from the host's cwd.
            os.chdir(root)

    overrides: dict[str, object] = {}
    if config_path is not None:
        overrides["config_path"] = config_path
    if include:
        overrides["include"] = list(include)
    if exclude:
        overrides["exclude"] = list(exclude)

    try:
        server = create_toolkit_mcp_server(name, root, login_file=login_file, **overrides)
    except (ValueError, ImportError) as exc:
        click.echo(f"Error: {exc}", err=True)
        # An unknown name (not a configured section) is the hard cut's only
        # migration aid — name the exact fix. An ImportError (the class path
        # resolves to a missing distribution) needs a different fix, so it
        # is left to its own message rather than advised to reinstall the
        # toolkit config, which cannot help it.
        if isinstance(exc, ValueError) and str(exc).startswith("Unknown toolkit name:"):
            click.echo(
                f"No toolkit named {name!r} is configured. Install it with: " f"parrot toolkits install {name}",
                err=True,
            )
        sys.exit(1)

    try:
        asyncio.run(_serve_with_shutdown(server))
    except KeyboardInterrupt:
        sys.exit(0)
