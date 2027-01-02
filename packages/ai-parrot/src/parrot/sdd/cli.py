"""``parrot sdd`` — install the SDD flow (commands, agents, rules, templates) into a repository,
and expose its packaged helpers as ``parrot sdd <noun> <verb>`` (C30) inside the venv the launcher resolved."""

from __future__ import annotations

import importlib
import json
from typing import Any
from pathlib import Path

import click

from parrot.launcher import InstallTargetError, install_root, require_primary_checkout
from parrot.sdd.installer import (
    SUPPORTED_HOSTS,
    install_sdd_integration,
    remove_stale_sdd_files,
    sdd_status,
    uninstall_sdd_integration,
)

_HELPER_PACKAGE = "parrot.sdd.scripts"
_dry_run_option = click.option("--dry-run", is_flag=True, help="Print the plan and change nothing.")
_keep_edits_option = click.option(
    "--keep-edits",
    is_flag=True,
    help=(
        "Leave SDD files that were edited since parrot wrote them, or that parrot did not record, untouched "
        "(default: replace/remove them — they are parrot-owned assets)."
    ),
)

_path_option = click.option(
    "--path",
    "path_",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="Target repository root (default: current directory).",
)
_host_option = click.option(
    "--host",
    "hosts",
    type=click.Choice(SUPPORTED_HOSTS),
    multiple=True,
    help="Assistant host(s) to install for; repeatable (default: claude).",
)


def _root(path_: Path | None, *, write: bool = True) -> Path:
    """Resolve an install target and reject implicit linked-worktree writes."""
    candidate = path_ or Path.cwd()
    if not candidate.is_dir():
        raise click.ClickException(f"Not a directory: {candidate.resolve()}")
    resolved = install_root(Path.cwd(), explicit=path_)
    try:
        return (require_primary_checkout(resolved) if write else resolved).root
    except InstallTargetError as exc:
        raise click.ClickException(str(exc)) from exc


def _echo_actions(actions: list[str]) -> None:
    for action in actions:
        if action.startswith(("warning:", "note:")):
            click.echo(f"  ! {action}", err=True)
        elif action.startswith("plan:"):
            click.echo(f"  · {action}")
        else:
            click.echo(f"  ✓ {action}")


@click.group(name="sdd")
def sdd() -> None:
    """Spec-Driven Development flow: install / uninstall / status, <noun> <verb>."""


@sdd.command()
@_path_option
@_host_option
@_keep_edits_option
@click.option("--regenerate-conventions", is_flag=True, help="Replace safe edited rules with a valid non-empty render.")
@click.option("--force", is_flag=True, hidden=True, help="Deprecated no-op: overwriting is now the default.")
@click.option(
    "--portable/--no-portable",
    "portable",
    default=None,
    help=("Bare launcher commands or baked paths; default keeps each host's form then follows the launcher."),
)
@click.option("--base-branch", "base_branch", default=None, help="SDD base branch to seed and prepare (default: dev).")
@click.option("--push-base", is_flag=True, help="Also `git push -u origin <base-branch>` when origin lacks it.")
@click.option(
    "--hotfix-base",
    "hotfix_base",
    default=None,
    help="Hotfix branch to seed (default: main); required with --base-branch main.",
)
@click.option(
    "--no-dangerous-guard",
    is_flag=True,
    help="Do not register the PreToolUse dangerous-actions guard in .claude/settings.json.",
)
@click.option(
    "--no-sdd-coder",
    is_flag=True,
    help="Do not register the sdd-coder and bounded-source MCP toolkits.",
)
@click.option(
    "--no-agy-permissions",
    is_flag=True,
    help="Do not register the Antigravity (agy) permission hook and rules for the google host.",
)
@click.option(
    "--fix-deny-rules/--no-fix-deny-rules",
    "fix_deny_rules",
    default=None,
    help=(
        "Narrow Read(...) deny rules in .claude/settings*.json that hide tracked files or installed modules "
        "(default: ask on a terminal, only warn otherwise)."
    ),
)
@_dry_run_option
def install(
    path_: Path | None,
    hosts: tuple[str, ...],
    keep_edits: bool,
    regenerate_conventions: bool,
    force: bool,
    portable: bool | None,
    base_branch: str | None,
    push_base: bool,
    hotfix_base: str | None,
    no_dangerous_guard: bool,
    no_sdd_coder: bool,
    no_agy_permissions: bool,
    fix_deny_rules: bool | None,
    dry_run: bool,
) -> None:
    """Deploy the packaged SDD assets into the repository, replacing older or edited copies (seeds are kept)."""
    if force and keep_edits:
        raise click.UsageError("--force and --keep-edits are mutually exclusive")
    root = _root(path_, write=True)
    try:
        _echo_actions(
            install_sdd_integration(
                root,
                hosts or ("claude",),
                keep_edits=keep_edits,
                regenerate_conventions=regenerate_conventions,
                dry_run=dry_run,
                portable=portable,
                base_branch=base_branch,
                push_base=push_base,
                hotfix_base=hotfix_base,
                dangerous_guard=not no_dangerous_guard,
                sdd_coder=not no_sdd_coder,
                agy_permissions=not no_agy_permissions,
            )
        )
    except (ValueError, RuntimeError) as exc:
        raise click.ClickException(str(exc)) from exc
    if "claude" in (hosts or ("claude",)):
        _review_deny_rules(root, fix=fix_deny_rules, dry_run=dry_run)


