"""Durable, bounded local closure operations and claim bindings."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import stat
import subprocess
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import islice
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

from pydantic import BaseModel, ConfigDict

from parrot.flows.dev_loop.sdd_coder.evidence import ExecutionEvidenceStore
from parrot.knowledge.wiki.ledger.outbox import _atomic_write_bytes
from parrot.knowledge.wiki.ledger.resolution_models import ClaimBinding, ClosureIntent, ClosureReceipt

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX host
    fcntl = None

_MANIFEST_LIMIT = 2 * 1024**2
_ARTIFACT_LIMIT = 8 * 1024**2
_EVIDENCE_LIMIT = 64 * 1024**2
_ENUMERATION_LIMIT = 10_000
_OPERATION_ID = re.compile(r"[a-f0-9]{64}")
_REVISION_ID = re.compile(r"[a-f0-9]{12}")
_VERDICT_MEDIA_TYPE = "application/vnd.parrot.closure-verdict+json"

#: Scan key for claim bindings left unread once the shared entry limit is spent. Not a path: never quarantined.
CLAIMS_LIMIT_ENTRY = "limit:claims"


class _EntryLimitExceeded(ValueError):
    """A directory holds more entries than the caller may enumerate."""


class _Manifest(BaseModel):
    """Keep immutable inputs and local snapshot locators together."""

    model_config = ConfigDict(extra="forbid")
    intent: ClosureIntent
    snapshots: list[str]


class _Snapshot(BaseModel):
    """Preserve the exact verified bytes inside a JSON evidence artifact."""

    model_config = ConfigDict(extra="forbid")
    content_base64: str


@dataclass(frozen=True)
class ClosureScan:
    """Readable operations and paths of records that could not be read."""

    operations: dict[str, tuple[ClosureIntent, ClosureReceipt]]
    unreadable: dict[str, str]


def _digest(data: bytes) -> str:
    """Hash bytes used for identity or a compare-and-swap."""
    return hashlib.sha256(data).hexdigest()


def _json_bytes(value: object, *, ensure_ascii: bool = True) -> bytes:
    """Encode canonical JSON, with UTF-8 output for evidence-store payloads."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=ensure_ascii, allow_nan=False).encode(
        "utf-8"
    )


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject ambiguous JSON object keys."""
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _check_path(path: Path) -> Path:
    """Reject symlinks in a local path, including dangling links and ancestors."""
    for entry in (*reversed(path.parents), path):
        if entry.is_symlink():
            raise ValueError(f"closure path is a symlink: {entry}")
    return path


def _fsync_directory(path: Path) -> None:
    """Flush directory metadata and surface failures to the caller."""
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _mkdir_durable(path: Path) -> None:
    """Flush each newly created directory entry before using it."""
    _check_path(path)
    if not path.is_dir():
        _mkdir_durable(path.parent)
        path.mkdir(exist_ok=True)
    if path != path.parent:
        _fsync_directory(path.parent)


def _read(path: Path, limit: int) -> bytes:
    """Read a confined regular file with a hard byte limit."""
    fd = os.open(_check_path(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"closure record is not a regular file: {path}")
        if info.st_size > limit:
            raise ValueError(f"closure record exceeds size limit: {path}")
        data = handle.read(limit + 1)
        if len(data) > limit:
            raise ValueError(f"closure record exceeds size limit: {path}")
    return data


def _entries(path: Path, limit: int = _ENUMERATION_LIMIT) -> list[Path]:
    """Snapshot a bounded directory in deterministic name order."""
    _check_path(path)
    try:
        with os.scandir(path) as scan:
            entries = [Path(entry.path) for entry in islice(scan, limit + 1)]
    except FileNotFoundError:
        return []
    if len(entries) > limit:
        raise _EntryLimitExceeded(f"closure enumeration exceeds entry limit: {path}")
    return sorted(entries)


def _lock_file(path: Path) -> int:
    """Acquire one process lock without waiting and return its owning descriptor."""
    if fcntl is None:
        raise ValueError("closure storage requires POSIX file locking")
    _mkdir_durable(path.parent)
    fd = os.open(_check_path(path), os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"closure lock is not a regular file: {path}")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BaseException:
        os.close(fd)
        raise
    return fd


@contextmanager
def _locked(path: Path) -> Iterator[None]:
    """Release a synchronous writer's process lock on every exit path."""
    fd = _lock_file(path)
    try:
        yield
    finally:
        os.close(fd)


