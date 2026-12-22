"""Idempotent feature/hotfix worktree provisioning for SDD commands (FEAT-552).

Replaces the hand-rolled ``git worktree add`` blocks that used to live in
``/sdd-task``, ``/sdd-start``, ``sdd-worker``, ``sdd-planner``,
``sdd-research`` and ``sdd-autopilot``. Naming and base ref come from
``scripts.sdd.sdd_meta.plan_worktree`` — never built here.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import logging
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Sequence

from parrot.sdd.config import load_sdd_config
from parrot.sdd.scripts.brief_meta import brief_worktree_plan
from parrot.sdd.scripts.sdd_meta import WorktreePlan, plan_worktree, resolve_flow


def _load_native_artifacts():
    """Load ``native_artifacts.py`` by file path (stdlib + pydantic only).

    Loaded standalone so the sync never depends on the Cython ``parrot.utils.types``
    artifact this command exists to provide (FEAT-722).
    """
    name = "_parrot_native_artifacts"
    if name in sys.modules:
        return sys.modules[name]
    path = Path(__file__).resolve().parents[2] / "flows" / "dev_loop" / "native_artifacts.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_native = _load_native_artifacts()
NativeSyncReport = _native.NativeSyncReport
sync_native_artifacts = _native.sync_native_artifacts

logger = logging.getLogger(__name__)


class EnsureWorktreeError(RuntimeError):
    """Raised when the worktree cannot be provisioned (CLI exit code 1)."""


def _git(*args: str, cwd: Path) -> str:
    """Run a git command, returning stdout; raise EnsureWorktreeError on failure."""
    res = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        cmd_str = " ".join(["git", *args])
        raise EnsureWorktreeError(
            f"Command '{cmd_str}' failed with exit code {res.returncode}.\n"
            f"stdout: {res.stdout.strip()}\n"
            f"stderr: {res.stderr.strip()}"
        )
    return res.stdout


def _clear_sandbox_config_lock(repo_root: Path) -> bool:
    """Remove a sandbox-created ``config.lock`` stub from the common git directory.

    The native sandbox runtime leaves a 0-byte, read-only placeholder where a denied path did not exist.
    Git creates real locks writable and writes into them, so an empty file with no write bits is never a
    live lock; anything else is left untouched.

    Args:
        repo_root: Path of the main clone (or any worktree of it).

    Returns:
        True when a stub was removed.
    """
    probe = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if probe.returncode != 0 or not probe.stdout.strip():
        return False
    lock = Path(probe.stdout.strip()) / "config.lock"
    try:
        info = lock.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size != 0 or info.st_mode & 0o222:
            return False
        lock.unlink()
    except OSError:
        return False
    logger.warning("Removed sandbox config.lock stub (0 bytes, read-only): %s", lock)
    return True


def ensure(
    plan: WorktreePlan,
    *,
    repo_root: Path,
    sync: bool = True,
    require_paths: Sequence[str] = (),
    dry_run: bool = False,
) -> tuple[Path, bool]:
    """Create the worktree if absent, reuse it if present, and verify it.

    Steps, in order:
      1. Reuse — if ``git worktree list --porcelain`` already lists a worktree
         whose path basename is ``plan.name``, confirm its checked-out branch
         is ``plan.name`` and return it. A path holding a DIFFERENT branch is
         an error, never a silent reuse.
      2. Sync (skipped when ``sync`` is False) — ``git fetch origin
         <base_branch>``. No local branch is checked out; no local commit moves.
      3. A branch named ``plan.name`` that exists but is checked out nowhere:
         with no commits beyond ``<base_ref>`` it is a leftover (an interrupted
         or failed creation) and is deleted, so Step 4 recreates it; with
         commits of its own it is refused, and the error says how to re-attach
         or drop it — the operator decides.
      4. Create — ``git worktree add -b <name> <path> <base_ref>``. When that
         fails or is interrupted before git registers the worktree, the branch
         git already created is deleted again (issue:253bdf0b3c45).
      5. Verify — every ``require_paths`` entry must exist inside the worktree.
         A miss means the base does not carry the task artifacts yet: the new
         worktree and branch are discarded, and when the paths are only on an
         unpushed local ``<base_branch>`` the error says to push it.
      6. Return ``(absolute_path, created)``.

    Args:
        plan: The naming/base-ref decision from ``plan_worktree``.
        repo_root: Absolute path to the main clone.
        sync: Fetch ``origin/<base_branch>`` before creating.
        require_paths: Repo-relative paths that must exist in the worktree.
        dry_run: Resolve and report without running any mutating git command.

    Returns:
        ``(path, created)`` — ``created`` is False when an existing worktree
        was reused.

    Raises:
        EnsureWorktreeError: On any refusal above, or a failing git command.
    """
    _reject_absolute_paths(require_paths)
    target_path = (repo_root / plan.path).resolve()

    # Step 1: Reuse
    reused_path = _find_reusable_worktree(plan, target_path, repo_root=repo_root)
    if reused_path is not None:
        missing = _missing_paths(reused_path, require_paths)
        if missing:
            raise EnsureWorktreeError(f"Required path {missing[0]!r} does not exist in reused worktree {reused_path}.")
        return reused_path, False

    if dry_run:
        return target_path, True

    _clear_sandbox_config_lock(repo_root)

    # Step 2: Sync — base_ref is origin/<base_branch>
    if sync:
        _git("fetch", "origin", plan.base_ref.split("/", 1)[1], cwd=repo_root)

    # Step 3: A branch that exists but is checked out nowhere. Step 1 already
    # walked every active worktree, so none of them holds it.
    if _branch_exists(plan.name, repo_root=repo_root):
        _discard_leftover_branch(plan, target_path, repo_root=repo_root)

    # Step 4: Create
    start_sha = _create_worktree(plan, target_path, repo_root=repo_root)
    try:
        _clear_upstream(plan, target_path)
    except EnsureWorktreeError:
        _discard_new_worktree(plan, target_path, start_sha, repo_root=repo_root)
        raise

    # Step 5: Verify
    missing = _missing_paths(target_path, require_paths)
    if missing:
        _discard_new_worktree(plan, target_path, start_sha, repo_root=repo_root)
        message = (
            f"Verification failed: the following required paths were missing from the new worktree: "
            f"{', '.join(missing)}"
        )
        hint = _unpushed_base_hint(plan, missing, repo_root=repo_root)
        raise EnsureWorktreeError(f"{message}\n{hint}" if hint else message)

    return target_path, True


def _reject_absolute_paths(require_paths: Sequence[str]) -> None:
    """Refuse absolute ``require_paths`` entries.

    ``Path(x) / y`` silently discards ``x`` when ``y`` is absolute, which would
    make the Step 5 verification report success for a path that was never
    inside the new worktree. ``require_paths`` is documented as repo-relative —
    enforce that instead of failing open.
    """
    for req in require_paths:
        if Path(req).is_absolute():
            raise EnsureWorktreeError(f"require_paths entries must be repo-relative, got absolute path: {req!r}")


def _worktree_branches(repo_root: Path) -> dict[Path, str]:
    """Map every registered worktree path to its checked-out local branch.

    Parses ``git worktree list --porcelain``, whose blocks look like::

        worktree /path/to/worktree
        branch refs/heads/branch-name

    A worktree with no ``branch`` line (detached HEAD, bare) is left out.
    """
    out = _git("worktree", "list", "--porcelain", cwd=repo_root)
    current: Path | None = None
    branches: dict[Path, str] = {}
    for raw in out.splitlines():
        line = raw.strip()
        if line.startswith("worktree "):
            current = Path(line[len("worktree ") :]).resolve()
        elif line.startswith("branch refs/heads/") and current is not None:
            branches[current] = line[len("branch refs/heads/") :]
    return branches


def _find_reusable_worktree(plan: WorktreePlan, target_path: Path, *, repo_root: Path) -> Path | None:
    """Return the worktree at exactly ``target_path`` on ``plan.name``, if any.

    A worktree at the target on a different branch is an error. The requested
    branch checked out anywhere else is also an error: it must be migrated to
    the resolved target rather than silently reused.
    """
    branches = _worktree_branches(repo_root)
    at_target = branches.get(target_path)
    if at_target is not None and at_target != plan.name:
        raise EnsureWorktreeError(
            f"Worktree at {target_path} is checked out on branch {at_target!r}, " f"but expected branch {plan.name!r}."
        )
    if at_target == plan.name:
        return target_path
    for worktree_path, branch_name in branches.items():
        if branch_name == plan.name:
            raise EnsureWorktreeError(
                f"Branch {plan.name!r} is already checked out at {worktree_path}, not at the expected "
                f"{target_path}; move it (see `parrot self doctor` for the migration recipe) or remove it first."
            )
    return None


def _missing_paths(root: Path, require_paths: Sequence[str]) -> list[str]:
    """Return the ``require_paths`` entries that do not exist under ``root``."""
    return [req for req in require_paths if not (root / req).exists()]


def _branch_exists(name: str, *, repo_root: Path) -> bool:
    """True when a local branch called ``name`` exists (checked out or not)."""
    out = _git("branch", "--list", name, cwd=repo_root)
    return any(line.strip().replace("*", "").strip() == name for line in out.splitlines())


def _discard_leftover_branch(plan: WorktreePlan, target_path: Path, *, repo_root: Path) -> None:
    """Delete a checked-out-nowhere ``plan.name`` branch that holds no work, or refuse it.

    ``git worktree add -b`` creates the branch before it checks the tree out, and
    keeps it when the checkout then fails or is interrupted (a Ctrl-C on
    ``parrot sdd launch worker``, an occupied target path): git drops the
    worktree but not the branch. Such a branch has no commits beyond
    ``<base_ref>``, so deleting it loses nothing and Step 4 recreates it from
    the current base. The delete is a compare-and-swap on the tip just read.

    Args:
        plan: The naming/base-ref decision from ``plan_worktree``.
        target_path: Where the worktree would be created, for the re-attach hint.
        repo_root: Absolute path to the main clone.

    Raises:
        EnsureWorktreeError: When the branch has commits not on ``<base_ref>``.
    """
    ref = f"refs/heads/{plan.name}"
    tip = _git("rev-parse", "--verify", f"{ref}^{{commit}}", cwd=repo_root).strip()
    ahead = int(_git("rev-list", "--count", f"{plan.base_ref}..{tip}", cwd=repo_root).strip())
    if ahead:
        raise EnsureWorktreeError(
            f"Branch {plan.name!r} already exists but is not checked out in any worktree, and it has "
            f"{ahead} commit(s) not on {plan.base_ref}. Re-attach it with "
            f"`git worktree add {target_path} {plan.name}` and run this command again, or delete it with "
            f"`git branch -D {plan.name}` if that work is not needed."
        )
    _git("update-ref", "-d", ref, tip, cwd=repo_root)
    logger.warning(
        "Deleted leftover branch %r (no commits beyond %s, checked out nowhere); recreating it.",
        plan.name,
        plan.base_ref,
    )


def _create_worktree(plan: WorktreePlan, target_path: Path, *, repo_root: Path) -> str:
    """``git worktree add -b <name> <path> <base_ref>``, undoing the branch on failure.

    When the command fails or is interrupted (``KeyboardInterrupt`` included)
    before git registered the worktree, git has still created the branch:
    ``_undo_failed_add`` deletes it again so no retry finds a leftover. A
    worktree git did register is left in place for Step 1 to reuse.

    Returns:
        The commit SHA the new branch was created at, so a later cleanup can
        delete the branch only while it still points there.
    """
    target_path.parent.mkdir(parents=True, exist_ok=True)
    base_sha = _git("rev-parse", "--verify", f"{plan.base_ref}^{{commit}}", cwd=repo_root).strip()
    try:
        _git("worktree", "add", "-b", plan.name, str(target_path), plan.base_ref, cwd=repo_root)
    except BaseException:
        _undo_failed_add(plan, target_path, base_sha, repo_root=repo_root)
        raise
    return _git("rev-parse", "--verify", f"refs/heads/{plan.name}^{{commit}}", cwd=repo_root).strip()


def _undo_failed_add(plan: WorktreePlan, target_path: Path, base_sha: str, *, repo_root: Path) -> None:
    """Best-effort cleanup after a failed or interrupted ``git worktree add -b``.

    Prunes the registration git may have half-written, then, unless git did
    register a worktree at ``target_path``, deletes the branch with a
    compare-and-swap on ``base_sha`` (the commit it was created at). The target
    directory is never removed: it may predate this call (git refuses an
    occupied path), and git removes a checkout it abandoned itself. Never raises.

    Args:
        plan: The naming/base-ref decision from ``plan_worktree``.
        target_path: Where the worktree was being created.
        base_sha: The commit ``<base_ref>`` resolved to before the add.
        repo_root: Absolute path to the main clone.
    """
    try:
        _git("worktree", "prune", cwd=repo_root)
        if _worktree_branches(repo_root).get(target_path) == plan.name:
            return
        if _branch_exists(plan.name, repo_root=repo_root):
            _git("update-ref", "-d", f"refs/heads/{plan.name}", base_sha, cwd=repo_root)
    except Exception as cleanup_err:  # noqa: BLE001 — never mask the original failure
        logger.warning("Failed to clean up branch %r after a failed worktree add: %s", plan.name, cleanup_err)


def _unpushed_base_hint(plan: WorktreePlan, missing: Sequence[str], *, repo_root: Path) -> str:
    """Explain a verification miss caused by a local base branch ahead of origin.

    The worktree is created from ``origin/<base>``, while ``/sdd-spec`` and
    ``/sdd-task`` commit on the local ``<base>``. When the missing paths exist
    on local ``<base>`` and it is ahead of ``origin/<base>``, the fix is a push.

    Returns:
        A one-line hint, or ``""`` when the local base does not explain the miss.
    """
    base = plan.base_ref.split("/", 1)[1]
    local_ref = f"refs/heads/{base}"
    try:
        ahead = int(_git("rev-list", "--count", f"{plan.base_ref}..{local_ref}", cwd=repo_root).strip())
    except (EnsureWorktreeError, ValueError):
        return ""
    if ahead == 0:
        return ""
    on_local = [
        path
        for path in missing
        if subprocess.run(
            ["git", "cat-file", "-e", f"{local_ref}:{path}"],
            cwd=repo_root,
            capture_output=True,
            check=False,
        ).returncode
        == 0
    ]
    if not on_local:
        return ""
    noun = "commit" if ahead == 1 else "commits"
    return (
        f"Local {base!r} has {', '.join(on_local)} but is {ahead} {noun} ahead of {plan.base_ref}, "
        f"and worktrees are created from {plan.base_ref}. Push it, then retry: git push origin {base}"
    )


_UPSTREAM_PROBE = ("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}")


def _clear_upstream(plan: WorktreePlan, target_path: Path) -> None:
    """Drop the upstream ``git worktree add -b`` sets and prove it is gone.

    ``worktree add -b <name> <path> origin/<base>`` makes ``<name>`` track
    ``origin/<base>``; for a hotfix that is ``origin/main``, so a bare
    ``git push`` would target main.

    Raises:
        EnsureWorktreeError: The upstream could not be unset or still resolves.
    """
    probe = subprocess.run(
        ["git", *_UPSTREAM_PROBE],
        cwd=target_path,
        capture_output=True,
        text=True,
        check=False,
    )
    if probe.returncode == 0:
        _git("branch", "--unset-upstream", cwd=target_path)

    verified = subprocess.run(
        ["git", *_UPSTREAM_PROBE],
        cwd=target_path,
        capture_output=True,
        text=True,
        check=False,
    )
    if verified.returncode == 0:
        raise EnsureWorktreeError(f"Failed to clear upstream for newly created worktree {plan.name!r}.")


def _discard_new_worktree(plan: WorktreePlan, target_path: Path, start_sha: str, *, repo_root: Path) -> None:
    """Undo a worktree ``_create_worktree`` just made, after verification failed.

    Delete the directory and let ``git worktree prune`` drop the now-stale
    registration, then remove the branch we created with a compare-and-swap
    on ``start_sha``: ``git update-ref -d refs/heads/<name> <start_sha>``
    deletes it only while it still points at the commit it was created at,
    so a branch that gained work of its own is kept. ``git branch -d`` is not
    used: it checks "merged into HEAD" of the primary checkout, which fails
    when the local base has diverged from ``origin/<base>`` and leaves the
    branch behind, so every retry is refused at Step 3. ``prune`` is
    repo-wide by git's own design but harmless here: it only forgets
    registrations whose directory is already gone from disk, so a concurrent
    process's still-live worktree is never touched (verified empirically — an
    unrelated live worktree/branch survives a run that hits this path).
    """
    try:
        if target_path.is_dir():
            shutil.rmtree(target_path)
        _git("worktree", "prune", cwd=repo_root)
        _git("update-ref", "-d", f"refs/heads/{plan.name}", start_sha, cwd=repo_root)
    except Exception as cleanup_err:  # noqa: BLE001 — never mask the verification error
        logger.warning("Failed to clean up worktree/branch after verification failure: %s", cleanup_err)


def _primary_checkout(cwd: Path) -> Path:
    """Return the primary checkout that owns ``cwd``, so the result never depends on the caller's directory.

    The worktree root is relative to the primary checkout. Resolving it from a linked worktree (or a
    subdirectory) planned a nested target and refused the worktree that already existed, so an agent
    started inside its feature worktree could not re-run the command it is told is idempotent.

    Args:
        cwd: Directory the command was invoked from.

    Returns:
        The primary checkout, or ``cwd`` unchanged outside a repository and for layouts whose common git
        directory is not ``<checkout>/.git`` (a bare repository, a submodule).
    """
    probe = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    common_dir = Path(probe.stdout.strip()) if probe.returncode == 0 and probe.stdout.strip() else None
    if common_dir is None or common_dir.name != ".git":
        return cwd
    return common_dir.parent


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point. Prints the worktree path to stdout; 0 on success.

    With ``--json``, prints one object instead —
    ``{"name": …, "path": …, "base_ref": …, "created": bool}`` — so
    ``sdd-planner``/``sdd-research`` can lift ``worktree_path`` straight into
    their ``PlannerOutput``/``ResearchOutput`` contracts (spec §8).
    """
    parser = argparse.ArgumentParser(
        description="Idempotent feature/hotfix worktree provisioning for SDD commands.",
        epilog="A fresh checkout does not automatically inherit ignored local config (git checks out "
        "tracked files only). Supply host prerequisites in your project's normal way before running "
        "tests that need them; do not copy credentials into the worktree or weaken sandbox isolation.",
    )
    parser.add_argument("--slug", required=True, help="Feature slug, kebab-case.")
    parser.add_argument("--feature-id", help="FEAT-<NNN>; required for feature runs.")
    parser.add_argument(
        "--jira-key",
        help="Jira issue key; required for hotfix runs. Implies --type hotfix "
        "and --base-branch main unless either is passed explicitly.",
    )
    parser.add_argument(
        "--brief-key",
        help="Brief identity (FEAT-698 /sdd-brief): Jira key, ledger short id, or slug. "
        "Plans hotfix-<KEY>-<slug> on main (default) or fix-<KEY>-<slug> on --base-branch; "
        "mutually exclusive with --feature-id, --jira-key and --type.",
    )
    parser.add_argument("--spec", help="Path to spec markdown file.")
    parser.add_argument("--index", help="Path to index JSON file.")
    parser.add_argument("--base-branch", help="Override base branch.")
    parser.add_argument("--type", choices=["feature", "hotfix"], help="Override flow type.")
    parser.add_argument("--no-sync", action="store_true", help="Skip fetching origin/<base_branch>.")
    parser.add_argument("--dry-run", action="store_true", help="Resolve and report without mutating git.")
    parser.add_argument("--json", action="store_true", help="Output JSON instead of bare path.")
    parser.add_argument(
        "--no-native-sync",
        action="store_true",
        help="Do not copy declared native build artifacts into the worktree (FEAT-722).",
    )
    parser.add_argument(
        "--no-autobuild",
        action="store_true",
        help="Copy native artifacts that exist, but never build a missing one (FEAT-722).",
    )

    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    try:
        repo_root = _primary_checkout(Path.cwd())
        cfg = load_sdd_config(repo_root)
        if args.brief_key:
            if args.feature_id or args.jira_key or args.type:
                raise ValueError("--brief-key is mutually exclusive with --feature-id, --jira-key, and --type")
            plan = brief_worktree_plan(
                slug=args.slug,
                key=args.brief_key,
                base_branch=args.base_branch or cfg.hotfix_base,
                config=cfg,
            )
        else:
            # Resolve flow. `--jira-key` with no explicit `--type` implies a
            # hotfix (and therefore `origin/main`) — without this, the
            # documented invocation `--slug <slug> --jira-key <KEY>` (see
            # CLAUDE.md and sdd-research.md) would fail with "feature_id is
            # required", since resolve_flow() defaults to type="feature" and
            # has no other signal here that this is a hotfix run.
            type_override = args.type
            base_branch_override = args.base_branch
            if args.jira_key and not type_override:
                type_override = "hotfix"
                if not base_branch_override:
                    base_branch_override = cfg.hotfix_base

            doc_path = Path(args.spec) if args.spec else None
            meta = resolve_flow(
                doc_path=doc_path,
                type_override=type_override,
                base_branch_override=base_branch_override,
                config=cfg,
            )

            # Plan worktree
            plan = plan_worktree(
                meta,
                slug=args.slug,
                feature_id=args.feature_id,
                jira_key=args.jira_key,
            )

        # Determine require_paths
        require_paths = []
        if args.spec:
            require_paths.append(args.spec)
        if args.index:
            require_paths.append(args.index)

        # Run ensure
        path, created = ensure(
            plan,
            repo_root=repo_root,
            sync=not args.no_sync,
            require_paths=require_paths,
            dry_run=args.dry_run,
        )

        native = NativeSyncReport(enabled=False)
        if not args.dry_run and not args.no_native_sync:
            try:
                native = sync_native_artifacts(
                    main_root=repo_root,
                    target=path,
                    autobuild=not args.no_autobuild,
                )
            except Exception as exc:  # never fail worktree creation (FEAT-722)
                native = NativeSyncReport(enabled=False, warnings=[f"native artifact sync failed: {exc}"])
        for warning in native.warnings:
            # stderr ONLY: stdout is captured as the worktree path by callers.
            sys.stderr.write(f"warning: {warning}\n")

        if args.json:
            print(
                json.dumps(
                    {
                        "name": plan.name,
                        "path": str(path),
                        # Alias of "path" — sdd-planner/sdd-research read this
                        # key name into their PlannerOutput/ResearchOutput
                        # `worktree_path` field (spec §8); both keys always
                        # carry the same value.
                        "worktree_path": str(path),
                        "base_ref": plan.base_ref,
                        "created": created,
                        "native": {
                            "enabled": native.enabled,
                            "copied": native.copied,
                            "skipped": native.skipped,
                            "built": native.built,
                            "missing": [entry.model_dump() for entry in native.missing],
                            "warnings": native.warnings,
                        },
                    }
                )
            )
        else:
            print(str(path))

        return 0

    except Exception as e:
        sys.stderr.write(f"Error: {e}\n")
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
