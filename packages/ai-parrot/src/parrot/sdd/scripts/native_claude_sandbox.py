"""Compile the strict Claude Code native sandbox policy for SDD sessions (FEAT-768).

Standard library only: the SDD PreToolUse hook imports this module as a script sibling (it lives in
``parrot/sdd/scripts/`` next to the hook; ``parrot/flows/dev_loop/native_claude_sandbox.py`` is a shim).
"""

from __future__ import annotations

import getpass
import importlib.util
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
import sys
import time
import tomllib
from typing import Any, Mapping, Sequence
import uuid

if __package__:
    from . import worktree_environment as _we
    from .shell_prefix import PrefixPolicy
else:  # run as a script: this file's directory is sys.path[0]
    import worktree_environment as _we

    _prefix_spec = importlib.util.spec_from_file_location("shell_prefix", Path(__file__).with_name("shell_prefix.py"))
    if _prefix_spec is None or _prefix_spec.loader is None:
        raise ImportError("could not load shell_prefix.py")
    _prefix_module = importlib.util.module_from_spec(_prefix_spec)
    sys.modules.setdefault("shell_prefix", _prefix_module)
    _prefix_spec.loader.exec_module(_prefix_module)
    PrefixPolicy = _prefix_module.PrefixPolicy

BACKEND_ENV = "PARROT_SDD_SANDBOX_BACKEND"
BACKEND_NATIVE = "claude-native"
BACKEND_BUBBLEWRAP = "bubblewrap"
CACHE_DIR_ENV = "PARROT_SDD_CACHE_DIR"
ROOTS_ENV = "PARROT_SDD_SANDBOX_ROOTS"  # root, common git dir, primary checkout — frozen at launch
MODE_ENV = "PARROT_SDD_SANDBOX_MODE"
DEGRADED_ENV = "PARROT_SDD_SANDBOX_DEGRADED"
# Set for every session whose injected settings carry the isolated experience hooks. The portable
# ``parrot sdd experience hook`` a project's settings.json may register reads it and stands down, so
# only the isolated copy runs (mirrors ``experience_hook.ISOLATED_ENV``; kept literal: no import here).
EXPERIENCE_ISOLATED_ENV = "PARROT_SDD_EXPERIENCE_ISOLATED"
SANDBOX_MODES = ("required", "preferred", "off", "legacy")
_HOSTNAME_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_NUMERIC_LABEL = re.compile(r"^(0x[0-9a-f]+|[0-9]+)$")
_CD_PREFIX = re.compile(r"^\s*cd\s+(?P<target>\S+)\s*&&\s*(?P<rest>.+)$", re.DOTALL)
logger = logging.getLogger(__name__)


def _review_runtime() -> Any:
    """Load the stdlib-only reviewer helper, including when imported through a legacy shim."""
    spec = importlib.util.spec_from_file_location("codex_review", Path(__file__).with_name("codex_review.py"))
    if spec is None or spec.loader is None:
        raise ImportError("could not load Codex review helper")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_review_command(command: str) -> bool:
    """Validate the single launcher-owned exception before the hook rewrites Bash."""
    executable = os.environ.get("PARROT_SDD_CODEX_REVIEW", "")
    return _review_runtime().validate_command(command, executable) if executable else False


def configure_codex_review(cwd: Path, settings: dict[str, Any], env: dict[str, str]) -> None:
    """Provision an opt-in, worktree-bound review exception from primary-checkout policy.

    No exception is installed in legacy, off or degraded modes. The private runtime and
    all its control paths must be outside every worker-writable root. Credentials stay
    in the operator's existing Codex home; the policy contains paths only.
    """
    env.pop("PARROT_SDD_CODEX_REVIEW", None)
    root, git_dir, primary = _native_roots(cwd)
    config_path = primary / "pyproject.toml"
    if not config_path.is_file():
        return
    with config_path.open("rb") as stream:
        table = tomllib.load(stream).get("tool", {}).get("parrot", {}).get("sdd", {})
    enabled = table.get("sandbox_codex_review", False)
    if not isinstance(enabled, bool):
        raise ValueError("sandbox_codex_review must be a boolean")
    if not enabled:
        return
    if not settings.get("sandbox", {}).get("enabled"):
        logger.warning("Codex review exception unavailable: requires an active native sandbox")
        return
    if root == primary:
        raise ValueError("Codex review exception requires a linked worktree")
    writable = _prefix_writable_roots(cwd)

    def protected(path: Path) -> Path:
        resolved = path.resolve()
        if any(_is_within(resolved, allowed) for allowed in writable):
            raise ValueError(f"Codex review control path is worker-writable: {resolved}")
        return resolved

    home = protected(Path.home())
    state = protected(shell_prefix_state_root().parent / "codex-review")
    if not state.is_relative_to(home):
        raise ValueError("Codex review state must be under the operator home, outside worker writable roots")
    if re.fullmatch(r"/[A-Za-z0-9_./-]+", str(state)) is None:
        raise ValueError("Codex review state path must not contain shell or command-pattern metacharacters")
    codex = shutil.which("codex", path=env.get("PATH"))
    git = shutil.which("git", path=env.get("PATH"))
    if not codex or not git:
        raise ValueError("Codex review exception requires codex and git on the host PATH")
    codex_path = protected(Path(codex))
    git_path = protected(Path(git))
    python = protected(Path(sys.executable))
    codex_home = protected(Path(env.get("CODEX_HOME", str(home / ".codex"))))
    # Do not let a review shell resolve commands through a writable worktree or relative PATH entry.
    safe_path = os.pathsep.join(
        str(protected(Path(entry)))
        for entry in env.get("PATH", os.defpath).split(os.pathsep)
        if entry
        and Path(entry).is_absolute()
        and not any(_is_within(Path(entry).resolve(), allowed) for allowed in writable)
    )
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    state.chmod(0o700)
    session = state / str(uuid.uuid4())
    session.mkdir(mode=0o700)
    policy = {
        "version": 1,
        "worktree": str(root),
        "git_dir": str(_worktree_admin_dir(root)),
        "codex": str(codex_path),
        "git": str(git_path),
        "home": str(home),
        "codex_home": str(codex_home),
        "path": safe_path,
    }
    policy_path = session / "policy.json"
    policy_path.write_text(json.dumps(policy, sort_keys=True), encoding="utf-8")
    policy_path.chmod(0o400)
    executable = session / "review"
    source = Path(__file__).with_name("codex_review.py").read_text(encoding="utf-8")
    executable.write_text(f"#!{python} -IS\n{source}", encoding="utf-8")
    executable.chmod(0o500)
    # Claude's command patterns without ` *` match only an invocation with NO arguments.
    # The hook validates every argument before this exact executable is allowed outside.
    settings["sandbox"]["excludedCommands"] = [f"{executable} *"]
    env["PARROT_SDD_CODEX_REVIEW"] = str(executable)
    logger.warning("Codex review exception enabled: %s", executable)


def sandbox_platform() -> str:
    """Return the supported native-sandbox platform for this interpreter."""
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform == "darwin":
        return "macos"
    if sys.platform in {"win32", "cygwin"}:
        return "windows"
    return "unsupported"


def _user_tag() -> str:
    """Return a filesystem-safe identifier for the current user."""
    if hasattr(os, "getuid"):
        return str(os.getuid())
    try:
        username = getpass.getuser()
    except (KeyError, OSError):
        username = ""
    return re.sub(r"[^A-Za-z0-9_.-]", "", username) or "user"


def _canonical(path: Path) -> Path:
    """Return a stable absolute representation without requiring existence."""
    return Path(os.path.abspath(path)).resolve(strict=False)


def _is_within(path: Path, root: Path) -> bool:
    """Return whether ``path`` is ``root`` or is contained by it."""
    return path == root or path.is_relative_to(root)


