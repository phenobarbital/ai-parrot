"""Contract tests for stack detection in isolated repositories."""

from pathlib import Path
import subprocess

import pytest

from parrot.sdd.conventions.detect import StackProfile, detect_stack, tracked_files


def write(root: Path, name: str, content: str = "") -> None:
    """Write a fixture file."""
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def git(root: Path, *args: str) -> None:
    """Run Git in the fixture repository."""
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    """Create an empty isolated Git index."""
    git(tmp_path, "init", "-q")
    return tmp_path


def test_detect_python_uv_workspace(git_repo: Path) -> None:
    """Detect workspace roots, tool settings, and mixed managers."""
    write(
        git_repo,
        "pyproject.toml",
        '[tool.uv.workspace]\nmembers = ["packages/*"]\n[tool.black]\nline-length = 120\n[tool.ruff]\nline-length = 88\n[tool.pytest.ini_options]\n',
    )
    write(git_repo, "packages/b/src/b.py")
    write(git_repo, "packages/a/tests/test_a.py")
    write(git_repo, "pnpm-lock.yaml")
    write(git_repo, "sdd/config.json", '{"test_command": "make test"}')
    git(git_repo, "add", ".")
    profile = detect_stack(git_repo)
    assert isinstance(profile, StackProfile)
    assert profile.signals == ["pnpm", "python", "uv"]
    assert profile.params == {
        "line_length": "120",
        "format_command": "black",
        "lint_command": "ruff check",
        "test_command": "make test",
        "package_manager": "uv, pnpm",
    }
    assert profile.source_roots == ["packages/b/src"]
    assert profile.test_roots == ["packages/a/tests"]


def test_detect_ruff_toml_line_length_and_lint(git_repo: Path) -> None:
    """Read ruff settings independently of pyproject."""
    write(git_repo, "ruff.toml", "line-length = 99\n")
    git(git_repo, "add", ".")
    assert detect_stack(git_repo).params == {"line_length": "99", "lint_command": "ruff check"}


def test_detect_rust_with_and_without_pyo3(git_repo: Path) -> None:
    """Detect PyO3 from a nested manifest or maturin backend."""
    write(git_repo, "crates/a/Cargo.toml", '[dependencies]\nother = "1"\n')
    git(git_repo, "add", ".")
    assert detect_stack(git_repo).signals == ["rust"]
    write(git_repo, "crates/a/Cargo.toml", '[dependencies]\npyo3 = "0.22"\n')
    assert detect_stack(git_repo).signals == ["pyo3", "rust"]
    write(git_repo, "crates/a/Cargo.toml", "")
    write(git_repo, "pyproject.toml", '[build-system]\nbuild-backend = "maturin"\n')
    git(git_repo, "add", ".")
    assert "pyo3" in detect_stack(git_repo).signals


def test_detect_svelte_major_version(git_repo: Path) -> None:
    """Only a Svelte 5 dependency produces the signal."""
    write(git_repo, "ui/package.json", '{"devDependencies": {"svelte": "^5.0.0"}}')
    git(git_repo, "add", ".")
    assert "svelte5" in detect_stack(git_repo).signals
    write(git_repo, "ui/package.json", '{"dependencies": {"svelte": "^4.0.0"}}')
    assert "svelte5" not in detect_stack(git_repo).signals


def test_detect_ignores_untracked_files(git_repo: Path) -> None:
    """An empty tracked census excludes ignored and untracked files."""
    write(git_repo, ".gitignore", "*.pyx\n")
    write(git_repo, "ignored.pyx")
    write(git_repo, "pyproject.toml", "[tool.uv]\n")
    assert tracked_files(git_repo) == []
    assert detect_stack(git_repo).signals == []


def test_detect_malformed_config_is_tolerated(git_repo: Path) -> None:
    """Malformed configurations do not suppress independent facts."""
    write(git_repo, "pyproject.toml", "[broken")
    write(git_repo, "package.json", "{")
    write(git_repo, "sdd/config.json", "{")
    write(git_repo, "ruff.toml", "line-length = 100")
    git(git_repo, "add", ".")
    profile = detect_stack(git_repo)
    assert profile.signals == ["python"]
    assert profile.params == {"lint_command": "ruff check", "line_length": "100"}


def test_detect_outside_git(tmp_path: Path) -> None:
    """Outside Git, inspect root configuration only."""
    write(tmp_path, "pyproject.toml", "[tool.pytest.ini_options]\n")
    write(tmp_path, "nested/Cargo.toml", '[dependencies]\npyo3 = "1"')
    assert tracked_files(tmp_path) is None
    profile = detect_stack(tmp_path)
    assert profile.signals == ["python"]
    assert profile.params["test_command"] == "pytest"
    assert profile.source_roots == []


def test_explicit_census_and_malformed_values(tmp_path: Path) -> None:
    """Explicit files and invalid values do not introduce unrelated facts."""
    write(tmp_path, "pyproject.toml", '[tool.black]\nline-length = "bad"\n[tool.ruff]\nline-length = 91\n')
    write(tmp_path, "src/a.py")
    write(tmp_path, "tests/test_a.py")
    write(tmp_path, "uv.lock")
    profile = detect_stack(tmp_path, files=["pyproject.toml", "src/a.py", "tests/test_a.py"])
    assert profile.params["line_length"] == "91"
    assert profile.source_roots == ["src"] and profile.test_roots == ["tests"]
    assert "uv" not in profile.signals


def test_invalid_ruff_and_unrelated_setup_config(git_repo: Path) -> None:
    """Invalid or unrelated settings do not invent commands."""
    write(git_repo, "ruff.toml", "[broken")
    write(git_repo, "setup.cfg", "[metadata]\nname = example\n")
    git(git_repo, "add", ".")
    assert detect_stack(git_repo).params == {}
    write(git_repo, "setup.cfg", "[tool:pytest]\naddopts = -q\n")
    assert detect_stack(git_repo).params == {"test_command": "pytest"}
