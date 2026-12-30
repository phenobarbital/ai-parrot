"""Check private destinations and sensitive SDD additions without reporting content."""

from __future__ import annotations

import argparse
import logging
import os
import re
import subprocess
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from parrot.sdd.scripts.check_secret_leaks import added_lines, load_secrets, published_patches
from parrot.sdd.scripts.worktree_environment import RESEARCH_DIR, repository_paths

logger = logging.getLogger(__name__)
TERMS_FILE = Path(".parrot") / "private-terms.txt"
TERMS_ENV = "SDD_PRIVATE_TERMS"

_EMAIL_RE = re.compile(
    r"(?<![\w.+-])([A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+)@" r"([A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?)(?![\w-]|\.[\w-])"
)


@dataclass(frozen=True)
class PrivacyFinding:
    """Carry location and classification only."""

    path: str
    line: int
    kind: str
    blocking: bool
    commit: str | None = None


def load_terms(primary: Path) -> list[str]:
    """Prefer the environment even when empty. Report invalid line numbers only."""
    configured = os.environ.get(TERMS_ENV)
    if configured is None:
        terms_path = primary / TERMS_FILE
        if not terms_path.is_file():
            return []
        content = terms_path.read_text(encoding="utf-8")
    else:
        content = configured

    terms: list[str] = []
    for line_number, raw_term in enumerate(content.splitlines(), start=1):
        term = raw_term.strip()
        if not term or term.startswith("#"):
            continue
        if len(term) < 3:
            raise ValueError(f"private terms configuration line {line_number} is too short")
        if term not in terms:
            terms.append(term)
    return terms


def _path_parts(path: str) -> list[str]:
    """Split a Git path without applying host-specific path semantics."""
    return path.replace("\\", "/").split("/")


def _is_forbidden_path(path: str) -> bool:
    """Return whether a repository-relative destination is private."""
    if path == str(TERMS_FILE):
        return True
    parts = _path_parts(path)
    if parts[:2] in (list(RESEARCH_DIR.parts), ["artifacts", "private"]):
        return True
    if parts[:2] == ["sdd", "state"]:
        return len(parts) < 3 or parts[2] not in {"jira-auto", "jira-auto-deferred"}
    return False


def forbidden_paths(paths: Iterable[str]) -> list[PrivacyFinding]:
    """Check exact private names and protected path components without opening files."""
    return [
        PrivacyFinding(path=path, line=0, kind="private-path", blocking=True)
        for path in paths
        if _is_forbidden_path(path)
    ]


def _is_sdd_path(path: str) -> bool:
    """Return whether a destination belongs to the SDD content plane."""
    return path == "sdd" or path.startswith("sdd/")


def _is_generated_path(path: str) -> bool:
    """Return whether a path is an automatically generated SDD export."""
    return path.startswith(("sdd/ledger/", "sdd/experience/"))


def _is_word_character(character: str) -> bool:
    """Return whether a character can join an identifier word."""
    return bool(character) and (character == "_" or character.isalnum())


def _term_occurs(text: str, term: str) -> bool:
    """Match a term as running text, excluding paths and identifiers."""
    for match in re.finditer(re.escape(term), text, flags=re.IGNORECASE):
        start, end = match.span()
        if start:
            previous = text[start - 1]
            if previous in "-/" or _is_word_character(previous):
                continue
            if previous == "." and start > 1 and _is_word_character(text[start - 2]):
                continue
        if end < len(text):
            following = text[end]
            if following in "-/" or _is_word_character(following):
                continue
            if following == "." and end + 1 < len(text) and _is_word_character(text[end + 1]):
                continue
        return True
    return False


def _allowed_email(local: str, domain: str) -> bool:
    """Return whether an address is a documented synthetic or transport address."""
    local = local.casefold()
    domain = domain.casefold()
    if local == "git":
        return True
    if local == "noreply" and domain == "anthropic.com":
        return True
    if domain == "users.noreply.github.com":
        return True
    if domain in {"example.com", "example.net", "example.org", "localhost"}:
        return True
    if domain.endswith((".example.com", ".example.net", ".example.org", ".example", ".test", ".invalid", ".localhost")):
        return True
    # Package metadata commonly uses ``name@1.2.3.js``; it is not an email address.
    version = r"[0-9]+(?:\.[0-9]+){0,2}(?:-(?:alpha|beta|rc|dev|pre|preview|next|canary)(?:\.?[0-9]+)?)?"
    return re.fullmatch(version + r"(?:\.js)?", domain) is not None


def _has_disallowed_email(text: str) -> bool:
    """Return whether text contains an email outside the allowlist."""
    return any(not _allowed_email(match.group(1), match.group(2)) for match in _EMAIL_RE.finditer(text))


def scan_lines(
    lines: Iterable[tuple[str, int, str]], *, terms: Sequence[str], secrets: Collection[str]
) -> list[PrivacyFinding]:
    """Examine only new SDD text and apply generated-folder exceptions."""
    findings: list[PrivacyFinding] = []
    for path, line_number, text in lines:
        if not _is_sdd_path(path):
            continue
        generated = _is_generated_path(path)
        if any(secret and secret in text for secret in secrets):
            findings.append(PrivacyFinding(path, line_number, "credential", True))
        if not generated and _has_disallowed_email(text):
            findings.append(PrivacyFinding(path, line_number, "email", True))
        if any(_term_occurs(text, term) for term in terms):
            findings.append(PrivacyFinding(path, line_number, "private-term", not generated))
    return findings


