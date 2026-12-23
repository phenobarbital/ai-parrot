"""Private, immutable recovery content for execution-owned deliveries (FEAT-1039).

A rejected attempt used to leave nothing reusable when the seat delivered its files without committing them
(``.git`` is read-only to a sandboxed seat). This module captures every Git layer of such an attempt into a
private, content-addressed snapshot kept OUTSIDE Git and outside any worker-controlled path:

* ``committed``  -- fork point to ``HEAD`` (one binary-safe patch, renames and deletions included)
* ``staged``     -- ``HEAD`` to the index (separate patch, so two versions of one file stay distinct)
* ``unstaged``   -- index to the working tree (separate patch)
* ``untracked``  -- every untracked file, byte for byte, with its mode
* ``ignored``    -- ignored files the task DECLARED as deliverables (never other ignored files)

Capture is fail-closed: anything it cannot store (too large, unreadable, a path under a directory that resolves outside
the root, credential-like names, an inventory that changed while reading) is listed explicitly and marks the snapshot
incomplete, and the original work is never touched. A symlink is stored as a link entry (its target text only): it is
never followed, previewed or transferred, so it cannot write outside the candidate. Holds record ownership before work
starts so an interrupted run stays identifiable; a missing hold or snapshot is never permission to delete.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import posixpath
import re
import shutil
import stat
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Set, Tuple

from parrot.flows.dev_loop.procs import git_env
from parrot.flows.dev_loop.sdd_coder.evidence import ATTEMPT_UID_PATTERN, ExecutionEvidenceStore
from parrot.flows.dev_loop.sdd_coder.fidelity import is_declared_path, partition_declared_paths
from parrot.flows.dev_loop.sdd_coder.models import (
    RecoveryBlob,
    RecoveryExcluded,
    RecoveryLayer,
    RecoveryReceipt,
    RecoveryResolution,
    RecoverySnapshot,
)

RECOVERY_DIRNAME = "recovery"
_PATCH_LAYER_ORDER = ("committed", "staged", "unstaged")
MAX_BLOB_BYTES = 32 * 1024 * 1024
MAX_TOTAL_BYTES = 256 * 1024 * 1024
GIT_CAPTURE_TIMEOUT_S = 120.0
_LITERAL_PATHSPECS: Dict[str, str] = {"GIT_LITERAL_PATHSPECS": "1"}
"""Only for git calls whose pathspecs a seat or reviewer chose; capture's credential filters need magic."""
_CHUNK = 1024 * 1024
_ATTEMPT_UID_RE = re.compile(ATTEMPT_UID_PATTERN)
_EXECUTION_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_CREDENTIAL_RE = re.compile(
    r"(^|/)(\.env(\..*)?|\.netrc|\.pgpass|id_(rsa|dsa|ecdsa|ed25519)(\.pub)?|credentials(\..*)?|"
    r".*\.(pem|key|p12|pfx|keystore|jks))$",
    re.IGNORECASE,
)


PAGE_ITEMS = 8
EXCERPT_CHARS = 1500
_LAYER_ORDER = ("committed", "staged", "unstaged", "untracked", "ignored")
_SECRET_RE = re.compile(
    r"(?i)((?:api[_-]?key|secret|token|passw(?:or)?d|authorization|bearer|private[_-]?key)\w*\s*[:=]\s*)\S+"
)
_PRIVATE_KEY_RE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)


