"""Worker assignment validation and private handoff regression tests."""

from __future__ import annotations
import builtins
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import pytest
from click.testing import CliRunner
from parrot.cli import cli as devloop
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
def _no_real_coder_preflight(monkeypatch: pytest.MonkeyPatch) -> None:
    """The coder preflight has dedicated tests; elsewhere it must not spawn an MCP server."""

    def stub(worktree: Path, env: dict[str, str]) -> str:
        return "launch-worker: parrot-sdd-coder preflight: reachable (stubbed)"

    monkeypatch.setattr(launcher, "_coder_preflight", stub)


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
    "raw,shown", [("=x", "<empty>"), ("1A=x", "1A"), ("A-B=x", "A-B"), ("", "argument 1"), ("A\n=x", "A\n")]
)
def test_parse_env_assignments_rejects_invalid_names(raw: str, shown: str) -> None:
    """Reject malformed names without echoing assignment values."""
    raw = raw.replace("=x", f"={SECRET}")
    with pytest.raises(launcher.LaunchError) as exc:
        launcher.parse_env_assignments([raw], {})
    assert exc.value.exit_code == 2
    assert shown in str(exc.value)
    assert SECRET not in str(exc.value)


def test_parse_env_assignments_bare_invalid_argument_not_echoed() -> None:
    """A bare malformed argument is reported by position, never by its text (AC12)."""
    with pytest.raises(launcher.LaunchError) as exc:
        launcher.parse_env_assignments(["ok=1", "sk-secret-123"], {})
    assert exc.value.exit_code == 2
    assert "argument 2" in str(exc.value)
    assert "sk-secret-123" not in str(exc.value)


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
def test_read_env_handoff_refuses_when_delete_fails(handoff_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A handoff that cannot be deleted is never returned, so no worker starts with it on disk."""
    path = launcher.write_env_handoff({"SCRATCH_DSN": SECRET})
    real_unlink = os.unlink

    def refuse(target: object, *args: object, **kwargs: object) -> None:
        if os.fspath(target) == os.fspath(path):  # type: ignore[arg-type]
            raise PermissionError("simulated")
        real_unlink(target, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(launcher.os, "unlink", refuse)
    with pytest.raises(launcher.LaunchError) as exc:
        launcher.read_env_handoff(path)
    assert exc.value.exit_code == 2 and SECRET not in str(exc.value)
    monkeypatch.setattr(launcher.os, "unlink", real_unlink)
    launcher._discard_env_handoff(path)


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
    private = handoff_dir / "parrot-sdd-env-test"
    private.mkdir(mode=0o700)

    def make(name: str, body: str, mode: int = 0o600) -> Path:
        target = private / name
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
    link = private / "link.json"
    link.symlink_to(target)
    refuse(link)
    assert target.read_text() == good and not link.is_symlink()
    # Group/other permission bits.
    refuse(make("open.json", good, 0o644))
    # Nonregular: FIFO must not block; directory is not removed.
    fifo = private / "fifo.json"
    os.mkfifo(fifo)
    refuse(fifo)
    directory = private / "dir.json"
    directory.mkdir()
    refuse(directory)
    assert directory.is_dir()
    # Missing file.
    refuse(private / "missing.json")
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


@posix_only
def test_read_env_handoff_refuses_unsafe_parent(handoff_dir: Path) -> None:
    """A symlinked, group-accessible or unprefixed parent is refused; nothing inside it is deleted (AC10)."""
    good = json.dumps({"A": SECRET})
    # Symlinked parrot-sdd-env- parent.
    real = handoff_dir / "real-target"
    real.mkdir(mode=0o700)
    (real / launcher.ENV_HANDOFF_NAME).write_text(good)
    (real / launcher.ENV_HANDOFF_NAME).chmod(0o600)
    link = handoff_dir / "parrot-sdd-env-link"
    link.symlink_to(real, target_is_directory=True)
    with pytest.raises(launcher.LaunchError) as exc:
        launcher.read_env_handoff(link / launcher.ENV_HANDOFF_NAME)
    assert exc.value.exit_code == 2 and SECRET not in str(exc.value)
    assert (real / launcher.ENV_HANDOFF_NAME).read_text() == good  # nothing deleted in a failed parent
    # Group/other-accessible parrot-sdd-env- parent.
    open_dir = handoff_dir / "parrot-sdd-env-open"
    open_dir.mkdir(mode=0o750)
    (open_dir / launcher.ENV_HANDOFF_NAME).write_text(good)
    (open_dir / launcher.ENV_HANDOFF_NAME).chmod(0o600)
    with pytest.raises(launcher.LaunchError) as exc:
        launcher.read_env_handoff(open_dir / launcher.ENV_HANDOFF_NAME)
    assert exc.value.exit_code == 2 and SECRET not in str(exc.value)
    assert (open_dir / launcher.ENV_HANDOFF_NAME).read_text() == good
    # Unprefixed parent, even with a private mode.
    plain = handoff_dir / "plain"
    plain.mkdir(mode=0o700)
    (plain / launcher.ENV_HANDOFF_NAME).write_text(good)
    (plain / launcher.ENV_HANDOFF_NAME).chmod(0o600)
    with pytest.raises(launcher.LaunchError) as exc:
        launcher.read_env_handoff(plain / launcher.ENV_HANDOFF_NAME)
    assert exc.value.exit_code == 2 and SECRET not in str(exc.value)
    assert (plain / launcher.ENV_HANDOFF_NAME).read_text() == good


@posix_only
def test_handoff_parent_reads_runtime_dir_from_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The snapshot's XDG_RUNTIME_DIR places the handoff; base_env=None keeps os.environ (AC11)."""
    from_env = tmp_path / "from-environ"
    from_env.mkdir()
    from_snapshot = tmp_path / "from-snapshot"
    from_snapshot.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(from_env))
    path = launcher.write_env_handoff({"A": "1"}, base_env={"XDG_RUNTIME_DIR": str(from_snapshot)})
    try:
        assert path.parent.parent == from_snapshot
    finally:
        launcher._discard_env_handoff(path)
    path = launcher.write_env_handoff({"A": "1"})
    try:
        assert path.parent.parent == from_env
    finally:
        launcher._discard_env_handoff(path)


