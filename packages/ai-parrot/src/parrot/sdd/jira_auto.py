"""Prepare immutable Jira publication intents for new SDD artifacts."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import re
import secrets
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from parrot.knowledge.wiki.ledger.jira_export import JiraSyncUnavailable, JiraWriter, build_writer
from parrot.sdd.config import JiraSyncSettings, load_sdd_config
from parrot.sdd.scripts.brief_meta import parse_brief

_IDENTITY_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")
_JIRA_KEY_RE = re.compile(r"[A-Z][A-Z0-9]+-\d+\Z")
_SPEC_JIRA_RE = re.compile(r"^jira:[ \t]*[\"']?([^\s\"']+)", re.MULTILINE)
_SPEC_JIRA_BODY_RE = re.compile(r"^\*\*Jira\*\*:[ \t]*\[?([A-Z][A-Z0-9]+-\d+)\b", re.MULTILINE)
_RECEIPT_BRANCH = "sdd-jira-receipts"
_INTENT_PREFIX = "sdd/state/jira-auto/"
_MAX_CAS_ATTEMPTS = 5

logger = logging.getLogger(__name__)


class JiraAutoConfigError(ValueError):
    """The local automatic-Jira switch is missing or invalid."""


def _git(
    root: Path,
    *args: str,
    check: bool = True,
    env_extra: dict[str, str] | None = None,
    stdin: str | None = None,
) -> str:
    """Run Git in ``root`` and return stdout, rejecting incomplete history."""
    environment = dict(os.environ)
    environment["GIT_TERMINAL_PROMPT"] = "0"
    if env_extra:
        environment.update(env_extra)
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
        env=environment,
        input=stdin,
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

    if not source.name.endswith((".brief.md", ".plan.md")):
        raise ValueError(f"brief source must end in .brief.md or .plan.md: {source}")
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
    if _git(root, "log", "--all", "--format=%H", f"--find-object={blob}").strip():
        return True
    return _is_uncommitted_rename(root, source)


def _is_uncommitted_rename(root: Path, source: Path) -> bool:
    """Return whether ``source`` is an edited rename of a spec or brief in ``HEAD``, using a scratch index."""
    if not _git(root, "rev-parse", "--verify", "--quiet", "HEAD", check=False).strip():
        return False
    areas = [
        area
        for area in ("sdd/specs", "sdd/briefs")
        if (root / area).is_dir() or _git(root, "ls-tree", "HEAD", "--", area).strip()
    ]
    with tempfile.TemporaryDirectory(prefix="jira-auto-") as temporary:
        environment = {"GIT_INDEX_FILE": str(Path(temporary) / "index")}
        _git(root, "read-tree", "HEAD", env_extra=environment)
        _git(root, "add", "-A", "--", *areas, env_extra=environment)
        changes = _git(root, "diff", "--cached", "-M", "--name-status", "HEAD", "--", *areas, env_extra=environment)
    for line in changes.splitlines():
        fields = line.split("\t")
        if len(fields) == 3 and fields[0].startswith("R") and fields[2] == source.as_posix():
            logger.warning("No Jira ticket for %s: it renames %s", source, fields[1])
            return True
    return False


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


async def _group_features(primary: Path, issue_ids: set[str]) -> list[str]:
    """Return the feature groups owning ``issue_ids`` according to the shared ledger."""
    # Imported here: the ledger service is only needed by repair briefs.
    from parrot.knowledge.wiki.ledger.service import LedgerService

    service = LedgerService.from_dir(primary / ".parrot" / "ledger")
    rows = await service.list_issues(statuses=("open", "claimed", "closed", "superseded"))
    return sorted({row["feature_id"] for row in rows if row["issue_id"] in issue_ids and row.get("feature_id")})


def _reference_group_bugs(root: Path, primary: Path, source: Path, config: object) -> None:
    """Record the confirmed group Bug keys of a repair brief under its frontmatter."""
    meta = parse_brief(root / source, config=config)  # type: ignore[arg-type]
    issue_ids = {*meta.ledger_issues, *([meta.ledger_issue] if meta.ledger_issue else [])}
    path = root / source
    text = path.read_text(encoding="utf-8")
    end = text.find("\n---", 4) if text.startswith("---\n") else -1
    if not issue_ids or end < 0 or "\n**Jira group**:" in text:
        return
    tip = _fetch_receipt_tip(root)
    keys: list[str] = []
    for feature_id in asyncio.run(_group_features(primary, issue_ids)):
        if not _IDENTITY_RE.fullmatch(feature_id):
            continue
        receipt = _read_receipt(root, tip, {"namespace": "group", "identity": feature_id})
        if receipt and receipt.get("status") == "confirmed" and _JIRA_KEY_RE.fullmatch(receipt.get("key", "")):
            keys.append(receipt["key"])
    if not keys:
        logger.warning("No confirmed group Bug to reference from %s", source)
        return
    cut = end + len("\n---")
    path.write_text(f"{text[:cut]}\n\n**Jira group**: {', '.join(keys)}{text[cut:]}", encoding="utf-8")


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
        # A repair never creates a ticket: it names the Bug(s) of its issues' groups.
        if not _has_historical_source(root, relative_source):
            _reference_group_bugs(root, primary, relative_source, config)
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


def _published_tip(root: Path, ref: str) -> str:
    """Fetch and return the immutable commit currently published at ``ref``."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", ref) or any(
        token in ref for token in ("..", "//", "@{", ".lock")
    ):
        raise ValueError(f"invalid published ref: {ref!r}")
    advertised = _git(root, "ls-remote", "--heads", "origin", f"refs/heads/{ref}", check=False).split()
    if len(advertised) < 2 or advertised[1] != f"refs/heads/{ref}":
        raise RuntimeError(f"cannot resolve published ref origin/{ref}")
    tip = advertised[0]
    if not re.fullmatch(r"[0-9a-f]{40,64}", tip):
        raise RuntimeError(f"cannot resolve published ref origin/{ref}")
    _git(root, "fetch", "--no-tags", "origin", tip)
    return tip