def _review_deny_rules(root: Path, *, fix: bool | None, dry_run: bool) -> None:
    """Warn about Read(...) deny rules that hide code from a sandboxed session; narrow them only on consent.

    Args:
        root: Repository root.
        fix: True narrows without asking, False only warns, None asks when stdin is a terminal.
        dry_run: Never write; report what would be narrowed.
    """
    from parrot.sdd.deny_rules import narrow_deny_rules, scan_deny_rules

    try:
        findings = scan_deny_rules(root)
    except (OSError, ValueError) as exc:
        click.echo(f"  ! warning: could not scan Claude Code deny rules: {exc}", err=True)
        return
    if not findings:
        return
    for finding in findings:
        click.echo(f"  ! warning: {finding.describe()} — {finding.remedy()}", err=True)
    fixable = [f for f in findings if f.replacement and f.settings.is_relative_to(root)]
    if not fixable or fix is False:
        return
    if dry_run:
        for finding in fixable:
            click.echo(f"  · plan: narrow {finding.rule} in {finding.settings.relative_to(root).as_posix()}")
        return
    if fix is None:
        interactive = click.get_text_stream("stdin").isatty()
        if not interactive or not click.confirm(
            f"Narrow {len(fixable)} deny rule(s) as shown above? This relaxes a read restriction", default=False
        ):
            click.echo("  ! note: deny rules left unchanged (re-run with --fix-deny-rules to narrow them)", err=True)
            return
    try:
        _echo_actions(narrow_deny_rules(root, fixable))
    except OSError as exc:
        raise click.ClickException(f"could not rewrite the deny rules: {exc}") from exc


@sdd.command()
@_path_option
@_host_option
@_keep_edits_option
@_dry_run_option
@click.option(
    "--stalled",
    "--stale",
    "stalled",
    is_flag=True,
    help=(
        "Remove only stale SDD files (hand-copied, retired or no longer shipped) and stale MCP toolkit entries for "
        "the selected hosts (default: claude, like a plain uninstall; repeat --host for codex/google); current "
        "assets are kept."
    ),
)
@click.option(
    "--keep",
    "keep",
    multiple=True,
    metavar="GLOB",
    help="With --stalled: never remove paths matching GLOB (repeatable); MCP entries match as <file>#<key>.",
)
def uninstall(
    path_: Path | None,
    hosts: tuple[str, ...],
    keep_edits: bool,
    dry_run: bool,
    stalled: bool,
    keep: tuple[str, ...],
) -> None:
    """Remove the SDD files (commands, agents, rules, templates); seeds and state are kept.

    With --stalled, remove only stale files and stale MCP entries instead.
    """
    if stalled and keep_edits:
        raise click.UsageError("--stalled cannot be combined with --keep-edits")
    if keep and not stalled:
        raise click.UsageError("--keep requires --stalled")
    root = _root(path_, write=True)
    if stalled:
        selected = hosts or ("claude",)
        refused: str | None = None
        try:
            _echo_actions(remove_stale_sdd_files(root, selected, keep=keep, dry_run=dry_run))
        except RuntimeError as exc:
            refused = str(exc)
            click.echo(f"  ! {exc}", err=True)
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
        from parrot.mcp.toolkit_stale import remove_stale_mcp_entries

        try:
            _echo_actions(remove_stale_mcp_entries(root, selected, keep=keep, dry_run=dry_run))
        except (ValueError, RuntimeError, OSError) as exc:
            raise click.ClickException(str(exc)) from exc
        if refused is not None:
            raise click.ClickException(refused)
        return
    try:
        _echo_actions(uninstall_sdd_integration(root, hosts or ("claude",), keep_edits=keep_edits, dry_run=dry_run))
    except (ValueError, RuntimeError) as exc:
        raise click.ClickException(str(exc)) from exc


