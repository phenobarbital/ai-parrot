"""Block /sdd-done when a commit to be pushed contains a credential from the operator's ``env/``.

Compares the added lines and messages of every commit in ``origin/<base>..HEAD`` with the real values kept in the
primary checkout's git-ignored ``env/``. Every commit is read, not the final diff: a secret added and later removed is
still published by the push. Reports variable names and locations, never values.

Exit: 0 clean (or no ``env/`` to compare with) · 1 leak found · 2 the check could not run.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from parrot.sdd.scripts.worktree_environment import repository_paths

EXIT_CLEAN, EXIT_LEAK, EXIT_ERROR = 0, 1, 2
MIN_LENGTH = 8
_TEMPLATE_SUFFIXES = (".example", ".sample", ".template", ".dist")
_SENSITIVE_RE = re.compile(r"(?i)(key(?!space|word)|token|secret|passw|passphrase|pwd|credential|(?:^|_)pass(?:$|_))")
_ASSIGNMENT_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_.-]*)\s*=\s*(.*?)\s*$")
_FILE_REFERENCE_RE = re.compile(r"(?i)^[^\s]+\.(json|pem|key|crt|cer|p12|pfx|asc|gpg|ya?ml|ini|txt)$")


def _secret_parts(name: str, value: str) -> set[str]:
    """Return the parts of one setting that must never be published."""
    if "://" in value:
        try:
            password = urlsplit(value).password
        except ValueError:
            password = None
        return {password, unquote(password)} if password else set()
    if not _SENSITIVE_RE.search(name) or _FILE_REFERENCE_RE.match(value):
        return set()
    return {value}


def _json_settings(node: Any, name: str = "") -> Iterator[tuple[str, str]]:
    """Yield every string of a JSON document with its key."""
    if isinstance(node, dict):
        for key, item in node.items():
            yield from _json_settings(item, str(key))
    elif isinstance(node, list):
        for item in node:
            yield from _json_settings(item, name)
    elif isinstance(node, str):
        yield name, node


def _file_settings(path: Path) -> Iterator[tuple[str, str]]:
    """Yield the settings of one ``.env`` or JSON credential file."""
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix == ".json":
        try:
            document = json.loads(text)
        except ValueError:
            return
        for name, value in _json_settings(document):
            yield name, value
            # A copied JSON file holds the escaped spelling (a private key's newlines).
            yield name, json.dumps(value)[1:-1]
        return
    for line in text.splitlines():
        if match := _ASSIGNMENT_RE.match(line):
            name, value = match.groups()
            if value[:1] in {"'", '"'}:
                end = value.find(value[0], 1)
                value = value[1:end] if end > 0 else value[1:]
            else:
                value = re.split(r"\s+#", value, maxsplit=1)[0]
            yield name, value


def load_secrets(env_dir: Path) -> tuple[dict[str, set[str]], int]:
    """Collect secret values from ``env_dir``.

    Args:
        env_dir: The navconfig ``env/`` directory.

    Returns:
        Each secret value mapped to the settings holding it, and how many settings were too short to compare.

    Raises:
        OSError: A directory or credential file cannot be read.
    """

    def _raise(error: OSError) -> None:
        raise error

    secrets: dict[str, set[str]] = {}
    short = 0
    for directory, _, files in os.walk(env_dir, onerror=_raise):
        for filename in sorted(files):
            path = Path(directory) / filename
            if filename.endswith(_TEMPLATE_SUFFIXES):
                continue
            if not filename.startswith(".env") and path.suffix not in {".env", ".json"}:
                continue
            for name, value in _file_settings(path):
                for part in _secret_parts(name, value):
                    if len(part) < MIN_LENGTH or (part.isdigit() and len(part) < 12):
                        short += bool(part)
                        continue
                    label = f"{name} ({path.relative_to(env_dir.parent)})"
                    # Diffs are read line by line, so a multi-line value is matched by its longest line.
                    secrets.setdefault(max(part.splitlines(), key=len), set()).add(label)
    return secrets, short


def _git(worktree: Path, *args: str) -> str:
    """Run one git command and return its output.

    Raises:
        RuntimeError: Git failed.
    """
    done = subprocess.run(["git", "-C", str(worktree), *args], capture_output=True, check=False)
    if done.returncode:
        raise RuntimeError(f"git {args[0]} failed: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout.decode("utf-8", errors="replace")


def published_patches(worktree: Path, base: str) -> Iterator[tuple[str, str]]:
    """Yield every commit and patch in base..HEAD or raise on incomplete history."""
    if _git(worktree, "rev-parse", "--is-shallow-repository").strip() != "false":
        raise RuntimeError("cannot inspect published history: repository history is shallow")
    _git(worktree, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}")
    commits = _git(worktree, "rev-list", f"{base}..HEAD").split()
    for commit in commits:
        args = [
            "git",
            "-C",
            str(worktree),
            "show",
            "--format=",
            "--root",
            "--cc",
            "--find-renames",
            "--unified=0",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            "--no-color",
            "--no-ext-diff",
            "--no-textconv",
            commit,
        ]
        done = subprocess.run(args, capture_output=True, check=False)
        if done.returncode:
            raise RuntimeError(f"git show failed: {done.stderr.decode(errors='replace').strip()}")
        try:
            patch = done.stdout.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise RuntimeError("cannot decode published patch as UTF-8") from exc
        yield commit, patch


def _patch_path(header: str) -> str:
    """Decode Git's C-quoted destination path."""
    if header.startswith('"'):
        raw = bytearray()
        body = header[1 : header.rfind('"')]
        index = 0
        escapes = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}
        while index < len(body):
            if body[index] != "\\":
                raw.extend(body[index].encode("utf-8"))
                index += 1
            elif body[index + 1 : index + 4].isdigit():
                raw.append(int(body[index + 1 : index + 4], 8))
                index += 4
            else:
                raw.append(escapes[body[index + 1]])
                index += 2
        path = raw.decode("utf-8")
    else:
        path = header.split("\t", 1)[0]
    return path.removeprefix("b/")