def _git(directory: Path, *args: str, git_dir: bool = False, input_text: str | None = None, timeout: float = 15) -> str:
    """Run a bounded local Git command with explicit repository selection."""
    env = os.environ.copy()
    for name in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_COMMON_DIR",
        "GIT_NAMESPACE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    ):
        env.pop(name, None)
    env.update(GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1")
    location = [f"--git-dir={directory}"] if git_dir else ["-C", str(directory)]
    return subprocess.run(
        ["git", *location, *args],
        capture_output=True,
        check=True,
        input=input_text,
        text=True,
        errors="surrogateescape",
        timeout=timeout,
        env=env,
    ).stdout


def repository_id(root: Path) -> Path:
    """Resolve the Git directory shared by every linked worktree."""
    return Path(_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip("\n")).resolve(strict=True)


def commit_id(root: Path, ref: str) -> str:
    """Resolve an exact commit without accepting ref text as an option."""
    sha = _git(root, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").strip()
    if not re.fullmatch(r"[a-f0-9]{40}", sha):
        raise ValueError("Expected a full SHA-1 commit ID.")
    return sha


def tree_entry(root: Path, commit: str, path: str) -> tuple[str, str] | None:
    """Read one literal file's Git mode and blob, or None when absent."""
    entry = _git(root, "--literal-pathspecs", "ls-tree", "-z", "--full-tree", commit, "--", path)
    if not entry:
        return None
    mode, kind, oid = entry.split("\t", 1)[0].split()
    if kind != "blob" or mode not in {"100644", "100755"}:
        raise ValueError(f"{path!r} is not a regular Git file at {commit}.")
    _git(root, "cat-file", "-e", f"{oid}^{{blob}}")
    return mode, oid


def _pins(repository: Path, intent: ClosureIntent) -> None:
    """Atomically verify or create both unsymbolic refs, then flush their directories."""
    prefix = f"refs/parrot/ledger-closure/{intent.operation_id}"
    refs = {f"{prefix}/base": intent.base_sha, f"{prefix}/head": intent.head_sha}
    for name in refs:
        _check_path(repository / name)
    directories = [
        repository / prefix,
        repository / "refs/parrot/ledger-closure",
        repository / "refs/parrot",
        repository / "refs",
        _check_path(repository / "reftable"),
        repository,
    ]
    existing = {}
    rows = _git(repository, "for-each-ref", "--format=%(refname)%00%(objectname)%00%(symref)", *refs, git_dir=True)
    for line in rows.splitlines():
        name, oid, target = line.split("\0")
        existing[name] = (oid, target)
    commands = ["start"]
    for name, sha in refs.items():
        if existing.get(name, (sha, "")) != (sha, ""):
            raise ValueError(f"conflicting closure Git pin: {name}")
        if _git(repository, "cat-file", "-t", sha, git_dir=True).strip() != "commit":
            raise ValueError(f"closure Git object is not a commit: {sha}")
        verb = "verify" if name in existing else "create"
        commands.extend(("option no-deref", f"{verb} {name} {sha}"))
    commands.extend(("prepare", "commit", ""))
    _git(
        repository,
        "-c",
        "core.fsync=reference",
        "-c",
        "core.fsyncMethod=fsync",
        "-c",
        "core.hooksPath=/dev/null",
        "update-ref",
        "--stdin",
        git_dir=True,
        input_text="\n".join(commands),
    )
    for path in directories:
        if _check_path(path).is_dir():
            _fsync_directory(path)


def _evidence_key(operation_id: str) -> str:
    """Derive a deterministic evidence execution UUID for this operation."""
    return str(uuid5(NAMESPACE_URL, f"parrot:ledger-closure:{operation_id}"))


def _snapshot_path(directory: Path, key: str, digest: str) -> Path:
    """Build the evidence store's confined content-addressed artifact path."""
    if not _OPERATION_ID.fullmatch(digest):
        raise ValueError("invalid closure snapshot hash")
    return directory / "executions" / key / "artifacts" / f"{digest}.json"


def _check_evidence(intent: ClosureIntent, index: int, data: bytes) -> None:
    """Check original bytes and the revision binding of review and verdict records."""
    ref = intent.validation.artifacts[index - 1] if index else intent.validation.review
    if len(data) != ref.size_bytes or _digest(data) != ref.sha256:
        raise ValueError("closure evidence size or hash mismatch")
    if index == 0 or ref.media_type == _VERDICT_MEDIA_TYPE:
        payload = json.loads(data, object_pairs_hook=_unique_pairs)
        if not isinstance(payload, dict) or payload.get("head_sha") != intent.validation.head_sha:
            raise ValueError("closure evidence revision mismatch")
        if index != 0:
            expected = {
                "schema_version": 1,
                "head_sha": intent.validation.head_sha,
                "verdict": intent.validation.verdict,
            }
            if _json_bytes(payload) != _json_bytes(expected):
                raise ValueError("invalid closure verdict artifact")


def _initial_receipt(operation_id: str, *, interrupted: bool = False) -> ClosureReceipt:
    """Represent preparation, including a manifest awaiting pin publication."""
    return ClosureReceipt(
        operation_id=operation_id,
        phase="prepared",
        issue_results={},
        event_ids={},
        pr_number=None,
        integration_sha=None,
        observed_base_sha=None,
        error_code="preparation_incomplete" if interrupted else None,
        detail="Retry preparation to verify and publish Git pins." if interrupted else "",
    )


class ClosureStore:
    """Persist immutable evidence and mutable CAS receipts outside feature worktrees."""

    def __init__(self, ledger_dir: Path) -> None:
        """Bind one absolute ledger directory without creating it."""
        self._ledger_dir = Path(ledger_dir).absolute()
        if ".." in self._ledger_dir.parts:
            raise ValueError("closure storage requires a canonical ledger directory")
        self._root = self._ledger_dir / "closure"
        self._operations = self._root / "operations"
        self._claims = self._root / "claims"

    @staticmethod
    def _operation_id(intent: ClosureIntent) -> str:
        """Derive an identity from canonical immutable inputs, including provenance."""
        payload = intent.model_dump(mode="json", exclude={"operation_id"})
        payload["resolutions"].sort(key=lambda row: row["issue_id"])
        payload["plan"]["candidates"].sort(key=lambda row: row["issue_id"])
        return _digest(_json_bytes(payload))

    def _operation_dir(self, operation_id: str) -> Path:
        """Validate an operation identifier before using it as a path component."""
        if not _OPERATION_ID.fullmatch(operation_id):
            raise ValueError("invalid closure operation ID")
        return self._operations / operation_id

    def _operation_lock(self, operation_id: str) -> Path:
        """Use the same lock for preparation and receipt writes."""
        return self._root / "locks" / f"{operation_id}.lock"

    def _stage_dir(self, directory: Path) -> Path:
        """Locate an operation's recoverable, unpublished evidence directory."""
        return directory.with_name(f".{directory.name}.staging")

    def _verify_intent(self, intent: ClosureIntent, operation_id: str) -> None:
        """Check immutable identity, repository spelling and bounded evidence references."""
        if intent.operation_id != operation_id or self._operation_id(intent) != operation_id:
            raise ValueError("closure operation ID does not match immutable inputs")
        if (
            not Path(intent.repository).is_absolute()
            or os.path.normpath(intent.repository) != intent.repository
            or "\0" in intent.repository
        ):
            raise ValueError("closure repository identity must be an absolute canonical path")
        plan = intent.plan
        intent_identity = (intent.repository, intent.feature_key, intent.base_sha, intent.head_sha)
        if (plan.repository, plan.feature_key, plan.base_sha, plan.head_sha) != intent_identity:
            raise ValueError("closure plan identity does not match immutable inputs")
        refs = [intent.validation.review, *intent.validation.artifacts]
        if any(ref.size_bytes > _ARTIFACT_LIMIT for ref in refs):
            raise ValueError("closure artifact exceeds size limit")
        if sum(ref.size_bytes for ref in refs) > _EVIDENCE_LIMIT:
            raise ValueError("closure evidence exceeds total size limit")
        verdicts = [ref for ref in intent.validation.artifacts if ref.media_type == _VERDICT_MEDIA_TYPE]
        if len(verdicts) != int(intent.validation.verdict is not None) or any(
            ref.relative_path == intent.validation.review.relative_path for ref in verdicts
        ):
            raise ValueError("invalid closure verdict references")
        if any(".git" in Path(ref.relative_path).parts or re.match(r"^[A-Za-z]:", ref.relative_path) for ref in refs):
            raise ValueError("unsafe closure evidence path")

    def _load_manifest(self, directory: Path, operation_id: str) -> ClosureIntent:
        """Validate the manifest and every persisted evidence snapshot."""
        raw = _read(directory / "manifest.json", _MANIFEST_LIMIT)
        manifest = _Manifest.model_validate_json(raw, strict=True)
        if raw != _json_bytes(manifest.model_dump(mode="json")):
            raise ValueError("closure manifest is not canonical")
        intent = manifest.intent
        self._verify_intent(intent, operation_id)
        if len(manifest.snapshots) != 1 + len(intent.validation.artifacts):
            raise ValueError("closure snapshot count does not match evidence references")
        remaining = _EVIDENCE_LIMIT
        key = _evidence_key(operation_id)
        for index, digest in enumerate(manifest.snapshots):
            data = _read(_snapshot_path(directory, key, digest), min(_ARTIFACT_LIMIT, remaining))
            remaining -= len(data)
            if _digest(data) != digest:
                raise ValueError("closure snapshot hash mismatch")
            snapshot = _Snapshot.model_validate_json(data, strict=True)
            _check_evidence(intent, index, base64.b64decode(snapshot.content_base64, validate=True))
        return intent

    def _stage_evidence(self, stage: Path, intent: ClosureIntent, repo_root: Path) -> None:
        """Verify and budget all inputs before publishing an immutable recovery manifest."""
        snapshots: dict[str, _Snapshot] = {}
        digests = []
        remaining = _EVIDENCE_LIMIT
        for index, ref in enumerate([intent.validation.review, *intent.validation.artifacts]):
            data = _read(repo_root / ref.relative_path, ref.size_bytes)
            _check_evidence(intent, index, data)
            snapshot = _Snapshot(content_base64=base64.b64encode(data).decode("ascii"))
            encoded = _json_bytes(snapshot.model_dump(mode="json"), ensure_ascii=False)
            if len(encoded) > min(_ARTIFACT_LIMIT, remaining):
                raise ValueError("stored closure evidence exceeds size limit")
            remaining -= len(encoded)
            digest = _digest(encoded)
            snapshots[digest] = snapshot
            digests.append(digest)
        manifest = _json_bytes(_Manifest(intent=intent, snapshots=digests).model_dump(mode="json"))
        if len(manifest) > _MANIFEST_LIMIT:
            raise ValueError("closure manifest exceeds size limit")
        key = _evidence_key(intent.operation_id)
        _mkdir_durable(_snapshot_path(stage, key, digests[0]).parent)
        _check_path(stage / "executions" / key / ".artifacts.lock")

        async def publish() -> None:
            """Use the evidence store to publish each verified snapshot."""
            store = ExecutionEvidenceStore(stage)
            for digest, snapshot in snapshots.items():
                path = _snapshot_path(stage, key, digest)
                try:
                    prior = await asyncio.to_thread(_read, path, _ARTIFACT_LIMIT)
                except FileNotFoundError:
                    prior = None
                if prior is not None and _digest(prior) != digest:
                    raise ValueError("staged closure snapshot hash mismatch")
                ref = await store.put_artifact(key, snapshot)
                if ref.sha256 != digest or ref.relative_path != path.relative_to(stage).as_posix():
                    raise ValueError("closure evidence store returned a mismatched reference")

        asyncio.run(publish())
        _fsync_directory(_snapshot_path(stage, key, digests[0]).parent)
        _atomic_write_bytes(_check_path(stage / "manifest.json"), manifest)

    def _prepare(self, intent: ClosureIntent, repo_root: Path) -> ClosureIntent:
        """Serialize preparation and resume from a validated manifest when available."""
        intent = ClosureIntent.model_validate(intent.model_dump(), strict=True)
        intent.resolutions.sort(key=lambda row: row.issue_id)
        intent.plan.candidates.sort(key=lambda row: row.issue_id)
        directory = self._operation_dir(intent.operation_id)
        self._verify_intent(intent, intent.operation_id)
        if len(_json_bytes(intent.model_dump(mode="json"))) > _MANIFEST_LIMIT:
            raise ValueError("closure manifest exceeds size limit")
        repo_root = repo_root.resolve(strict=True)
        repository = Path(_git(repo_root, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip("\n"))
        repository = repository.resolve(strict=True)
        if str(repository) != intent.repository:
            raise ValueError("closure repository identity mismatch")
        if repository not in (repo_root, repo_root / ".git") and self._root.is_relative_to(repo_root):
            raise ValueError("closure storage cannot be inside a linked worktree")
        with _locked(self._operation_lock(intent.operation_id)):
            if _check_path(directory).exists():
                stored, receipt, _ = self._load(directory, intent.operation_id)
            else:
                _mkdir_durable(self._operations)
                stage = _check_path(self._stage_dir(directory))
                if not _check_path(stage / "manifest.json").exists():
                    self._stage_evidence(stage, intent, repo_root)
                stored = self._load_manifest(stage, intent.operation_id)
                receipt = _initial_receipt(intent.operation_id, interrupted=True)
                marker = _check_path(stage / "receipt.json")
                marker_bytes = _json_bytes(receipt.model_dump(mode="json"))
                if marker.exists():
                    if _read(marker, _MANIFEST_LIMIT) != marker_bytes:
                        raise ValueError("invalid staged closure receipt")
                else:
                    _atomic_write_bytes(marker, marker_bytes)
                _fsync_directory(stage)
                stage.rename(directory)
            if stored != intent:
                raise ValueError("conflicting immutable closure intent")
            _fsync_directory(self._operations)
            _pins(repository, stored)
            if receipt.error_code == "preparation_incomplete":
                prepared = _initial_receipt(intent.operation_id)
                _atomic_write_bytes(
                    _check_path(directory / "receipt.json"), _json_bytes(prepared.model_dump(mode="json"))
                )
            _fsync_directory(directory)
            return stored

    async def prepare(self, intent: ClosureIntent, *, repo_root: Path) -> ClosureIntent:
        """Publish bounded evidence and pins durably; identical input is idempotent."""
        return await asyncio.to_thread(self._prepare, intent, repo_root)

    def _load(self, directory: Path, operation_id: str) -> tuple[ClosureIntent, ClosureReceipt, str]:
        """Read a consistent immutable manifest and one atomic receipt version."""
        intent = self._load_manifest(directory, operation_id)
        raw = _read(directory / "receipt.json", _MANIFEST_LIMIT)
        receipt = ClosureReceipt.model_validate_json(raw, strict=True)
        if receipt.operation_id != operation_id or raw != _json_bytes(receipt.model_dump(mode="json")):
            raise ValueError("malformed closure receipt or operation ID mismatch")
        if receipt.error_code == "preparation_incomplete" and receipt != _initial_receipt(
            operation_id, interrupted=True
        ):
            raise ValueError("invalid interrupted closure receipt")
        return intent, receipt, _digest(raw)

    def _load_visible(self, operation_id: str) -> tuple[ClosureIntent, ClosureReceipt]:
        """Read a published operation or a staged intent whose evidence is complete."""
        directory = self._operation_dir(operation_id)
        if not _check_path(directory).exists():
            try:
                intent = self._load_manifest(self._stage_dir(directory), operation_id)
            except FileNotFoundError:
                # The staging directory can be renamed while a reader is opening its files.
                if not _check_path(directory).exists():
                    raise
            else:
                if not _check_path(directory).exists():
                    return intent, _initial_receipt(operation_id, interrupted=True)
        intent, receipt, _ = self._load(directory, operation_id)
        return intent, receipt

    async def load(self, operation_id: str) -> tuple[ClosureIntent, ClosureReceipt]:
        """Validate an operation without changing its receipt, evidence or refs."""
        return await asyncio.to_thread(self._load_visible, operation_id)

    def _scan(self) -> ClosureScan:
        """Read bounded operation and binding snapshots, isolating corrupt entries."""
        operations: dict[str, tuple[ClosureIntent, ClosureReceipt]] = {}
        unreadable: dict[str, str] = {}

        def report(path: Path, exc: Exception) -> None:
            unreadable[path.relative_to(self._root).as_posix()] = str(exc)

        for path in _entries(self._operations):
            stage = re.fullmatch(r"\.([a-f0-9]{64})\.staging", path.name)
            operation_id = stage.group(1) if stage else path.name
            try:
                self._operation_dir(operation_id)
                if stage:
                    if not stat.S_ISDIR(_check_path(path).lstat().st_mode):
                        raise ValueError(f"invalid closure staging directory: {path}")
                    if (
                        not _check_path(path / "manifest.json").exists()
                        and not self._operation_dir(operation_id).exists()
                    ):
                        continue
                for attempt in range(2):
                    try:
                        operations[operation_id] = self._load_visible(operation_id)
                        break
                    except FileNotFoundError:
                        if attempt:
                            raise
            except FileNotFoundError:
                if path.exists():
                    report(path, ValueError("closure record is incomplete"))
            except (OSError, ValueError) as exc:
                report(path, exc)

        remaining = _ENUMERATION_LIMIT
        for directory in _entries(self._claims):
            try:
                if not _REVISION_ID.fullmatch(directory.name):
                    raise ValueError(f"invalid claim directory: {directory}")
                entries = _entries(directory, remaining)
                remaining -= len(entries)
            except FileNotFoundError:
                continue
            except _EntryLimitExceeded:
                # The budget is shared: this directory and the ones after it are unread, not unreadable.
                unreadable[CLAIMS_LIMIT_ENTRY] = "claim bindings exceed the enumeration limit; the rest were not read"
                break
            except (OSError, ValueError) as exc:
                report(directory, exc)
                continue
            for path in entries:
                try:
                    if re.fullmatch(r"\.[a-f0-9]{12}\.json\.[a-f0-9]{32}\.tmp", path.name):
                        _check_path(path)
                        continue
                    for attempt in range(2):
                        try:
                            self._read_binding(path)
                            break
                        except FileNotFoundError:
                            if attempt:
                                raise
                except FileNotFoundError:
                    continue
                except (OSError, ValueError) as exc:
                    report(path, exc)
        return ClosureScan(operations=operations, unreadable=unreadable)

    async def scan(self) -> ClosureScan:
        """Read a bounded snapshot without creating storage."""
        return await asyncio.to_thread(self._scan)

    def _quarantine(self, entry: str, reason: str) -> Path:
        """Move one unreadable entry under the lock its writers use."""
        if entry == CLAIMS_LIMIT_ENTRY:
            raise ValueError("the claim enumeration limit is not a closure entry and cannot be quarantined")
        if not isinstance(entry, str) or entry not in self._scan().unreadable:
            raise ValueError("unknown or readable closure entry")
        path = self._root / entry
        parts = Path(entry).parts
        if parts[0] == "operations":
            match = re.fullmatch(r"\.([a-f0-9]{64})\.staging", path.name)
            lock = self._operation_lock(match.group(1) if match else path.name)
        else:
            lock = self._binding_lock_path(path)
        with _locked(lock):
            if entry not in self._scan().unreadable:
                raise ValueError("unknown or readable closure entry")
            now = datetime.now(timezone.utc)
            destination = self._root / "quarantine" / f"{now.strftime('%Y%m%dT%H%M%S%fZ')}-{uuid4().hex}-{path.name}"
            _mkdir_durable(destination)
            _atomic_write_bytes(
                destination / "note.json", _json_bytes({"entry": entry, "reason": reason, "time": now.isoformat()})
            )
            path.rename(destination / path.name)
            _fsync_directory(path.parent)
            _fsync_directory(destination)
            return destination

    async def quarantine(self, entry: str, *, reason: str) -> Path:
        """Set one unreadable record aside; ValueError when it is readable or unknown."""
        return await asyncio.to_thread(self._quarantine, entry, reason)

    def _pending(self) -> list[str]:
        """Return nonterminal IDs and report malformed operation entries."""
        operation_ids = set()
        for path in _entries(self._operations):
            if re.fullmatch(r"\.[a-f0-9]{64}\.staging", path.name):
                try:
                    mode = _check_path(path).lstat().st_mode
                except FileNotFoundError:
                    pass  # A writer may have just published this directory.
                else:
                    if not stat.S_ISDIR(mode):
                        raise ValueError(f"invalid closure staging directory: {path}")
                operation_id = path.name[1:65]
                directory = self._operation_dir(operation_id)
                if _check_path(path / "manifest.json").exists() or _check_path(directory).exists():
                    operation_ids.add(operation_id)
            else:
                self._operation_dir(path.name)
                operation_ids.add(path.name)
        result = []
        for operation_id in sorted(operation_ids):
            _, receipt = self._load_visible(operation_id)
            if receipt.phase not in {"complete", "superseded", "blocked"}:
                result.append(operation_id)
        return result

    async def pending(self) -> list[str]:
        """Read a bounded stable snapshot without creating storage."""
        return await asyncio.to_thread(self._pending)

    def _save_receipt(self, receipt: ClosureReceipt, expected_hash: str | None) -> None:
        """Compare receipt bytes under the operation lock and publish a new version."""
        receipt = ClosureReceipt.model_validate(receipt.model_dump(), strict=True)
        directory = self._operation_dir(receipt.operation_id)
        data = _json_bytes(receipt.model_dump(mode="json"))
        if len(data) > _MANIFEST_LIMIT:
            raise ValueError("closure receipt exceeds size limit")
        if receipt.error_code == "preparation_incomplete":
            raise ValueError("closure preparation marker is reserved")
        with _locked(self._operation_lock(receipt.operation_id)):
            _, previous, actual = self._load(directory, receipt.operation_id)
            if actual != expected_hash:
                raise ValueError("closure receipt CAS conflict")
            if previous.error_code == "preparation_incomplete":
                raise ValueError("closure preparation must be resumed before saving a receipt")
            _atomic_write_bytes(_check_path(directory / "receipt.json"), data)

    async def save_receipt(self, receipt: ClosureReceipt, *, expected_hash: str | None) -> None:
        """Replace the initialized receipt only when its canonical JSON hash matches."""
        await asyncio.to_thread(self._save_receipt, receipt, expected_hash)

    def _supersede(self, operation_id: str, reason: str) -> ClosureReceipt:
        """Retire one unintegrated operation under the lock that receipt writes use."""
        directory = self._operation_dir(operation_id)
        with _locked(self._operation_lock(operation_id)):
            if not _check_path(directory).exists():
                # An interrupted preparation is visible only as staging; publish it so it can be retired.
                stage = _check_path(self._stage_dir(directory))
                self._load_manifest(stage, operation_id)
                marker = _initial_receipt(operation_id, interrupted=True)
                _atomic_write_bytes(_check_path(stage / "receipt.json"), _json_bytes(marker.model_dump(mode="json")))
                _fsync_directory(stage)
                stage.rename(directory)
                _fsync_directory(self._operations)
            _, previous, _ = self._load(directory, operation_id)
            if previous.phase == "superseded":
                return previous
            if previous.phase not in {"prepared", "pending_merge"} or previous.integration_sha is not None:
                raise ValueError(f"supersede conflict: the operation is already {previous.phase}")
            retired = ClosureReceipt.model_validate(
                {**previous.model_dump(), "phase": "superseded", "error_code": None, "detail": reason}
            )
            data = _json_bytes(retired.model_dump(mode="json"))
            if len(data) > _MANIFEST_LIMIT:
                raise ValueError("closure receipt exceeds size limit")
            _atomic_write_bytes(_check_path(directory / "receipt.json"), data)
            return retired

    async def supersede(self, operation_id: str, *, reason: str) -> ClosureReceipt:
        """Mark a prepared or pending-merge operation as superseded; identical repeats are harmless."""
        return await asyncio.to_thread(self._supersede, operation_id, reason)

    def _claim_path(self, issue_id: str, revision: str) -> Path:
        """Locate a binding by its exact issue and lifecycle revision."""
        if not issue_id.startswith("issue:") or not _REVISION_ID.fullmatch(issue_id[6:]):
            raise ValueError("invalid closure claim issue ID")
        if not _REVISION_ID.fullmatch(revision):
            raise ValueError("invalid closure claim revision")
        return self._claims / issue_id[6:] / f"{revision}.json"

    def _binding_lock_path(self, path: Path) -> Path:
        """Locate the stable process lock shared by handoff and release."""
        return self._root / "claim-locks" / path.parent.name / path.with_suffix(".lock").name

    @asynccontextmanager
    async def _binding_lock(self, issue_id: str, revision: str) -> AsyncIterator[None]:
        """Allow host recovery to hold the same lock before entering its ledger transaction."""
        claim_path = self._claim_path(issue_id, revision)
        acquisition = asyncio.create_task(asyncio.to_thread(_lock_file, self._binding_lock_path(claim_path)))
        try:
            fd = await asyncio.shield(acquisition)
        except asyncio.CancelledError:

            def close_acquired(task: asyncio.Task[int]) -> None:
                """Close a descriptor acquired after cancellation."""
                if not task.cancelled() and task.exception() is None:
                    os.close(task.result())

            acquisition.add_done_callback(close_acquired)
            raise
        try:
            yield
        finally:
            os.close(fd)

    def _read_binding(self, path: Path) -> tuple[ClaimBinding, str]:
        """Validate a binding against both its exact path and canonical bytes."""
        raw = _read(path, _MANIFEST_LIMIT)
        binding = ClaimBinding.model_validate_json(raw, strict=True)
        if (
            path != self._claim_path(binding.issue_id, binding.expectation.lifecycle_event_id)
            or raw != _json_bytes(binding.model_dump(mode="json"))
            or binding.expectation.status != "claimed"
        ):
            raise ValueError("malformed closure binding or lifecycle identity mismatch")
        return binding, _digest(raw)

    def _write_binding(self, path: Path, data: bytes, expected_hash: str | None) -> None:
        """Apply binding CAS while the caller owns the binding lock."""
        try:
            _, actual = self._read_binding(path)
        except FileNotFoundError:
            actual = None
        if actual != expected_hash:
            raise ValueError("closure binding CAS conflict")
        _mkdir_durable(path.parent)
        _atomic_write_bytes(_check_path(path), data)

    def _bind_claim(self, binding: ClaimBinding, expected_binding_hash: str | None) -> None:
        """Validate and apply binding CAS within one worker and process lock."""
        binding = ClaimBinding.model_validate(binding.model_dump(), strict=True)
        if binding.expectation.status != "claimed":
            raise ValueError("closure binding requires a claimed lifecycle revision")
        revision = binding.expectation.lifecycle_event_id
        path = self._claim_path(binding.issue_id, revision)
        data = _json_bytes(binding.model_dump(mode="json"))
        if len(data) > _MANIFEST_LIMIT:
            raise ValueError("closure binding exceeds size limit")
        with _locked(self._binding_lock_path(path)):
            self._write_binding(path, data, expected_binding_hash)

    async def bind_claim(self, binding: ClaimBinding, *, expected_binding_hash: str | None) -> None:
        """Publish a revision-bound claim record only against the expected binding hash."""
        await asyncio.to_thread(self._bind_claim, binding, expected_binding_hash)

    def _bindings(self) -> list[ClaimBinding]:
        """Read a bounded binding snapshot and surface unexpected storage entries."""
        result = []
        remaining = _ENUMERATION_LIMIT
        for path in _entries(self._claims):
            if not _REVISION_ID.fullmatch(path.name):
                raise ValueError(f"invalid claim directory: {path}")
            entries = _entries(path, remaining)
            remaining -= len(entries)
            for entry in entries:
                if re.fullmatch(r"\.[a-f0-9]{12}\.json\.[a-f0-9]{32}\.tmp", entry.name):
                    _check_path(entry)
                    continue
                binding, _ = self._read_binding(entry)
                result.append(binding)
        return result

    async def bindings(self) -> list[ClaimBinding]:
        """Read validated bindings without inventing legacy owners."""
        return await asyncio.to_thread(self._bindings)