@sdd.command()
@_path_option
@click.option("--json", "as_json", is_flag=True, help="Machine-readable output.")
def status(path_: Path | None, as_json: bool) -> None:
    """Show each SDD asset as current, outdated, edited, foreign or missing per host, plus seeds and state."""
    report = sdd_status(_root(path_, write=False))
    if as_json:
        click.echo(json.dumps(report, indent=2))
        return
    for host, states in report["hosts"].items():
        counts = ", ".join(
            f"{len(states[name])} {name}" for name in ("current", "outdated", "edited", "foreign", "missing")
        )
        click.echo(f"{host}: {counts}")
        for name in ("outdated", "edited", "foreign"):
            for target in states[name]:
                click.echo(f"  {name}: {target}")
    for target, state in report["seeds"].items():
        click.echo(f"seed {target}: {state}")
    for flag in ("config", "gitignore", "id_ledger", "gitattributes", "ledger_hooks"):
        click.echo(f"{flag}: {'yes' if report[flag] else 'no'}")
    guard = report["guard_hook"]
    if guard["form"] is not None:
        click.echo(f"guard hook: {guard['form']} ({'resolvable' if guard['resolvable'] else 'NOT resolvable'})")
    click.echo(f"stale: {len(report['stale'])}")
    for entry in report["stale"]:
        click.echo(f"  stale: {entry['path']} ({entry['reason']})")
    click.echo(f"stale mcp: {len(report['stale_mcp'])}")
    for entry in report["stale_mcp"]:
        click.echo(f"  stale mcp: {entry['file']}#{entry['key']} ({entry['reason']})")
    click.echo(f"receipt version: {report['receipt_version'] or 'none'}")