# --- launcher transport ------------------------------------------------------------------------------------

_SRC = str(Path(__file__).resolve().parents[2] / "src")


def _result(argv: list[str], code: int = 0, stdout: str = "") -> subprocess.CompletedProcess[str]:
    """Build a scripted subprocess result."""
    return subprocess.CompletedProcess(argv, code, stdout, "")


def _primary(tmp_path: Path) -> Path:
    """Create a minimal primary checkout with one feature index."""
    primary = tmp_path / "primary"
    (primary / ".git").mkdir(parents=True, exist_ok=True)
    index = primary / "sdd" / "tasks" / "index" / "sandbox.json"
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_text(
        json.dumps({"feature": "sandbox", "feature_id": "FEAT-768", "spec": "sdd/specs/sandbox.md"}), encoding="utf-8"
    )
    return primary


def _host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, session: bool | None) -> Path:
    """Stub the host boundary; ``session=None`` leaves ``tmux_session_exists`` real."""
    primary = _primary(tmp_path)
    worktree = tmp_path / "feature"
    worktree.mkdir(exist_ok=True)
    monkeypatch.chdir(primary)
    monkeypatch.setenv("PWD", str(primary))
    monkeypatch.delenv("TMUX", raising=False)
    if session is not None:
        monkeypatch.setattr(launcher, "tmux_session_exists", lambda name: session)
    monkeypatch.setattr(launcher, "ensure_feature_worktree", lambda checkout, ref: worktree)
    monkeypatch.setattr(launcher, "resolve_agy", lambda: tmp_path / "agy")
    monkeypatch.setattr(launcher, "require_official_agy", lambda agy: None)
    monkeypatch.setattr(launcher, "google_worker_sandbox", lambda sandbox, domains: "bubblewrap")
    monkeypatch.setattr(launcher, "_require_agy_hooks", lambda checkout: None)
    monkeypatch.setattr(launcher.shutil, "which", lambda name, path=None: "/opt/bin/tmux" if name == "tmux" else None)
    monkeypatch.setattr(launcher.native_claude_sandbox, "sandbox_platform", lambda: "linux")
    # Host-only git step; stubbed so the subprocess spy sees only tmux clients on any host.
    monkeypatch.setattr(launcher, "_enable_push_protection", lambda worktree: "push protection stubbed")
    monkeypatch.setattr(launcher, "_defer_commit_signing", lambda worktree: None)
    return worktree


