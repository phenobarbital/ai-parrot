"""Prepare immutable Jira publication intents for new SDD artifacts."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Literal

from parrot.sdd.config import load_sdd_config
from parrot.sdd.scripts.brief_meta import parse_brief

_IDENTITY_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")
_JIRA_KEY_RE = re.compile(r"[A-Z][A-Z0-9]+-\d+\Z")
_SPEC_JIRA_RE = re.compile(r"^jira:[ \t]*[\"']?([^\s\"']+)", re.MULTILINE)
_SPEC_JIRA_BODY_RE = re.compile(r"^\*\*Jira\*\*:[ \t]*\[?([A-Z][A-Z0-9]+-\d+)\b", re.MULTILINE)


class JiraAutoConfigError(ValueError):
    """The local automatic-Jira switch is missing or invalid."""


def _git(root: Path, *args: str, check: bool = True) -> str:
    """Run Git in ``root`` and return stdout, rejecting incomplete history."""
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if check and result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or "unknown Git error"
        raise RuntimeError(f"cannot inspect published history: {detail}")
    return result.stdout


def _primary_checkout(root: Path) -> Path:
    """Resolve the repository's primary checkout for shared local configuration."""
    common_dir = _git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    if not common_dir:
        raise RuntimeError("cannot inspect published history: Git did not report a common directory")
    return Path(common_dir).parent


def _enabled(primary: Path) -> bool:
    """Read the strictly typed local automatic-publication switch."""
    path = primary / ".parrot" / "config.json"
    if not path.exists():
        return True
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise JiraAutoConfigError(f"sdd_jira_auto_create: malformed {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise JiraAutoConfigError(f"sdd_jira_auto_create: malformed {path}: expected a JSON object")
    value = data.get("sdd_jira_auto_create", True)
    if not isinstance(value, bool):
        raise JiraAutoConfigError("sdd_jira_auto_create: expected a boolean")
    return value


def _relative_source(root: Path, source: Path) -> Path:
    """Return a regular SDD source path confined to the publishing checkout."""
    resolved_root = root.resolve()
    resolved_source = source.resolve()
    try:
        relative = resolved_source.relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError(f"source must be inside {resolved_root}: {resolved_source}") from exc
    if not resolved_source.is_file():
        raise ValueError(f"source must be a regular file: {resolved_source}")
    if relative.parts[:2] not in (("sdd", "specs"), ("sdd", "briefs")):
        raise ValueError(f"source must be an SDD spec or brief: {relative}")
    return relative


def _spec_identity(source: Path) -> str:
    """Return the immutable spec-slug identity from a validated source filename."""
    suffix = ".spec.md"
    if not source.name.endswith(suffix):
        raise ValueError(f"spec source must end in {suffix}: {source}")
    return source.name[: -len(suffix)]


def _frontmatter(text: str) -> str:
    """Return a Markdown document's leading frontmatter block, if present."""
    if not text.startswith("---\n"):
        return ""
    end = text.find("\n---", 4)
    return text[4:end] if end >= 0 else ""


def _source_details(root: Path, source: Path, config: object) -> tuple[str, str, str | None]:
    """Classify a direct spec or standalone brief without creating a Jira client."""
    if source.parts[1] == "specs":
        identity = _spec_identity(source)
        text = (root / source).read_text(encoding="utf-8")
        match = _SPEC_JIRA_RE.search(_frontmatter(text))
        adopted_key = match.group(1) if match else None
        if adopted_key in ("null", "~"):
            adopted_key = None
        if adopted_key and not _JIRA_KEY_RE.fullmatch(adopted_key):
            raise ValueError(f"invalid Jira key in {source}: {adopted_key!r}")
        if adopted_key is None:
            # Specs also record their ticket as a header line: **Jira**: KEY or [KEY](url).
            body = _SPEC_JIRA_BODY_RE.search(text.split("\n## ", 1)[0])
            adopted_key = body.group(1) if body else None
        return "spec", identity, adopted_key

    if not source.name.endswith(".brief.md"):
        raise ValueError(f"brief source must end in .brief.md: {source}")
    meta = parse_brief(root / source, config=config)  # type: ignore[arg-type]
    if meta.source.type == "ledger":
        return "ledger", meta.key, None
    adopted_key = meta.jira_issue_key or (meta.source.ref if meta.source.type == "jira" else None)
    if adopted_key and not _JIRA_KEY_RE.fullmatch(adopted_key):
        raise ValueError(f"invalid Jira key in {source}: {adopted_key!r}")
    return "brief", meta.key, adopted_key


def _has_historical_source(root: Path, source: Path) -> bool:
    """Return whether the source path or its current blob exists in reachable Git history."""
    if _git(root, "rev-parse", "--is-shallow-repository").strip() == "true":
        raise RuntimeError("cannot inspect published history: repository history is shallow")
    path_history = _git(root, "log", "--all", "--format=%H", "--", source.as_posix()).strip()
    if path_history:
        return True
    blob = _git(root, "hash-object", source.as_posix()).strip()
    if not blob:
        raise RuntimeError("cannot inspect published history: Git did not hash the source")
    return bool(_git(root, "log", "--all", "--format=%H", f"--find-object={blob}").strip())


def _intent_path(root: Path, namespace: str, identity: str) -> Path:
    """Construct an intent path after validating every path-bearing identity segment."""
    if not _IDENTITY_RE.fullmatch(namespace) or not _IDENTITY_RE.fullmatch(identity):
        raise ValueError(f"unsafe Jira intent identity: {namespace!r}/{identity!r}")
    return root / "sdd" / "state" / "jira-auto" / namespace / f"{identity}.json"


def _write_intent(path: Path, intent: dict[str, str]) -> None:
    """Atomically create an immutable intent, leaving a concurrent/retry winner unchanged."""
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = (json.dumps(intent, indent=2, sort_keys=True) + "\n").encode("utf-8")
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as temporary:
            temporary.write(encoded)
            temporary.flush()
            os.fsync(temporary.fileno())
        try:
            os.link(temporary_name, path)
        except FileExistsError:
            return
        finally:
            if os.path.exists(temporary_name):
                os.unlink(temporary_name)
    except BaseException:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)
        raise


def prepare(root: Path, source: Path, *, work_kind: Literal["feature", "enhancement", "hotfix"]) -> Path | None:
    """Write an eligible new artifact intent in the publishing worktree. Return its path."""
    primary = _primary_checkout(root)
    if not _enabled(primary):
        return None
    config = load_sdd_config(primary)
    if config.issue_tracker != "jira" or config.jira is None:
        return None
    relative_source = _relative_source(root, source)
    namespace, identity, adopted_key = _source_details(root, relative_source, config)
    if namespace == "ledger":
        return None
    path = _intent_path(root, namespace, identity)
    if path.exists():
        return path
    if _has_historical_source(root, relative_source):
        return None
    issue_types = {
        "feature": config.jira.feature_issue_type,
        "enhancement": config.jira.enhancement_issue_type,
        "hotfix": config.jira.hotfix_issue_type,
    }
    intent = {
        "identity": identity,
        "issue_type": issue_types[work_kind],
        "namespace": namespace,
        "project": config.jira.project,
        "source": relative_source.as_posix(),
    }
    if adopted_key:
        intent["adopted_key"] = adopted_key
    _write_intent(path, intent)
    return path