def _git_bytes(worktree: Path, *arguments: str) -> bytes:
    """Run Git without exposing its stderr, paths, or arguments in an exception."""
    try:
        completed = subprocess.run(["git", "-C", str(worktree), *arguments], capture_output=True, check=False)
    except OSError as exc:
        raise RuntimeError("Git is unavailable") from exc
    if completed.returncode:
        raise RuntimeError("Git inspection failed")
    return completed.stdout


def _nul_records(output: bytes) -> list[str]:
    """Decode NUL-delimited Git names without reading any file contents."""
    return [os.fsdecode(record) for record in output.split(b"\0") if record]


def _destinations_from_status(output: bytes) -> list[str]:
    """Return non-deleted destinations from ``git --name-status -z`` output."""
    records = _nul_records(output)
    destinations: list[str] = []
    index = 0
    while index < len(records):
        status = records[index]
        index += 1
        if not status:
            continue
        code = status[0]
        if code in {"R", "C"}:
            if index + 1 >= len(records):
                raise RuntimeError("Git returned an incomplete name list")
            index += 1
            destinations.append(records[index])
            index += 1
        else:
            if index >= len(records):
                raise RuntimeError("Git returned an incomplete name list")
            path = records[index]
            index += 1
            if code != "D":
                destinations.append(path)
    return destinations


def _changed_destinations(worktree: Path, commit: str) -> list[str]:
    """Collect every destination changed by one published commit."""
    output = _git_bytes(
        worktree,
        "show",
        "--format=",
        "--root",
        "--cc",
        "--name-status",
        "-z",
        "--find-renames",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        commit,
    )
    return _destinations_from_status(output)


def _staged_destinations(worktree: Path) -> list[str]:
    """Collect staged destinations independently from the staged patch."""
    output = _git_bytes(
        worktree,
        "diff",
        "--cached",
        "--name-status",
        "-z",
        "--find-renames",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
    )
    return _destinations_from_status(output)


def _tracked_paths(worktree: Path) -> list[str]:
    """Return every final tracked file destination."""
    return _nul_records(_git_bytes(worktree, "ls-tree", "-r", "-z", "--name-only", "HEAD"))


def _with_commit(findings: Iterable[PrivacyFinding], commit: str) -> list[PrivacyFinding]:
    """Attach an originating commit while retaining only finding metadata."""
    return [PrivacyFinding(finding.path, finding.line, finding.kind, finding.blocking, commit) for finding in findings]


def _report(finding: PrivacyFinding) -> None:
    """Report only safe finding metadata."""
    details = f"privacy check: {'BLOCK' if finding.blocking else 'WARN'} path={finding.path}"
    details += f" line={finding.line} kind={finding.kind}"
    if finding.commit:
        details += f" commit={finding.commit}"
    if finding.blocking:
        logger.error(details)
    else:
        logger.warning(details)


def _primary_checkout(root: Path, git_dir: Path | None) -> Path:
    """Resolve the primary checkout used for local operator inputs."""
    return git_dir.parent if git_dir is not None else root


def main(argv: Sequence[str] | None = None) -> int:
    """Inspect staged objects or published history. Return 0 clean, 1 blocking, 2 incomplete."""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--staged", action="store_true")
    mode.add_argument("--base")
    args = parser.parse_args(argv)

    try:
        root, git_dir = repository_paths(Path.cwd())
        findings: list[PrivacyFinding] = []
        lines: list[tuple[str, int, str]] = []
        history_lines: list[tuple[str, list[tuple[str, int, str]]]] = []
        final_paths: list[str] = []
        if args.staged:
            staged_paths = _staged_destinations(root)
            findings.extend(forbidden_paths(staged_paths))
            if str(TERMS_FILE) in staged_paths:
                for finding in findings:
                    _report(finding)
                return 1
            patch = _git_bytes(
                root,
                "diff",
                "--cached",
                "--patch",
                "--src-prefix=a/",
                "--dst-prefix=b/",
                "--binary",
                "--unified=0",
                "--find-renames",
                "--no-color",
                "--no-ext-diff",
                "--no-textconv",
            ).decode("utf-8")
            lines.extend(added_lines(patch))
        else:
            commits = list(published_patches(root, args.base))
            for commit, patch in commits:
                commit_findings = forbidden_paths(_changed_destinations(root, commit))
                findings.extend(_with_commit(commit_findings, commit))
                history_lines.append((commit, list(added_lines(patch))))
            final_paths = _tracked_paths(root)
            findings.extend(forbidden_paths(final_paths))

        primary = _primary_checkout(root, git_dir)
        terms_path_is_tracked = str(TERMS_FILE) in final_paths
        try:
            terms = [] if terms_path_is_tracked else load_terms(primary)
        except ValueError as exc:
            message = str(exc)
            line_match = re.search(r"line \d+", message)
            suffix = f" at {line_match.group(0)}" if line_match else ""
            logger.error(f"privacy check: invalid terms configuration{suffix}")
            return 2
        env_dir = primary / "env"
        secrets: Collection[str] = ()
        if env_dir.exists():
            secret_values, _ = load_secrets(env_dir)
            secrets = secret_values.keys()
        else:
            logger.warning("privacy check: credential check skipped, no env/")

        if args.staged:
            findings.extend(scan_lines(lines, terms=terms, secrets=secrets))
        else:
            for commit, commit_lines in history_lines:
                findings.extend(_with_commit(scan_lines(commit_lines, terms=terms, secrets=secrets), commit))
        if not terms:
            logger.warning("privacy check: private-term check skipped, no terms configured")
    except (OSError, RuntimeError, UnicodeDecodeError, ValueError, subprocess.SubprocessError):
        logger.error("privacy check: could not run, Git or input inspection was incomplete")
        return 2

    for finding in findings:
        _report(finding)
    return 1 if any(finding.blocking for finding in findings) else 0


if __name__ == "__main__":
    raise SystemExit(main())
