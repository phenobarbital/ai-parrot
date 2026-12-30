"""``install_hooks.py`` — install the SDD git hooks: intake prune (FEAT-577) and privacy check (FEAT-1096).

Adds a marker-delimited block to post-checkout / post-merge / post-commit in the
effective hooks directory (``git rev-parse --git-path hooks``). The block runs
``python -m scripts.sdd.prune_intake --daily --apply`` from the primary checkout;
the ``--daily`` stamp limits it to once per 24 h. Idempotent; ``--uninstall``
removes only the installed blocks. Refuses (exit 2) when the hooks directory is missing.

It also adds a blocking pre-commit block that runs ``check_sdd_privacy --staged`` in the
committing checkout. That block goes first in the hook, so an earlier ``exit`` or
``exec`` cannot skip it and the status of the existing hook content stays unchanged.
"""

from __future__ import annotations

import argparse
import shlex
import stat
import subprocess
import sys
from pathlib import Path

MARKER_BEGIN: str = "# >>> sdd-intake-prune >>>"
MARKER_END: str = "# <<< sdd-intake-prune <<<"
PRIVACY_MARKER_BEGIN: str = "# >>> sdd-privacy >>>"
PRIVACY_MARKER_END: str = "# <<< sdd-privacy <<<"
HOOK_EVENTS: tuple[str, ...] = ("post-checkout", "post-merge", "post-commit")
SHEBANG: str = "#!/bin/sh\n"


def hooks_dir(repo_root: Path) -> Path:
    """Resolve ``git rev-parse --git-path hooks`` against ``repo_root`` (honours core.hooksPath)."""
    out = subprocess.run(
        ["git", "rev-parse", "--git-path", "hooks"], cwd=repo_root, capture_output=True, text=True, check=True
    ).stdout.strip()
    path = Path(out)
    return path if path.is_absolute() else (repo_root / path).resolve()


def primary_checkout(repo_root: Path) -> Path:
    """Resolve the primary checkout of ``repo_root``'s repository.

    The hooks directory is shared by every worktree of a repository, so the installed
    block must ``cd`` into the *primary* checkout — not into whichever linked worktree
    (or subdirectory) happened to run the installer. ``git rev-parse --git-common-dir``
    always points at the primary checkout's ``.git``, so its parent is that checkout.
    Falls back to ``repo_root`` resolved when git cannot answer.
    """
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (subprocess.CalledProcessError, OSError):
        return repo_root.resolve()

    if not out:
        return repo_root.resolve()

    common = Path(out)
    if not common.is_absolute():
        common = (repo_root / common).resolve()
    return common.parent


def render_block(python: str, repo_root: Path) -> str:
    """The marker-delimited shell block: primary checkout only; prune --daily --apply; never fails."""
    return (
        f"{MARKER_BEGIN}\n"
        "# Prune /sdd-spec intake staging older than 10 days, at most once a day (FEAT-577).\n"
        "# Installed by `python -m parrot.sdd.scripts.install_hooks`; remove with `--uninstall`.\n"
        "if [ -d .git ]; then\n"
        f'    ( cd "{repo_root}" && "{python}" -m parrot.sdd.scripts.prune_intake --daily --apply ) >/dev/null 2>&1 || true\n'
        "fi\n"
        f"{MARKER_END}\n"
    )


def render_privacy_block(python: str) -> str:
    """Render a blocking staged inspection that runs in the committing worktree.

    The shell prefilter skips Python only when Git successfully reports no staged
    destination under ``sdd/`` or a private path. A Git error stops the commit.

    Args:
        python: Interpreter that runs the check.

    Returns:
        The marker-delimited shell block.
    """
    quoted = shlex.quote(python)
    return (
        f"{PRIVACY_MARKER_BEGIN}\n"
        "# Block commits that would publish private SDD data (FEAT-1096).\n"
        "# Installed by `parrot sdd hooks install`; remove with `--uninstall`.\n"
        "if ! sdd_privacy_staged=$(GIT_LITERAL_PATHSPECS=0 git diff --cached --name-only --no-renames \\\n"
        "    --diff-filter=d --no-ext-diff -- ':(top)sdd' ':(top).parrot/research' \\\n"
        "    ':(top)artifacts/private' ':(top).parrot/private-terms.txt'); then\n"
        '    echo "privacy check: Git could not list staged files; commit blocked" >&2\n'
        "    exit 1\n"
        "fi\n"
        'if [ -n "$sdd_privacy_staged" ]; then\n'
        f"    if [ ! -x {quoted} ]; then\n"
        '        echo "privacy check: Python interpreter is missing; commit blocked." >&2\n'
        '        echo "Recover with: parrot sdd hooks install" >&2\n'
        "        exit 1\n"
        "    fi\n"
        f"    {quoted} -m parrot.sdd.scripts.check_sdd_privacy --staged || exit $?\n"
        "fi\n"
        f"{PRIVACY_MARKER_END}\n"
    )