def validate_allowed_domains(domains: Sequence[str]) -> list[str]:
    """Normalize exact DNS hostnames and reject broader network grants.

    Args:
        domains: Candidate DNS hostnames.

    Returns:
        Lowercase, deduplicated hostnames.

    Raises:
        ValueError: If a value is not an exact DNS hostname.
    """
    normalized: list[str] = []
    for raw in domains:
        if not isinstance(raw, str) or any(token in raw for token in ("://", "/", "*", ":")):
            raise ValueError(f"Invalid allowed domain: {raw!r}")
        host = raw.lower().removesuffix(".")
        if not host:
            raise ValueError("Allowed domains must not be empty")
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise ValueError(f"IP literals are not allowed domains: {raw!r}")
        labels = host.split(".")
        if any(not label or _HOSTNAME_LABEL.fullmatch(label) is None for label in labels):
            raise ValueError(f"Invalid allowed domain: {raw!r}")
        # inet_aton-style forms (``127.1``, ``2130706433``, ``0x7f.1``) parse as addresses for libc even
        # though ``ipaddress`` rejects them, and a TLD is never numeric; single labels are not DNS names.
        if len(labels) < 2 or _NUMERIC_LABEL.fullmatch(labels[-1]) is not None:
            raise ValueError(f"Allowed domains must be qualified DNS hostnames, not addresses: {raw!r}")
        if host not in normalized:
            normalized.append(host)
    return normalized


def _worktree_admin_dir(root: Path) -> Path:
    """Resolve the linked worktree's Git administration directory.

    Args:
        root: Linked worktree root.

    Returns:
        The administration directory named by its ``.git`` marker.

    Raises:
        ValueError: If the marker is absent or malformed.
    """
    marker = root / ".git"
    if not marker.is_file():
        raise ValueError("Native sandbox requires a linked Git worktree")
    content = marker.read_text(encoding="utf-8").strip()
    if not content.startswith("gitdir: "):
        raise ValueError(f"Invalid Git worktree marker: {marker}")
    admin_dir = _canonical(root / content.removeprefix("gitdir: "))
    if not admin_dir.is_dir():
        raise ValueError("Native sandbox requires an existing worktree administration directory")
    return admin_dir


def _native_roots(cwd: Path) -> tuple[Path, Path, Path]:
    """Return linked-worktree, common-Git and primary-checkout roots.

    Args:
        cwd: A path inside the proposed linked worktree.

    Returns:
        The worktree root, common Git directory and primary checkout.

    Raises:
        ValueError: If ``cwd`` is not a valid linked worktree.
    """
    frozen = _frozen_roots(cwd)
    if frozen is not None:
        return frozen
    root, git_dir = _we.repository_paths(cwd)
    if git_dir is None:
        raise ValueError("Native sandbox requires a Git worktree")
    root = _canonical(root)
    git_dir = _canonical(git_dir)
    primary = git_dir.parent
    if primary == root:
        raise ValueError("Native sandbox cannot run from the primary checkout")
    admin_dir = _worktree_admin_dir(root)
    common = admin_dir / "commondir"
    if not common.is_file():
        raise ValueError("Native sandbox requires valid linked-worktree Git metadata")
    if _canonical(admin_dir / common.read_text(encoding="utf-8").strip()) != git_dir:
        raise ValueError("Linked worktree does not resolve to its common Git directory")
    return root, git_dir, primary


def _frozen_roots(cwd: Path) -> tuple[Path, Path, Path] | None:
    """Return the roots the launcher froze in :data:`ROOTS_ENV` when ``cwd`` lies inside them.

    The worktree's ``.git`` marker is writable by the session; re-deriving the policy roots from it on
    every hook call would let a forged marker steer the hook. The launcher/dispatcher therefore pins the
    three roots in the child environment; a cwd outside the frozen root (a pool sub-worktree) still
    derives its own roots, exactly as before.
    """
    raw = os.environ.get(ROOTS_ENV, "")
    parts = raw.split(os.pathsep) if raw else []
    if len(parts) != 3 or not all(parts):
        return None
    root, git_dir, primary = (Path(part) for part in parts)
    if not _is_within(_canonical(cwd), root):
        return None
    return root, git_dir, primary


def native_root_env(cwd: Path) -> dict[str, str]:
    """Return the :data:`ROOTS_ENV` entry that freezes ``cwd``'s policy roots for a child session."""
    root, git_dir, primary = _native_roots(cwd)
    return {ROOTS_ENV: os.pathsep.join((str(root), str(git_dir), str(primary)))}


def experience_isolation_env() -> dict[str, str]:
    """Return the marker that silences a project-settings experience hook in a sandboxed session.

    Every launch that injects :func:`native_sandbox_settings` must merge this into the child
    environment: those settings already run the experience hook through the isolated shared
    interpreter, and a ``--setting-sources project`` session would otherwise fire the portable,
    unisolated hook from ``.claude/settings.json`` as well.
    """
    return {EXPERIENCE_ISOLATED_ENV: "1"}


def _rtk_data_dir() -> Path:
    """Return RTK's data directory without importing RTK."""
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "rtk"


# Packages whose ``__init__.py`` runs when the host-side hooks import their modules
# (``parrot.sdd.scripts.*`` and ``parrot.knowledge.wiki.experience.*``).
_HOOK_PACKAGE_PARTS: tuple[tuple[str, ...], ...] = (
    (),
    ("sdd",),
    ("sdd", "scripts"),
    ("knowledge",),
    ("knowledge", "wiki"),
    ("knowledge", "wiki", "experience"),
)


def _control_files(root: Path) -> list[Path]:
    """Return the hook/policy files to protect: the files the hook runs from, plus the monorepo copies.

    The running files are resolved from ``__file__`` (a consumer repository has no ``packages/`` tree and
    the hook may run from an installed wheel); the monorepo implementation and the ``flows/dev_loop``
    shims are protected under ``root`` as well.
    """
    here = Path(__file__).resolve().parent
    parrot_dir = root / "packages" / "ai-parrot" / "src" / "parrot"
    names = (
        "native_claude_sandbox.py",
        "codex_review.py",
        "worktree_environment.py",
        "experience_hook.py",
        "procedure_advice.py",
        "procedure_sources.py",
        # The sdd-worker's coder fallback gate / engine mark hooks and the preflight they import (brief
        # worker-coder-fallback-gate): a worker that could rewrite them could unlock its own fallback.
        "coder_fallback_gate.py",
        "coder_preflight.py",
    )
    found: list[Path] = []
    shim_dir = here.parent.parent / "flows" / "dev_loop"
    for directory in (here, parrot_dir / "sdd" / "scripts", parrot_dir / "flows" / "dev_loop", shim_dir):
        found.extend(directory / name for name in names)
    for package_root in (here.parent.parent, parrot_dir):
        experience_dir = package_root / "knowledge" / "wiki" / "experience"
        found.extend(
            (
                experience_dir / "fastpath.py",
                # experience_hook imports transitions at module top, so it runs host-side too.
                experience_dir / "transitions.py",
                package_root / "launcher.py",
            )
        )
        # Importing the hook modules executes every parent package's __init__ first.
        found.extend(package_root.joinpath(*parts, "__init__.py") for parts in _HOOK_PACKAGE_PARTS)
        # parrot/__init__.py imports .version at module top, so every hook import runs it too.
        found.append(package_root / "version.py")
    return list(dict.fromkeys(found))


def _denied_write_paths(root: Path, git_dir: Path) -> list[str]:
    """Return canonical paths that remain read-only under native policy."""
    admin_dir = _worktree_admin_dir(root)
    paths = [
        *_we.shared_environments(root),
        _rtk_data_dir(),
        # Policy/hook control files: the hook only guards file tools, so Bash needs the OS deny too.
        *_control_files(root),
        root / ".claude" / "settings.json",
        root / ".claude" / "settings.local.json",
        root / ".claude" / "agents",
        git_dir / "hooks",
        # config is ro-bound, so a rename of config.lock onto it fails EBUSY. Do NOT list config.lock: the
        # sandbox runtime materialises every nonexistent deny path as a 0-byte 0444 host stub that git then
        # treats as a held lock, blocking every host-side `git config` write.
        git_dir / "config",
        admin_dir / "config.worktree",
        admin_dir / "hooks",
    ]
    # Other linked worktrees' administration directories: the common Git directory is writable so this
    # worktree can commit, but a sibling's config.worktree/hooks/HEAD are not this session's business.
    worktrees_dir = git_dir / "worktrees"
    if worktrees_dir.is_dir():
        paths.extend(sorted(entry for entry in worktrees_dir.iterdir() if _canonical(entry) != admin_dir))
    denied: list[str] = []
    for path in paths:
        canonical = str(_canonical(path))
        if canonical not in denied:
            denied.append(canonical)
    return denied


