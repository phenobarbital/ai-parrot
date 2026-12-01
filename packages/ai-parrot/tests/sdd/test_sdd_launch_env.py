"""Worker assignment validation and private handoff regression tests."""

from __future__ import annotations
import json
import os
from pathlib import Path
import stat
import pytest
from parrot.flows.dev_loop import feature_launcher as launcher

SECRET = "s3cr3t-sentinel-value"


@pytest.fixture
def handoff_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep normal handoff creation in a test-owned runtime directory."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture(autouse=True)
def _no_real_sandbox_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    """Avoid real sandbox preflight in launcher tests."""
    monkeypatch.setattr(launcher, "_preflight_sandbox", lambda worktree, domains: None)


@pytest.fixture(autouse=True)
def _no_grace_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    """Avoid real detach polling delays."""
    monkeypatch.setattr(launcher.time, "sleep", lambda seconds: None)


@pytest.fixture(autouse=True)
def _restore_sandbox_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Restore the pre-existing sandbox mode after launch tests."""
    monkeypatch.setenv(launcher.native_claude_sandbox.MODE_ENV, "required")
    monkeypatch.delenv(launcher.native_claude_sandbox.MODE_ENV)


posix_only = pytest.mark.skipif(os.name != "posix", reason="POSIX file modes and symlinks")


def test_parse_env_assignments_sets_and_forwards() -> None:
    """Preserve empty values, equals signs, bare snapshots and last assignment wins."""
    base = {"SCRATCH_DSN": "postgres://x", "EMPTY": ""}
    parsed = launcher.parse_env_assignments(["A=1", "B=", "C=a=b", "SCRATCH_DSN", "A=2", "PATH=/x", "EMPTY"], base)
    assert parsed == {"A": "2", "B": "", "C": "a=b", "SCRATCH_DSN": "postgres://x", "PATH": "/x", "EMPTY": ""}
    assert launcher.parse_env_assignments([], base) == {}


@pytest.mark.parametrize(
    "raw,shown", [("=x", "<empty>"), ("1A=x", "1A"), ("A-B=x", "A-B"), ("", "<empty>"), ("A\n=x", "A\n")]
)
def test_parse_env_assignments_rejects_invalid_names(raw: str, shown: str) -> None:
    """Reject malformed names without echoing assignment values."""
    raw = raw.replace("=x", f"={SECRET}")
    with pytest.raises(launcher.LaunchError) as exc:
        launcher.parse_env_assignments([raw], {})
    assert exc.value.exit_code == 2
    assert shown in str(exc.value)
    assert SECRET not in str(exc.value)


def test_parse_env_assignments_rejects_reserved_names() -> None:
    """Every reserved name and prefix is rejected, with the sandbox hint where relevant."""
    names = [*launcher.RESERVED_ENV_NAMES, "PARROT_SDD_ANYTHING", "PARROT_SDD_SANDBOX_MODE"]
    for name in names:
        for form in (f"{name}={SECRET}", name):
            with pytest.raises(launcher.LaunchError) as exc:
                launcher.parse_env_assignments([form], {name: SECRET})
            assert exc.value.exit_code == 2
            assert name in str(exc.value)
            assert SECRET not in str(exc.value)
    with pytest.raises(launcher.LaunchError, match="--sandbox"):
        launcher.parse_env_assignments(["PARROT_SDD_SANDBOX_MODE=off"], {})
    for allowed in ("PATH", "VIRTUAL_ENV", "GH_TOKEN", "SITE_ROOT", "SCRATCH_DSN"):
        assert launcher.parse_env_assignments([f"{allowed}=1"], {}) == {allowed: "1"}


def test_parse_env_assignments_bare_name_unset_is_exit_two() -> None:
    """A bare name absent from the snapshot is rejected."""
    with pytest.raises(launcher.LaunchError, match="not set in the launching environment") as exc:
        launcher.parse_env_assignments(["MISSING"], {"OTHER": SECRET})
    assert exc.value.exit_code == 2
    assert SECRET not in str(exc.value)


def test_parse_env_assignments_rejects_nul_value() -> None:
    """A NUL cannot be represented in an exec environment."""
    with pytest.raises(launcher.LaunchError) as exc:
        launcher.parse_env_assignments(["A=x\x00y"], {})
    assert exc.value.exit_code == 2
    assert "x" not in str(exc.value).split("A", 1)[1].replace("exec", "")


@posix_only
def test_write_and_read_env_handoff_round_trip(handoff_dir: Path) -> None:
    """Check permissions, JSON round-trip and deletion before return."""
    payload = {"SCRATCH_DSN": SECRET, "EMPTY": ""}
    path = launcher.write_env_handoff(payload)
    assert path.parent.parent == handoff_dir
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(path.read_text()) == payload
    assert launcher.read_env_handoff(path) == payload
    assert not path.exists()
    assert not path.parent.exists()


@posix_only
def test_handoff_path_never_embeds_forwarded_runtime_or_temp_dirs(
    handoff_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A forwarded XDG_RUNTIME_DIR/TMPDIR value must not decide where the handoff lives."""
    forwarded = tmp_path / "forwarded-secret-dir"
    forwarded.mkdir()
    monkeypatch.setenv("TMPDIR", str(forwarded))
    fallback = tmp_path / "fallback"
    fallback.mkdir()
    monkeypatch.setattr(launcher, "_HANDOFF_FALLBACK_DIR", str(fallback))
    path = launcher.write_env_handoff({"XDG_RUNTIME_DIR": str(forwarded), "TMPDIR": str(forwarded)})
    try:
        assert str(forwarded) not in str(path)
        assert path.parent.parent == fallback
    finally:
        launcher._discard_env_handoff(path)
    assert not path.parent.exists()