def _strip_block(text: str, *, begin: str = MARKER_BEGIN, end: str = MARKER_END) -> str:
    """Remove an existing ``begin``/``end`` block (markers inclusive); return the rest unchanged."""
    lines = text.splitlines(keepends=True)
    start_idx = -1
    end_idx = -1
    for i, line in enumerate(lines):
        if line.strip() == begin:
            start_idx = i
        elif line.strip() == end:
            end_idx = i
            break

    if start_idx != -1 and end_idx != -1 and end_idx >= start_idx:
        new_lines = lines[:start_idx] + lines[end_idx + 1 :]
        return "".join(new_lines)
    return text


def _read_hook(path: Path) -> str:
    """Read a hook without newline translation, so unrelated bytes survive a rewrite."""
    return path.read_bytes().decode("utf-8", errors="surrogateescape")


def _write_hook(path: Path, content: str) -> None:
    """Write a hook without newline translation."""
    path.write_bytes(content.encode("utf-8", errors="surrogateescape"))


def _insert_after_shebang(content: str, block: str) -> str:
    """Place ``block`` ahead of every command in ``content``, keeping the shebang first."""
    if not content.startswith("#!"):
        return block + content
    shebang, newline, rest = content.partition("\n")
    return shebang + (newline or "\n") + block + rest


def install(
    hooks: Path,
    block: str,
    events: tuple[str, ...] = HOOK_EVENTS,
    *,
    begin: str = MARKER_BEGIN,
    end: str = MARKER_END,
) -> list[Path]:
    """Add or replace the block in each hook; create + chmod +x missing hooks.

    The privacy block is inserted right after the shebang; other blocks are appended.

    Raises:
        FileNotFoundError: ``hooks`` is missing.
    """
    if not hooks.is_dir():
        raise FileNotFoundError(hooks)

    modified_paths: list[Path] = []
    for event in events:
        hook_path = hooks / event
        content = _read_hook(hook_path) if hook_path.exists() else SHEBANG
        stripped = _strip_block(content, begin=begin, end=end)

        if begin == PRIVACY_MARKER_BEGIN:
            new_content = _insert_after_shebang(stripped, block)
        else:
            if not stripped.endswith("\n") and stripped != "":
                stripped += "\n"
            new_content = stripped + block
        _write_hook(hook_path, new_content)

        # Add execute permissions
        current_mode = hook_path.stat().st_mode
        hook_path.chmod(current_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        modified_paths.append(hook_path)

    return modified_paths


def uninstall(
    hooks: Path, events: tuple[str, ...] = HOOK_EVENTS, *, begin: str = MARKER_BEGIN, end: str = MARKER_END
) -> list[Path]:
    """Remove only the ``begin``/``end`` block from each hook; leave everything else byte-identical."""
    modified_paths: list[Path] = []
    if not hooks.is_dir():
        return modified_paths

    for event in events:
        hook_path = hooks / event
        if not hook_path.exists():
            continue

        content = _read_hook(hook_path)
        if begin not in content:
            continue

        _write_hook(hook_path, _strip_block(content, begin=begin, end=end))
        modified_paths.append(hook_path)

    return modified_paths


def main(argv: list[str] | None = None) -> int:
    """CLI: [--uninstall] [--repo-root]. Exit 0; 2 when the hooks dir is missing (message names core.hooksPath)."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)

    repo_root = args.repo_root.resolve()
    try:
        hooks = hooks_dir(repo_root)
    except (subprocess.CalledProcessError, OSError):
        # Expected when git is absent or this is not a git repo; anything else is a
        # genuine bug and must surface instead of being masked by this fallback.
        hooks = repo_root / ".git" / "hooks"

    if not hooks.is_dir():
        print(
            f"hooks directory {hooks} does not exist — check `git config core.hooksPath`; nothing installed",
            file=sys.stderr,
        )
        return 2

    privacy = {"begin": PRIVACY_MARKER_BEGIN, "end": PRIVACY_MARKER_END}
    if args.uninstall:
        uninstalled = uninstall(hooks)
        for p in uninstalled:
            print(f"Uninstalled prune hook from {p}")
        for p in uninstall(hooks, ("pre-commit",), **privacy):
            print(f"Uninstalled privacy hook from {p}")
    else:
        block = render_block(sys.executable, primary_checkout(repo_root))
        installed = install(hooks, block)
        for p in installed:
            print(f"Installed prune hook to {p}")
        for p in install(hooks, render_privacy_block(sys.executable), ("pre-commit",), **privacy):
            print(f"Installed privacy hook to {p}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