class RecoveryReviewError(Exception):
    """A recovery review request was refused; ``code`` is one of the ``recovery_*`` error codes."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


class RecoveryCaptureError(Exception):
    """The snapshot could not be stored or verified; the original attempt must be retained."""


class _TooLarge(Exception):
    """A streamed object exceeded its byte cap."""


def _canonical(model: Any) -> bytes:
    return json.dumps(model, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _resolution_payload(res: RecoveryResolution) -> Dict[str, Any]:
    """Canonical resolution payload (FEAT-1050): defaulted fields are omitted so pre-change payloads keep their digest."""
    return res.model_dump(mode="json", exclude_defaults=True)


def _snapshot_digest(snapshot: RecoverySnapshot) -> str:
    payload = snapshot.model_dump(mode="json")
    payload["digest"] = ""
    return hashlib.sha256(_canonical(payload)).hexdigest()


def _private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o700)


def _atomic_write(path: Path, data: bytes) -> None:
    """Write *data* to *path* atomically with owner-only permissions."""
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


async def _git_bytes(
    args: Sequence[str], cwd: str, *, cap: int = MAX_BLOB_BYTES, env_extra: Optional[Dict[str, str]] = None
) -> bytes:
    """Run git and return stdout bytes, bounded in time and size."""
    proc = await asyncio.create_subprocess_exec(
        "git",
        *args,
        cwd=cwd,
        env={**git_env(), **(env_extra or {})},
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), GIT_CAPTURE_TIMEOUT_S)
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        with contextlib.suppress(Exception):
            await proc.wait()
        raise
    if proc.returncode != 0:
        raise RecoveryCaptureError(
            f"git {' '.join(args[:2])} failed rc={proc.returncode}: {err.decode(errors='replace')[:300]}"
        )
    if len(out) > cap:
        raise _TooLarge(f"git {' '.join(args[:2])} output exceeds {cap} bytes")
    return out


def _split_nul(raw: bytes) -> List[str]:
    return [p.decode("utf-8", errors="surrogateescape") for p in raw.split(b"\0") if p]


def _safe_relpath(rel: str) -> bool:
    if not rel or rel.startswith("/") or "\0" in rel:
        return False
    return all(part not in ("", ".", "..") for part in rel.split("/"))


def _stat_digest_sync(path: str, head: bytes, index: bytes, names: Set[str]) -> str:
    """Digest of HEAD, the index and the lstat of every name (blocking; called through ``asyncio.to_thread``)."""
    h = hashlib.sha256()
    h.update(head + b"\0" + hashlib.sha256(index).digest())
    for name in sorted(names):
        try:
            st = os.lstat(os.path.join(path, name))
            h.update(f"\0{name}\0{st.st_mode}\0{st.st_size}\0{st.st_mtime_ns}".encode("utf-8", "surrogateescape"))
        except OSError:
            h.update(f"\0{name}\0missing".encode("utf-8", "surrogateescape"))
    return h.hexdigest()


async def _ignored_declared(path: str, declared: Sequence[str]) -> List[str]:
    """Ignored, untracked files matching ``declared`` — exact paths and ``<NNN>`` placeholders.

    Exact paths are passed literally to ``git ls-files --others --ignored``; a placeholder
    declaration (``migrations/<NNN>_init.sql``) never reaches git: only its concrete parent
    directory (``.`` at the repo root) is queried, and the returned candidates are filtered
    through ``is_declared_path``. The one-file-per-placeholder limit is the caller's to enforce.

    Args:
        path: Attempt worktree to query.
        declared: Repo-relative declared paths (already filtered by ``_safe_relpath``).

    Returns:
        Concrete repo-relative ignored paths matching ``declared``, in git's order.
    """
    exact, placeholders = partition_declared_paths(declared)
    candidates: List[str] = []
    if exact:
        candidates.extend(
            _split_nul(
                await _git_bytes(
                    ["ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--", *exact],
                    path,
                    env_extra=_LITERAL_PATHSPECS,
                )
            )
        )
    if placeholders:
        dirs = sorted({posixpath.dirname(p) or "." for p in placeholders})
        candidates.extend(
            _split_nul(
                await _git_bytes(
                    ["ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--", *dirs],
                    path,
                    env_extra=_LITERAL_PATHSPECS,
                )
            )
        )
    if not candidates:
        return []
    # Every matching file is returned, excess ones included: cardinality is judged by the caller,
    # so a second ignored file for one placeholder is reported instead of silently dropped.
    return [p for p in dict.fromkeys(candidates) if is_declared_path(p, declared)]


async def _inventory(path: str, declared: Sequence[str]) -> str:
    """Digest of HEAD, the index and the stat of every changed/untracked/declared-ignored path."""
    try:
        head = (await _git_bytes(["rev-parse", "--verify", "HEAD"], path)).strip()
    except RecoveryCaptureError:
        head = b""
    index = await _git_bytes(["ls-files", "-s", "-z"], path)
    names = set(_split_nul(await _git_bytes(["ls-files", "-z", "--modified", "--others", "--exclude-standard"], path)))
    if declared:
        names.update(await _ignored_declared(path, declared))
    return await asyncio.to_thread(_stat_digest_sync, path, head, index, names)


def _redact(text: str) -> str:
    """Mask credential-looking assignments and private-key blocks before text leaves the private store."""
    text = _PRIVATE_KEY_RE.sub("[REDACTED PRIVATE KEY]", text)
    return _SECRET_RE.sub(lambda m: m.group(1) + "[REDACTED]", text)


def _excerpt(data: bytes) -> Tuple[str, str]:
    """Return ``(excerpt, unavailable_reason)``: bounded, redacted text, or why it cannot be previewed."""
    if b"\0" in data[:8192]:
        return "", "binary"
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return "", "binary"
    return _redact(text[:EXCERPT_CHARS]), ""


_C_ESCAPES = {b"a": b"\a", b"b": b"\b", b"t": b"\t", b"n": b"\n", b"v": b"\v", b"f": b"\f", b"r": b"\r"}
_QUOTED_PATH = rb'"(?:[^"\\]|\\.)*"'


def _git_path(token: bytes) -> bytes:
    """One path as git prints it in a patch header (C-quoted or plain), minus the TAB git adds after a space."""
    token = token.rstrip(b"\t")
    if len(token) >= 2 and token.startswith(b'"') and token.endswith(b'"'):

        def _one(m: "re.Match[bytes]") -> bytes:
            esc = m.group(1)
            return bytes([int(esc, 8) & 0xFF]) if len(esc) == 3 else _C_ESCAPES.get(esc, esc)

        token = re.sub(rb"\\([0-7]{3}|.)", _one, token[1:-1], flags=re.DOTALL)
    return token


def _diff_header_paths(line: bytes) -> Optional[Tuple[bytes, bytes]]:
    """``(a, b)`` of a ``diff --git`` line, decoded, without ``a/`` / ``b/``; None when it cannot be split."""
    if not line.startswith(b"diff --git "):
        return None
    rest = line[len(b"diff --git ") :]
    m = re.fullmatch(rb"(%s) (%s|.+)|(.+?) (%s)" % (_QUOTED_PATH, _QUOTED_PATH, _QUOTED_PATH), rest, flags=re.DOTALL)
    half = len(rest) // 2
    if m:
        a, b = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
    elif len(rest) % 2 == 1 and rest[half : half + 1] == b" ":
        a, b = rest[:half], rest[half + 1 :]  # plain "a/X b/X": the same name on both sides
    else:
        return None
    a, b = _git_path(a), _git_path(b)
    return (a[2:], b[2:]) if a.startswith(b"a/") and b.startswith(b"b/") else None


def _patch_sections(layer: str, data: bytes) -> List[Dict[str, Any]]:
    """Split one layer patch into per-path preview items (bytes are never applied or executed)."""
    items: List[Dict[str, Any]] = []
    for chunk in re.split(rb"(?m)^(?=diff --git )", data):
        if not chunk.startswith(b"diff --git "):
            continue
        head = chunk.split(b"\n", 1)[0]
        plus = re.search(rb"(?m)^\+\+\+ (.+)$", chunk)
        rename = re.search(rb"(?m)^rename to (.+)$", chunk)
        plus_path, pair = (_git_path(plus.group(1)) if plus else b""), _diff_header_paths(head)
        if plus_path.startswith(b"b/"):
            raw = plus_path[2:]
        else:
            raw = _git_path(rename.group(1)) if rename else (pair[1] if pair else head)
        path = raw.decode("utf-8", "replace")
        if b"GIT binary patch" in chunk or b"\nBinary files " in chunk:
            text, reason = "", "binary"
        else:
            text, reason = _excerpt(chunk)
        items.append({"layer": layer, "path": path, "excerpt": text, "unavailable_reason": reason})
    return items


def _item_key(item: Dict[str, Any]) -> Tuple[str, str]:
    return (item["layer"], item["path"])


class RecoveryStore:
    """Holds and immutable snapshots for rejected attempts, rooted under a private durable directory.

    Args:
        root: Durable directory outside every worktree (``None`` keeps holds in memory and makes any non-empty
            capture fail closed, since nothing could be stored).
        evidence: Optional ``ExecutionEvidenceStore``; when given with an execution UUID, snapshot METADATA
            (never raw bytes) is also persisted there.
    """

    def __init__(self, root: Optional[Path], evidence: Optional[ExecutionEvidenceStore] = None) -> None:
        self.logger = logging.getLogger(__name__)
        self.root: Optional[Path] = Path(root) / RECOVERY_DIRNAME if root is not None else None
        self._evidence = evidence
        self._locks: Dict[str, asyncio.Lock] = {}
        self._held: Dict[str, Dict[str, Any]] = {}

    # -- paths ---------------------------------------------------------------

    def _attempt_dir(self, attempt_uid: str) -> Path:
        if not _ATTEMPT_UID_RE.match(attempt_uid or ""):
            raise RecoveryCaptureError(f"unsafe attempt uid {attempt_uid!r}")
        assert self.root is not None
        return self.root / attempt_uid

    def lock_for(self, attempt_uid: str) -> asyncio.Lock:
        """Per-attempt lock serializing hold, capture and release of one attempt."""
        return self._locks.setdefault(attempt_uid, asyncio.Lock())

    # -- holds ---------------------------------------------------------------

    async def hold(
        self,
        attempt_uid: str,
        *,
        task_id: str,
        branch: str,
        path: str,
        execution_id: str = "",
        meta: Optional[Dict[str, str]] = None,
    ) -> None:
        """Persist the ownership hold BEFORE the attempt does any work.

        ``meta`` (feature worktree/branch, task file) is stored so a restarted engine can resume the review under
        the same authenticated ownership.

        Raises:
            RecoveryCaptureError: the hold could not be made durable.
        """
        record = {
            "state": "held",
            "attempt_uid": attempt_uid,
            "task_id": task_id,
            "branch": branch,
            "path": path,
            "execution_id": execution_id,
            "snapshot_digest": "",
            "meta": dict(meta or {}),
            "held_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        async with self.lock_for(attempt_uid):
            receipt: Optional[Dict[str, Any]] = None
            if self.root is not None:
                directory = self._attempt_dir(attempt_uid)
                previous = await asyncio.to_thread(self._read_json, directory / "hold.json") or {}
                owner = str(previous.get("execution_id") or "")
                if owner and owner != execution_id:
                    raise RecoveryCaptureError(f"attempt {attempt_uid} is held by another execution")
                # A re-hold from a path that does not know the seat must not erase it: repair routes by seat.
                seat_label = str((previous.get("meta") or {}).get("seat_label") or "")
                if seat_label and not record["meta"].get("seat_label"):
                    record["meta"]["seat_label"] = seat_label
                receipt = await asyncio.to_thread(self._read_json, directory / "decision.json")
                if receipt:
                    record["revision"] = max(
                        int(previous.get("revision", 0)),
                        int(receipt.get("revision", 0)),
                    )
                    record["returned_digest"] = str(receipt.get("payload_digest", ""))
                try:
                    await asyncio.to_thread(self._write_hold_sync, attempt_uid, record)
                except OSError as exc:
                    raise RecoveryCaptureError(f"cannot persist hold for {attempt_uid}: {exc}") from exc
                if receipt:
                    await asyncio.to_thread(
                        self._void_after_commit_sync,
                        attempt_uid,
                        directory,
                        receipt,
                        "recovery_reheld",
                        "attempt was held again after its decision",
                    )
            self._held[attempt_uid] = record

    def _write_hold_sync(self, attempt_uid: str, record: Dict[str, Any]) -> None:
        directory = self._attempt_dir(attempt_uid)
        _private_dir(self.root)  # type: ignore[arg-type]
        _private_dir(directory)
        _atomic_write(directory / "hold.json", _canonical(record))

    async def release(self, attempt_uid: str) -> None:
        """Mark an attempt settled (merged or verified empty). A persistence error keeps the hold."""
        async with self.lock_for(attempt_uid):
            await self._release_locked(attempt_uid)

    async def _release_locked(self, attempt_uid: str) -> None:
        record = self._held.get(attempt_uid)
        if record is None and self.root is not None:
            record = await asyncio.to_thread(self._read_json, self._hold_path(attempt_uid))
        if record is None:
            return
        released = dict(record)
        released["state"] = "released"
        if self.root is not None and (self._attempt_dir(attempt_uid) / "hold.json").exists():
            try:
                await asyncio.to_thread(self._write_hold_sync, attempt_uid, released)
            except OSError:
                self.logger.warning("could not release hold of %s; it stays held", attempt_uid, exc_info=True)
                return
        self._held.pop(attempt_uid, None)

    async def held_branches(self) -> Set[str]:
        """Branches of every unreleased hold (in memory and persisted by earlier runs)."""
        branches = {str(rec.get("branch", "")) for rec in self._held.values()}
        if self.root is not None:
            branches |= await asyncio.to_thread(self._scan_held_sync)
        branches.discard("")
        return branches

    def _scan_held_sync(self) -> Set[str]:
        found: Set[str] = set()
        assert self.root is not None
        if not self.root.is_dir():
            return found
        for child in self.root.iterdir():
            hold = child / "hold.json"
            try:
                data = json.loads(hold.read_text("utf-8"))
            except (OSError, ValueError):
                if hold.exists():
                    # An unreadable hold is never permission to delete: treat the whole directory as unknown.
                    self.logger.warning("unreadable recovery hold %s", hold)
                continue
            if isinstance(data, dict) and data.get("state") == "held":
                found.add(str(data.get("branch", "")))
        return found

    def is_held(self, attempt_uid: str) -> bool:
        """True while *attempt_uid* has an unreleased hold in this process."""
        return attempt_uid in self._held

    def hold_record(self, attempt_uid: str) -> Optional[Dict[str, Any]]:
        """The in-memory hold record of *attempt_uid*, else its durable hold.json; None when unknown (sync, disk I/O)."""
        record = self._held.get(attempt_uid)
        if record is not None:
            return record
        if self.root is None or not _ATTEMPT_UID_RE.fullmatch(attempt_uid or ""):
            return None
        return self._read_json(self._attempt_dir(attempt_uid) / "hold.json")

    # -- capture -------------------------------------------------------------

    async def capture(
        self,
        *,
        attempt_uid: str,
        task_id: str,
        branch: str,
        path: str,
        base_ref: str,
        declared: Sequence[str],
        execution_id: str = "",
    ) -> RecoverySnapshot:
        """Capture every layer of the attempt in *path*; never modifies the attempt.

        Args:
            attempt_uid: Attempt being captured.
            task_id: Owning task id.
            branch: Attempt branch.
            path: Attempt sub-worktree (the idle, owned tree).
            base_ref: Fork point the committed layer is measured from.
            declared: Repo-relative files the task declares; ignored ones among them are captured.
            execution_id: Execution UUID used to persist snapshot metadata, when available.

        Returns:
            The published, digest-verified snapshot (``empty`` when there was nothing to lose).

        Raises:
            RecoveryCaptureError: any step could not be completed or verified; the work stays untouched.
        """
        async with self.lock_for(attempt_uid):
            try:
                return await self._capture_locked(
                    attempt_uid=attempt_uid,
                    task_id=task_id,
                    branch=branch,
                    path=path,
                    base_ref=base_ref,
                    declared=[d for d in declared if _safe_relpath(d)],
                    execution_id=execution_id,
                )
            except RecoveryCaptureError:
                raise
            except (OSError, _TooLarge, asyncio.TimeoutError, ValueError) as exc:
                raise RecoveryCaptureError(f"{type(exc).__name__}: {exc}") from exc

    async def _capture_locked(
        self,
        *,
        attempt_uid: str,
        task_id: str,
        branch: str,
        path: str,
        base_ref: str,
        declared: List[str],
        execution_id: str,
    ) -> RecoverySnapshot:
        before = await _inventory(path, declared)
        head = (await _git_bytes(["rev-parse", "--verify", "HEAD"], path)).decode().strip()
        root_real = await asyncio.to_thread(os.path.realpath, path)

        blobs: List[RecoveryBlob] = []
        excluded: List[RecoveryExcluded] = []
        counter = 0
        pending: List[Tuple[RecoveryBlob, bytes]] = []

        patches: List[Tuple[RecoveryLayer, List[str]]] = [
            (
                "committed",
                ["diff", "--binary", "--full-index", "-M", "--no-ext-diff", "--no-textconv", base_ref, "HEAD"],
            ),
            ("staged", ["diff", "--cached", "--binary", "--full-index", "-M", "--no-ext-diff", "--no-textconv"]),
            ("unstaged", ["diff", "--binary", "--full-index", "-M", "--no-ext-diff", "--no-textconv"]),
        ]
        # Follow rename chains across all layers before collecting bytes. A later patch
        # can expose a secret in its deleted lines even when the new name looks safe.
        aliases: Dict[str, Set[str]] = {}
        changed: Dict[str, Set[str]] = {}
        for layer, args in patches:
            entries = iter(_split_nul(await _git_bytes([*args, "--name-status", "-z"], path)))
            changed[layer] = set()
            for status in entries:
                name = next(entries)
                changed[layer].add(name)
                if status.startswith(("R", "C")):
                    other = next(entries)
                    changed[layer].add(other)
                    aliases.setdefault(name, set()).add(other)
                    aliases.setdefault(other, set()).add(name)
        blocked = {name for names in changed.values() for name in names if _CREDENTIAL_RE.search(name)}
        queue = list(blocked)
        while queue:
            for other in aliases.get(queue.pop(), set()) - blocked:
                blocked.add(other)
                queue.append(other)

        patch_data: List[Tuple[RecoveryLayer, bytes]] = []
        filters = [f":(top,exclude,literal){name}" for name in sorted(blocked)]
        for layer, args in patches:
            for name in sorted(changed[layer] & blocked):
                excluded.append(RecoveryExcluded(layer=layer, path=name, reason="credential_like"))
            try:
                data = await _git_bytes([*args, "--", *filters], path)
            except _TooLarge:
                excluded.append(RecoveryExcluded(layer=layer, path="", reason="too_large"))
                continue
            if data:
                patch_data.append((layer, data))

        untracked = _split_nul(await _git_bytes(["ls-files", "-z", "--others", "--exclude-standard"], path))
        # `_ignored_declared` already filters through `is_declared_path`, so every entry here
        # matches a declaration (excess placeholder matches are captured too).
        ignored: List[str] = await _ignored_declared(path, declared) if declared else []
        wanted: List[Tuple[RecoveryLayer, str]] = [("untracked", n) for n in untracked] + [
            ("ignored", n) for n in ignored
        ]

        file_items: List[Tuple[RecoveryLayer, str, bytes, int, str]] = []
        for layer, rel in wanted:
            if not _safe_relpath(rel):
                excluded.append(RecoveryExcluded(layer=layer, path=rel, reason="unsafe_path"))
                continue
            if rel in blocked or _CREDENTIAL_RE.search(rel):
                excluded.append(RecoveryExcluded(layer=layer, path=rel, reason="credential_like"))
                continue
            full = os.path.join(path, rel)
            parent_real = await asyncio.to_thread(os.path.realpath, os.path.dirname(full))
            if parent_real != root_real and not parent_real.startswith(root_real + os.sep):
                excluded.append(RecoveryExcluded(layer=layer, path=rel, reason="outside_root"))
                continue
            try:
                st = await asyncio.to_thread(os.lstat, full)
            except OSError:
                excluded.append(RecoveryExcluded(layer=layer, path=rel, reason="unreadable"))
                continue
            if stat.S_ISLNK(st.st_mode):
                target = await asyncio.to_thread(os.readlink, full)
                blobs.append(RecoveryBlob(layer=layer, kind="symlink", path=rel, mode=st.st_mode, link_target=target))
                continue
            if not stat.S_ISREG(st.st_mode):
                excluded.append(RecoveryExcluded(layer=layer, path=rel, reason="not_regular_file"))
                continue
            if st.st_size > MAX_BLOB_BYTES:
                excluded.append(RecoveryExcluded(layer=layer, path=rel, reason="too_large"))
                continue
            try:
                data = await asyncio.to_thread(self._read_regular, full, st)
            except (OSError, _TooLarge):
                excluded.append(RecoveryExcluded(layer=layer, path=rel, reason="unreadable"))
                continue
            file_items.append((layer, rel, data, st.st_mode, hashlib.sha256(data).hexdigest()))

        is_empty = not patch_data and not file_items and not blobs and not excluded
        after = await _inventory(path, declared)
        if after != before:
            raise RecoveryCaptureError("inventory changed while the attempt was being read; retry once it is idle")
        if is_empty:
            snapshot = RecoverySnapshot(
                attempt_uid=attempt_uid,
                task_id=task_id,
                branch=branch,
                base_ref=base_ref,
                head=head,
                complete=True,
                empty=True,
            )
            return snapshot.model_copy(update={"digest": _snapshot_digest(snapshot)})
        if self.root is None:
            raise RecoveryCaptureError("no durable recovery root is configured; the attempt is retained")

        for layer, data in patch_data:
            counter += 1
            name = f"{layer}.patch"
            blobs.append(
                RecoveryBlob(
                    layer=layer,
                    kind="patch",
                    blob=name,
                    sha256=hashlib.sha256(data).hexdigest(),
                    size=len(data),
                )
            )
            pending.append((blobs[-1], data))
        for layer, rel, data, mode, digest in file_items:
            counter += 1
            blobs.append(
                RecoveryBlob(
                    layer=layer,
                    kind="file",
                    path=rel,
                    blob=f"{layer}-{counter:05d}.bin",
                    sha256=digest,
                    size=len(data),
                    mode=mode,
                )
            )
            pending.append((blobs[-1], data))
        total = sum(len(d) for _b, d in pending)
        if total > MAX_TOTAL_BYTES:
            raise RecoveryCaptureError(f"snapshot of {total} bytes exceeds the {MAX_TOTAL_BYTES} byte cap")

        complete = not excluded
        snapshot = RecoverySnapshot(
            attempt_uid=attempt_uid,
            task_id=task_id,
            branch=branch,
            base_ref=base_ref,
            head=head,
            complete=complete,
            empty=False,
            blobs=blobs,
            excluded=excluded,
        )
        snapshot = snapshot.model_copy(update={"digest": _snapshot_digest(snapshot)})
        await asyncio.to_thread(self._publish_sync, attempt_uid, snapshot, pending)
        await self._note_snapshot(attempt_uid, snapshot.digest)
        if self._evidence is not None and _EXECUTION_UUID_RE.match(execution_id or ""):
            try:
                await self._evidence.put_artifact(execution_id, snapshot)
            except Exception as exc:  # noqa: BLE001 - metadata persistence failure keeps the original work
                raise RecoveryCaptureError(f"snapshot metadata not persisted: {exc}") from exc
        return snapshot

    @staticmethod
    def _read_regular(full: str, expected: os.stat_result) -> bytes:
        """Read a regular file without following a symlink, bounded, verifying it did not change underfoot."""
        fd = os.open(full, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0))
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or (st.st_ino, st.st_dev) != (expected.st_ino, expected.st_dev):
                raise OSError("file changed type or identity while reading")
            chunks: List[bytes] = []
            size = 0
            while True:
                chunk = os.read(fd, _CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_BLOB_BYTES:
                    raise _TooLarge(full)
                chunks.append(chunk)
            return b"".join(chunks)
        finally:
            os.close(fd)

    def _publish_sync(
        self, attempt_uid: str, snapshot: RecoverySnapshot, pending: List[Tuple[RecoveryBlob, bytes]]
    ) -> None:
        """Write blobs + manifest to a private temp dir, verify digests, then publish atomically."""
        attempt_dir = self._attempt_dir(attempt_uid)
        snapshots = attempt_dir / "snapshots"
        _private_dir(self.root)  # type: ignore[arg-type]
        _private_dir(attempt_dir)
        _private_dir(snapshots)
        final = snapshots / snapshot.digest
        if final.is_dir():
            self._verify_sync(final, snapshot)
            return
        tmp = snapshots / f".tmp-{uuid.uuid4().hex}"
        _private_dir(tmp)
        try:
            for blob, data in pending:
                _atomic_write(tmp / blob.blob, data)
            _atomic_write(tmp / "manifest.json", snapshot.model_dump_json().encode("utf-8"))
            self._verify_sync(tmp, snapshot)
            os.replace(tmp, final)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise

    @staticmethod
    def _verify_sync(directory: Path, snapshot: RecoverySnapshot) -> None:
        for blob in snapshot.blobs:
            if not blob.blob:
                continue
            target = directory / blob.blob
            digest = hashlib.sha256()
            with open(target, "rb") as handle:
                for chunk in iter(lambda: handle.read(_CHUNK), b""):
                    digest.update(chunk)
            if digest.hexdigest() != blob.sha256:
                raise RecoveryCaptureError(f"stored blob {blob.blob} failed digest verification")

    # -- reading back (used by tests and by a human/owner recovering the work) --

    def snapshot_dir(self, attempt_uid: str, digest: str) -> Path:
        """Directory of a published snapshot (``manifest.json`` plus its blobs)."""
        return self._attempt_dir(attempt_uid) / "snapshots" / digest

    # -- review (FEAT-1039: complete, owner-bound review before any disposal) -----------------------------

    async def _note_snapshot(self, attempt_uid: str, digest: str) -> None:
        """Record the published digest and bump the revision on the hold (caller holds the attempt lock)."""
        record = self._held.get(attempt_uid)
        if record is None:
            record = await asyncio.to_thread(self._read_json, self._hold_path(attempt_uid)) if self.root else None
        if not isinstance(record, dict) or record.get("state") != "held":
            return
        if record.get("snapshot_digest") != digest:
            record = dict(record, snapshot_digest=digest, revision=int(record.get("revision", 0)) + 1)
            if self.root is not None:
                try:
                    await asyncio.to_thread(self._write_hold_sync, attempt_uid, record)
                except OSError as exc:
                    raise RecoveryCaptureError(f"cannot record snapshot digest for {attempt_uid}: {exc}") from exc
            self._held[attempt_uid] = record

    def _hold_path(self, attempt_uid: str) -> Path:
        return self._attempt_dir(attempt_uid) / "hold.json"

    @staticmethod
    def _read_json(path: Path) -> Optional[Dict[str, Any]]:
        try:
            data = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    async def pending_attempts(self) -> Dict[str, str]:
        """``attempt_uid -> task_id`` of every held attempt with a snapshot awaiting review or transfer."""
        found: Dict[str, str] = {
            uid: str(rec.get("task_id", ""))
            for uid, rec in self._held.items()
            if rec.get("snapshot_digest") and rec.get("state") == "held"
        }
        if self.root is not None:
            found.update(await asyncio.to_thread(self._scan_pending_sync))
        return found

    def _scan_pending_sync(self) -> Dict[str, str]:
        out: Dict[str, str] = {}
        assert self.root is not None
        if not self.root.is_dir():
            return out
        for child in self.root.iterdir():
            rec = self._read_json(child / "hold.json")
            if rec and rec.get("state") == "held" and rec.get("snapshot_digest"):
                out[str(rec.get("attempt_uid") or child.name)] = str(rec.get("task_id", ""))
        return out

    def _load_review_target(self, attempt_uid: str, execution_id: str) -> Tuple[Dict[str, Any], RecoverySnapshot, Path]:
        """Load the held record and verified snapshot of *attempt_uid* for its owning execution only."""
        if self.root is None:
            raise RecoveryReviewError("recovery_scope_mismatch", "no durable recovery root is configured")
        record = self._read_json(self._hold_path(attempt_uid))
        if not record or record.get("state") != "held" or not record.get("snapshot_digest"):
            raise RecoveryReviewError("recovery_scope_mismatch", f"attempt {attempt_uid} has no held recovery snapshot")
        if not execution_id or record.get("execution_id") != execution_id:
            raise RecoveryReviewError(
                "recovery_scope_mismatch", f"attempt {attempt_uid} is not owned by execution {execution_id}"
            )
        directory = self.snapshot_dir(attempt_uid, str(record["snapshot_digest"]))
        try:
            snapshot = RecoverySnapshot.model_validate_json((directory / "manifest.json").read_bytes())
            if snapshot.digest != record["snapshot_digest"] or _snapshot_digest(snapshot) != snapshot.digest:
                raise RecoveryCaptureError("manifest digest mismatch")
            self._verify_sync(directory, snapshot)
        except (OSError, ValueError, RecoveryCaptureError) as exc:
            raise RecoveryReviewError("recovery_stale", f"stored snapshot cannot be verified: {exc}") from exc
        return record, snapshot, directory

    @staticmethod
    def _owner_tag(execution_id: str) -> str:
        return hashlib.sha256(execution_id.encode()).hexdigest()[:12]

    def _build_items(
        self, snapshot: RecoverySnapshot, directory: Path, classify: Callable[[str], str]
    ) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        for blob in snapshot.blobs:
            if blob.kind == "patch":
                for item in _patch_sections(blob.layer, (directory / blob.blob).read_bytes()):
                    items.append(item)
            elif blob.kind == "symlink":
                items.append({"layer": blob.layer, "path": blob.path, "excerpt": "", "unavailable_reason": "symlink"})
            else:
                text, reason = _excerpt((directory / blob.blob).read_bytes()[: EXCERPT_CHARS * 4])
                items.append({"layer": blob.layer, "path": blob.path, "excerpt": text, "unavailable_reason": reason})
        for ex in snapshot.excluded:
            items.append(
                {
                    "layer": ex.layer,
                    "path": ex.path or f"<{ex.layer}-layer>",
                    "excerpt": "",
                    "unavailable_reason": f"excluded:{ex.reason}",
                }
            )
        items.sort(key=lambda i: (_LAYER_ORDER.index(i["layer"]), i["path"]))
        unique: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for item in items:
            unique.setdefault(_item_key(item), item)
        out = list(unique.values())
        for item in out:
            item["scope"] = classify(item["path"])
            item["previewable"] = not item["unavailable_reason"]
        return out

    async def report(
        self,
        attempt_uid: str,
        execution_id: str,
        cursor: Optional[str],
        *,
        classify: Callable[[str], str],
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """One redacted page of the authorized snapshot; the last page binds the completed-report receipt.

        Raises:
            RecoveryReviewError: ``recovery_scope_mismatch`` (foreign attempt/owner/cursor),
                ``recovery_stale`` (cursor or snapshot revision no longer current, or an unissued page).
        """
        async with self.lock_for(attempt_uid):
            return await asyncio.to_thread(
                self._report_sync, attempt_uid, execution_id, cursor, classify, context or {}
            )

    def _report_sync(
        self,
        attempt_uid: str,
        execution_id: str,
        cursor: Optional[str],
        classify: Callable[[str], str],
        context: Dict[str, Any],
    ) -> Dict[str, Any]:
        record, snapshot, directory = self._load_review_target(attempt_uid, execution_id)
        revision = int(record.get("revision", 1))
        tag = self._owner_tag(execution_id)
        attempt_dir = self._attempt_dir(attempt_uid)
        review = self._read_json(attempt_dir / "review.json") or {}
        if (review.get("digest"), review.get("revision"), review.get("owner")) != (snapshot.digest, revision, tag):
            review = {"digest": snapshot.digest, "revision": revision, "owner": tag, "next_index": 0, "report_ref": ""}
        index = 0
        if cursor is not None:
            parts = cursor.split(".")
            if len(parts) != 4 or not parts[2].isdigit() or not parts[1].isdigit():
                raise RecoveryReviewError("recovery_scope_mismatch", "malformed cursor")
            if parts[3] != tag:
                raise RecoveryReviewError("recovery_scope_mismatch", "cursor was issued to another reviewer")
            if parts[0] != snapshot.digest[:16] or int(parts[1]) != revision:
                raise RecoveryReviewError("recovery_stale", "cursor belongs to a superseded snapshot revision")
            index = int(parts[2])
            if index > int(review["next_index"]):
                raise RecoveryReviewError("recovery_stale", "cursor skips a page that was never retrieved")
        items = self._build_items(snapshot, directory, classify)
        total = len(items)
        page = items[index : index + PAGE_ITEMS]
        new_index = index + len(page)
        if new_index > int(review["next_index"]):
            review["next_index"] = new_index
        complete = new_index >= total
        next_cursor = None if complete else f"{snapshot.digest[:16]}.{revision}.{new_index}.{tag}"
        report_ref = ""
        if int(review["next_index"]) >= total:
            report_ref = hashlib.sha256(
                _canonical(
                    {
                        "attempt": attempt_uid,
                        "digest": snapshot.digest,
                        "revision": revision,
                        "owner": tag,
                        "items": [list(_item_key(i)) for i in items],
                    }
                )
            ).hexdigest()
            review["report_ref"] = report_ref
        _atomic_write(attempt_dir / "review.json", _canonical(review))
        data: Dict[str, Any] = {
            "attempt_uid": attempt_uid,
            "snapshot_digest": snapshot.digest,
            "revision": revision,
            "complete_snapshot": snapshot.complete,
            "total_items": total,
            "page_start": index,
            "items": page,
            "cursor": next_cursor,
            "report_ref": report_ref if complete else "",
            "decision": self._read_json(attempt_dir / "decision.json"),
        }
        data.update(context)
        return data

    def is_recorded(self, attempt_uid: str, res: RecoveryResolution) -> bool:
        """Whether exactly this decision is already on disk, so its route and budget were accepted before."""
        if self.root is None or not _ATTEMPT_UID_RE.fullmatch(attempt_uid):
            return False
        stored = self._read_json(self._attempt_dir(attempt_uid) / "decision.json")
        digest = hashlib.sha256(_canonical(_resolution_payload(res))).hexdigest()
        return bool(stored) and stored.get("payload_digest") == digest

    def completed_resolution(
        self, attempt_uid: str, execution_id: str, worktree: str, task_id: str, res: RecoveryResolution
    ) -> Optional[Dict[str, Any]]:
        """Replay a released decision without needing the purged snapshot or re-running a handoff."""
        if self.root is None or not _ATTEMPT_UID_RE.fullmatch(attempt_uid):
            return None
        directory = self._attempt_dir(attempt_uid)
        hold = self._read_json(directory / "hold.json")
        if not hold or hold.get("state") != "released":
            return None
        if (
            not execution_id
            or not self.owned_by(hold, execution_id)
            or hold.get("task_id") != task_id
            or hold.get("meta", {}).get("feature_worktree") != worktree
        ):
            raise RecoveryReviewError("recovery_scope_mismatch", "decision outside this execution or task")
        stored = self._read_json(directory / "decision.json")
        if not stored:
            return None
        receipt = RecoveryReceipt.model_validate(stored)
        digest = hashlib.sha256(_canonical(_resolution_payload(res))).hexdigest()
        if receipt.reviewer_execution_id != execution_id or receipt.attempt_uid != attempt_uid:
            raise RecoveryReviewError("recovery_scope_mismatch", "decision owner mismatch")
        if receipt.payload_digest != digest:
            raise RecoveryReviewError("recovery_conflict", "a different resolution was already recorded")
        result = {"receipt": stored, "replayed": True}
        if receipt.decision != "discard":
            transfer = self._read_json(directory / "transfer.json") or {}
            if (transfer.get("state"), transfer.get("snapshot_digest"), transfer.get("request_id")) != (
                "verified",
                receipt.snapshot_digest,
                receipt.request_id,
            ):
                raise RecoveryReviewError("recovery_stale", "the verified transfer receipt is unavailable")
            result["transfer"] = transfer
        return result

    async def resolve(
        self,
        attempt_uid: str,
        execution_id: str,
        resolution: RecoveryResolution,
        *,
        classify: Callable[[str], str],
    ) -> Tuple[RecoveryReceipt, bool]:
        """Validate complete review evidence and record one decision atomically (compare-and-swap).

        Returns:
            ``(receipt, is_new)``. An exact replay returns the stored receipt with ``is_new`` False.

        Raises:
            RecoveryReviewError: ``recovery_conflict`` / ``recovery_stale`` / ``recovery_scope_mismatch`` /
                ``recovery_review_required``. Nothing is merged, released or erased on error.
        """
        async with self.lock_for(attempt_uid):
            receipt, is_new = await asyncio.to_thread(
                self._resolve_sync, attempt_uid, execution_id, resolution, classify
            )
            # decision.json is written before the hold is released. If the release fails, the hold stays held and an
            # identical replay returns the stored receipt and retries the release, so this order is safe.
            if receipt.decision == "discard":
                await self._release_locked(attempt_uid)
            return receipt, is_new

    def _resolve_sync(
        self, attempt_uid: str, execution_id: str, res: RecoveryResolution, classify: Callable[[str], str]
    ) -> Tuple[RecoveryReceipt, bool]:
        record, snapshot, directory = self._load_review_target(attempt_uid, execution_id)
        attempt_dir = self._attempt_dir(attempt_uid)
        payload_digest = hashlib.sha256(_canonical(_resolution_payload(res))).hexdigest()

        def _existing() -> Optional[RecoveryReceipt]:
            stored = self._read_json(attempt_dir / "decision.json")
            if stored is None:
                return None
            receipt = RecoveryReceipt.model_validate(stored)
            if receipt.request_id == res.request_id and receipt.payload_digest == payload_digest:
                return receipt
            raise RecoveryReviewError(
                "recovery_conflict", f"attempt {attempt_uid} already has a different recorded decision"
            )

        returned = record.get("returned_digest")
        if returned:
            stored = self._read_json(attempt_dir / "decision.json") or {}
            if stored.get("payload_digest") == returned:
                # FEAT-1055: finish a return that stopped after re-holding. review.json is kept -- it now holds
                # the reviewer's fresh report at the new revision.
                self._void_receipt_sync(
                    attempt_dir, stored, "recovery_reheld", "finished an interrupted return", ("decision.json",)
                )

        prior = _existing()
        if prior is not None:
            return prior, False
        if res.decision != "discard":
            sibling = self._sibling_handoff_sync(attempt_uid, execution_id, record)
            if sibling:
                raise RecoveryReviewError(
                    "recovery_conflict",
                    f"task {record.get('task_id', '')} already has a reviewed handoff in attempt {sibling}; at most one "
                    f"attempt per task may hand off work -- resolve attempt {attempt_uid} with decision=discard",
                )
        revision = int(record.get("revision", 1))
        if res.snapshot_digest != snapshot.digest or res.revision != revision:
            raise RecoveryReviewError("recovery_stale", "resolution targets a superseded snapshot or revision")
        tag = self._owner_tag(execution_id)
        review = self._read_json(attempt_dir / "review.json") or {}
        if (
            not review.get("report_ref")
            or review.get("report_ref") != res.report_ref
            or (review.get("digest"), review.get("revision"), review.get("owner")) != (snapshot.digest, revision, tag)
        ):
            raise RecoveryReviewError(
                "recovery_review_required",
                "retrieve every page of the report before resolving; report_ref is not current",
            )
        items = self._build_items(snapshot, directory, classify)
        expected = {_item_key(i) for i in items}
        given = [(d.layer, d.path) for d in res.paths]
        if len(set(given)) != len(given):
            raise RecoveryReviewError("recovery_review_required", "duplicate path dispositions")
        unknown = set(given) - expected
        if unknown:
            raise RecoveryReviewError("recovery_scope_mismatch", f"paths outside the snapshot: {sorted(unknown)[:5]}")
        missing = expected - set(given)
        if missing:
            raise RecoveryReviewError(
                "recovery_review_required", f"{len(missing)} path(s) lack a disposition, e.g. {sorted(missing)[:3]}"
            )
        actions = {d.action for d in res.paths}
        if res.decision == "discard" and "reuse" in actions:
            raise RecoveryReviewError("recovery_review_required", "a discard cannot mark a path for reuse")
        if res.decision == "adopt" and "exclude" in actions:
            raise RecoveryReviewError("recovery_review_required", "adoption requires every change")
        if res.decision != "discard" and "reuse" not in actions:
            raise RecoveryReviewError("recovery_review_required", "a reuse decision needs at least one reused path")
        if res.decision == "redispatch" and len(res.repair_unsuitable) < 3:
            raise RecoveryReviewError(
                "recovery_review_required",
                "redispatch requires repair_unsuitable: why a repair on the same seat cannot fix it",
            )
        if res.decision in ("salvage", "reuse") and len(res.remaining_work) < 3:
            raise RecoveryReviewError(
                "recovery_review_required", "salvage requires remaining_work: what the selected subset leaves undone"
            )
        if res.decision == "discard" and not snapshot.complete:
            raise RecoveryReviewError(
                "recovery_review_required", "the snapshot is incomplete; the original attempt must be retained"
            )
        receipt = RecoveryReceipt(
            attempt_uid=attempt_uid,
            request_id=res.request_id,
            decision=res.decision,
            state="resolved" if res.decision == "discard" else "pending_transfer",
            snapshot_digest=snapshot.digest,
            revision=revision,
            report_ref=res.report_ref,
            reviewer_execution_id=execution_id,
            payload_digest=payload_digest,
            path_count=len(res.paths),
            decided_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        # Keep the original reasons and evidence private, keyed by the winning receipt digest.
        _atomic_write(attempt_dir / f"review-{payload_digest}.json", _canonical(_resolution_payload(res)))
        tmp = attempt_dir / f".decision.{uuid.uuid4().hex}.tmp"
        _atomic_write(tmp, _canonical(receipt.model_dump(mode="json")))
        try:
            os.link(tmp, attempt_dir / "decision.json")  # compare-and-swap: fails if a decision already exists
        except FileExistsError:
            prior = _existing()
            if prior is not None:
                return prior, False
            raise
        finally:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
        return receipt, True

    # -- verified selective transfer (FEAT-1039 M4) ----------------------------------------------------------

    async def transfer(
        self,
        attempt_uid: str,
        execution_id: str,
        resolution: RecoveryResolution,
        *,
        base_cwd: str,
        current_ref: str,
    ) -> Dict[str, Any]:
        """Materialize exactly the reused versions into a fresh private candidate and verify every byte.

        The source attempt and the private snapshot are never modified. The hold is released only after the
        candidate bytes and its durable manifest are verified. Any failure keeps the hold, records the cause,
        invalidates the stale decision/report receipts (so review restarts) and raises.

        Args:
            attempt_uid: Attempt whose ``pending_transfer`` decision is being applied.
            execution_id: Owning execution (must match the hold).
            resolution: The recorded decision; its digest must equal the stored receipt's.
            current_ref: The current integration tip; the recorded base must be its ancestor and no selected
                path may have changed between them (base drift is refused before any write).
            base_cwd: A checkout sharing the object database of the snapshot's ``base_ref`` (base content for
                patch layers is read with ``git show``; nothing is ever checked out or applied there).

        Returns:
            The transfer record (``state == "verified"``, ``candidate_dir``, ``files``, ``excluded``).

        Raises:
            RecoveryReviewError: ``recovery_scope_mismatch`` / ``recovery_review_required`` /
                ``recovery_stale``. Nothing is erased on error.
        """
        async with self.lock_for(attempt_uid):
            # Ownership/decision checks run BEFORE the failure path so a foreign caller can never invalidate receipts.
            snapshot, directory, prior = await asyncio.to_thread(
                self._transfer_precheck_sync, attempt_uid, execution_id, resolution
            )
            if prior is not None:
                # The candidate is verified, so a hold that is still held (interrupted release, or taken again over
                # the same snapshot by an older engine) has nothing left to protect.
                await self._release_locked(attempt_uid)
                return prior  # replay of a completed transfer
            try:
                record = await self._transfer_locked(
                    attempt_uid, resolution, base_cwd, current_ref, snapshot, directory
                )
            except RecoveryReviewError as exc:
                await asyncio.to_thread(self._fail_transfer_sync, attempt_uid, exc.code, exc.message)
                raise
            except (RecoveryCaptureError, OSError, _TooLarge, asyncio.TimeoutError, ValueError) as exc:
                cause = f"{type(exc).__name__}: {exc}"
                await asyncio.to_thread(self._fail_transfer_sync, attempt_uid, "recovery_stale", cause)
                raise RecoveryReviewError("recovery_stale", f"transfer failed, source retained: {cause}") from exc
            await self._release_locked(attempt_uid)
            return record

    async def reject_transfer(self, attempt_uid: str, code: str, cause: str) -> None:
        """Return an attempt to review after a refused transfer: keep the hold, invalidate stale receipts."""
        async with self.lock_for(attempt_uid):
            await asyncio.to_thread(self._fail_transfer_sync, attempt_uid, code, cause)

    def _fail_transfer_sync(self, attempt_uid: str, code: str, cause: str) -> None:
        """Record why the transfer failed and invalidate the receipts so the attempt returns to review."""
        attempt_dir = self._attempt_dir(attempt_uid)
        with contextlib.suppress(OSError):
            for tmp in attempt_dir.glob(".candidate-*"):
                shutil.rmtree(tmp, ignore_errors=True)
        failed = {"state": "failed", "code": code, "cause": cause[:1000]}
        with contextlib.suppress(OSError):
            _atomic_write(attempt_dir / "transfer.json", _canonical(failed))
        for stale in ("decision.json", "review.json"):
            with contextlib.suppress(OSError):
                os.unlink(attempt_dir / stale)

    async def return_to_review(self, attempt_uid: str, execution_id: str, *, code: str, cause: str) -> Dict[str, Any]:
        """Re-hold a released, unspent handoff and void its receipt so it is reviewed again (FEAT-1055/1074).

        Repair/redispatch may return when their route becomes unavailable. Adopt/salvage may return only after the
        engine has verified task-contract drift and reports ``recovery_scope_mismatch``.

        Args:
            attempt_uid: The reviewed attempt whose handoff can no longer dispatch.
            execution_id: Owning execution (must own the hold).
            code: Why it returns (e.g. ``recovery_route_unavailable``); stored with the voided receipt.
            cause: Human-readable cause (truncated to 1000 characters).

        Returns:
            The re-held hold record (``state == "held"``, ``revision`` + 1, ``returned_digest``).

        Raises:
            RecoveryReviewError: ``recovery_scope_mismatch`` (unknown or foreign attempt), ``recovery_conflict`` (not an
                eligible unspent handoff), ``recovery_stale`` (its snapshot is gone). Nothing changes on a refusal.
        """
        async with self.lock_for(attempt_uid):
            record = await asyncio.to_thread(self._return_to_review_sync, attempt_uid, execution_id, code, cause)
            self._held[attempt_uid] = record
            return record

    def _return_to_review_sync(self, attempt_uid: str, execution_id: str, code: str, cause: str) -> Dict[str, Any]:
        if self.root is None or not _ATTEMPT_UID_RE.fullmatch(attempt_uid or ""):
            raise RecoveryReviewError("recovery_scope_mismatch", "no durable recovery root or an unsafe attempt uid")
        directory = self._attempt_dir(attempt_uid)
        hold = self._read_json(directory / "hold.json")
        if not hold or not execution_id or not self.owned_by(hold, execution_id):
            raise RecoveryReviewError(
                "recovery_scope_mismatch", f"attempt {attempt_uid} is not owned by execution {execution_id}"
            )
        receipt = self._read_json(directory / "decision.json") or {}
        if hold.get("state") == "held" and hold.get("returned_digest"):
            # Idempotent retry: a return that stopped after step 1 left decision.json carrying the returned digest;
            # finish steps 2 and 3 for it. The revision never moves twice.
            if receipt.get("payload_digest") == hold["returned_digest"]:
                self._void_after_commit_sync(attempt_uid, directory, receipt, code, cause)
            return hold
        allowed_decisions = {"repair", "redispatch"}
        if code == "recovery_scope_mismatch":
            allowed_decisions.update(("adopt", "salvage"))
        if (
            hold.get("state") != "released"
            or receipt.get("decision") not in allowed_decisions
            or (directory / "seeded.json").exists()
        ):
            raise RecoveryReviewError(
                "recovery_conflict", "this decision and cause do not identify an eligible unspent handoff"
            )
        digest = str(hold.get("snapshot_digest") or "")
        try:
            if not digest:
                raise RecoveryCaptureError("no snapshot digest")
            snapshot_path = self.snapshot_dir(attempt_uid, digest)
            snapshot = RecoverySnapshot.model_validate_json((snapshot_path / "manifest.json").read_bytes())
            if snapshot.digest != digest or _snapshot_digest(snapshot) != digest:
                raise RecoveryCaptureError("manifest digest mismatch")
            self._verify_sync(snapshot_path, snapshot)
        except (OSError, ValueError, RecoveryCaptureError) as exc:
            raise RecoveryReviewError(
                "recovery_stale", f"the reviewed snapshot of attempt {attempt_uid} is gone or damaged: {exc}"
            ) from exc
        payload_digest = str(receipt.get("payload_digest", ""))
        record = dict(hold, state="held", revision=int(hold.get("revision", 1)) + 1, returned_digest=payload_digest)
        self._write_hold_sync(attempt_uid, record)  # (1) commit point: reviewable from here on
        self._void_after_commit_sync(attempt_uid, directory, receipt, code, cause)  # (2) + (3)
        return record

    def _void_after_commit_sync(
        self, attempt_uid: str, directory: Path, receipt: Dict[str, Any], code: str, cause: str
    ) -> None:
        """Void the receipt of an already re-held attempt; an I/O error is logged, never raised.

        The hold is the commit point: raising here would report a failed return for an attempt that is in fact
        reviewable. A leftover ``decision.json`` is finished by the next return or resolution (``returned_digest``).
        """
        try:
            self._void_receipt_sync(directory, receipt, code, cause)
        except OSError:
            self.logger.warning("attempt %s returned to review; voiding its receipt failed", attempt_uid, exc_info=True)

    @staticmethod
    def _void_receipt_sync(
        directory: Path,
        receipt: Dict[str, Any],
        code: str,
        cause: str,
        stale_names: Sequence[str] = ("decision.json", "review.json"),
    ) -> None:
        """Steps 2 and 3 of a return to review: record the voided receipt, then unlink decision/review receipts.

        The candidate directory and ``review-<digest>.json`` stay, exactly as after a refused transfer.
        """
        payload_digest = str(receipt.get("payload_digest", ""))
        returned = {
            "receipt": receipt,
            "code": code,
            "cause": cause[:1000],
            "returned_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        if not (directory / f"returned-{payload_digest}.json").exists():  # keep the first recorded cause
            _atomic_write(directory / f"returned-{payload_digest}.json", _canonical(returned))
        transfer = {
            "state": "returned",
            "code": code,
            "cause": cause[:1000],
            "request_id": receipt.get("request_id", ""),
        }
        _atomic_write(directory / "transfer.json", _canonical(transfer))
        # A later decision of this attempt must not look spent because an earlier one was seeded.
        with contextlib.suppress(FileNotFoundError):
            os.replace(directory / "seeded.json", directory / f"seeded-{payload_digest}.json")
        for stale in stale_names:
            with contextlib.suppress(OSError):
                os.unlink(directory / stale)

    def _transfer_precheck_sync(
        self, attempt_uid: str, execution_id: str, res: RecoveryResolution
    ) -> Tuple[RecoverySnapshot, Path, Optional[Dict[str, Any]]]:
        _record, snapshot, directory = self._load_review_target(attempt_uid, execution_id)
        attempt_dir = self._attempt_dir(attempt_uid)
        stored = self._read_json(attempt_dir / "decision.json")
        if not stored:
            raise RecoveryReviewError("recovery_review_required", "no recorded decision to transfer")
        receipt = RecoveryReceipt.model_validate(stored)
        payload_digest = hashlib.sha256(_canonical(_resolution_payload(res))).hexdigest()
        if receipt.payload_digest != payload_digest or receipt.snapshot_digest != snapshot.digest:
            raise RecoveryReviewError("recovery_stale", "the resolution does not match the recorded decision")
        if receipt.decision == "discard" or receipt.state != "pending_transfer":
            raise RecoveryReviewError("recovery_review_required", "only a reuse decision pending transfer transfers")
        prior = self._read_json(attempt_dir / "transfer.json")
        if (
            prior
            and prior.get("state") == "verified"
            and prior.get("snapshot_digest") == snapshot.digest
            and prior.get("request_id") == receipt.request_id
            and prior.get("candidate_dir") == str(attempt_dir / f"candidate-{payload_digest[:16]}")
        ):
            return snapshot, directory, prior
        return snapshot, directory, None

    async def _transfer_locked(
        self,
        attempt_uid: str,
        res: RecoveryResolution,
        base_cwd: str,
        current_ref: str,
        snapshot: RecoverySnapshot,
        directory: Path,
    ) -> Dict[str, Any]:
        attempt_dir = self._attempt_dir(attempt_uid)
        payload_digest = hashlib.sha256(_canonical(_resolution_payload(res))).hexdigest()
        if not snapshot.complete:
            raise RecoveryReviewError(
                "recovery_review_required", "the snapshot is incomplete; no partial transfer is allowed"
            )

        selected = [(d.layer, d.path) for d in res.paths if d.action == "reuse"]
        by_path: Dict[str, List[str]] = {}
        folded: Dict[str, str] = {}
        for layer, rel in selected:
            reason = self._unsafe_reason(rel)
            if reason:
                raise RecoveryReviewError("recovery_scope_mismatch", f"{rel}: {reason}")
            other = folded.setdefault(rel.casefold(), rel)
            if other != rel:
                raise RecoveryReviewError("recovery_scope_mismatch", f"{rel}: aliases {other}")
            by_path.setdefault(rel, []).append(layer)
        for rel, layers in by_path.items():
            if len(layers) > 1:
                raise RecoveryReviewError(
                    "recovery_scope_mismatch", f"{rel}: several versions ({sorted(layers)}) selected; pick one layer"
                )

        try:
            await _git_bytes(["merge-base", "--is-ancestor", snapshot.base_ref, current_ref], base_cwd)
            drift = _split_nul(
                await _git_bytes(
                    ["diff", "--name-only", "-z", snapshot.base_ref, current_ref, "--", *by_path],
                    base_cwd,
                    env_extra=_LITERAL_PATHSPECS,
                )
            )
        except RecoveryCaptureError as exc:
            raise RecoveryReviewError("recovery_stale", f"the base changed or cannot be verified: {exc}") from exc
        if drift:
            raise RecoveryReviewError("recovery_stale", f"base drift on selected path(s): {sorted(drift)[:5]}")

        tmp = attempt_dir / f".candidate-{uuid.uuid4().hex}"
        files: Dict[str, Dict[str, Any]] = {}
        _private_dir(tmp)
        for layer, rel in selected:
            files[rel] = await self._materialize(snapshot, directory, tmp, layer, rel, base_cwd)
        await asyncio.to_thread(self._verify_candidate_sync, tmp, files)
        final = attempt_dir / f"candidate-{payload_digest[:16]}"
        excluded = [{"layer": d.layer, "path": d.path, "reason": d.reason} for d in res.paths if d.action == "exclude"]
        manifest = {
            "state": "verified",
            "attempt_uid": attempt_uid,
            "snapshot_digest": snapshot.digest,
            "request_id": res.request_id,
            "candidate_dir": str(final),
            "base_ref": snapshot.base_ref,
            "files": files,
            "excluded": excluded,
            "verified_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        await asyncio.to_thread(self._publish_candidate_sync, tmp, final, manifest, attempt_dir)
        return manifest

    @staticmethod
    def _unsafe_reason(rel: str) -> str:
        if not _safe_relpath(rel):
            return "unsafe path"
        if _CREDENTIAL_RE.search(rel):
            return "credential-like path"
        if any(ch in rel for ch in "*?[]\\") or rel.startswith((".git/", ":")) or "/.git/" in rel or rel == ".git":
            return "reserved or pattern path"
        return ""

    async def _materialize(
        self, snapshot: RecoverySnapshot, directory: Path, cand: Path, layer: str, rel: str, base_cwd: str
    ) -> Dict[str, Any]:
        dest = cand / rel
        _private_dir(dest.parent)
        if await asyncio.to_thread(os.path.lexists, dest):
            raise RecoveryReviewError("recovery_scope_mismatch", f"{rel}: collision in the candidate")
        file_blob = next((b for b in snapshot.blobs if b.layer == layer and b.kind == "file" and b.path == rel), None)
        if file_blob is not None:
            data = await asyncio.to_thread((directory / file_blob.blob).read_bytes)
            if hashlib.sha256(data).hexdigest() != file_blob.sha256:
                raise RecoveryCaptureError(f"{rel}: stored bytes failed verification")
            await asyncio.to_thread(_atomic_write, dest, data)
            os.chmod(dest, 0o755 if file_blob.mode & 0o111 else 0o644)
            return {"layer": layer, "sha256": file_blob.sha256, "size": len(data)}
        if any(b.layer == layer and b.kind == "symlink" and b.path == rel for b in snapshot.blobs):
            raise RecoveryReviewError("recovery_scope_mismatch", f"{rel}: symlinks are never transferred")
        patch_blob = next((b for b in snapshot.blobs if b.layer == layer and b.kind == "patch"), None)
        if patch_blob is None:
            raise RecoveryReviewError("recovery_scope_mismatch", f"{rel}: no {layer} version in the snapshot")
        section = self._patch_section((directory / patch_blob.blob).read_bytes(), rel)
        # A staged/unstaged patch is relative to HEAD/the index, not to ``base_ref``: replaying it on the base
        # would silently drop an earlier layer's change to the same path and invent a version that never existed.
        want = rel.encode("utf-8", "surrogateescape")
        for earlier in _PATCH_LAYER_ORDER[: _PATCH_LAYER_ORDER.index(layer)] if layer in _PATCH_LAYER_ORDER else ():
            other = next((b for b in snapshot.blobs if b.layer == earlier and b.kind == "patch"), None)
            if other is not None and any(
                _diff_header_paths(h) == (want, want)
                for h in re.findall(rb"(?m)^diff --git [^\n]*", (directory / other.blob).read_bytes())
            ):
                raise RecoveryReviewError(
                    "recovery_scope_mismatch",
                    f"{rel}: also changed in the {earlier} layer; the {layer} patch alone is not a version the attempt had",
                )
        try:
            await _git_bytes(["rev-parse", "--verify", "--quiet", f"{snapshot.base_ref}^{{commit}}"], base_cwd)
        except RecoveryCaptureError as exc:
            raise RecoveryReviewError("recovery_stale", f"{rel}: the recorded base is not a commit: {exc}") from exc
        creates = re.search(rb"(?m)^new file mode ", section) is not None
        try:
            base = await _git_bytes(["show", f"{snapshot.base_ref}:{rel}"], base_cwd)
        except RecoveryCaptureError as exc:
            if not creates:
                raise RecoveryReviewError("recovery_stale", f"{rel}: the base version cannot be read: {exc}") from exc
            base = b""  # absent at the verified base: a file the attempt created
        if base:
            await asyncio.to_thread(_atomic_write, dest, base)
        patch_file = cand / f".{uuid.uuid4().hex}.patch"
        await asyncio.to_thread(_atomic_write, patch_file, section)
        try:
            await _git_bytes(
                ["apply", str(patch_file)], str(cand), env_extra={"GIT_CEILING_DIRECTORIES": str(cand.parent)}
            )
        except RecoveryCaptureError as exc:
            raise RecoveryReviewError(
                "recovery_stale", f"{rel}: the {layer} version does not apply to the recorded base: {exc}"
            ) from exc
        finally:
            with contextlib.suppress(OSError):
                os.unlink(patch_file)
        data = await asyncio.to_thread(dest.read_bytes)
        os.chmod(dest, 0o644)
        return {"layer": layer, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}

    @staticmethod
    def _patch_section(data: bytes, rel: str) -> bytes:
        """The single ``diff --git`` section of *rel*; renames, deletions and mode-only changes are refused."""
        want = rel.encode("utf-8", "surrogateescape")
        for chunk in re.split(rb"(?m)^(?=diff --git )", data):
            if _diff_header_paths(chunk.split(b"\n", 1)[0]) != (want, want):
                continue
            if re.search(rb"(?m)^(rename (from|to) |deleted file mode |old mode |new mode |copy (from|to) )", chunk):
                raise RecoveryReviewError("recovery_scope_mismatch", f"{rel}: rename, delete or mode change")
            return chunk
        raise RecoveryReviewError("recovery_scope_mismatch", f"{rel}: not found as a plain patch section")

    @staticmethod
    def _verify_candidate_sync(cand: Path, files: Dict[str, Dict[str, Any]]) -> None:
        """Re-read the candidate: exactly the selected files, regular, with the recorded hashes."""
        found: Set[str] = set()
        for dirpath, _dirs, names in os.walk(cand):
            for name in names:
                full = Path(dirpath, name)
                if full.is_symlink() or not full.is_file():
                    raise RecoveryCaptureError(f"unexpected non-regular candidate entry {full.name}")
                found.add(str(full.relative_to(cand)))
        if found != set(files):
            raise RecoveryCaptureError(
                f"candidate content differs from the selection: {sorted(found ^ set(files))[:5]}"
            )
        for rel, meta in files.items():
            if hashlib.sha256((cand / rel).read_bytes()).hexdigest() != meta["sha256"]:
                raise RecoveryCaptureError(f"{rel}: candidate bytes failed verification")

    @staticmethod
    def _publish_candidate_sync(tmp: Path, final: Path, manifest: Dict[str, Any], attempt_dir: Path) -> None:
        if final.exists():
            shutil.rmtree(final)  # a previous failed run of the same decision; never the source or the snapshot
        os.replace(tmp, final)
        _atomic_write(attempt_dir / "transfer.json", _canonical(manifest))

    # -- durable retention across cleanup and restart (FEAT-1039 M5) -------------------------------------

    def _sibling_handoff_sync(self, attempt_uid: str, execution_id: str, record: Dict[str, Any]) -> str:
        """Return another attempt of the same task whose non-discard handoff is still unspent, else an empty string.

        FEAT-1050 (issue:fef87537cbce): a task may carry at most one reviewed handoff; a second one would make
        pending_seed ambiguous forever.
        """
        worktree = record.get("meta", {}).get("feature_worktree")
        handoffs = self._unspent_handoffs(execution_id, record.get("task_id"), worktree)
        return next((uid for uid, _hold, _directory, _receipt in handoffs if uid != attempt_uid), "")

    def _unspent_handoffs(
        self, execution_id: str, task_id: Optional[str], worktree: Optional[str]
    ) -> Iterator[Tuple[str, Dict[str, Any], Path, Dict[str, Any]]]:
        """Yield (uid, hold, directory, receipt) of each non-discard decision of the task not yet seeded."""
        for uid, hold in sorted(self._inventory_sync().items()):
            if not self.owned_by(hold, execution_id):
                continue
            if hold.get("task_id") != task_id or hold.get("meta", {}).get("feature_worktree") != worktree:
                continue
            directory = self._attempt_dir(uid)
            receipt = self._unspent_receipt(directory)
            if receipt:
                yield uid, hold, directory, receipt

    def _unspent_receipt(self, directory: Path) -> Optional[Dict[str, Any]]:
        """The decision receipt of an attempt whose non-discard handoff is not seeded yet, else ``None``."""
        receipt = self._read_json(directory / "decision.json")
        if receipt and receipt.get("decision") != "discard" and not (directory / "seeded.json").exists():
            return receipt
        return None

    def unspent_handoff_branches(self, inventory: Dict[str, Dict[str, Any]]) -> Set[str]:
        """Branches of released holds in *inventory* whose non-discard handoff is not seeded yet (sync, disk reads).

        FEAT-1055: cleanup keeps these sources (and so their snapshots) until the handoff is seeded, because a handoff
        that can no longer dispatch returns to review and needs its snapshot.
        """
        branches: Set[str] = set()
        for uid, rec in inventory.items():
            if rec.get("state") != "released" or not rec.get("branch"):
                continue
            try:
                directory = self._attempt_dir(uid)
            except RecoveryCaptureError:
                continue
            if self._unspent_receipt(directory):
                branches.add(str(rec["branch"]))
        return branches

    def pending_seed(self, execution_id: str, task_id: str, worktree: str) -> Optional[Dict[str, Any]]:
        """Find the verified handoff for the next authorized attempt, including after restart."""
        if not execution_id:
            return None
        found = None
        for uid, hold, directory, receipt in self._unspent_handoffs(execution_id, task_id, worktree):
            if hold["state"] != "released":
                continue
            digest = receipt["payload_digest"]
            evidence = self._read_json(directory / f"review-{digest}.json")
            transfer = self._read_json(directory / "transfer.json") or {}
            if (
                found is not None
                or not evidence
                or hashlib.sha256(_canonical(evidence)).hexdigest() != digest
                or transfer.get("state") != "verified"
                or transfer.get("candidate_dir") != str(directory / f"candidate-{digest[:16]}")
                or transfer.get("snapshot_digest") != hold.get("snapshot_digest")
                or transfer.get("request_id") != receipt["request_id"]
                or set(transfer["files"]) != {d["path"] for d in evidence["paths"] if d["action"] == "reuse"}
            ):
                raise RecoveryReviewError(
                    "recovery_stale",
                    f"ambiguous or unverifiable recovery handoff for {task_id}: attempt {uid}"
                    + (f" and attempt {found['uid']}" if found is not None else ""),
                )
            notes = "".join(
                f"\n{key}: {evidence[key]}" for key in ("remaining_work", "repair_unsuitable") if evidence.get(key)
            )
            found = {
                "uid": uid,
                "seat": hold["meta"].get("seat_label", ""),
                "decision": evidence["decision"],
                "brief": f"Reviewed {evidence['decision']}: {evidence['reason']}\n{evidence['review_evidence']}{notes}",
                "transfer": transfer,
            }
        return found

    async def seed_attempt(self, seed: Dict[str, Any], path: str, attempt_uid: str) -> str:
        """Install reviewed files once into a newly admitted worktree, preserving the private candidate."""
        uid = seed["uid"]
        transfer = seed["transfer"]
        async with self.lock_for(uid):
            try:
                drift = await _git_bytes(
                    ["diff", "--name-only", "-z", transfer["base_ref"], "HEAD", "--", *transfer["files"]],
                    path,
                    env_extra=_LITERAL_PATHSPECS,
                )
                if drift:
                    raise RecoveryReviewError("recovery_stale", "selected base changed before dispatch")
                await asyncio.to_thread(self._seed_sync, uid, transfer, Path(path), attempt_uid)
            except (OSError, RecoveryCaptureError, _TooLarge) as exc:
                raise RecoveryReviewError("recovery_stale", "failed to verify or seed the reviewed candidate") from exc
        return seed["brief"]

    def _seed_sync(self, uid: str, transfer: Dict[str, Any], root: Path, attempt_uid: str) -> None:
        """Check all destination paths and bytes before publishing the handoff receipt."""
        marker = self._attempt_dir(uid) / "seeded.json"
        if marker.exists():
            raise RecoveryReviewError("recovery_conflict", "candidate already seeded")
        candidate = Path(transfer["candidate_dir"])
        files = transfer["files"]
        self._verify_candidate_sync(candidate, files)
        for rel in files:
            dest = root / rel
            if self._unsafe_reason(rel) or dest.resolve() != root.resolve() / rel:
                raise RecoveryReviewError("recovery_scope_mismatch", "unsafe seed destination")
            if files[rel]["layer"] in ("untracked", "ignored") and dest.exists():
                raise RecoveryReviewError("recovery_stale", "seed destination already exists")
        for rel, info in files.items():
            dest = root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = (candidate / rel).read_bytes()
            if hashlib.sha256(data).hexdigest() != info["sha256"]:
                raise RecoveryReviewError("recovery_stale", "candidate changed while seeding")
            mode = (dest if dest.exists() else candidate / rel).stat().st_mode
            _atomic_write(dest, data)
            dest.chmod(0o755 if mode & 0o111 else 0o644)
            if dest.read_bytes() != data:
                raise RecoveryReviewError("recovery_stale", "seed verification failed")
        _atomic_write(marker, _canonical({"attempt_uid": attempt_uid, "request_id": transfer["request_id"]}))

    def _inventory_sync(self) -> Dict[str, Dict[str, Any]]:
        """Classify every attempt directory: ``held`` / ``released`` / ``unknown`` (never a reason to delete)."""
        out: Dict[str, Dict[str, Any]] = {}
        if self.root is None or not self.root.is_dir():
            return out
        for child in sorted(self.root.iterdir()):
            if not child.is_dir():
                continue
            rec = self._read_json(child / "hold.json")
            valid = (
                rec is not None
                and rec.get("state") in ("held", "released")
                and str(rec.get("attempt_uid", "")) == child.name
                and _ATTEMPT_UID_RE.match(child.name) is not None
            )
            if not valid:
                out[child.name] = {"state": "unknown", "attempt_uid": child.name}
                continue
            assert rec is not None
            raw = (child / "hold.json").read_bytes() if (child / "hold.json").exists() else b""
            out[child.name] = dict(rec, fingerprint=hashlib.sha256(raw).hexdigest())
        return out

    async def inventory(self) -> Dict[str, Dict[str, Any]]:
        """``attempt_uid -> record`` for every attempt directory, merged with in-memory holds."""
        found = await asyncio.to_thread(self._inventory_sync)
        for uid, rec in self._held.items():
            if uid not in found and rec.get("state") == "held":
                found[uid] = dict(rec)
        return found

    @staticmethod
    def owned_by(record: Dict[str, Any], execution_id: str) -> bool:
        """True when *record* belongs to *execution_id* (the legacy no-execution scope owns empty-owner holds)."""
        return str(record.get("execution_id", "")) == (execution_id or "")

    async def reconstruct(
        self, execution_id: str, *, active_tasks: Set[str], worktree: str
    ) -> Dict[str, Dict[str, Any]]:
        """Rebuild the in-memory holds of *execution_id* from durable evidence after a restart.

        Only a readable, held record owned by this exact execution, whose task is verifiably inactive and whose
        recorded feature worktree is *worktree*, is adopted. Unknown, foreign, active or unverifiable records are
        left untouched on disk (and keep blocking removal); a timeout never changes that.

        Returns:
            The adopted ``attempt_uid -> record`` map.
        """
        adopted: Dict[str, Dict[str, Any]] = {}
        for uid, rec in (await self.inventory()).items():
            if rec.get("state") != "held" or not self.owned_by(rec, execution_id) or not execution_id:
                continue
            if str(rec.get("task_id", "")) in active_tasks:
                self.logger.warning("recovery hold %s has unknown activity; not adopted", uid)
                continue
            if rec.get("meta", {}).get("feature_worktree") not in ("", None, worktree):
                continue
            async with self.lock_for(uid):
                self._held.setdefault(uid, {k: v for k, v in rec.items() if k != "fingerprint"})
            adopted[uid] = rec
        return adopted

    @contextlib.asynccontextmanager
    async def retention_gate(self, execution_id: str):
        """Serialize with capture/resolution/transfer of every unreleased attempt and recheck their hashes.

        Yields the inventory observed UNDER the attempt locks, so a decision racing the caller is either complete
        before the caller looks or waits until the caller is done.

        Raises:
            RecoveryReviewError: ``recovery_stale`` when the durable state keeps changing under the locks.
        """
        for _ in range(3):
            first = await self.inventory()
            uids = sorted(uid for uid, rec in first.items() if rec.get("state") != "released")
            async with contextlib.AsyncExitStack() as stack:
                for uid in uids:
                    await stack.enter_async_context(self.lock_for(uid))
                second = await self.inventory()
                if {u: second.get(u, {}).get("fingerprint") for u in uids} == {
                    u: first[u].get("fingerprint") for u in uids
                } and {u for u, r in second.items() if r.get("state") != "released"} == set(uids):
                    yield second
                    return
        raise RecoveryReviewError("recovery_stale", "recovery state kept changing; retry once it settles")

    async def release_branch(self, branch: str) -> None:
        """Release every unreleased hold recorded for *branch* (it was merged, so nothing is left to review)."""
        for uid, rec in (await self.inventory()).items():
            if rec.get("state") == "held" and rec.get("branch") == branch and not rec.get("snapshot_digest"):
                await self.release(uid)

    async def annotate(self, attempt_uid: str, **fields: str) -> None:
        """Merge attribution (``cause``/``backend``/``model``) into an existing hold; never creates one."""
        async with self.lock_for(attempt_uid):
            record = self._held.get(attempt_uid)
            if record is None and self.root is not None:
                record = await asyncio.to_thread(self._read_json, self._hold_path(attempt_uid))
            if not isinstance(record, dict) or record.get("state") not in ("held", "released"):
                return
            merged = dict(record, **{k: v for k, v in fields.items() if v})
            if self.root is not None:
                try:
                    await asyncio.to_thread(self._write_hold_sync, attempt_uid, merged)
                except OSError:
                    self.logger.warning("could not annotate hold of %s", attempt_uid, exc_info=True)
                    return
            if record.get("state") == "held":
                self._held[attempt_uid] = merged

    def _purge_sync(self, attempt_uid: str) -> bool:
        directory = self._attempt_dir(attempt_uid)
        record = self._read_json(directory / "hold.json")
        if not record or record.get("state") != "released":
            return False  # never purge a hold that is not provably released
        decision = self._read_json(directory / "decision.json") or {}
        transfer = self._read_json(directory / "transfer.json") or {}
        audit = {
            "attempt_uid": attempt_uid,
            "task_id": record.get("task_id", ""),
            "execution_id": record.get("execution_id", ""),
            "cause": record.get("cause", ""),
            "backend": record.get("backend", ""),
            "model": record.get("model", ""),
            "decision": decision.get("decision", ""),
            "path_count": decision.get("path_count", 0),
            "selected": len(transfer.get("files", {})) if transfer.get("state") == "verified" else 0,
            "excluded": len(transfer.get("excluded", [])) if transfer.get("state") == "verified" else 0,
            "failed_transfer": transfer.get("state") == "failed",
            "purged_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        _atomic_write(directory / "audit.json", _canonical(audit))
        shutil.rmtree(directory / "snapshots", ignore_errors=True)  # private source bytes; receipts stay
        return True

    async def purge(self, attempt_uids: Sequence[str]) -> int:
        """Delete the private snapshot bytes of released attempts whose removal already succeeded."""
        purged = 0
        for uid in attempt_uids:
            async with self.lock_for(uid):
                with contextlib.suppress(OSError, RecoveryCaptureError):
                    purged += 1 if await asyncio.to_thread(self._purge_sync, uid) else 0
        return purged

    def hold_cause(self, attempt_uid: str) -> Optional[str]:
        """Recovery cause recorded on *attempt_uid*'s hold; ``None`` without a hold or a cause (FEAT-1050 M3).

        Sync (``hold_record`` may read ``hold.json``): call it through ``asyncio.to_thread`` from async code.
        """
        record = self.hold_record(attempt_uid)
        cause = record.get("cause") if record else None
        return str(cause) if cause else None

    def _metrics_sync(self) -> Dict[str, Any]:
        counts: Dict[Tuple[str, str, str, str], int] = {}
        out: Dict[str, Any] = {"pending": 0, "unknown": 0, "selected": 0, "excluded": 0, "failed_transfers": 0}
        if self.root is None or not self.root.is_dir():
            return dict(out, by=[])
        for child in sorted(self.root.iterdir()):
            if not child.is_dir():
                continue
            rec = self._read_json(child / "hold.json")
            if not rec or rec.get("state") not in ("held", "released") or rec.get("attempt_uid") != child.name:
                out["unknown"] += 1
                continue
            decision = self._read_json(child / "decision.json")
            audit = self._read_json(child / "audit.json") or {}
            transfer = self._read_json(child / "transfer.json") or {}
            if rec.get("state") == "held" or not decision:
                if rec.get("state") == "held":
                    out["pending"] += 1
                continue  # a final decision is counted once, from its single compare-and-swap receipt
            key = (
                str(rec.get("cause") or "unknown"),
                str(decision.get("decision", "")),
                str(rec.get("backend") or "unknown"),
                str(rec.get("model") or "unknown"),
            )
            counts[key] = counts.get(key, 0) + 1
            if audit:
                out["selected"] += int(audit.get("selected", 0))
                out["excluded"] += int(audit.get("excluded", 0))
                out["failed_transfers"] += 1 if audit.get("failed_transfer") else 0
            elif transfer.get("state") == "verified":
                out["selected"] += len(transfer.get("files", {}))
                out["excluded"] += len(transfer.get("excluded", []))
            elif transfer.get("state") == "failed":
                out["failed_transfers"] += 1
        out["by"] = [
            {"cause": c, "decision": d, "backend": b, "model": m, "count": n}
            for (c, d, b, m), n in sorted(counts.items())
        ]
        return out

    async def metrics(self) -> Dict[str, Any]:
        """Unique-receipt counts by cause, decision, backend and model; pending and unknown reported apart.

        ``feedback_eligible`` counts only verified implementation defects: an invalid contract or an
        infrastructure cause alone never justifies model feedback or suspension.
        """
        data = await asyncio.to_thread(self._metrics_sync)
        data["feedback_eligible"] = sum(r["count"] for r in data["by"] if r["cause"] == "implementation_defect")
        return data