@posix_only
def test_write_env_handoff_failure_removes_directory(
    handoff_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failure after the directory exists leaves nothing behind."""

    def boom(*args: object, **kwargs: object) -> int:
        raise OSError("boom")

    monkeypatch.setattr(launcher.os, "open", boom)
    with pytest.raises(OSError):
        launcher.write_env_handoff({"A": "1"})
    assert list(handoff_dir.iterdir()) == []


@posix_only
def test_read_env_handoff_refuses_unsafe_files(
    handoff_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Refuse symlinks, nonregular files, ownership/mode errors and invalid payloads."""

    def make(name: str, body: str, mode: int = 0o600) -> Path:
        target = handoff_dir / name
        target.write_text(body)
        target.chmod(mode)
        return target

    def refuse(path: Path) -> None:
        with pytest.raises(launcher.LaunchError) as exc:
            launcher.read_env_handoff(path)
        assert exc.value.exit_code == 2
        assert SECRET not in str(exc.value)

    good = json.dumps({"A": SECRET})
    # Symlink: refused, target preserved, only the link removed.
    target = make("target.json", good)
    link = handoff_dir / "link.json"
    link.symlink_to(target)
    refuse(link)
    assert target.read_text() == good and not link.is_symlink()
    # Group/other permission bits.
    refuse(make("open.json", good, 0o644))
    # Nonregular: FIFO must not block; directory is not removed.
    fifo = handoff_dir / "fifo.json"
    os.mkfifo(fifo)
    refuse(fifo)
    directory = handoff_dir / "dir.json"
    directory.mkdir()
    refuse(directory)
    assert directory.is_dir()
    # Missing file.
    refuse(handoff_dir / "missing.json")
    # Malformed payloads: JSON syntax, non-object, non-str value, non-str-safe name, reserved, NUL.
    bad_bodies = [
        f"{{not json {SECRET}",
        json.dumps([SECRET]),
        json.dumps({"A": 1, "B": SECRET}),
        json.dumps({"1A": SECRET}),
        json.dumps({"PYTHONPATH": SECRET}),
        json.dumps({"PARROT_SDD_X": SECRET}),
        json.dumps({"A": "x\x00" + SECRET}),
    ]
    for index, body in enumerate(bad_bodies):
        bad = make(f"bad{index}.json", body)
        refuse(bad)
        assert not bad.exists()
    # Foreign owner (simulated: this process claims a different uid).
    owned = make("foreign.json", good)
    real_uid = os.getuid()
    monkeypatch.setattr(launcher.os, "getuid", lambda: real_uid + 1)
    refuse(owned)
    assert owned.exists()  # not ours to delete
    monkeypatch.undo()
    # Oversized payload.
    big = make("big.json", json.dumps({"A": "x" * (launcher._ENV_HANDOFF_MAX_BYTES + 1)}))
    refuse(big)
