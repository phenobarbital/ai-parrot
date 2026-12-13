"""`parrot sdd launch worker|brief|fix` — the three interactive entry points of an SDD cycle (FEAT-633, C30 item 5)."""

from __future__ import annotations

import json
import os
from typing import Any, Callable, TypeVar

import click

_PASSTHROUGH = {"ignore_unknown_options": True, "allow_interspersed_args": False}
F = TypeVar("F", bound=Callable[..., Any])


def _host_option() -> Callable[[F], F]:
    """Add the ``--host claude|google`` option used by SDD launch commands."""
    return click.option(
        "--host",
        type=click.Choice(["claude", "google"]),
        default="claude",
        envvar="PARROT_SDD_HOST",
        show_envvar=True,
        help="Agent CLI to launch: Claude Code or Google Antigravity (agy).",
    )


@click.group(name="launch")
def launch() -> None:
    """Start an SDD cycle interactively: a sandboxed feature worker, a brief, or a ledger fix session."""


@launch.command("worker", context_settings={"ignore_unknown_options": True})
@click.argument("feature")
@click.option("--tmux", "use_tmux", is_flag=True, default=False)
@click.option("--detach", is_flag=True, default=False)
@click.option("--sandbox", type=click.Choice(["required", "preferred", "off", "legacy"]), default=None)
@click.option("--sandbox-allow-domain", "allowed_domains", multiple=True, metavar="HOST")
@click.option("--no-upstream", is_flag=True, default=False)
@click.option("--no-gh-token", is_flag=True, default=False, help="Do not resolve GH_TOKEN from the host's gh.")
@_host_option()
@click.option(
    "--env",
    "env_assignments",
    multiple=True,
    metavar="NAME[=VALUE]",
    help="Set a variable in the worker's environment; a bare NAME forwards its current value. Repeatable.",
)
@click.argument("claude_args", nargs=-1, type=click.UNPROCESSED)
@click.pass_context
def worker(
    ctx: click.Context,
    feature: str,
    use_tmux: bool,
    detach: bool,
    sandbox: str | None,
    allowed_domains: tuple[str, ...],
    no_upstream: bool,
    no_gh_token: bool,
    host: str,
    env_assignments: tuple[str, ...],
    claude_args: tuple[str, ...],
) -> None:
    """Prepare FEATURE and launch its sdd-worker console."""
    if detach and not use_tmux:
        raise click.UsageError("--detach requires --tmux")
    # Snapshot BEFORE importing parrot.flows: that import lets navconfig load the project's settings
    # .env (API keys and other secrets) into os.environ, and none of it may reach the worker.
    base_env = dict(os.environ)
    from parrot.flows.dev_loop import feature_launcher  # noqa: PLC0415

    try:
        extra_env = feature_launcher.parse_env_assignments(env_assignments, base_env) if env_assignments else {}
        code = feature_launcher.launch(
            feature,
            tmux=use_tmux,
            detach=detach,
            sandbox=sandbox,
            allowed_domains=allowed_domains,
            no_upstream=no_upstream,
            claude_args=claude_args,
            base_env=base_env,
            gh_token=not no_gh_token,
            host=host,
            extra_env=extra_env,
        )
    except feature_launcher.LaunchError as exc:
        click.echo(f"launch-worker: {exc}", err=True)
        ctx.exit(exc.exit_code)
    ctx.exit(code)


def _session(ctx: click.Context, prompt_words: list[str], host: str = "claude") -> None:
    """Exec an interactive Claude session in the primary checkout with the slash command as first prompt."""
    base_env = dict(os.environ)  # snapshot BEFORE importing parrot.flows (navconfig loads .env secrets on import)
    from parrot.flows.dev_loop import feature_launcher  # noqa: PLC0415

    try:
        cwd = feature_launcher.resolve_primary_checkout(feature_launcher._invocation_dir())
    except feature_launcher.LaunchError as exc:
        click.echo(f"launch: {exc}", err=True)
        ctx.exit(exc.exit_code)
    ctx.exit(feature_launcher.launch_session(" ".join(prompt_words), cwd=cwd, base_env=base_env, host=host))


@launch.command("brief", context_settings=_PASSTHROUGH, add_help_option=False)
@_host_option()
@click.argument("source")
@click.argument("rest", nargs=-1, type=click.UNPROCESSED)
@click.pass_context
def brief(ctx: click.Context, host: str, source: str, rest: tuple[str, ...]) -> None:
    """Open a Claude session running `/sdd-brief SOURCE [flags...]` in the primary checkout."""
    _session(ctx, ["/sdd-brief", source, *rest], host=host)


@launch.command("fix", context_settings=_PASSTHROUGH, add_help_option=False)
@_host_option()
@click.argument("rest", nargs=-1, type=click.UNPROCESSED)
@click.pass_context
def fix(ctx: click.Context, host: str, rest: tuple[str, ...]) -> None:
    """Open a Claude session running `/sdd-fix [issue-id | --top N ...]` in the primary checkout."""
    _session(ctx, ["/sdd-fix", *rest], host=host)


@launch.command("workers")
@click.option("--json", "as_json", is_flag=True, default=False, help="Print the result as JSON.")
@click.pass_context
def workers(ctx: click.Context, as_json: bool) -> None:
    """Print this repository's live workers and the remaining /sdd-fix capacity (read-only)."""
    from parrot.flows.dev_loop import feature_launcher  # noqa: PLC0415
    from parrot.sdd.config import SddConfigError, load_sdd_config  # noqa: PLC0415

    try:
        primary = feature_launcher.resolve_primary_checkout(feature_launcher._invocation_dir())
        cap = load_sdd_config(primary).fix_max_workers
    except feature_launcher.LaunchError as exc:
        click.echo(f"launch: {exc}", err=True)
        ctx.exit(exc.exit_code)
    except SddConfigError as exc:
        click.echo(f"launch: {exc}", err=True)
        ctx.exit(2)

    live = feature_launcher.live_worker_sessions(primary)
    payload = {"live": live, "cap": cap, "available": max(cap - len(live), 0)}
    if as_json:
        click.echo(json.dumps(payload))
        return
    for name in live:
        click.echo(name)
    click.echo(f"{payload['available']}/{cap} worker slot(s) free")
