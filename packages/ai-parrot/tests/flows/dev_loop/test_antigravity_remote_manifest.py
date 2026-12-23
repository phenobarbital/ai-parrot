"""FEAT-966 M5: remote manifest + diff validation."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Dict, List, Literal

import pytest

from parrot.flows.dev_loop.dispatchers.antigravity_remote import (
    RemoteEntry,
    RemoteFidelityError,
    RemoteManifest,
    build_baseline,
    diff_manifests,
    validate_remote_diff,
)

TARGET = "pkg/target.py"
NEW = "pkg/new.py"
CONTRACT = "pkg/contract.py"
TASK_FILE = "sdd/tasks/active/TASK-1.md"
WRITABLE = [TARGET, NEW]


def _baseline(tmp_path: Path) -> RemoteManifest:
    for rel in (TARGET, CONTRACT, TASK_FILE):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"original {rel}\n")
    return build_baseline(str(tmp_path), writable=WRITABLE, read_only=[CONTRACT, TASK_FILE])


def _entry(path: str, content: str = "changed", *, kind: Literal["file", "link", "other"] = "file") -> RemoteEntry:
    data = content.encode()
    return RemoteEntry(path=path, sha256=hashlib.sha256(data).hexdigest(), size=len(data), writable=False, kind=kind)


def _remote(baseline: RemoteManifest, *changes: RemoteEntry, drop: tuple[str, ...] = ()) -> RemoteManifest:
    entries: Dict[str, RemoteEntry] = {k: v for k, v in baseline.entries.items() if k not in drop}
    entries.update({entry.path: entry for entry in changes})
    return RemoteManifest(entries=entries)


def _validate(
    baseline: RemoteManifest,
    remote: RemoteManifest,
    *,
    writable: List[str] = WRITABLE,
    max_files: int = 100,
    max_bytes: int = 100_000,
) -> List[str]:
    return validate_remote_diff(
        diff_manifests(baseline, remote),
        baseline,
        remote,
        writable=writable,
        max_files=max_files,
        max_bytes=max_bytes,
    )


def _code(baseline: RemoteManifest, remote: RemoteManifest, **kwargs: int) -> str:
    with pytest.raises(RemoteFidelityError) as excinfo:
        _validate(baseline, remote, **kwargs)
    assert str(excinfo.value).startswith(f"{excinfo.value.code}: ")
    return excinfo.value.code


def test_validate_diff_readonly_modified(tmp_path: Path) -> None:
    baseline = _baseline(tmp_path)
    remote = _remote(baseline, _entry(TARGET), _entry(CONTRACT))
    assert _code(baseline, remote) == "readonly_modified"


def test_validate_diff_readonly_deleted(tmp_path: Path) -> None:
    baseline = _baseline(tmp_path)
    remote = _remote(baseline, _entry(TARGET), drop=(CONTRACT,))
    assert _code(baseline, remote) == "readonly_deleted"


def test_validate_diff_undeclared_addition(tmp_path: Path) -> None:
    baseline = _baseline(tmp_path)
    remote = _remote(baseline, _entry(TARGET), _entry("pkg/extra.py"))
    assert _code(baseline, remote) == "undeclared_change"


def test_validate_diff_scratch_allowed(tmp_path: Path) -> None:
    baseline = _baseline(tmp_path)
    remote = _remote(baseline, _entry(TARGET), _entry("scratch/notes.txt"), _entry("scratch/sdd/x.md"))
    assert diff_manifests(baseline, remote).added == []
    assert _validate(baseline, remote) == [TARGET]


def test_validate_diff_scratch_link_rejected(tmp_path: Path) -> None:
    baseline = _baseline(tmp_path)
    remote = _remote(baseline, _entry(TARGET), _entry("scratch/into-project", kind="link"))
    assert _code(baseline, remote) == "unsafe_path"
    # The same code covers links and escaping keys under the project, even when the content is unchanged.
    linked = baseline.entries[TARGET].model_copy(update={"kind": "link"})
    assert _code(baseline, _remote(baseline, linked)) == "unsafe_path"
    for bad in ("/etc/passwd", "../outside.py", "pkg//new.py", "./pkg/new.py", "pkg\\new.py", "scratch/../x"):
        assert _code(baseline, _remote(baseline, _entry(bad))) == "unsafe_path", bad
    mismatched = RemoteManifest(entries={**baseline.entries, NEW: _entry("pkg/other.py")})
    assert _code(baseline, mismatched) == "unsafe_path"


def test_validate_diff_limits(tmp_path: Path) -> None:
    baseline = _baseline(tmp_path)
    # Also violates later checks: limits are reported first.
    remote = _remote(baseline, _entry("../outside.py"))
    assert _code(baseline, remote, max_files=len(remote.entries) - 1) == "limit_exceeded"
    total = sum(entry.size for entry in remote.entries.values())
    assert _code(baseline, remote, max_bytes=total - 1) == "limit_exceeded"
    within = _remote(baseline, _entry(TARGET))
    size = sum(entry.size for entry in within.entries.values())
    assert _validate(baseline, within, max_files=len(within.entries), max_bytes=size) == [TARGET]


def test_validate_diff_deletion_unsupported(tmp_path: Path) -> None:
    baseline = _baseline(tmp_path)
    remote = _remote(baseline, _entry(NEW), drop=(TARGET,))
    assert _code(baseline, remote) == "unsupported_deletion"


def test_validate_diff_protected_path(tmp_path: Path) -> None:
    baseline = _baseline(tmp_path)
    for path in ("sdd/ledger/issues.jsonl", ".git/config", ".git", ".sdd-coder/state.json"):
        assert _code(baseline, _remote(baseline, _entry(path))) == "protected_path", path
    # Read-only files under sdd/ are protected first; declaring a protected path does not unlock it.
    assert _code(baseline, _remote(baseline, _entry(TASK_FILE))) == "protected_path"
    assert _code(baseline, _remote(baseline, drop=(TASK_FILE,))) == "protected_path"
    declared = _remote(baseline, _entry("sdd/WORKFLOW.md"))
    with pytest.raises(RemoteFidelityError) as excinfo:
        _validate(baseline, declared, writable=["sdd/WORKFLOW.md"])
    assert excinfo.value.code == "protected_path"


def test_build_baseline_rejects_symlink(tmp_path: Path) -> None:
    root = tmp_path / "checkout"
    (root / "real").mkdir(parents=True)
    (root / "real" / "a.py").write_text("a\n")
    outside = tmp_path / "outside.py"
    outside.write_text("secret\n")
    (root / "escape.py").symlink_to(outside)
    (root / "inner").symlink_to(root / "real")
    (root / "dangling.py").symlink_to(root / "missing.py")
    for bad in ("escape.py", "inner/a.py", "dangling.py", "../outside.py", str(outside), "real", "scratch/a.py"):
        for writable, read_only in (([bad], []), ([], [bad])):
            with pytest.raises(RemoteFidelityError) as excinfo:
                build_baseline(str(root), writable=writable, read_only=read_only)
            assert excinfo.value.code == "unsafe_path", bad


def test_validate_diff_accepts_declared_changes(tmp_path: Path) -> None:
    baseline = _baseline(tmp_path)
    assert sorted(baseline.entries) == sorted([TARGET, CONTRACT, TASK_FILE])
    content = (tmp_path / TARGET).read_bytes()
    assert baseline.entries[TARGET].sha256 == hashlib.sha256(content).hexdigest()
    assert baseline.entries[TARGET].size == len(content)
    assert baseline.entries[TARGET].writable is True
    assert baseline.entries[CONTRACT].writable is False
    remote = _remote(baseline, _entry(TARGET), _entry(NEW))
    assert _validate(baseline, remote) == [NEW, TARGET]
    assert _validate(baseline, _remote(baseline)) == []


# ---------------------------------------------------------------------------
# FEAT-1085 / TASK-6806 -- <NNN> migration placeholders in remote baseline
# and diff validation (spec G4 / AC 11).
# ---------------------------------------------------------------------------

PLACEHOLDER = "pkg/migrations/<NNN>_backfill.sql"
CONCRETE = "pkg/migrations/201_backfill.sql"


def test_build_baseline_omits_valid_writable_placeholder(tmp_path: Path) -> None:
    baseline = build_baseline(str(tmp_path), writable=[PLACEHOLDER], read_only=[])
    assert baseline.entries == {}
    # Even if the literal path somehow exists, it is never hashed.
    literal = tmp_path / PLACEHOLDER
    literal.parent.mkdir(parents=True)
    literal.write_text("literal\n")
    assert build_baseline(str(tmp_path), writable=[PLACEHOLDER], read_only=[]).entries == {}


@pytest.mark.parametrize(
    "placeholder",
    [
        "pkg/migrations/<NNN>/up.sql",
        "pkg/migrations/<NNN>_a_<NNN>.sql",
    ],
)
def test_build_baseline_rejects_invalid_placeholder_placement(tmp_path: Path, placeholder: str) -> None:
    for writable, read_only in (([placeholder], []), ([], [placeholder])):
        with pytest.raises(RemoteFidelityError) as excinfo:
            build_baseline(str(tmp_path), writable=writable, read_only=read_only)
        assert excinfo.value.code == "unsafe_path"


def test_build_baseline_rejects_placeholder_in_read_only(tmp_path: Path) -> None:
    with pytest.raises(RemoteFidelityError) as excinfo:
        build_baseline(str(tmp_path), writable=[], read_only=[PLACEHOLDER])
    assert excinfo.value.code == "unsafe_path"


def test_build_baseline_still_rejects_scratch_placeholder(tmp_path: Path) -> None:
    with pytest.raises(RemoteFidelityError) as excinfo:
        build_baseline(str(tmp_path), writable=["scratch/<NNN>.sql"], read_only=[])
    assert excinfo.value.code == "unsafe_path"


def test_validate_diff_matches_one_concrete_migration_for_placeholder(tmp_path: Path) -> None:
    baseline = _baseline(tmp_path)
    remote = _remote(baseline, _entry(TARGET), _entry(CONCRETE))
    assert _validate(baseline, remote, writable=[TARGET, PLACEHOLDER]) == sorted([TARGET, CONCRETE])


def test_validate_diff_rejects_two_concrete_migrations_for_one_placeholder(tmp_path: Path) -> None:
    baseline = _baseline(tmp_path)
    other = "pkg/migrations/202_other.sql"
    remote = _remote(baseline, _entry(TARGET), _entry(CONCRETE), _entry(other))
    with pytest.raises(RemoteFidelityError) as excinfo:
        _validate(baseline, remote, writable=[TARGET, PLACEHOLDER])
    assert excinfo.value.code == "undeclared_change"


def test_validate_diff_exact_declaration_wins_over_placeholder(tmp_path: Path) -> None:
    """An exact concrete declaration is consumed by exact matching, not the placeholder."""
    baseline = _baseline(tmp_path)
    concrete_placeholder = "pkg/migrations/<NNN>_backfill.sql"
    remote = _remote(baseline, _entry(TARGET), _entry(CONCRETE), _entry("pkg/migrations/202_backfill.sql"))
    # Exact declaration consumes CONCRETE; placeholder matches the other one.
    assert _validate(baseline, remote, writable=[TARGET, CONCRETE, concrete_placeholder]) == sorted(
        [TARGET, CONCRETE, "pkg/migrations/202_backfill.sql"]
    )