def _go(*, tmux: bool = True, detach: bool = True, host: str = "claude", **kwargs: object) -> int:
    """Launch FEAT-768 with the shared test arguments."""
    return launcher.launch(
        "FEAT-768",
        tmux=tmux,
        detach=detach,
        sandbox=None,
        allowed_domains=(),
        no_upstream=True,
        claude_args=(),
        host=host,  # type: ignore[arg-type]
        **kwargs,  # type: ignore[arg-type]
    )


def _tmux_spy(
    monkeypatch: pytest.MonkeyPatch, *, pane: str = "0|||claude", new_session_code: int = 0
) -> list[tuple[list[str], dict[str, str] | None]]:
    """Intercept subprocess.run at the lowest level, recording (argv, env) of every call."""
    calls: list[tuple[list[str], dict[str, str] | None]] = []

    def fake(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append((list(argv), kwargs.get("env")))  # type: ignore[arg-type]
        verb = argv[1] if len(argv) > 1 else ""
        if verb == "has-session":
            return _result(argv, 1)
        if verb == "display-message":
            return _result(argv, stdout=pane + "\n")
        if verb == "new-session":
            return _result(argv, new_session_code)
        return _result(argv)

    monkeypatch.setattr(launcher.subprocess, "run", fake)
    return calls


def _leftover_handoffs(root: Path) -> list[Path]:
    return sorted(root.glob("parrot-sdd-env-*"))


@pytest.mark.parametrize("host", ["claude", "google"])
def test_launch_non_tmux_merges_extra_env_into_worker_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], host: str
) -> None:
    """Both hosts get overrides without parent mutation or value diagnostics."""
    _host(tmp_path, monkeypatch, session=False)
    monkeypatch.delenv("SCRATCH_DSN", raising=False)
    seen: dict[str, object] = {}
    monkeypatch.setattr(launcher.native_claude_sandbox, "launch_worker", lambda argv, **kw: seen.update(kw) or 0)
    monkeypatch.setattr(launcher, "launch_agy_worker", lambda argv, **kw: seen.update(kw) or 0)
    extra = {"SCRATCH_DSN": SECRET, "A_NAME": "1", "PATH": "/forwarded"}
    assert _go(tmux=False, detach=False, host=host, base_env={"PATH": "/usr/bin", "K": "v"}, extra_env=extra) == 0
    assert seen["base_env"] == {"PATH": "/forwarded", "K": "v", "SCRATCH_DSN": SECRET, "A_NAME": "1"}
    assert "SCRATCH_DSN" not in os.environ
    err = capsys.readouterr().err
    assert "launch-worker: worker environment: A_NAME, PATH, SCRATCH_DSN" in err and SECRET not in err