def _committed_intents(root: Path, tip: str, identity: str | None) -> list[tuple[str, dict[str, str], str]]:
    """Read validated intents and source details from their immutable creation commits."""
    paths = _git(root, "ls-tree", "-r", "--name-only", tip, "--", _INTENT_PREFIX).splitlines()
    intents: list[tuple[str, dict[str, str], str]] = []
    for path in sorted(paths):
        if not path.startswith(_INTENT_PREFIX) or not path.endswith(".json"):
            continue
        try:
            raw = json.loads(_git(root, "show", f"{tip}:{path}"))
        except (json.JSONDecodeError, RuntimeError) as exc:
            raise ValueError(f"invalid published Jira intent {path}") from exc
        if not isinstance(raw, dict) or any(
            not isinstance(key, str) or not isinstance(value, str) for key, value in raw.items()
        ):
            raise ValueError(f"invalid published Jira intent {path}")
        intent = dict(raw)
        namespace = intent.get("namespace", "")
        intent_identity = intent.get("identity", "")
        expected = f"{_INTENT_PREFIX}{namespace}/{intent_identity}.json"
        if path != expected or not _IDENTITY_RE.fullmatch(namespace) or not _IDENTITY_RE.fullmatch(intent_identity):
            raise ValueError(f"unsafe published Jira intent {path}")
        if identity is not None and intent_identity != identity:
            continue
        source = intent.get("source", "")
        if namespace in {"spec", "brief"}:
            source_path = Path(source)
            if (
                source_path.is_absolute()
                or ".." in source_path.parts
                or source_path.parts[:2]
                not in {
                    ("sdd", "specs"),
                    ("sdd", "briefs"),
                }
            ):
                raise ValueError(f"unsafe source in published Jira intent {path}")
        creation_lines = _git(root, "log", "--reverse", "--diff-filter=A", "--format=%H", tip, "--", path).splitlines()
        if not creation_lines:
            raise ValueError(f"published Jira intent has no creation commit: {path}")
        creation_commit = creation_lines[0]
        source_text = _git(root, "show", f"{creation_commit}:{source}") if source else ""
        intents.append((path, intent, source_text))
    return intents