#: C30 item 1 — normative command ↔ module map: noun → verb → (module, argv prefix, one-line help).
VERBS: dict[str, dict[str, tuple[str, tuple[str, ...], str]]] = {
    "worktree": {
        "ensure": ("ensure_worktree", (), "Create or reuse the feature/hotfix worktree (idempotent)."),
        "root": ("worktree_root", (), "Print the resolved worktree root."),
        "status": ("worktree_status", (), "Discover SDD worktrees and report task state and health."),
        "guard": ("worktree_environment", (), "Serve the PreToolUse shared-environment guard (--hook)."),
        "baseline": (
            "worktree_baseline",
            (),
            "Create/remove a runnable baseline checkout of a base ref, compiled .so files included.",
        ),
        "list": ("remove_worktree", ("list",), "List worktrees and orphan dirs: dirty, unpushed, PR, live processes."),
        "sync-base": (
            "worktree_sync",
            (),
            "Bring origin/<base_branch> (or chosen commits) into a worktree; never pushes.",
        ),
        "push-protection": (
            "worktree_push_protection",
            (),
            "Enable/disable/inspect the host-provisioned no_push guard sandboxed sync-base needs.",
        ),
        "remove": (
            "remove_worktree",
            ("remove",),
            "Remove a worktree safely (refuses a live sdd-worker, dirty, unpushed).",
        ),
    },
    "task": {
        "close": ("close_task", (), "Close a task: move it to completed/ and stamp the per-spec index."),
        "started": ("task_started", (), "Record a best-effort task.started ledger event."),
        "finalize": ("finalize_task", (), "Finalize a task from its evidence file."),
        "heal": ("heal_orphans", (), "Re-attach orphaned task files to their per-spec index."),
        "graph": ("check_task_graph", (), "Validate a per-spec index task graph."),
        "complexity": ("task_complexity", (), "Report the strong-seat share of a planned feature."),
        "state": ("check_task_state", (), "Read-only backstop for stalled task files."),
        "review": ("review_checkpoint", (), "Review: prepare | validate | record."),
    },
    "experience": {
        "init": ("experience_cli", ("init",), "Initialize the experience plane."),
        "brief": ("experience_cli", ("brief",), "Show known pitfalls."),
        "record": ("experience_cli", ("record",), "Record a candidate lesson."),
        "list": ("experience_cli", ("list",), "List experience lessons."),
        "show": ("experience_cli", ("show",), "Show one lesson."),
        "retire": ("experience_cli", ("retire",), "Retire one lesson."),
        "sync": ("experience_cli", ("sync",), "Sync global experience events."),
        "export": ("experience_cli", ("export",), "Export shared lesson definitions."),
        "rebuild": ("experience_cli", ("rebuild",), "Rebuild experience indexes."),
        "hook": ("experience_hook", (), "Handle a host hook event."),
    },
    "ids": {
        "reserve": ("reserve_ids", (), "Reserve TASK/FEAT ids on the git-native ledger."),
        "check": ("check_id_collisions", (), "Scan for TASK/FEAT id collisions."),
        "ledger": ("id_ledger", (), "Inspect or bootstrap the TASK/FEAT id counter."),
    },
    "spec": {
        **{
            v: ("spec_tools", (v,), f"spec_tools {v}")
            for v in (
                "init-run",
                "render-brief",
                "stamp-run",
                "validate-suggestions",
                "check-path",
                "commit-intake",
                "existing-feature-id",
            )
        },
        "prune-intake": ("prune_intake", (), "Prune stale /sdd-spec intake staging."),
        "consequences": ("check_spec_consequences", (), "Decision-audit gate for a spec (FEAT-784)."),
        "ladder": ("check_spec_ladder", (), "Check a spec's Necessity Ladder (FEAT-909)."),
        "criteria": ("check_spec_criteria", (), "Validate numbered acceptance criteria in a spec."),
    },
    "converge": {
        "check": ("converge", ("check",), "Report evidence for each acceptance criterion."),
        "apply": ("converge", ("apply",), "Apply a current blocked acceptance plan on the host."),
    },
    "brief": {v: ("brief_meta", (v,), f"brief_meta {v}") for v in ("plan", "write-index")},
    "docs": {
        **{v: ("sdd_meta", (v,), f"Document flow metadata: {v}") for v in ("parse", "taxonomy", "resolve-flow")},
        "list": ("doc_taxonomy", (), "List SDD docs by projects/tags frontmatter."),
        "backfill": ("backfill_taxonomy", (), "Infer projects frontmatter for existing SDD docs."),
        "migrate-index": ("migrate_index", (), "One-shot monolith → per-spec index migration."),
    },
    "tests": {
        "select": ("select_tests", (), "Select the tests a task/feature must run."),
        "report": ("test_report", (), "Test report: render | decide-rerun."),
        "contract": ("cache_test_contract", (), "Cache a spec's Validation Contract into its index."),
        "e2e-closeout": ("check_e2e_closeout", (), "E2E evidence gate for the closeout surfaces."),
    },
    "closeout": {
        "run": ("run_closeout_hooks", (), "Dispatch /sdd-done closeout hooks."),
        "context": ("hook_context", (), "Write the /sdd-done closeout hook context JSON."),
        "check-secrets": ("check_secret_leaks", (), "Block a push that would publish a value from env/."),
        "check-privacy": ("check_sdd_privacy", (), "Check private paths and sensitive SDD additions."),
        "resolve-issues": ("close_resolved_issues", (), "Close the ledger issues a finished feature fixed."),
        "prune-branches": ("prune_branches", (), "Clean up delivered local coder branches for one feature."),
    },
    "techwiki": {
        "api": ("techwiki_api", (), "Generate the markdown API reference for the configured packages."),
        "bundle": ("techwiki_bundle", (), "Assemble the publishable GitHub-wiki bundle (authored + API + ADRs)."),
        "check": ("techwiki_check", (), "Report a spec's declared documentation pages (never blocking)."),
        "sidebar": ("techwiki_bundle", ("--sidebar-only",), "Render Home.md and _Sidebar.md only."),
    },
    "jira": {
        "prepare": ("jira_auto", ("prepare",), "Write the Jira publication intent of a new spec or brief."),
        "dispatch": ("jira_auto", ("dispatch",), "Publish or retry the pending Jira intents of a pushed ref."),
        "reconcile": ("jira_auto", ("reconcile",), "Settle one uncertain Jira claim after checking Jira."),
    },
    "procedure": {
        v: ("procedure", (v,), f"Procedure graph: {v}") for v in ("build", "list", "show", "next", "check", "brief")
    },
    "hooks": {
        "install": ("install_hooks", (), "Install the SDD git hooks."),
        "dangerous-actions": ("dangerous_actions", (), "Serve the PreToolUse dangerous-actions guard (--hook)."),
        "coder-gate": (
            "coder_fallback_gate",
            ("gate",),
            "Serve the PreToolUse parrot-sdd-coder fallback gate (--hook).",
        ),
        "coder-mark": (
            "coder_fallback_gate",
            ("mark",),
            "Record the parrot-sdd-coder engine outcome for the fallback gate (PostToolUse --hook).",
        ),
        "agy-permissions": (
            "agy_permissions",
            (),
            "Serve the Antigravity (agy) PreToolUse permission policy (--hook).",
        ),
    },
    "lint": {
        "check": ("lint_scope", ("check",), "Report diff-scoped lint without writes."),
        "apply": ("lint_scope", ("apply",), "Apply and commit only verified owned lint edits."),
    },
    "supervision": {
        "arm": ("supervision", ("arm",), "Arm the worker supervisor: suspend the host once every worker is quiet."),
        "status": ("supervision", ("status",), "Show whether the supervisor is armed and each worker's activity."),
        "cancel": ("supervision", ("cancel",), "Disarm the worker supervisor."),
        "watch": ("supervision", ("watch",), "Run the internal watcher for an owned arm launch."),
    },
    "coder": {
        "preflight": (
            "coder_preflight",
            (),
            "Verify parrot-sdd-coder answers an MCP handshake (initialize + tools/list).",
        ),
    },
}
#: Packaged modules with a main() that are deliberately NOT mounted (C22: /sdd-insight does not ship).
# `native_claude_sandbox.main()` serves the `launch-worker` script entry; its CLI is `parrot sdd launch worker`.
# `shell_prefix.main()` is the host-configured shell prefix and replaces the current process.
# `worker_notification.main()` is invoked as a host lifecycle hook, not as an operator-facing SDD command.
# `codex_review.main()` is the private helper embedded by native_claude_sandbox.
_UNMOUNTED: frozenset[str] = frozenset({"native_claude_sandbox", "shell_prefix", "worker_notification", "codex_review"})
_PASSTHROUGH = {"ignore_unknown_options": True, "allow_interspersed_args": False}


