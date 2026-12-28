"""``parrot codex`` — install WikiToolkit as Codex infrastructure."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import click
from parrot.knowledge.wiki.codex.installer import (
    install_codex_integration,
    integration_status,
    uninstall_codex_integration,
)
from parrot.knowledge.wiki.project import WikiConfigError, load_effective_config
from parrot.launcher import InstallTargetError, install_root, require_primary_checkout, shared_state_root

path_option = click.option(
    "--path",
    "path_",
    default=None,
    help="Repo root (default: auto-detect).",
)


def _resolve_root(path: Optional[str], *, write: bool = True) -> Path:
    """Resolve the install target, rejecting implicit worktree writes before side effects."""
    explicit: Path | None = None
    if path:
        explicit = Path(path).resolve()
        if not explicit.is_dir():
            raise click.ClickException(f"Not a directory: {explicit}")
    try:
        resolved = install_root(Path.cwd(), explicit=explicit)
        if write:
            require_primary_checkout(resolved)
    except InstallTargetError as exc:
        raise click.ClickException(str(exc)) from exc
    return resolved.root


@click.group(name="codex")
def codex() -> None:
    """Codex integration for the repository LLM Wiki and Bookstore."""


@codex.command()
@path_option
@click.option(
    "--gitignore/--no-gitignore",
    default=True,
    show_default=True,
    help="Add .parrot/ to .gitignore.",
)
@click.option(
    "--build/--no-build",
    "build_now",
    default=True,
    show_default=True,
    help="Build the wiki plane now if it does not exist yet.",
)
@click.option(
    "--bookstore/--no-bookstore",
    default=True,
    show_default=True,
    help="Install Bookstore MCP and skill when an indexed library exists (no indexing).",
)
@click.option(
    "--tool-guards/--no-tool-guards",
    default=False,
    show_default=True,
    help="Install the opt-in PreToolUse read guard (FEAT-543) that denies unbounded reads of large files.",
)
@click.option(
    "--remote",
    "use_remote",
    is_flag=True,
    help=(
        "Register wikitoolkit as a native HTTP MCP (url + bearer_token_env_var). "
        "NOTE: Codex cannot send X-Wiki-Actor; the stdio pass-through is recommended."
    ),
)
@click.option(
    "--remote-url", default=None, help="Remote wiki mount URL (default: `remote.url` from .parrot/wiki.json)."
)
@click.option(
    "--token-env",
    default=None,
    help="Env var holding the bearer token (default: `remote.token_env` or WIKITOOLKIT_TOKEN).",
)
@click.option(
    "--portable/--no-portable",
    default=None,
    help="Emit bare launcher commands with no absolute paths (committable .codex/config.toml). "
    "Default: keep the current form; a fresh install follows the managed launcher.",
)
def install(
    path_: Optional[str],
    gitignore: bool,
    build_now: bool,
    bookstore: bool,
    tool_guards: bool,
    use_remote: bool,
    remote_url: Optional[str],
    token_env: Optional[str],
    portable: Optional[bool],
) -> None:
    """Install WikiToolkit and Bookstore MCP servers and skills for Codex.

    Refresh unavailable sdd-coder Codex models using newer versions of the same
    family listed by `codex debug models`. Existing available models stay pinned.
    """
    root = _resolve_root(path_)
    try:
        state_root = shared_state_root(root)
        config = load_effective_config(state_root).config
        remote = None
        if use_remote:
            from parrot.knowledge.wiki.project import WikiRemoteConfig

            if remote_url:
                remote = WikiRemoteConfig(url=remote_url, token_env=token_env or "WIKITOOLKIT_TOKEN")
            elif config.remote is not None:
                remote = (
                    config.remote if token_env is None else config.remote.model_copy(update={"token_env": token_env})
                )
            else:
                raise click.ClickException("--remote needs --remote-url or a `remote` block in .parrot/wiki.json")
        actions = install_codex_integration(
            root, config, gitignore=gitignore, bookstore=bookstore, remote=remote, portable=portable
        )
    except (RuntimeError, WikiConfigError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc

    for action in actions:
        if action.startswith("warning:"):
            click.secho(f"  {action}", fg="yellow", err=True)
        else:
            click.echo(f"  ✓ {action}")

    if tool_guards:
        # Lazy import: core must not hard-depend on ai-parrot-tools.
        try:
            from parrot_tools.tool_optimizations.installation import install_guards
        except ImportError as exc:  # pragma: no cover - exercised via monkeypatch
            raise click.ClickException("tool guards require ai-parrot-tools: uv pip install ai-parrot-tools") from exc
        try:
            for action in install_guards(root, "codex"):
                click.echo(f"  ✓ {action}")
        except RuntimeError as exc:
            raise click.ClickException(str(exc)) from exc

    if build_now and not config.is_built(state_root):
        click.echo("Building the wiki plane (first run)...")
        from parrot.knowledge.wiki.cli import build as wiki_build

        context = click.Context(wiki_build)
        context.invoke(wiki_build, path_=str(state_root), quiet=True)

    click.secho(
        "Codex integration installed. Restart Codex in this trusted repository "
        "to load its MCP servers, skills, and permission rules.",
        fg="green",
    )


@codex.command()
@path_option
def uninstall(path_: Optional[str]) -> None:
    """Remove the Codex integration while retaining the wiki plane."""
    root = _resolve_root(path_)
    try:
        actions = uninstall_codex_integration(root)
    except RuntimeError as exc:
        raise click.ClickException(str(exc)) from exc
    for action in actions:
        click.echo(f"  ✓ {action}")

    try:
        from parrot_tools.tool_optimizations.installation import uninstall_guards
    except ImportError:
        pass
    else:
        try:
            for action in uninstall_guards(root, "codex"):
                click.echo(f"  ✓ {action}")
        except RuntimeError as exc:
            raise click.ClickException(str(exc)) from exc


@codex.command()
@path_option
@click.option("--json", "as_json", is_flag=True, help="Emit raw JSON.")
def status(path_: Optional[str], as_json: bool) -> None:
    """Show which Codex integration pieces are installed."""
    root = _resolve_root(path_, write=False)
    try:
        info = integration_status(root)
    except (RuntimeError, WikiConfigError) as exc:
        raise click.ClickException(str(exc)) from exc

    try:
        from parrot_tools.tool_optimizations.installation import guard_status
    except ImportError:
        pass
    else:
        info["tool_guards"] = guard_status(root, "codex")
    if as_json:
        click.echo(json.dumps(info, indent=2))
        return
    click.echo(f"Repository: {info['root']}")
    labels = {
        "config": ".parrot/wiki.json config",
        "wiki_built": "wiki plane built",
        "agents_md_section": "AGENTS.md wiki section",
        "skill": "parrot-wiki Codex skill",
        "mcp": "wikitoolkit MCP with automatic approval",
        "permissions": "wikitoolkit command permissions",
        "bookstore_mcp": "bookstore PageIndex MCP",
        "bookstore_skill": "bookstore research skill",
    }
    for key, label in labels.items():
        mark = "✓" if info.get(key) else "✗"
        click.echo(f"  {mark} {label}")