def _validate_intent(intent: dict[str, str], settings: JiraSyncSettings) -> None:
    """Reject stale project/type mappings before a receipt claim is written."""
    project = getattr(settings, "project", None)
    if intent.get("project") != project:
        raise ValueError(
            f"Jira auto intent targets project {intent.get('project')!r}, configured project is {project!r}"
        )
    allowed_types = {
        getattr(settings, "feature_issue_type", None),
        getattr(settings, "enhancement_issue_type", None),
        getattr(settings, "hotfix_issue_type", None),
        getattr(settings, "bug_issue_type", None),
    }
    if not intent.get("issue_type") or intent["issue_type"] not in allowed_types:
        raise ValueError(f"Jira project {project} rejects unmapped issue type {intent.get('issue_type')!r}")
    adopted_key = intent.get("adopted_key")
    if adopted_key and not _JIRA_KEY_RE.fullmatch(adopted_key):
        raise ValueError(f"invalid adopted Jira key for project {project}")


def _normalize_remote(remote: str) -> str:
    """Reduce SSH, scp-like and HTTPS spellings of one repository URL to ``host/path``."""
    scp = re.fullmatch(r"(?:[^@/]+@)?([^/:]+):(?!//)(.+)", remote)
    if scp:
        host, path = scp.groups()
    else:
        url = re.fullmatch(r"[a-z+]+://(?:[^@/]+@)?([^/:]*)(?::\d+)?(/.*)", remote)
        if not url:
            return remote
        host, path = url.groups()
    return f"{host.lower()}/{path.strip('/').removesuffix('.git')}"


def _remote_identity(root: Path) -> str:
    """Return a stable, non-sensitive identifier for the repository remote."""
    remote = _git(root, "remote", "get-url", "origin").strip()
    if not remote:
        raise RuntimeError("origin has no configured URL")
    return hashlib.sha256(_normalize_remote(remote).encode("utf-8")).hexdigest()[:12]


def _dedupe_label(root: Path, intent: dict[str, str], prefix: str) -> str:
    """Build the repository-, namespace- and identity-scoped Jira label."""
    identity_hash = hashlib.sha256(intent["identity"].encode("utf-8")).hexdigest()[:16]
    return f"{prefix}-sdd-{_remote_identity(root)}-{intent['namespace']}-{identity_hash}"


def _fetch_receipt_tip(root: Path) -> str | None:
    """Fetch the receipt branch and return its current tip, or ``None`` before first use."""
    advertised = _git(root, "ls-remote", "--heads", "origin", f"refs/heads/{_RECEIPT_BRANCH}", check=False).split()
    if len(advertised) < 2 or advertised[1] != f"refs/heads/{_RECEIPT_BRANCH}":
        return None
    tip = advertised[0]
    if not re.fullmatch(r"[0-9a-f]{40,64}", tip):
        raise RuntimeError("remote Jira receipt branch has an invalid tip")
    _git(root, "fetch", "--no-tags", "origin", tip)
    return tip


def _receipt_path(intent: dict[str, str]) -> str:
    """Return the journal path for one validated intent."""
    return f"receipts/{intent['namespace']}/{intent['identity']}.json"


def _read_receipt(root: Path, tip: str | None, intent: dict[str, str]) -> dict[str, str] | None:
    """Read one receipt from a fetched journal tip."""
    if tip is None:
        return None
    payload = _git(root, "show", f"{tip}:{_receipt_path(intent)}", check=False)
    if not payload:
        return None
    try:
        raw = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"invalid Jira receipt for {intent['namespace']}/{intent['identity']}") from exc
    if not isinstance(raw, dict) or any(
        not isinstance(key, str) or not isinstance(value, str) for key, value in raw.items()
    ):
        raise RuntimeError(f"invalid Jira receipt for {intent['namespace']}/{intent['identity']}")
    return dict(raw)