def resolve_sandbox_mode(repo_root: Path) -> str:
    """Resolve the native sandbox transition mode for a repository.

    Args:
        repo_root: Linked worktree root containing the repository configuration.

    Returns:
        One of :data:`SANDBOX_MODES`.

    Raises:
        ValueError: If an environment or project value is malformed.
    """
    environment_value = (os.environ.get(MODE_ENV) or "").strip().lower()
    if environment_value:
        mode = environment_value
        source = MODE_ENV
    else:
        config_path = repo_root / "pyproject.toml"
        mode = "required"
        source = "default"
        if config_path.is_file():
            try:
                with config_path.open("rb") as handle:
                    configuration = tomllib.load(handle)
            except (OSError, ValueError) as exc:  # TOMLDecodeError and UnicodeDecodeError are ValueErrors
                raise ValueError(
                    f"Invalid sandbox mode in {config_path}: unreadable or malformed TOML ({exc})"
                ) from exc
            configured: Any = configuration
            seen = ""
            for table in ("tool", "parrot", "sdd"):
                if not isinstance(configured, dict):
                    raise ValueError(f"Invalid sandbox mode in {config_path}: [{seen}] is not a table")
                configured = configured.get(table)
                seen = f"{seen}.{table}" if seen else table
                if configured is None:
                    break
            if isinstance(configured, dict):
                configured = configured.get("sandbox")
            if configured is not None:
                if not isinstance(configured, str):
                    raise ValueError(f"Invalid sandbox mode in {config_path}: {configured!r}")
                mode = configured.strip().lower()
                source = str(config_path)
                if mode in ("off", "legacy"):
                    # The worktree's pyproject is writable by the sandboxed session itself; letting it
                    # weaken the boundary would be a self-disable path. Only the operator's
                    # environment may select "off" or "legacy"; a repository may go as far as "preferred".
                    raise ValueError(
                        f"Invalid sandbox mode in {config_path}: '{mode}' may only be set through {MODE_ENV}"
                    )
    if mode not in SANDBOX_MODES:
        raise ValueError(f"Invalid sandbox mode from {source}: {mode!r}")
    return mode


_PROBE_TTL_SECONDS = 60.0
_probe_cache: tuple[float, bool, str] | None = None