def added_lines(patch: str) -> Iterator[tuple[str, int, str]]:
    """Yield destination, result line number and text for each true addition."""
    path = "?"
    remaining: list[int] = []
    result_line = 0
    for line in patch.split("\n"):
        if remaining and any(remaining):
            if line.startswith("\\ No newline at end of file"):
                continue
            columns = line[: len(remaining) - 1]
            if len(columns) != len(remaining) - 1 or any(c not in " +-" for c in columns):
                raise ValueError("invalid patch hunk")
            for index, column in enumerate(columns):
                if column == "-" or (column == " " and "-" not in columns):
                    remaining[index] -= 1
            if "-" not in columns:
                if all(column == "+" for column in columns):
                    yield path, result_line, line[len(columns) :]
                remaining[-1] -= 1
                result_line += 1
            continue
        if line.startswith("diff --"):
            path = "?"
        elif line.startswith("+++ "):
            path = _patch_path(line[4:])
        elif line.startswith("@@"):
            match = re.match(r"^(@@+) (.+?) \1", line)
            if not match:
                raise ValueError("invalid patch hunk header")
            parents = len(match.group(1)) - 1
            ranges = re.findall(r"([-+])(\d+)(?:,(\d+))?", match.group(2))
            if len(ranges) != parents + 1 or any(r[0] != "-" for r in ranges[:-1]) or ranges[-1][0] != "+":
                raise ValueError("invalid patch hunk ranges")
            remaining = [int(count) if count else 1 for _, _, count in ranges]
            result_line = int(ranges[-1][1])


def published_lines(worktree: Path, base: str) -> Iterator[tuple[str, str]]:
    """Yield ``(location, text)`` for each message line and added line of ``base..HEAD``."""
    for commit, patch in published_patches(worktree, base):
        short = commit[:10]
        for line in _git(worktree, "show", "-s", "--format=%B", commit).splitlines():
            yield f"{short} commit message", line
        for path, _, line in added_lines(patch):
            yield f"{short} {path}", line


def _known_in_base(worktree: Path, base: str, value: str) -> bool:
    """Return whether the base branch already publishes ``value``; the value goes through stdin, never argv."""
    done = subprocess.run(
        ["git", "-C", str(worktree), "grep", "-qF", "-f", "-", base],
        input=value.encode(),
        capture_output=True,
        check=False,
    )
    if done.returncode not in {0, 1}:
        raise RuntimeError(f"git grep failed: {done.stderr.decode(errors='replace').strip()}")
    return done.returncode == 0


def find_leaks(worktree: Path, base: str, secrets: dict[str, set[str]]) -> tuple[list[str], list[str]]:
    """Look for ``secrets`` in the commits to be pushed.

    Args:
        worktree: The feature worktree.
        base: The ref the branch is published against.
        secrets: Values mapped to setting names, from :func:`load_secrets`.

    Returns:
        Leaks that block, and matches already present in the base branch (reported only). Neither has values.
    """
    if not secrets:
        return [], []
    matches: dict[str, set[str]] = {}
    for location, text in published_lines(worktree, base):
        for value in secrets:
            if value in text:
                matches.setdefault(value, set()).add(location)
    leaks: set[str] = set()
    known: set[str] = set()
    for value, locations in matches.items():
        target = known if _known_in_base(worktree, base, value) else leaks
        target.update(f"{', '.join(sorted(secrets[value]))} in {location}" for location in locations)
    return sorted(leaks), sorted(known)


def _default_base() -> str | None:
    """Return ``origin/<base_branch>`` from the closeout hook context, when there is one."""
    context = os.environ.get("SDD_HOOK_CONTEXT")
    if not context:
        return None
    return f"origin/{json.loads(Path(context).read_text(encoding='utf-8'))['base_branch']}"


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(prog="check_secret_leaks", description=__doc__)
    parser.add_argument("--worktree", type=Path, default=Path("."))
    parser.add_argument("--base", help="Published ref (default: origin/<base_branch> of the hook context).")
    parser.add_argument("--env-dir", type=Path, help="Default: env/ of the primary checkout.")
    parser.add_argument("--show-known", action="store_true", help="Name the matches already in the base branch.")
    args = parser.parse_args(argv)
    try:
        base = args.base or _default_base()
        if not base:
            parser.error("--base is required outside a closeout hook")
        root, git_dir = repository_paths(args.worktree)
        env_dir = args.env_dir or (git_dir.parent if git_dir else root) / "env"
        if args.env_dir is None and not env_dir.exists():
            print("secret check: skipped, no env/ to compare with")
            return EXIT_CLEAN
        secrets, short = load_secrets(env_dir)
        leaks, known = find_leaks(root, base, secrets)
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        print(f"secret check: could not run: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_ERROR
    if known and args.show_known:
        for item in known:
            print(f"already in {base} (not blocking): {item}")
    elif known:
        # A passing hook's output is copied to the PR body: never tell its readers which published value is real.
        print(f"{len(known)} matches already in {base} (not blocking); run by hand with --show-known to list them")
    if leaks:
        for item in leaks:
            print(f"LEAK: {item}")
        print("Do not push. Remove the value from every listed commit, not only from the last one.")
        return EXIT_LEAK
    print(f"secret check: clean, {len(secrets)} values compared, {short} too short to compare")
    return EXIT_CLEAN


if __name__ == "__main__":
    raise SystemExit(main())