def _build_commit(root: Path, parent: str | None, path: str, content: str, message: str) -> str:
    """Build a one-path commit against ``parent`` without touching the checkout index."""
    with tempfile.TemporaryDirectory(prefix="jira-auto-") as temporary:
        environment = {"GIT_INDEX_FILE": str(Path(temporary) / "index")}
        blob = _git(root, "hash-object", "-w", "--stdin", stdin=content).strip()
        if parent is not None:
            _git(root, "read-tree", parent, env_extra=environment)
        _git(root, "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env_extra=environment)
        tree = _git(root, "write-tree", env_extra=environment).strip()
        parent_args = ("-p", parent) if parent is not None else ()
        return _git(root, "commit-tree", tree, *parent_args, "-m", message).strip()


def _push_cas(root: Path, commit: str, branch: str) -> bool:
    """Push ``commit``, a child of the observed tip, as a fast-forward only compare-and-swap."""
    result = subprocess.run(
        ["git", "push", "--porcelain", "origin", f"{commit}:refs/heads/{branch}"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    return result.returncode == 0


def _write_receipt(root: Path, parent: str | None, intent: dict[str, str], receipt: dict[str, str]) -> bool:
    """Compare-and-swap one sanitized receipt onto the shared journal branch."""
    content = json.dumps(receipt, indent=2, sort_keys=True) + "\n"
    commit = _build_commit(root, parent, _receipt_path(intent), content, "sdd: update Jira publication receipt")
    return _push_cas(root, commit, _RECEIPT_BRANCH)


def _source_summary(intent: dict[str, str], source_text: str) -> tuple[str, str]:
    """Extract a bounded title and concise description from immutable source text.

    Frontmatter (whose ``#`` lines are YAML comments) and HTML comments are ignored.
    The description comes from the motivation or problem section when there is one.
    """
    block = _frontmatter(source_text)
    body = source_text[len(block) + 8 :] if block else source_text
    body = re.sub(r"<!--.*?-->", "", body, flags=re.DOTALL)
    title = next((line[2:].strip() for line in body.splitlines() if line.startswith("# ") and line[2:].strip()), "")
    title = title or intent["identity"]
    paragraphs: list[tuple[bool, str]] = []
    pending: list[str] = []
    motivating = False
    for line in [*body.splitlines(), ""]:
        heading = line.startswith("#")
        if line.strip() and not heading:
            pending.append(line.strip())
            continue
        if pending:
            paragraphs.append((motivating, " ".join(pending)))
            pending = []
        if heading:
            motivating = "motivation" in line.lower() or "problem" in line.lower()
    # Metadata blocks (``**Feature ID**: ...``), quoted guidance and rules are not prose.
    usable = [(wanted, part) for wanted, part in paragraphs if not part.startswith(("**", ">", "---"))]
    prose = next((part for wanted, part in usable if wanted), usable[0][1] if usable else "")
    summary = f"[{intent['identity']}] {title}"[:255]
    description = f"SDD {intent['namespace']}: {intent['identity']}\nSource: {intent.get('source', 'shared ledger')}"
    if prose:
        description = f"{description}\n\n{prose[:1000]}"
    return summary, description


def _linked_source(text: str, namespace: str, key: str) -> str | None:
    """Return source text carrying ``key`` in its frontmatter, or ``None`` for conflicting metadata."""
    field = "jira" if namespace == "spec" else "jira_issue_key"
    end = text.find("\n---", 4) if text.startswith("---\n") else -1
    if end < 0:
        return None
    header, rest = text[:end], text[end:]
    match = re.search(rf"^{field}:[ \t]*(.*)$", header, re.MULTILINE)
    if match is None:
        return f"{header[:4]}{field}: {key}\n{header[4:]}{rest}"
    if match.group(1).strip().strip("\"'") not in {"", "null", "~", key}:
        return None
    return f"{header[: match.start()]}{field}: {key}{header[match.end() :]}{rest}"


def _push_link(root: Path, ref: str, intent: dict[str, str], key: str) -> bool:
    """Retry a focused metadata commit independently of Jira creation."""
    if intent["namespace"] not in {"spec", "brief"}:
        return True
    source = intent.get("source", "")
    for _ in range(_MAX_CAS_ATTEMPTS):
        tip = _published_tip(root, ref)
        if not _git(root, "ls-tree", tip, "--", source).strip():
            logger.warning("Jira %s is confirmed; source %s is gone from %s, so it stays unlinked", key, source, ref)
            return True
        current = _git(root, "show", f"{tip}:{source}")
        linked = _linked_source(current, intent["namespace"], key)
        if linked is None:
            logger.warning("Jira %s is confirmed but source %s contains conflicting metadata", key, source)
            return False
        if linked == current:
            return True
        commit = _build_commit(root, tip, source, linked, f"sdd: link {intent['identity']} to {key}")
        if _push_cas(root, commit, ref):
            return True
    logger.warning("Jira %s is confirmed but its source link is still pending", key)
    return False


async def _search(writer: JiraWriter, label: str, intent: dict[str, str]) -> tuple[str, str | None]:
    """Search without converting errors or multiple matches into permission to create."""
    try:
        matches = await writer.find_by_label(label)
    except Exception:  # noqa: BLE001 - transport/auth details must not enter receipts
        logger.warning("Jira search failed for %s/%s", intent["namespace"], intent["identity"])
        return "error", None
    valid = [key for key in matches if _JIRA_KEY_RE.fullmatch(key)]
    if len(matches) != len(valid) or len(valid) > 1:
        logger.warning("Jira search is ambiguous for %s/%s", intent["namespace"], intent["identity"])
        return "conflict", None
    return ("found", valid[0]) if valid else ("empty", None)


async def _dispatch_intent(
    root: Path,
    ref: str,
    intent: dict[str, str],
    source_text: str,
    writer: JiraWriter,
    settings: JiraSyncSettings,
) -> int:
    """Claim, deliver, confirm and link one immutable intent."""
    label = await asyncio.to_thread(_dedupe_label, root, intent, settings.label_prefix)
    claim_id = secrets.token_hex(12)
    for _ in range(_MAX_CAS_ATTEMPTS):
        tip = await asyncio.to_thread(_fetch_receipt_tip, root)
        receipt = await asyncio.to_thread(_read_receipt, root, tip, intent)
        if receipt and receipt.get("status") == "confirmed":
            key = receipt.get("key", "")
            if not _JIRA_KEY_RE.fullmatch(key):
                logger.warning(
                    "Confirmed receipt contains an invalid key for %s/%s", intent["namespace"], intent["identity"]
                )
                return 1
            return 0 if await asyncio.to_thread(_push_link, root, ref, intent, key) else 1
        if receipt and receipt.get("status") == "sending":
            search_status, key = await _search(writer, label, intent)
            if search_status != "found" or key is None:
                return 1
            confirmed = {**receipt, "status": "confirmed", "key": key}
            if await asyncio.to_thread(_write_receipt, root, tip, intent, confirmed):
                return 0 if await asyncio.to_thread(_push_link, root, ref, intent, key) else 1
            continue

        # Validated only before a new claim: a changed mapping never affects already claimed work.
        try:
            _validate_intent(intent, settings)
        except ValueError as exc:
            logger.warning("Jira intent %s/%s is not dispatchable: %s", intent["namespace"], intent["identity"], exc)
            return 1

        adopted_key = intent.get("adopted_key")
        if adopted_key:
            confirmed = {
                "identity": intent["identity"],
                "key": adopted_key,
                "namespace": intent["namespace"],
                "status": "confirmed",
            }
            if await asyncio.to_thread(_write_receipt, root, tip, intent, confirmed):
                return 0 if await asyncio.to_thread(_push_link, root, ref, intent, adopted_key) else 1
            continue

        search_status, key = await _search(writer, label, intent)
        if search_status in {"error", "conflict"}:
            return 1
        if search_status == "found" and key is not None:
            confirmed = {
                "identity": intent["identity"],
                "key": key,
                "namespace": intent["namespace"],
                "status": "confirmed",
            }
            if await asyncio.to_thread(_write_receipt, root, tip, intent, confirmed):
                return 0 if await asyncio.to_thread(_push_link, root, ref, intent, key) else 1
            continue

        sending = {
            "claim_id": claim_id,
            "identity": intent["identity"],
            "namespace": intent["namespace"],
            "status": "sending",
        }
        if not await asyncio.to_thread(_write_receipt, root, tip, intent, sending):
            continue
        summary, description = _source_summary(intent, source_text)
        try:
            key = await writer.create(
                issue_type=intent["issue_type"],
                summary=summary,
                description=description,
                labels=[label],
                parent_key=None,
            )
        except Exception as exc:  # noqa: BLE001 - distinguish a definitive Jira rejection from an uncertain write
            status_code = getattr(exc, "status_code", None)
            # The toolkit refuses an unknown type or a bad template with ValueError before any POST.
            # A JSON decode error is also a ValueError, but it happens after the request was sent.
            refused = isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError)
            unauthorized = isinstance(exc, JiraSyncUnavailable) or status_code == 403
            if unauthorized or refused or status_code == 400:
                detail = (
                    f"not authorized to create in project {intent['project']}"
                    if unauthorized
                    else f"project {intent['project']} rejected type {intent['issue_type']}"
                )
                latest = await asyncio.to_thread(_fetch_receipt_tip, root)
                current = await asyncio.to_thread(_read_receipt, root, latest, intent)
                if current and current.get("claim_id") == claim_id and current.get("status") == "sending":
                    rejected = {**current, "status": "rejected", "detail": detail}
                    await asyncio.to_thread(_write_receipt, root, latest, intent, rejected)
                logger.warning("Jira create refused: %s", detail)
            else:
                logger.warning(
                    "Jira create outcome is uncertain for %s/%s; check Jira, then run "
                    "`parrot sdd jira reconcile`",
                    intent["namespace"],
                    intent["identity"],
                )
            return 1
        if not _JIRA_KEY_RE.fullmatch(key):
            logger.warning("Jira returned an invalid key for %s/%s", intent["namespace"], intent["identity"])
            return 1
        latest = await asyncio.to_thread(_fetch_receipt_tip, root)
        current = await asyncio.to_thread(_read_receipt, root, latest, intent)
        if not current or current.get("claim_id") != claim_id or current.get("status") != "sending":
            logger.warning("Jira %s was created but its sending claim changed", key)
            return 1
        confirmed = {**current, "status": "confirmed", "key": key}
        if not await asyncio.to_thread(_write_receipt, root, latest, intent, confirmed):
            logger.warning("Jira %s was created but confirmation is pending", key)
            return 1
        return 0 if await asyncio.to_thread(_push_link, root, ref, intent, key) else 1
    logger.warning("Jira receipt contention did not settle for %s/%s", intent["namespace"], intent["identity"])
    return 1


async def dispatch(root: Path, ref: str, *, identity: str | None = None) -> int:
    """Publish or reconcile eligible intents and return their recovery status."""
    if identity is not None and not _IDENTITY_RE.fullmatch(identity):
        raise ValueError(f"unsafe Jira intent identity: {identity!r}")
    primary = await asyncio.to_thread(_primary_checkout, root)
    if not await asyncio.to_thread(_enabled, primary):
        return 0
    tip = await asyncio.to_thread(_published_tip, root, ref)
    config = await asyncio.to_thread(load_sdd_config, primary)
    if config.issue_tracker != "jira" or config.jira is None:
        return 0
    intents = await asyncio.to_thread(_committed_intents, root, tip, identity)
    if not intents:
        return 0
    writer = await asyncio.to_thread(build_writer, config.jira)
    pending = 0
    for _, intent, source_text in intents:
        pending |= await _dispatch_intent(root, ref, intent, source_text, writer, config.jira)
    return 1 if pending else 0


def reconcile(root: Path, namespace: str, identity: str, *, key: str | None = None) -> int:
    """Settle one uncertain ``sending`` claim after an operator has checked Jira.

    Args:
        root: Publishing checkout.
        namespace: Intent namespace (``spec``, ``brief`` or ``group``).
        identity: Intent identity within the namespace.
        key: The ticket that exists for this claim; ``None`` releases the claim so dispatch may create one.

    Returns:
        ``0`` when the receipt was updated, ``1`` when there is no ``sending`` claim to settle.
    """
    if not _IDENTITY_RE.fullmatch(namespace) or not _IDENTITY_RE.fullmatch(identity):
        raise ValueError(f"unsafe Jira intent identity: {namespace!r}/{identity!r}")
    if key is not None and not _JIRA_KEY_RE.fullmatch(key):
        raise ValueError(f"invalid Jira key: {key!r}")
    intent = {"namespace": namespace, "identity": identity}
    for _ in range(_MAX_CAS_ATTEMPTS):
        tip = _fetch_receipt_tip(root)
        receipt = _read_receipt(root, tip, intent)
        if not receipt or receipt.get("status") != "sending":
            logger.warning("No uncertain Jira claim for %s/%s", namespace, identity)
            return 1
        if key is None:
            settled = {**receipt, "status": "rejected", "detail": "released by operator"}
        else:
            settled = {**receipt, "status": "confirmed", "key": key}
        if _write_receipt(root, tip, intent, settled):
            return 0
    logger.warning("Jira receipt contention did not settle for %s/%s", namespace, identity)
    return 1


def main(argv: Sequence[str] | None = None) -> int:
    """Run prepare, dispatch or reconcile in the publishing checkout."""
    parser = argparse.ArgumentParser(prog="parrot sdd jira")
    commands = parser.add_subparsers(dest="command", required=True)
    prepare_parser = commands.add_parser("prepare")
    prepare_parser.add_argument("source", type=Path)
    prepare_parser.add_argument("--work-kind", required=True, choices=("feature", "enhancement", "hotfix"))
    dispatch_parser = commands.add_parser("dispatch")
    dispatch_parser.add_argument("--ref", required=True)
    dispatch_parser.add_argument("--identity")
    reconcile_parser = commands.add_parser(
        "reconcile",
        help="settle an uncertain claim; check Jira first and make sure no dispatch is running",
    )
    reconcile_parser.add_argument("--namespace", required=True, choices=("spec", "brief", "group"))
    reconcile_parser.add_argument("--identity", required=True)
    outcome = reconcile_parser.add_mutually_exclusive_group(required=True)
    outcome.add_argument("--key", help="the ticket that was created for this claim")
    outcome.add_argument("--release", action="store_true", help="Jira has no ticket: allow dispatch to create it")
    arguments = parser.parse_args(argv)
    root = Path.cwd()
    try:
        if arguments.command == "prepare":
            path = prepare(root, arguments.source, work_kind=arguments.work_kind)
            if path is not None:
                sys.stdout.write(f"{path}\n")
            return 0
        if arguments.command == "reconcile":
            status = reconcile(root, arguments.namespace, arguments.identity, key=arguments.key)
            if status == 0:
                sys.stdout.write("confirmed; run dispatch to link\n" if arguments.key else "released\n")
            return status
        status = asyncio.run(dispatch(root, arguments.ref, identity=arguments.identity))
        sys.stdout.write("handled\n" if status == 0 else "pending\n")
        return status
    except Exception as exc:  # noqa: BLE001 - CLI boundary reports diagnostics without a traceback or secret payload
        logger.error("Jira automatic publication failed: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
