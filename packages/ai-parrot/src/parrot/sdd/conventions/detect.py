"""Detect repository stack and tool settings."""

from collections.abc import Sequence
import configparser
import json
from pathlib import Path
import subprocess
import tomllib

from pydantic import BaseModel, ConfigDict


class StackProfile(BaseModel):
    """Sorted unique signals and discovered project settings."""

    model_config = ConfigDict(extra="forbid")
    signals: list[str]
    params: dict[str, str]
    source_roots: list[str] = []
    test_roots: list[str] = []


def tracked_files(root: Path) -> list[str] | None:
    """Return Git's tracked paths under root, or None when Git cannot list them."""
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z"],
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if result.returncode:
        return None
    return sorted(path.decode("utf-8", errors="surrogateescape") for path in result.stdout.split(b"\0") if path)


def _read_toml(path: Path) -> dict | None:
    """Read a TOML table, tolerating independent file failures."""
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except (OSError, ValueError, UnicodeError):
        return None


def _read_json(path: Path) -> dict:
    """Read a JSON object, tolerating independent file failures."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _table(value: object) -> dict:
    """Return a configuration table or an empty table."""
    return value if isinstance(value, dict) else {}


def detect_stack(root: Path, *, files: Sequence[str] | None = None) -> StackProfile:
    """Profile tracked stack signals and settings without a model."""
    census = tracked_files(root) if files is None else list(files)
    if census is None:
        names = {
            name
            for name in (
                "pyproject.toml",
                "setup.py",
                "setup.cfg",
                "Cargo.toml",
                "package.json",
                "tsconfig.json",
                "uv.lock",
                "pnpm-lock.yaml",
                "ruff.toml",
                "sdd/config.json",
                "pytest.ini",
                "tox.ini",
            )
            if (root / name).is_file()
        }
    else:
        names = set(census)
    paths = sorted(names)
    signals: set[str] = set()
    params: dict[str, str] = {}
    pyprojects: list[dict] = []
    workspace = False

    for name in paths:
        path = Path(name)
        basename = path.name
        if basename in {"pyproject.toml", "setup.py", "setup.cfg"}:
            signals.add("python")
        if path.suffix in {".pyx", ".pxd"}:
            signals.add("cython")
        if basename == "tsconfig.json":
            signals.add("typescript")
        if basename == "uv.lock":
            signals.add("uv")
        if basename == "pnpm-lock.yaml":
            signals.add("pnpm")
        if basename == "pyproject.toml":
            project = _read_toml(root / path) or {}
            pyprojects.append(project)
            tool = _table(project.get("tool"))
            if isinstance(tool.get("uv"), dict):
                signals.add("uv")
                if isinstance(tool["uv"].get("workspace"), dict):
                    workspace = True
            if _table(project.get("build-system")).get("build-backend") == "maturin":
                signals.add("pyo3")
        if basename == "Cargo.toml":
            signals.add("rust")
            cargo = _read_toml(root / path) or {}
            dependency_tables = [cargo, _table(cargo.get("workspace"))]
            dependency_tables.extend(_table(value) for value in _table(cargo.get("target")).values())
            if any(
                "pyo3" in _table(table.get(key))
                for table in dependency_tables
                for key in ("dependencies", "dev-dependencies", "build-dependencies")
            ):
                signals.add("pyo3")
        if basename == "package.json":
            package = _read_json(root / path)
            for key in ("dependencies", "devDependencies"):
                version = _table(package.get(key)).get("svelte")
                if isinstance(version, str) and version.lstrip("~^= ").split(".", 1)[0] == "5":
                    signals.add("svelte5")

    black = None
    ruff = None
    pytest_configured = False
    for project in pyprojects:
        tool = _table(project.get("tool"))
        if black is None and isinstance(tool.get("black"), dict):
            black = tool["black"]
        if ruff is None and isinstance(tool.get("ruff"), dict):
            ruff = tool["ruff"]
        if isinstance(tool.get("pytest"), dict):
            pytest_configured = True
    if "ruff.toml" in names:
        root_ruff = _read_toml(root / "ruff.toml")
        if ruff is None and root_ruff is not None:
            ruff = root_ruff
        elif ruff is not None and root_ruff is not None and "line-length" not in ruff and "line-length" in root_ruff:
            ruff = {**ruff, "line-length": root_ruff["line-length"]}
    if black is not None:
        params["format_command"] = "black"
    if ruff is not None:
        params["lint_command"] = "ruff check"
    for table in (black, ruff):
        length = _table(table).get("line-length")
        if isinstance(length, int) and not isinstance(length, bool) and length > 0:
            params["line_length"] = str(length)
            break
    config = _read_json(root / "sdd/config.json") if "sdd/config.json" in names else {}
    command = config.get("test_command")
    if isinstance(command, str) and command.strip():
        params["test_command"] = command
    elif pytest_configured or any(
        _has_pytest_config(root / name) for name in ("pytest.ini", "tox.ini", "setup.cfg") if name in names
    ):
        params["test_command"] = "pytest"
    managers = [manager for manager in ("uv", "pnpm") if manager in signals]
    if managers:
        params["package_manager"] = ", ".join(managers)

    roots: dict[str, set[str]] = {"src": set(), "tests": set()}
    for name in paths:
        parts = Path(name).parts
        if workspace and len(parts) >= 4 and parts[0] == "packages" and parts[2] in roots:
            roots[parts[2]].add("/".join(parts[:3]))
        elif not workspace and len(parts) >= 2 and parts[0] in roots:
            roots[parts[0]].add(parts[0])
    return StackProfile(
        signals=sorted(signals), params=params, source_roots=sorted(roots["src"]), test_roots=sorted(roots["tests"])
    )


def _has_pytest_config(path: Path) -> bool:
    """Check INI files for their pytest configuration section."""
    parser = configparser.ConfigParser(interpolation=None)
    try:
        with path.open(encoding="utf-8") as handle:
            parser.read_file(handle)
    except (OSError, UnicodeError, configparser.Error):
        return False
    return parser.has_section("pytest" if path.name == "pytest.ini" else "tool:pytest")