def mounted_modules() -> set[str]:
    """Return every ``parrot.sdd.scripts`` module reachable through a verb."""
    return {module for verbs in VERBS.values() for module, _, _ in verbs.values()}


def _mount(noun: click.Group, verb: str, module: str, prefix: tuple[str, ...], help_: str) -> None:
    """Mount ``noun verb [args…]`` → ``parrot.sdd.scripts.<module>.main([*prefix, *args])`` (C30 item 2)."""

    @noun.command(name=verb, help=help_, add_help_option=False, context_settings=_PASSTHROUGH)
    @click.argument("args", nargs=-1, type=click.UNPROCESSED)
    def _verb(args: tuple[str, ...]) -> None:
        main = importlib.import_module(f"{_HELPER_PACKAGE}.{module}").main
        try:
            code = main([*prefix, *args])
        except SystemExit as exc:  # the helper's own exit (argparse --help exits 0)
            code = exc.code
        raise click.exceptions.Exit(code if isinstance(code, int) else (0 if code is None else 1))


class _LazyProxyGroup(click.Group):
    """A click group that resolves `module:attr` on first use and delegates listing/lookup to it (C30 item 4).

    The ledger commands read only `ctx.obj["remote"]`, which `remote_aware` fills itself, so no `wiki` group
    callback has to run first and no `invoke()` override is needed.
    """

    def __init__(self, name: str, target: str, **kwargs: Any) -> None:
        super().__init__(name, **kwargs)
        self._target = target
        self._real: click.Group | None = None

    def _resolve(self) -> click.Group:
        if self._real is None:
            module, _, attr = self._target.partition(":")
            self._real = getattr(importlib.import_module(module), attr)
        return self._real

    def list_commands(self, ctx: click.Context) -> list[str]:
        """Forward to the real group."""
        return self._resolve().list_commands(ctx)

    def get_command(self, ctx: click.Context, name: str) -> click.Command | None:
        """Forward to the real group."""
        return self._resolve().get_command(ctx, name)


sdd.add_command(
    _LazyProxyGroup(
        "ledger",
        "parrot.knowledge.wiki.cli:ledger",
        help="Work ledger (same commands as `wikitoolkit ledger`; both spellings are valid).",
    ),
)

from parrot.sdd.launch_cli import launch as _launch  # noqa: E402  light: click only; parrot.flows loads inside

sdd.add_command(_launch)

# Lazy: parrot.sdd.experts_cli pulls in parrot.experts -> parrot.bots -> navconfig, whose bootstrap raises in a
# repository without an env/ directory. Every other `parrot sdd` command must stay import-light.
sdd.add_command(
    _LazyProxyGroup("experts", "parrot.sdd.experts_cli:experts", help="Expert delegation helpers."),
)

for _noun, _verbs in VERBS.items():
    _group = sdd.group(name=_noun, help=f"SDD {_noun} helpers.")(lambda: None)
    for _verb, (_module, _prefix, _help) in _verbs.items():
        _mount(_group, _verb, _module, _prefix, _help)