@pytest.mark.skipif(os.name != "posix", reason="POSIX tmux transport")
def test_tmux_launch_hands_off_env_without_argv_or_client_env(
    handoff_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Probe, start, poll and attach never transmit forwarded inherited values."""
    _host(handoff_dir, monkeypatch, session=None)
    calls = _tmux_spy(monkeypatch)
    execs: list[tuple[str, list[str], dict[str, str]]] = []
    monkeypatch.setattr(launcher.os, "execvpe", lambda file, argv, env: execs.append((file, list(argv), env)))
    base = {
        "PATH": "/usr/bin:/bin",
        "VIRTUAL_ENV": "/v",
        "HOME": "/home/x",
        "DISPLAY": ":7",
        "XDG_RUNTIME_DIR": str(handoff_dir),
        "SCRATCH_DSN": SECRET,
        "PARROT_SDD_OPERATOR": "kept",
    }
    extra = {"SCRATCH_DSN": SECRET, "DISPLAY": ":9", "SITE_ROOT": "/srv/site"}
    handoffs: list[dict[str, str]] = []
    original_run = launcher.subprocess.run

    def watch(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if "--env-file" in argv:
            handoffs.append(json.loads(Path(argv[argv.index("--env-file") + 1]).read_text()))
        return original_run(argv, **kwargs)

    monkeypatch.setattr(launcher.subprocess, "run", watch)
    assert _go(detach=True, base_env=base, extra_env=extra) == 0
    assert _go(detach=False, base_env=base, extra_env=extra) == 1  # execvpe stub returns
    assert handoffs and handoffs[0] == extra
    assert calls[0][0][0] == "/opt/bin/tmux"
    new_session = [argv for argv, _ in calls if argv[1] == "new-session"][0]
    assert not any(SECRET in item or "/srv/site" in item for item in new_session)
    assert "PATH=/usr/bin:/bin" in new_session and "VIRTUAL_ENV=/v" in new_session
    assignments = dict(item.split("=", 1) for item in new_session if item.startswith("PARROT_SDD_"))
    assert json.loads(assignments["PARROT_SDD_NOTIFY_DESKTOP"]) == {
        "PATH": "/usr/bin:/bin",
        "HOME": "/home/x",
        "DISPLAY": ":7",
        "XDG_RUNTIME_DIR": str(handoff_dir),
    }
    assert not any(":9" in item for item in new_session)
    for name in extra:
        marker = ["set-environment", "-t", "=sdd-feat-768-sandbox:", "-r", name]
        assert any(new_session[i : i + 5] == marker for i in range(len(new_session)))
    for argv, env in calls:
        assert env is not None and not set(extra) & set(env)
        assert all(SECRET not in item for item in argv)
        assert env.get("PATH") == "/usr/bin:/bin"
    assert execs and execs[0][0] == "/opt/bin/tmux" and "-E" in execs[0][1]
    assert not set(extra) & set(execs[0][2]) and execs[0][2]["PATH"] == "/usr/bin:/bin"
    assert "--env-file" in new_session


@pytest.mark.skipif(os.name != "posix", reason="POSIX tmux transport")
def test_tmux_desktop_metadata_keeps_operator_values(handoff_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A forwarded DISPLAY never reaches the notification metadata or the tmux argv (AC7)."""
    _host(handoff_dir, monkeypatch, session=None)
    calls = _tmux_spy(monkeypatch)
    monkeypatch.setattr(launcher.os, "execvpe", lambda file, argv, env: None)
    base = {"PATH": "/usr/bin:/bin", "HOME": "/home/x", "DISPLAY": ":7", "XDG_RUNTIME_DIR": str(handoff_dir)}
    assert _go(detach=True, base_env=base, extra_env={"DISPLAY": ":9"}) == 0
    new_session = [argv for argv, _ in calls if argv[1] == "new-session"][0]
    assignments = dict(item.split("=", 1) for item in new_session if item.startswith("PARROT_SDD_"))
    assert json.loads(assignments["PARROT_SDD_NOTIFY_DESKTOP"])["DISPLAY"] == ":7"
    assert not any(":9" in item for item in new_session)


@pytest.mark.skipif(os.name != "posix", reason="POSIX tmux transport")
def test_tmux_session_restores_operator_path_and_home(handoff_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Forwarded PATH/HOME restore the operator value in the session; other names keep -r (AC8)."""
    _host(handoff_dir, monkeypatch, session=None)
    calls = _tmux_spy(monkeypatch)
    monkeypatch.setattr(launcher.os, "execvpe", lambda file, argv, env: None)
    base = {"PATH": "/usr/bin:/bin", "HOME": "/home/x", "XDG_RUNTIME_DIR": str(handoff_dir)}
    extra = {"PATH": "/forwarded", "HOME": "/forwarded-home", "A": SECRET}
    assert _go(detach=True, base_env=base, extra_env=extra) == 0
    new_session = [argv for argv, _ in calls if argv[1] == "new-session"][0]
    session = "=sdd-feat-768-sandbox:"
    for name, value in (("PATH", "/usr/bin:/bin"), ("HOME", "/home/x")):
        marker = ["set-environment", "-t", session, name, value]
        assert any(new_session[i : i + 5] == marker for i in range(len(new_session)))
        assert not any(
            new_session[i : i + 5] == ["set-environment", "-t", session, "-r", name] for i in range(len(new_session))
        )
    assert any(new_session[i : i + 5] == ["set-environment", "-t", session, "-r", "A"] for i in range(len(new_session)))
    assert not any(SECRET in item or "/forwarded" in item for item in new_session)


@pytest.mark.skipif(os.name != "posix", reason="POSIX tmux transport")
def test_detach_interrupt_keeps_handoff_for_live_child(handoff_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An interrupt after a successful new-session keeps the handoff for the live child (AC9)."""
    _host(handoff_dir, monkeypatch, session=None)
    calls = _tmux_spy(monkeypatch)
    monkeypatch.setattr(launcher.os, "execvpe", lambda file, argv, env: None)
    monkeypatch.setattr(
        launcher, "tmux_session_exists", lambda name: any(argv[1] == "new-session" for argv, _ in calls)
    )
    monkeypatch.setattr(launcher, "_dead_worker_status", lambda name: None)

    def interrupt(name: str) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(launcher, "_await_worker_start", interrupt)
    base = {"PATH": "/usr/bin", "XDG_RUNTIME_DIR": str(handoff_dir)}
    with pytest.raises(KeyboardInterrupt):
        _go(detach=True, base_env=base, extra_env={"A": SECRET})
    leftovers = _leftover_handoffs(handoff_dir)
    assert len(leftovers) == 1
    assert (leftovers[0] / launcher.ENV_HANDOFF_NAME).is_file()
    launcher._discard_env_handoff(leftovers[0] / launcher.ENV_HANDOFF_NAME)


@pytest.mark.skipif(os.name != "posix", reason="POSIX tmux transport")
def test_detach_dead_pane_discards_handoff(handoff_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A dead pane after a successful new-session lets the launcher remove the handoff (AC9)."""
    _host(handoff_dir, monkeypatch, session=None)
    calls = _tmux_spy(monkeypatch)
    monkeypatch.setattr(launcher.os, "execvpe", lambda file, argv, env: None)
    monkeypatch.setattr(
        launcher, "tmux_session_exists", lambda name: any(argv[1] == "new-session" for argv, _ in calls)
    )
    monkeypatch.setattr(launcher, "_dead_worker_status", lambda name: "status 1")

    def dead(name: str) -> None:
        raise launcher.LaunchError(1, "the worker in tmux session exited (status 1)")

    monkeypatch.setattr(launcher, "_await_worker_start", dead)
    base = {"PATH": "/usr/bin", "XDG_RUNTIME_DIR": str(handoff_dir)}
    with pytest.raises(launcher.LaunchError, match="exited"):
        _go(detach=True, base_env=base, extra_env={"A": SECRET})
    assert _leftover_handoffs(handoff_dir) == []


@pytest.mark.parametrize("host", ["claude", "google"])
def test_tmux_child_applies_env_file_and_deletes_it(
    handoff_dir: Path, monkeypatch: pytest.MonkeyPatch, host: str
) -> None:
    """Both child hosts see values only after the private handoff has been deleted."""
    worktree = handoff_dir / "wt"
    worktree.mkdir()
    monkeypatch.setattr(launcher.os, "environ", os.environ.copy())
    path = launcher.write_env_handoff({"SCRATCH_DSN": SECRET})
    seen: dict[str, object] = {}

    def host_launch(argv: object, **kw: object) -> int:
        seen["value"] = os.environ.get("SCRATCH_DSN")
        seen["file"] = path.exists() or path.parent.exists()
        return 0

    monkeypatch.setattr(launcher.native_claude_sandbox, "launch_worker", host_launch)
    monkeypatch.setattr(launcher, "launch_agy_worker", host_launch)
    argv = ["--in-session", "FEAT-768", "--cwd", str(worktree), "--env-file", str(path), "--host", host]
    assert launcher.main(argv) == 0
    assert seen == {"value": SECRET, "file": False}
    # An invalid handoff launches neither host and reports no value.
    bad = handoff_dir / "bad.json"
    bad.write_text(json.dumps({"PYTHONPATH": SECRET}))
    bad.chmod(0o600)
    seen.clear()
    assert launcher.main(["--in-session", "FEAT-768", "--cwd", str(worktree), "--env-file", str(bad)]) == 2
    assert not seen


def test_tmux_new_session_failure_removes_handoff(
    handoff_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Creation failure and detached dead-worker failure leave no owned handoff."""
    _host(handoff_dir, monkeypatch, session=False)
    _tmux_spy(monkeypatch, new_session_code=1)
    base = {"PATH": "/usr/bin", "XDG_RUNTIME_DIR": str(handoff_dir)}
    with pytest.raises(launcher.LaunchError):
        _go(base_env=base, extra_env={"A": SECRET})
    assert _leftover_handoffs(handoff_dir) == []
    _tmux_spy(monkeypatch, pane="1|3||python")
    with pytest.raises(launcher.LaunchError, match="exited"):
        _go(base_env=base, extra_env={"A": SECRET})
    assert _leftover_handoffs(handoff_dir) == []
    assert SECRET not in capsys.readouterr().err


def test_tmux_transport_context_restored(
    handoff_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Subsequent launches do not retain exclusions after returns or exceptions."""
    _host(handoff_dir, monkeypatch, session=False)
    calls = _tmux_spy(monkeypatch)
    base = {"PATH": "/usr/bin", "XDG_RUNTIME_DIR": str(handoff_dir)}
    assert _go(base_env=base, extra_env={"A": "1"}) == 0
    assert launcher._TMUX_TRANSPORT.get() is None
    _tmux_spy(monkeypatch, new_session_code=1)
    with pytest.raises(launcher.LaunchError):
        _go(base_env=base, extra_env={"A": "1"})
    assert launcher._TMUX_TRANSPORT.get() is None
    # None and empty extras build exactly the same, handoff-free command.
    commands = []
    for extra in (None, {}):
        calls = _tmux_spy(monkeypatch)
        assert _go(base_env=base, extra_env=extra) == 0
        commands.append([argv for argv, _ in calls if argv[1] == "new-session"][0])
        assert calls[0][0][0] == "tmux"
    assert commands[0] == commands[1]
    assert "--env-file" not in commands[0] and "set-environment" not in commands[0]
    for leftover in _leftover_handoffs(handoff_dir):  # detached launches leave the handoff to the (stubbed) child
        launcher._discard_env_handoff(leftover / launcher.ENV_HANDOFF_NAME)
    # Reattach: warn, write no handoff, rewrite nothing.
    _host(handoff_dir, monkeypatch, session=True)
    calls = _tmux_spy(monkeypatch)
    capsys.readouterr()
    assert _go(base_env=base, extra_env={"A": SECRET}) == 0
    err = capsys.readouterr().err
    assert (
        "launch-worker: --env ignored: a worker already runs in tmux session" in err
        and "(A)" in err
        and SECRET not in err
    )
    assert _leftover_handoffs(handoff_dir) == []
    assert not any(argv[1] in {"new-session", "set-environment"} for argv, _ in calls)
    assert launcher._TMUX_TRANSPORT.get() is None


@pytest.mark.skipif(os.name != "posix", reason="POSIX handoff")
def test_env_file_child_runs_under_python_dash_s(handoff_dir: Path) -> None:
    """The real script-mode child (python -S, no parrot import) consumes the handoff before launching."""
    worktree = handoff_dir / "wt"
    worktree.mkdir()
    path = launcher.write_env_handoff({"SCRATCH_DSN": SECRET})
    directory = str(Path(launcher.__file__).resolve().parent)
    code = (
        "import os, sys; sys.path.insert(0, %r); import feature_launcher as fl; seen = {}; "
        "fl.native_claude_sandbox.launch_worker = lambda argv, **kw: seen.update("
        "value=os.environ.get('SCRATCH_DSN'), gone=not os.path.exists(%r)) or 0; "
        "rc = fl.main(['--in-session', 'FEAT-768', '--cwd', %r, '--env-file', %r]); "
        "assert rc == 0 and seen == {'value': %r, 'gone': True}, seen; "
        "assert 'parrot' not in sys.modules"
    ) % (directory, str(path.parent), str(worktree), str(path), SECRET)
    result = subprocess.run(
        [sys.executable, "-S", "-c", code],
        cwd=worktree,
        capture_output=True,
        text=True,
        timeout=60,
        env={"PATH": "/usr/bin"},
    )
    assert result.returncode == 0, result.stderr[-2000:]
    assert not path.parent.exists()


# --- CLI ---------------------------------------------------------------------------------------------------


def _stub_launch(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """Replace ``launch`` with a recorder."""
    seen: dict[str, object] = {}
    monkeypatch.setattr(launcher, "launch", lambda key, **kwargs: seen.update(key=key, **kwargs) or 0)
    return seen


@pytest.mark.parametrize("host", ["claude", "google"])
@pytest.mark.parametrize("key", ["FEAT-768", "NAV-1"])
def test_cli_env_option_parses_and_forwards(monkeypatch: pytest.MonkeyPatch, host: str, key: str) -> None:
    """Repeated assignments and bare values reach launch as one validated mapping."""
    seen = _stub_launch(monkeypatch)
    args = ["sdd", "launch", "worker", key, "--host", host, "--env", "A=1", "--env", "B=", "--env", "C=x=y"]
    args += ["--env", "SCRATCH_DSN", "--env", "A=2"]
    result = CliRunner().invoke(devloop, args, env={"SCRATCH_DSN": SECRET})
    assert result.exit_code == 0, result.output
    assert seen["key"] == key and seen["host"] == host
    assert seen["extra_env"] == {"A": "2", "B": "", "C": "x=y", "SCRATCH_DSN": SECRET}
    result = CliRunner().invoke(devloop, ["sdd", "launch", "worker", key])
    assert result.exit_code == 0 and seen["extra_env"] == {}


@pytest.mark.parametrize(
    "assignment",
    [
        "PYTHONPATH=SECRET",
        "PYTHONPATH",
        "PARROT_SDD_X=SECRET",
        "PARROT_SDD_SANDBOX_MODE=SECRET",
        "BAD-NAME=SECRET",
        "=SECRET",
    ],
)
def test_cli_env_reserved_name_exits_two(monkeypatch: pytest.MonkeyPatch, assignment: str) -> None:
    """Reserved and invalid names fail before any launch side effect."""
    monkeypatch.setattr(launcher, "launch", lambda *a, **k: pytest.fail("launch must not be called"))
    result = CliRunner().invoke(
        devloop, ["sdd", "launch", "worker", "FEAT-768", "--env", assignment], env={"PYTHONPATH": "SECRET"}
    )
    assert result.exit_code == 2
    assert result.output.startswith("launch-worker: --env ")
    assert "SECRET" not in result.output
    if assignment.startswith("PARROT_SDD_SANDBOX_MODE"):
        assert "--sandbox" in result.output


def test_cli_env_bare_name_uses_pre_import_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    """Values injected during the lazy import cannot be forwarded by bare name."""
    seen = _stub_launch(monkeypatch)
    monkeypatch.setenv("EXPORTED", "before")
    real_import = builtins.__import__

    def spying_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "parrot.flows.dev_loop":
            monkeypatch.setenv("FROM_DOTENV", SECRET)
            monkeypatch.setenv("EXPORTED", "after")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", spying_import)
    result = CliRunner().invoke(devloop, ["sdd", "launch", "worker", "FEAT-768", "--env", "FROM_DOTENV"])
    assert result.exit_code == 2 and "FROM_DOTENV is not set" in result.output and SECRET not in result.output
    monkeypatch.setenv("EXPORTED", "before")
    result = CliRunner().invoke(devloop, ["sdd", "launch", "worker", "FEAT-768", "--env", "EXPORTED"])
    assert result.exit_code == 0, result.output
    assert seen["extra_env"] == {"EXPORTED": "before"}


def test_cli_env_help_and_passthrough(monkeypatch: pytest.MonkeyPatch) -> None:
    """Expose NAME[=VALUE] and keep args after -- for the worker host."""
    result = CliRunner().invoke(devloop, ["sdd", "launch", "worker", "--help"])
    assert result.exit_code == 0 and "--env NAME[=VALUE]" in result.output
    seen = _stub_launch(monkeypatch)
    result = CliRunner().invoke(
        devloop, ["sdd", "launch", "worker", "FEAT-768", "--env", "A=1", "--", "--verbose", "--env", "X=1"]
    )
    assert result.exit_code == 0, result.output
    assert seen["extra_env"] == {"A": "1"}
    assert list(seen["claude_args"]) == ["--verbose", "--env", "X=1"]


@pytest.mark.parametrize(
    "spec",
    ["sdd/specs/env-vars-sdd-worker-launch.spec.md", "sdd/specs/dev-loop-feature-launcher-fixes-2.spec.md"],
)
def test_worker_environment_techwiki(spec: str) -> None:
    """Require the declared wiki page to pass the real documentation check for both launcher specs."""
    root = Path(__file__).resolve().parents[4]
    result = subprocess.run(
        [
            "parrot",
            "sdd",
            "techwiki",
            "check",
            "--spec",
            spec,
            "--root",
            ".",
            "--json",
        ],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    decision = json.loads(result.stdout)
    assert decision["status"] == "ok", decision