def _bwrap_probe(executable: str) -> tuple[bool, str]:
    """Probe whether Bubblewrap can create the namespaces needed by a sandbox.

    Args:
        executable: Resolved path to the Bubblewrap executable.

    Returns:
        Whether Bubblewrap is usable and a human-readable failure reason.
    """
    try:
        probe = subprocess.run(
            [executable, "--unshare-user", "--unshare-pid", "--ro-bind", "/", "/", "true"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, "bwrap probe timed out"
    if probe.returncode:
        return False, next((line for line in probe.stderr.splitlines() if line.strip()), "bwrap probe failed")
    return True, ""


def bwrap_probe(executable: str) -> tuple[bool, str]:
    """Public entry point to probe whether Bubblewrap can create the namespaces a sandbox needs.

    Args:
        executable: Resolved path to the Bubblewrap executable.

    Returns:
        Whether Bubblewrap is usable and a human-readable failure reason.
    """
    return _bwrap_probe(executable)


def native_sandbox_available() -> tuple[bool, str]:
    """Probe whether the native Claude sandbox can start on this host.

    The probe is a weaker proxy than Claude's own runtime (user and PID namespaces plus a read-only
    root bind, no network namespace); a false positive still fails closed because the compiled
    settings carry ``failIfUnavailable``. The result is cached for :data:`_PROBE_TTL_SECONDS` so a
    long-lived dispatcher does not block on ``bwrap`` for every launch.

    Returns:
        Whether the sandbox is available and a human-readable failure reason.
    """
    global _probe_cache
    now = time.monotonic()
    if _probe_cache is not None and now - _probe_cache[0] < _PROBE_TTL_SECONDS:
        return _probe_cache[1], _probe_cache[2]
    platform = sandbox_platform()
    if platform == "linux":
        executables = {name: shutil.which(name) for name in ("bwrap", "socat")}
        missing = [name for name, executable in executables.items() if executable is None]
        if missing:
            outcome = (False, f"missing prerequisite(s): {', '.join(missing)}")
        else:
            outcome = _bwrap_probe(executables["bwrap"] or "bwrap")
    elif platform == "macos":
        executable = shutil.which("sandbox-exec")
        if executable is None:
            outcome = (False, "missing prerequisite(s): sandbox-exec")
        else:
            try:
                probe = subprocess.run(
                    [executable, "-p", "(version 1)(allow default)", "/usr/bin/true"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                outcome = (False, "sandbox-exec probe timed out")
            else:
                if probe.returncode:
                    outcome = (
                        False,
                        next((line for line in probe.stderr.splitlines() if line.strip()), "sandbox-exec probe failed"),
                    )
                else:
                    outcome = (True, "")
    elif platform == "windows":
        outcome = (
            False,
            "native Windows has no Claude Code sandbox; run the worker inside WSL2, or set "
            "PARROT_SDD_SANDBOX_MODE=preferred for a degraded (hook-only) launch",
        )
    else:
        outcome = (False, f"unsupported platform {sys.platform!r} for the native sandbox")
    _probe_cache = (now, outcome[0], outcome[1])
    return outcome


def _shared_python(primary: Path) -> Path:
    """Locate the primary checkout's shared virtual-environment interpreter.

    The path is made absolute but never resolved: a venv's ``bin/python`` is usually a symlink to the
    base interpreter, and CPython only finds ``pyvenv.cfg`` (hence the venv's ``site-packages`` and
    ``parrot``) when started through the link itself.
    """
    candidates = (primary / ".venv" / "bin" / "python", primary / ".venv" / "bin" / "python3")
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate.absolute()
        except OSError:
            continue
    return Path(sys.executable).absolute()


def _experience_hook_entries(python: Path) -> dict[str, list[dict[str, Any]]]:
    """Build the two advisory Bash hooks using the absolute shared interpreter."""
    return {
        event_name: [
            {
                "matcher": "Bash",
                "hooks": [
                    {
                        "type": "command",
                        "command": shlex.join(
                            [
                                str(python),
                                "-I",
                                "-m",
                                "parrot.sdd.scripts.experience_hook",
                                "--host",
                                "claude",
                                "--event",
                                event,
                                "--isolated",
                            ]
                        ),
                        "timeout": 5,
                    }
                ],
            }
        ]
        for event_name, event in (("PostToolUse", "post"), ("PostToolUseFailure", "post-failure"))
    }


def native_sandbox_settings(
    cwd: Path, *, allowed_domains: Sequence[str] = (), include_sandbox: bool = True
) -> dict[str, Any]:
    """Build strict CLI settings including hooks.

    Args:
        cwd: A path in the linked worktree.
        allowed_domains: Exact DNS hostnames permitted for network egress.

    Returns:
        The complete native Claude sandbox settings object.
    """
    domains = validate_allowed_domains(allowed_domains)
    root, git_dir, primary = _native_roots(cwd)
    allow_paths = [root, git_dir, _we.claude_scratch_root(), *_we.worktree_admin_dirs(root, git_dir)]
    allow_paths.extend(_we.shared_ledger_dirs(root, git_dir))
    allow_paths.extend(_we.coder_evidence_dirs(root, git_dir))
    allow_paths.extend(_we.experience_dirs(root, git_dir))
    allow_paths.extend(_we.research_dirs(root, git_dir))
    allow_paths.extend(_we.sandbox_extra_write_dirs(root, git_dir))
    allow_write: list[str] = []
    for path in allow_paths:
        canonical = str(_canonical(path))
        if canonical not in allow_write:
            allow_write.append(canonical)
    # `-m` keeps the command free of monorepo paths (C16): the shared interpreter can import
    # parrot in every supported context (venv editable install, wheel install in a foreign repo).
    python = _shared_python(primary)
    hook_command = shlex.join([str(python), "-m", "parrot.sdd.scripts.worktree_environment", "--hook"]) + " || exit 2"
    settings: dict[str, Any] = {
        "hooks": {
            "PreToolUse": [
                {
                    "matcher": "Bash|Monitor|Write|Edit|MultiEdit|NotebookEdit",
                    "hooks": [{"type": "command", "command": hook_command, "timeout": 10}],
                }
            ]
        }
    }
    settings["hooks"].update(_experience_hook_entries(python))
    if include_sandbox:
        settings["sandbox"] = {
            "enabled": True,
            "failIfUnavailable": True,
            "allowUnsandboxedCommands": False,
            "excludedCommands": [],
            "allowNestedUserNamespaces": False,
            "network": {"allowAllUnixSockets": False, "strictAllowlist": True, "allowedDomains": domains},
            "filesystem": {"allowWrite": allow_write, "denyWrite": _denied_write_paths(root, git_dir)},
        }
    return settings


def plan_native_launch(cwd: Path, *, allowed_domains: Sequence[str] = ()) -> tuple[str, bool, str, dict[str, Any]]:
    """Resolve native-sandbox policy and settings for one Claude launch.

    Args:
        cwd: A path inside the linked worktree to launch from.
        allowed_domains: Exact DNS hostnames permitted for network egress.

    Returns:
        Mode, degraded flag, reason, and the corresponding Claude settings.

    Raises:
        ValueError: If the mode or working tree is invalid.
        RuntimeError: If required sandboxing cannot be started.
    """
    root, _git_dir, _primary = _native_roots(cwd)
    mode = resolve_sandbox_mode(root)
    if mode == "off":
        return (
            mode,
            True,
            "sandbox mode off",
            native_sandbox_settings(cwd, allowed_domains=allowed_domains, include_sandbox=False),
        )
    if mode == "legacy":
        if sandbox_platform() != "linux":
            raise RuntimeError(f"legacy mode needs Linux Bubblewrap; not available on {sandbox_platform()}")
        executable = shutil.which("bwrap")
        if executable is None:
            raise RuntimeError("legacy mode needs a working Bubblewrap: missing prerequisite(s): bwrap")
        available, reason = _bwrap_probe(executable)
        if not available:
            raise RuntimeError(f"legacy mode needs a working Bubblewrap: {reason}")
        return mode, False, "", native_sandbox_settings(cwd, include_sandbox=False)
    available, reason = native_sandbox_available()
    if not available:
        if mode == "required":
            raise RuntimeError(reason)
        return mode, True, reason, native_sandbox_settings(cwd, allowed_domains=allowed_domains, include_sandbox=False)
    return mode, False, "", native_sandbox_settings(cwd, allowed_domains=allowed_domains)


def launch_backend(mode: str) -> str:
    """Return the retained hook backend selected by a sandbox mode.

    Args:
        mode: Resolved native sandbox mode.

    Returns:
        Bubblewrap for legacy mode, otherwise the native backend.
    """
    return BACKEND_BUBBLEWRAP if mode == "legacy" else BACKEND_NATIVE


def _control_path(root: Path, target: Path) -> bool:
    """Return whether a target is a native-policy or hook control file."""
    if target in set(_control_files(root)):
        return True
    claude_dir = root / ".claude"
    if target.parent == claude_dir and target.name.startswith("settings") and target.suffix == ".json":
        return True
    agents_dir = claude_dir / "agents"
    return target.suffix == ".md" and _is_within(target, agents_dir)


def validate_native_write_path(cwd: Path, path: Path) -> None:
    """Reject paths outside native allowances or in protected control areas.

    Args:
        cwd: A path in the linked worktree.
        path: Requested write destination.

    Raises:
        ValueError: If the destination is not permitted.
    """
    root, git_dir, _primary = _native_roots(cwd)
    target = _canonical(path)
    _we.validate_write_path(cwd, path)
    denied = [Path(value) for value in _denied_write_paths(root, git_dir)]
    if any(_is_within(target, item) for item in denied) or _control_path(root, target):
        raise ValueError("Native sandbox policy forbids writes to protected paths")
    settings = native_sandbox_settings(root)
    allowed = [Path(value) for value in settings["sandbox"]["filesystem"]["allowWrite"]]
    if not any(_is_within(target, item) for item in allowed):
        raise ValueError("Native sandbox policy forbids writes outside allowed roots")


def native_task_cwd(session_cwd: Path, command: str) -> Path:
    """Resolve an exact leading ``cd`` prefix to the task worktree it selects.

    An absolute target selects a sibling linked worktree (a pool sub-worktree). A relative target
    (``cd packages && …``) is resolved against ``session_cwd`` and must stay inside the session worktree
    or one of its permitted sibling worktrees — so the ordinary ``cd <subdir> && <command>`` idiom keeps
    working under the native backend instead of being denied (issue:2860a2723bad).

    Args:
        session_cwd: The session's linked-worktree directory.
        command: A shell command from the native hook payload.

    Returns:
        The task worktree for a valid prefix, otherwise ``session_cwd``.

    Raises:
        ValueError: If a leading ``cd`` is malformed or targets a disallowed path.
    """
    match = _CD_PREFIX.match(command)
    if match is None:
        if command.lstrip().startswith("cd "):
            raise ValueError("A leading cd must have the exact form 'cd <path> && <command>'")
        return session_cwd
    target_text = match.group("target")
    if any(character in target_text for character in ("'", '"', "$", "`", "~", "*")):
        raise ValueError("Native task cwd must be an unquoted, literal path")
    try:
        tokens = shlex.split(target_text)
    except ValueError as exc:
        raise ValueError("Invalid native task cwd prefix") from exc
    if len(tokens) != 1:
        raise ValueError("Native task cwd must be a single literal path")
    target = Path(tokens[0])
    if not target.is_absolute():
        target = session_cwd / target
    session_root, _session_git, session_primary = _native_roots(session_cwd)
    target_root, target_git, target_primary = _native_roots(target)
    if target_primary != session_primary:
        raise ValueError("Native task cwd must belong to the session primary checkout")
    permitted_roots = (session_root, *_we.worktree_admin_dirs(session_root, target_git))
    if not any(_is_within(target_root, _canonical(item)) for item in permitted_roots):
        raise ValueError("Native task cwd is outside the allowed worktree roots")
    return target_root


def native_command_environment(cwd: Path, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return task-cwd import, cache and safety overrides without mutation.

    The launcher exports these for the session worktree (``launch_worker``), so the hook only has to emit
    the variables that differ from the inherited environment — in practice ``PYTHONPATH`` for a sub-worktree
    task cwd. An inherited ``PYTHONPATH`` that already starts with this root's source roots is kept as is,
    so the result is a fixed point.

    Args:
        cwd: A path in the linked worktree.
        environ: Environment to inherit from; defaults to ``os.environ``.

    Returns:
        Environment variables for native child commands.
    """
    source = os.environ if environ is None else environ
    root, _git_dir, _primary = _native_roots(cwd)
    env = {"UV_NO_SYNC": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    source_roots = sorted((root / "packages").glob("*/src"))
    if source_roots:
        python_path = os.pathsep.join(map(str, source_roots))
        inherited = source.get("PYTHONPATH")
        if inherited and inherited != python_path and not inherited.startswith(python_path + os.pathsep):
            python_path += os.pathsep + inherited
        elif inherited:
            python_path = inherited
        env["PYTHONPATH"] = python_path
    scratch_root = _we.claude_scratch_root()
    configured = source.get(CACHE_DIR_ENV)
    cache_root = (
        _canonical(Path(configured)) if configured else scratch_root / "parrot-sdd-cache" / f"shared-{_user_tag()}"
    )
    if not _is_within(cache_root, scratch_root):
        cache_root = scratch_root / "parrot-sdd-cache" / f"shared-{_user_tag()}"
    env["XDG_CACHE_HOME"] = str(cache_root / "xdg")
    env["UV_CACHE_DIR"] = str(cache_root / "uv")
    env["TIKTOKEN_CACHE_DIR"] = str(tiktoken_cache_dir())
    return env


def tiktoken_cache_dir() -> Path:
    """Return the persistent, per-user tiktoken cache shared by native sessions.

    tiktoken defaults to ``$TMPDIR/data-gym-cache``, which is private and empty inside the sandbox, so every
    sandboxed process tried to download its encoding from ``openaipublic.blob.core.windows.net`` and was
    denied. This directory lives under the scratch root (bound into the sandbox) but outside the per-session
    caches the launcher reaps, so the launcher can seed it once on the host.

    Returns:
        The cache directory path (not created).
    """
    return _we.claude_scratch_root() / "parrot-sdd-cache" / f"shared-{_user_tag()}" / "tiktoken"


_TIKTOKEN_CACHE_NAME = re.compile(r"[0-9a-f]{40}")
_TIKTOKEN_WARM_TIMEOUT_S = 15


def warm_tiktoken_cache(target: Path, environ: Mapping[str, str]) -> None:
    """Seed the sandbox tiktoken cache on the host, where the network is reachable.

    Copies cached encodings from the host's tiktoken cache directories. When none are found, downloads
    ``cl100k_base`` in a short-lived subprocess. Best effort: tiktoken missing, offline or slow only
    leaves the cache empty, and in-sandbox callers fall back to their own token estimate.

    Args:
        target: Cache directory exported to the sandbox as ``TIKTOKEN_CACHE_DIR``.
        environ: Host environment, used to find the host's own cache directories.
    """
    try:
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
        sources = [environ.get("TIKTOKEN_CACHE_DIR"), environ.get("DATA_GYM_CACHE_DIR")]
        sources.append(str(Path(environ.get("TMPDIR") or "/tmp") / "data-gym-cache"))
        for source in sources:
            if not source or not Path(source).is_dir() or _canonical(Path(source)) == _canonical(target):
                continue
            for entry in Path(source).iterdir():
                destination = target / entry.name
                if (
                    _TIKTOKEN_CACHE_NAME.fullmatch(entry.name)
                    and entry.is_file()
                    and not entry.is_symlink()
                    and not destination.exists()
                ):
                    shutil.copyfile(entry, destination)
        if any(_TIKTOKEN_CACHE_NAME.fullmatch(entry.name) for entry in target.iterdir()):
            return
        if importlib.util.find_spec("tiktoken") is None:
            return
        subprocess.run(
            [sys.executable, "-c", "import tiktoken; tiktoken.get_encoding('cl100k_base')"],
            env={**environ, "TIKTOKEN_CACHE_DIR": str(target)},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=_TIKTOKEN_WARM_TIMEOUT_S,
            check=False,
        )
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        logger.debug("tiktoken cache warm-up skipped: %s", exc)


_REJECTED_OPTIONS = (
    "--settings",
    "--add-dir",
    "--dangerously-skip-permissions",
    "--plugin-dir",
    "--mcp-config",
    "--strict-mcp-config",
    "--agents",
)
_DEFAULT_MODEL = "sonnet"


def _option_value(argv: Sequence[str], index: int, option: str) -> tuple[str, int]:
    """Return a split option value and the index after it.

    Args:
        argv: Launcher arguments.
        index: Index of ``option``.
        option: Option whose value is required.

    Returns:
        The option value and next unconsumed argument index.

    Raises:
        ValueError: If the option has no value.
    """
    if index + 1 >= len(argv) or not argv[index + 1] or argv[index + 1].startswith("--"):
        raise ValueError(f"{option} requires a value")
    return argv[index + 1], index + 2


def load_launch_config(primary: Path) -> tuple[list[str], bool]:
    """Read the launcher's network/token policy from ``[tool.parrot.sdd]``.

    Call it with the PRIMARY checkout, never the worktree: the sandboxed session can write its own
    worktree ``pyproject.toml``, so only the primary checkout's file is trusted.

    Args:
        primary: Primary checkout root.

    Returns:
        Validated ``sandbox_allowed_domains`` (default ``[]``) and ``gh_token`` (default ``False``).

    Raises:
        ValueError: If the file is malformed, a value has the wrong type or is not an exact hostname, or
            ``sandbox_extra_write_paths`` names an unacceptable path.
    """
    config_path = primary / "pyproject.toml"
    if not config_path.is_file():
        return [], False
    prefix = f"Invalid sandbox launch config in {config_path}"
    try:
        with config_path.open("rb") as handle:
            configuration = tomllib.load(handle)
    except (OSError, ValueError) as exc:
        raise ValueError(f"{prefix}: unreadable or malformed TOML ({exc})") from exc
    table: Any = configuration
    for name in ("tool", "parrot", "sdd"):
        table = table.get(name) if isinstance(table, dict) else None
        if table is None:
            return [], False
    if not isinstance(table, dict):
        raise ValueError(f"{prefix}: [tool.parrot.sdd] must be a table")
    raw_domains = table.get("sandbox_allowed_domains", [])
    if not isinstance(raw_domains, list) or not all(isinstance(item, str) for item in raw_domains):
        raise ValueError(f"{prefix}: sandbox_allowed_domains must be a list of strings")
    gh_token = table.get("gh_token", False)
    if not isinstance(gh_token, bool):
        raise ValueError(f"{prefix}: gh_token must be a boolean")
    try:
        domains = validate_allowed_domains(raw_domains)
        # Validated here so a bad value refuses to launch; the hook reads it again per command.
        _we.load_extra_write_paths(primary)
    except ValueError as exc:
        raise ValueError(f"{prefix}: {exc}") from exc
    return domains, gh_token


def merge_domains(*groups: Sequence[str]) -> list[str]:
    """Return the order-stable, de-duplicated union of domain lists."""
    merged: list[str] = []
    for group in groups:
        for domain in group:
            if domain not in merged:
                merged.append(domain)
    return merged


def _resolve_gh_token() -> tuple[str | None, str]:
    """Run ``gh auth token`` on the host; return the token (or ``None``) and a failure reason."""
    gh = shutil.which("gh")
    if gh is None:
        return None, "gh not on PATH"
    try:
        result = subprocess.run([gh, "auth", "token"], capture_output=True, text=True, timeout=10, check=False)
    except subprocess.TimeoutExpired:
        return None, "timeout"
    except OSError as exc:
        return None, f"gh failed to run: {type(exc).__name__}"
    if result.returncode != 0:
        return None, f"gh exited {result.returncode}"
    token = result.stdout.strip()
    if not token:
        return None, "gh returned an empty token"
    return token, ""


def _parse_launch_arguments(argv: Sequence[str]) -> tuple[list[str], list[str], bool, bool, bool]:
    """Validate launcher arguments and separate policy-only domain grants.

    Args:
        argv: Arguments intended for Claude Code.

    Returns:
        Allowed domains, forwarded arguments, model presence, setting-source presence and whether
        ``--no-gh-token`` was given.

    Raises:
        ValueError: If an argument attempts to override launcher policy.
    """
    domains: list[str] = []
    forwarded: list[str] = []
    has_model = False
    has_sources = False
    no_gh_token = False
    index = 0
    while index < len(argv):
        argument = argv[index]
        if argument == "--":
            forwarded.extend(argv[index:])
            break
        if argument == "--no-gh-token":
            no_gh_token = True
            index += 1
            continue
        if argument == "--sandbox-allow-domain":
            domain, index = _option_value(argv, index, argument)
            domains.append(domain)
            continue
        if argument.startswith("--sandbox-allow-domain="):
            domain = argument.partition("=")[2]
            if not domain:
                raise ValueError("--sandbox-allow-domain requires a value")
            domains.append(domain)
            index += 1
            continue
        if any(argument == option or argument.startswith(f"{option}=") for option in _REJECTED_OPTIONS):
            raise ValueError(f"{argument.split('=', 1)[0]} is controlled by the native launcher")
        if argument == "--agent":
            agent, index = _option_value(argv, index, argument)
            if agent != "sdd-worker":
                raise ValueError("--agent must be sdd-worker")
            continue
        if argument.startswith("--agent="):
            if argument.partition("=")[2] != "sdd-worker":
                raise ValueError("--agent must be sdd-worker")
            index += 1
            continue
        if argument == "--setting-sources":
            sources, next_index = _option_value(argv, index, argument)
            if any(source.strip() == "user" for source in sources.split(",")):
                raise ValueError("--setting-sources must not include user")
            has_sources = True
            forwarded.extend((argument, sources))
            index = next_index
            continue
        if argument.startswith("--setting-sources="):
            sources = argument.partition("=")[2]
            if not sources:
                raise ValueError("--setting-sources requires a value")
            if any(source.strip() == "user" for source in sources.split(",")):
                raise ValueError("--setting-sources must not include user")
            has_sources = True
        if argument == "--model":
            model, next_index = _option_value(argv, index, argument)
            has_model = True
            forwarded.extend((argument, model))
            index = next_index
            continue
        if argument.startswith("--model="):
            if not argument.partition("=")[2]:
                raise ValueError("--model requires a value")
            has_model = True
        forwarded.append(argument)
        index += 1
    return domains, forwarded, has_model, has_sources, no_gh_token


def _process_is_alive(pid: int) -> bool:
    """Return whether a process exists or cannot safely be inspected."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _allocate_session_cache() -> Path:
    """Remove dead launcher-owned caches and allocate one for this process."""
    cache_root = _we.claude_scratch_root() / "parrot-sdd-cache"
    cache_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    for candidate in cache_root.iterdir():
        owner_file = candidate / "owner.pid"
        if candidate.is_symlink() or not candidate.is_dir() or not owner_file.is_file():
            continue
        try:
            cache_id = uuid.UUID(candidate.name)
            owner_pid = int(owner_file.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            continue
        if cache_id.version != 4 or str(cache_id) != candidate.name:
            continue
        if owner_pid > 0 and not _process_is_alive(owner_pid):
            try:
                shutil.rmtree(candidate)
            except FileNotFoundError:
                pass
    session_cache = cache_root / str(uuid.uuid4())
    session_cache.mkdir(mode=0o700)
    (session_cache / "owner.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
    return session_cache


def shell_prefix_state_root() -> Path:
    """Return the per-user state root for immutable shell-prefix sessions."""
    state_home = os.environ.get("XDG_STATE_HOME")
    if state_home:
        return Path(state_home) / "parrot-sdd" / "shell-prefix"
    return Path.home() / ".local" / "state" / "parrot-sdd" / "shell-prefix"


def _prefix_writable_roots(cwd: Path) -> tuple[Path, ...]:
    """Return every path that the legacy Bubblewrap session can write."""
    worktree, git_dir, primary = _native_roots(cwd)
    return (
        _canonical(worktree),
        _canonical(_worktree_admin_dir(worktree)),
        _canonical(primary),
        _canonical(primary / ".parrot" / "ledger"),
        _canonical(primary / "artifacts" / "logs" / "sdd-coder-usage"),
        _canonical(primary / ".parrot" / "experience"),
        *_we.research_dirs(worktree, git_dir),
        _canonical(_we.claude_scratch_root()),
        *(_canonical(path) for path in _we.sandbox_extra_write_dirs(worktree, git_dir)),
    )


def _hook_commands(document: object) -> list[str]:
    """Collect command hooks from a Claude settings document or hooks frontmatter."""
    commands: list[str] = []
    if isinstance(document, dict):
        command = document.get("command")
        if isinstance(command, str):
            commands.append(command)
        for value in document.values():
            commands.extend(_hook_commands(value))
    elif isinstance(document, list):
        for value in document:
            commands.extend(_hook_commands(value))
    return commands


def _load_json(path: Path) -> dict[str, Any]:
    """Load an optional JSON object, treating absent or malformed files as empty."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _agent_hook_commands(path: Path) -> list[str]:
    """Extract literal hook command values from the agent's YAML frontmatter without a YAML dependency.

    Only ``command:`` lines inside the top-level ``hooks:`` block count: every collected string is
    allowed to run outside the sandbox, so a ``command:`` key anywhere else must not be picked up.

    Args:
        path: The agent definition file.

    Returns:
        The hook command strings, unquoted, in file order.
    """
    try:
        frontmatter = path.read_text(encoding="utf-8").split("---", 2)[1]
    except (OSError, IndexError):
        return []
    commands: list[str] = []
    in_hooks = False
    for line in frontmatter.splitlines():
        if line and not line[0].isspace() and not line.startswith("#"):
            in_hooks = re.fullmatch(r"hooks:(?:[ \t]+#.*|[ \t]*)", line) is not None
            continue
        match = re.match(r"^\s+(?:-\s+)?command:\s*(.*?)\s*$", line) if in_hooks else None
        if match is None:
            continue
        raw = match.group(1)
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in {"'", '"'}:
            raw = raw[1:-1]
        if raw:
            commands.append(raw)
    return commands


_MCP_VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def _expand_mcp_argument(value: str, environ: Mapping[str, str]) -> str:
    """Expand Claude's ``${VAR}`` / ``${VAR:-default}`` variable syntax once.

    Follows bash ``:-`` semantics: the default is used when the variable is
    **unset or empty**.  Unset variables without a default are preserved
    verbatim.  Expansion is single-pass (non-recursive).

    Args:
        value: A command or argument from the MCP configuration.
        environ: The environment passed to Claude, not the importing process's environment.

    Returns:
        Expanded text, preserving unset variables without defaults verbatim.
    """

    def substitute(match: re.Match[str]) -> str:
        raw = environ.get(match[1])
        if raw is None:
            # Unset: use the default if one was given, otherwise keep the literal.
            return match[2] if match[2] is not None else match[0]
        if raw == "" and match[2] is not None:
            # Empty with a ``:-`` default: use the default (bash ``:-`` semantics).
            return match[2]
        return raw

    return _MCP_VARIABLE.sub(substitute, value)


def _prefix_mcp_argv(document: Mapping[str, Any], environ: Mapping[str, str]) -> list[list[str]]:
    """Collect stdio argv from the snapshot, expanded in Claude's launch environment."""
    servers = document.get("mcpServers")
    if not isinstance(servers, dict):
        return []
    result: list[list[str]] = []
    for server in servers.values():
        if not isinstance(server, dict) or not isinstance(command := server.get("command"), str):
            continue
        arguments = server.get("args", [])
        if isinstance(arguments, list) and all(isinstance(argument, str) for argument in arguments):
            result.append([_expand_mcp_argument(value, environ) for value in (command, *arguments)])
    return result


#: Oldest Claude Code on which the prefix was verified live to receive every Bash call
#: (HOTFIX-legacy-sandbox-shell-prefix-3). An older CLI could run hooks through the prefix but not Bash.
MIN_PREFIX_CLAUDE_VERSION = (2, 1, 321)
#: Oldest Claude Code on which the prefix was verified live to run inside the native sandbox; 2.1.321 did not
#: call it there.
MIN_NATIVE_PREFIX_CLAUDE_VERSION = (2, 1, 347)


def _claude_version(claude: str) -> tuple[int, int, int] | None:
    """Return the Claude Code version reported by ``claude --version``.

    Args:
        claude: Path of the ``claude`` executable.

    Returns:
        ``(major, minor, patch)``, or ``None`` when the command fails or prints no version.
    """
    try:
        result = subprocess.run([claude, "--version"], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, ValueError, subprocess.SubprocessError):  # ValueError: undecodable output
        return None
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", result.stdout) if result.returncode == 0 else None
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def _prefix_session_owner_alive(session_dir: Path) -> bool:
    """Return whether the launcher process recorded in ``owner.pid`` still exists.

    ``launch_worker`` replaces itself with Claude Code, so the recorded pid is the session's own.
    """
    try:
        owner_pid = int((session_dir / "owner.pid").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    return owner_pid > 0 and _process_is_alive(owner_pid)


def _remove_expired_prefix_sessions(state_root: Path) -> None:
    """Remove old session directories of dead sessions without following links outside the state root."""
    cutoff = time.time() - 7 * 24 * 60 * 60
    try:
        candidates = tuple(state_root.iterdir())
    except OSError:
        return
    for candidate in candidates:
        try:
            metadata = candidate.lstat()
            session = uuid.UUID(candidate.name)
        except (OSError, ValueError):
            continue
        if session.version != 4 or str(session) != candidate.name or metadata.st_mtime >= cutoff:
            continue
        if candidate.is_dir() and not candidate.is_symlink() and not _prefix_session_owner_alive(candidate):
            try:
                shutil.rmtree(candidate)
            except OSError:
                pass


#: The prefix entry point and the sibling modules it imports; copied into every session directory.
_PREFIX_RUNTIME_FILES = ("shell_prefix.py", "worktree_environment.py", "native_claude_sandbox.py")
#: Agents whose frontmatter hooks a policy lists, by mode. A legacy entry runs outside Bubblewrap, so that list holds
#: the worker only; a native entry just gets the token, and native coder seats need it too.
_PREFIX_HOOK_AGENTS = {"legacy": ("sdd-worker.md",), "native": ("sdd-worker.md", "sdd-coder.md")}


def load_prefix_mcp_config(cwd: Path) -> dict[str, Any]:
    """Read the primary MCP configuration once without following a symlink.

    Args:
        cwd: A path inside the linked worker worktree.

    Returns:
        The parsed configuration, or an empty server configuration if absent or malformed.

    Raises:
        RuntimeError: The primary configuration is a symlink or not a regular file.
    """
    path = _native_roots(cwd)[2] / ".mcp.json"
    empty = {"mcpServers": {}}
    # O_NOFOLLOW closes the lstat/open race; O_NONBLOCK prevents a FIFO from hanging the launcher.
    try:
        if path.is_symlink():
            raise RuntimeError("primary MCP configuration must not be a symlink")
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return empty
    except OSError as exc:
        raise RuntimeError("cannot safely open primary MCP configuration") from exc
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise RuntimeError("primary MCP configuration must be a regular file")
    with os.fdopen(descriptor, "r", encoding="utf-8") as source:
        try:
            document = json.load(source)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            sys.stderr.write(
                f"launch_worker: WARNING {path} is malformed ({exc.__class__.__name__}); " "treating as absent\n"
            )
            return empty
    if not isinstance(document, dict) or not isinstance(document.get("mcpServers"), dict):
        return empty
    return document


def prepare_shell_prefix(
    cwd: Path, settings: dict, mode: str, *, rtk: bool, environ: Mapping[str, str] | None = None
) -> dict[str, str]:
    """Write an immutable shell-prefix policy, runtime copy and executable launcher.

    In ``legacy`` mode the prefix is the sandbox boundary, so the MCP servers it lets through are frozen in a session
    snapshot. In ``native`` mode it only adjusts the environment and applies RTK; MCP loading stays Claude's own.

    Args:
        cwd: The linked worker worktree.
        settings: Final launcher settings, including notification hooks.
        mode: Prefix policy mode, ``legacy`` or ``native``.
        rtk: Whether the prefix applies RTK rewrites.
        environ: The child environment used for MCP expansion; defaults to os.environ.

    Returns:
        Environment variables that select this prefix and its policy.

    Raises:
        RuntimeError: If the state root is writable by the session or the MCP source is unsafe.
    """
    legacy = mode == "legacy"
    mcp_config: dict[str, Any] = load_prefix_mcp_config(cwd) if legacy else {"mcpServers": {}}
    state_root = _canonical(shell_prefix_state_root())
    writable = _prefix_writable_roots(cwd)
    if any(_is_within(state_root, root) for root in writable):
        raise RuntimeError(f"shell prefix state root is writable by the session: {state_root}")
    state_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if state_root.is_symlink():
        raise RuntimeError("shell prefix state root must not be a symlink")
    state_root.chmod(0o700)
    _remove_expired_prefix_sessions(state_root)
    session_dir = state_root / str(uuid.uuid4())
    session_dir.mkdir(mode=0o700)
    (session_dir / "owner.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")

    hook_commands = _hook_commands(settings.get("hooks", {}))
    for path in (cwd / ".claude" / "settings.json", cwd / ".claude" / "settings.local.json"):
        hook_commands.extend(_hook_commands(_load_json(path).get("hooks", {})))
    for agent in _PREFIX_HOOK_AGENTS[mode]:
        hook_commands.extend(_agent_hook_commands(cwd / ".claude" / "agents" / agent))
    if legacy:
        mcp_path = session_dir / "mcp.json"
        mcp_path.write_text(json.dumps(mcp_config), encoding="utf-8")
        mcp_path.chmod(0o400)
    if legacy and not mcp_config["mcpServers"]:
        sys.stderr.write(
            "launch_worker: WARNING no MCP servers: the primary checkout has no usable .mcp.json; "
            "the session starts without MCP tools\n"
        )
    policy = PrefixPolicy(
        schema_version=1,
        mode=mode,
        worktree=str(_native_roots(cwd)[0]),
        hook_commands=tuple(hook_commands),
        mcp_argv=tuple(
            tuple(argv) for argv in _prefix_mcp_argv(mcp_config, os.environ if environ is None else environ)
        ),
        rtk=rtk,
    )
    policy_path = session_dir / "policy.json"
    policy_path.write_text(
        json.dumps(
            {
                "schema_version": policy.schema_version,
                "mode": policy.mode,
                "worktree": policy.worktree,
                "hook_commands": list(policy.hook_commands),
                "mcp_argv": [list(argv) for argv in policy.mcp_argv],
                "rtk": policy.rtk,
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    policy_path.chmod(0o400)
    prefix_path = session_dir / "prefix"
    # The prefix runs outside Bubblewrap on every shell call, so it must not execute from a source tree
    # the session can write (a launcher started from a feature worktree). Run a private read-only copy.
    scripts = Path(__file__).resolve().parent
    for name in _PREFIX_RUNTIME_FILES:
        runtime = session_dir / name
        shutil.copyfile(scripts / name, runtime)
        runtime.chmod(0o400)
    shell_prefix = session_dir / _PREFIX_RUNTIME_FILES[0]
    prefix_path.write_text(
        f'#!/bin/sh\nexec {shlex.quote(str(Path(sys.executable).resolve()))} -E -s {shlex.quote(str(shell_prefix))} "$@"\n',
        encoding="utf-8",
    )
    prefix_path.chmod(0o500)
    return {"CLAUDE_CODE_SHELL_PREFIX": str(prefix_path), "PARROT_SDD_SHELL_PREFIX_POLICY": str(policy_path)}


def _shell_prefix_environment(
    claude: str, cwd: Path, settings: dict[str, Any], mode: str, env: Mapping[str, str]
) -> dict[str, str]:
    """Prepare the shell prefix for one launch after checking that this Claude Code supports it.

    Args:
        claude: Path of the ``claude`` executable.
        cwd: The linked worker worktree.
        settings: Final launcher settings, including notification hooks.
        mode: Prefix policy mode, ``legacy`` or ``native``.
        env: The child environment.

    Returns:
        Environment variables that select the prefix and its policy.

    Raises:
        RuntimeError: If the CLI is too old or the prefix state cannot be prepared safely.
    """
    version = _claude_version(claude)
    minimum = MIN_PREFIX_CLAUDE_VERSION if mode == "legacy" else MIN_NATIVE_PREFIX_CLAUDE_VERSION
    if version is None or version < minimum:
        found = ".".join(map(str, version)) if version else "unknown"
        required = ".".join(map(str, minimum))
        raise RuntimeError(f"Claude Code {found}; the {mode} prefix needs >= {required}")
    return prepare_shell_prefix(cwd, settings, mode, rtk=True, environ=env)


def launch_worker(
    argv: Sequence[str],
    *,
    cwd: Path | None = None,
    initial_prompt: str | None = None,
    base_env: Mapping[str, str] | None = None,
) -> int:
    """Launch sdd-worker with strict settings; return policy or host errors.

    Args:
        argv: Arguments forwarded to Claude after launcher-owned options.
        cwd: Worktree in which Claude must start. Defaults to the current directory.
        initial_prompt: Optional final Claude argument, normally the worker trigger.
        base_env: Environment to start Claude from. Defaults to ``os.environ``; callers that imported
            ``parrot`` must pass a snapshot taken before that import (navconfig loads the settings
            ``.env`` secrets into ``os.environ``).
    """
    cwd = cwd or Path.cwd()
    try:
        argv_domains, forwarded, has_model, has_sources, no_gh_token = _parse_launch_arguments(argv)
    except ValueError as exc:
        print(f"launch_worker: {exc}", file=sys.stderr)
        return 2
    claude = shutil.which("claude")
    if claude is None:
        print("launch_worker: missing host prerequisite(s): claude", file=sys.stderr)
        return 1
    try:
        mode = resolve_sandbox_mode(_native_roots(cwd)[0])
        config_domains, gh_token = load_launch_config(_native_roots(cwd)[2])
        domains = merge_domains(config_domains, validate_allowed_domains(argv_domains))
        mode, degraded, reason, settings = plan_native_launch(cwd, allowed_domains=domains)
    except ValueError as exc:
        print(f"launch_worker: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"launch_worker: native sandbox unavailable ({exc}); mode={mode} refuses to start", file=sys.stderr)
        return 1
    env = dict(os.environ if base_env is None else base_env)
    env[BACKEND_ENV] = launch_backend(mode)
    env.update(native_root_env(cwd))
    env.update(experience_isolation_env())
    if mode == "legacy":
        ignored_domains = "; --sandbox-allow-domain ignored" if domains else ""
        print(
            "launch_worker: mode=legacy — native sandbox disabled, Bash runs in the hook's Bubblewrap "
            f"(filesystem only, no network isolation){ignored_domains}",
            file=sys.stderr,
        )
        env.pop(DEGRADED_ENV, None)
    elif degraded:
        print(
            f"launch_worker: WARNING native sandbox unavailable ({reason}); mode={mode} launches DEGRADED "
            "(hook only, no OS write boundary)",
            file=sys.stderr,
        )
        env[DEGRADED_ENV] = "1"
    else:
        env.pop(DEGRADED_ENV, None)
        if sandbox_platform() == "macos":
            print(
                "launch_worker: NOTICE macOS Seatbelt backend is implemented but not certified "
                "(see wiki/sdd-tooling/dev_loop/claude-native-sandbox.md)",
                file=sys.stderr,
            )
    if gh_token and not no_gh_token and not env.get("GH_TOKEN"):
        # gh's keyring is a D-Bus socket the sandbox blocks, so the host resolves the token. Never printed.
        token, failure = _resolve_gh_token()
        if token is not None:
            env["GH_TOKEN"] = token
        else:
            print(
                f"launch_worker: WARNING gh_token is enabled but no token could be obtained ({failure}); "
                "launching without GH_TOKEN",
                file=sys.stderr,
            )
    env[CACHE_DIR_ENV] = str(_allocate_session_cache())
    if mode != "legacy":
        # Session-fixed variables ride in the launch environment, so the hook need not prefix every command.
        env.update(native_command_environment(cwd, env))
        warm_tiktoken_cache(Path(env["TIKTOKEN_CACHE_DIR"]), base_env if base_env is not None else os.environ)
    env.pop("PARROT_SDD_NOTIFY_PYTHON", None)
    env.pop("PARROT_SDD_NOTIFY_HELPER", None)
    notification_metadata = (
        env.get("TMUX_PANE"),
        env.get("PARROT_SDD_NOTIFY_FEATURE"),
        env.get("PARROT_SDD_NOTIFY_SLUG"),
        env.get("PARROT_SDD_NOTIFY_DESKTOP"),
    )
    if all(isinstance(value, str) and value for value in notification_metadata):
        helper_path = Path(__file__).resolve().with_name("worker_notification.py")
        try:
            helper_spec = importlib.util.spec_from_file_location("worker_notification", helper_path)
            if helper_spec is None or helper_spec.loader is None:
                raise ImportError(f"could not load notification helper at {helper_path}")
            notification_module = importlib.util.module_from_spec(helper_spec)
            helper_spec.loader.exec_module(notification_module)
            hook_command = notification_module.configure_notification(Path(env[CACHE_DIR_ENV]), worktree=cwd, env=env)
        except (ImportError, OSError, ValueError, AttributeError, RuntimeError) as exc:
            logger.warning("notification setup skipped: %s", exc)
        else:
            if hook_command is not None:
                settings.setdefault("hooks", {}).setdefault("Stop", []).append(
                    {"hooks": [{"type": "command", "command": hook_command, "timeout": 5}]}
                )
                env["PARROT_SDD_NOTIFY_PYTHON"] = str(Path(sys.executable).absolute())
                env["PARROT_SDD_NOTIFY_HELPER"] = str(helper_path)
    legacy = mode == "legacy"
    # A token is only ever minted by the prefix for one hook invocation; never inherit one. A prefix inherited from
    # a parent session belongs to that session's policy, not this one.
    for name in ("PARROT_SDD_SHELL_PREFIX_TOKEN", "CLAUDE_CODE_SHELL_PREFIX", "PARROT_SDD_SHELL_PREFIX_POLICY"):
        env.pop(name, None)
    if legacy or not degraded:
        try:
            env.update(_shell_prefix_environment(claude, cwd, settings, "legacy" if legacy else "native", env))
        except (OSError, RuntimeError, ValueError) as exc:  # ValueError: undecodable settings or agent file
            if legacy:  # the prefix is the sandbox boundary there
                print(f"launch_worker: shell prefix unavailable ({exc})", file=sys.stderr)
                return 1
            print(
                f"launch_worker: WARNING native shell prefix unavailable ({exc}); under auto mode, commands that the "
                "hook rewrites are refused once",
                file=sys.stderr,
            )
    try:
        configure_codex_review(cwd, settings, env)
    except (OSError, ValueError) as exc:
        logger.error("Codex review exception setup failed: %s", exc)
        return 2
    command = [claude, "--agent", "sdd-worker"]
    if legacy:
        # Both consumers use the one session snapshot; Claude expands its variable references using
        # the same child environment used to compile the allowlist. Never reopen the primary config.
        mcp_config = Path(env["PARROT_SDD_SHELL_PREFIX_POLICY"]).with_name("mcp.json")
        command += ["--mcp-config", str(mcp_config), "--strict-mcp-config"]
    if not has_sources:
        command += ["--setting-sources", "project,local"]
    if not has_model:
        command += ["--model", _DEFAULT_MODEL]
    command += ["--settings", json.dumps(settings), *forwarded]
    if initial_prompt is not None:
        command.append(initial_prompt)
    os.chdir(cwd)
    os.execvpe(command[0], command, env)
    return 1


def main() -> None:
    """Serve the launch-worker subcommand, forwarding the child exit status."""
    if len(sys.argv) < 2 or sys.argv[1] != "launch-worker":
        print("usage: native_claude_sandbox.py launch-worker [args...]", file=sys.stderr)
        raise SystemExit(2)
    raise SystemExit(launch_worker(sys.argv[2:]))


if __name__ == "__main__":
    main()
