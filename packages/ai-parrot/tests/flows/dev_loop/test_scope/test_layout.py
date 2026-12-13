"""Tests for test_scope.layout — Python source-layout detection (FEAT-916)."""

from __future__ import annotations

from pathlib import Path

import pytest

from parrot.flows.dev_loop.test_scope.layout import ROOT_DISTRIBUTION, PythonLayout


def _write(root: Path, rel: str, text: str = "") -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_detect_flat_from_project_name(tmp_path: Path) -> None:
    """A dashed project name maps to its underscored package directory."""
    _write(tmp_path, "pyproject.toml", '[project]\nname = "navigator-auth"\n')
    _write(tmp_path, "navigator_auth/__init__.py")
    _write(tmp_path, "docs/conf.py")
    assert PythonLayout.detect(tmp_path) == PythonLayout(flat_packages=("navigator_auth",))


def test_detect_ignores_workspace_root(tmp_path: Path) -> None:
    """ai-parrot's workspace declarator names no existing directory, so nothing is detected."""
    _write(tmp_path, "pyproject.toml", '[project]\nname = "ai-parrot-workspace"\n')
    _write(tmp_path, "packages/a/src/a/__init__.py")
    _write(tmp_path, "scripts/sdd/__init__.py")
    assert PythonLayout.detect(tmp_path) == PythonLayout()


@pytest.mark.parametrize(
    "pyproject",
    [None, "[project\nname = 'pkg'\n", "[tool.x]\nname = 'pkg'\n", "[project]\nname = 3\n", '[project]\nname = " "\n'],
)
def test_detect_tolerates_missing_or_invalid_pyproject(tmp_path: Path, pyproject: str | None) -> None:
    """No file, invalid TOML, no [project].name or a non-string name: no flat package, no exception."""
    if pyproject is not None:
        _write(tmp_path, "pyproject.toml", pyproject)
    _write(tmp_path, "pkg/__init__.py")
    assert PythonLayout.detect(tmp_path).flat_packages == ()


def test_detect_src_layout(tmp_path: Path) -> None:
    """Every src/<name> holding __init__.py is a src package; plain directories are ignored."""
    _write(tmp_path, "src/zeta/__init__.py")
    _write(tmp_path, "src/alpha/__init__.py")
    _write(tmp_path, "src/notpkg/mod.py")
    assert PythonLayout.detect(tmp_path) == PythonLayout(src_packages=("alpha", "zeta"))


def test_module_name_and_distribution_per_layout() -> None:
    """The three layouts map to dotted modules and distributions; anything else does not."""
    layout = PythonLayout(src_packages=("spkg",), flat_packages=("fpkg",))
    cases = {
        "packages/ai-parrot/src/parrot/flows/x.py": ("parrot.flows.x", "ai-parrot"),
        "packages/ai-parrot/src/parrot/__init__.py": ("parrot", "ai-parrot"),
        "src/spkg/sub/mod.py": ("spkg.sub.mod", ROOT_DISTRIBUTION),
        "src/spkg/__init__.py": ("spkg", ROOT_DISTRIBUTION),
        "fpkg/a/b.py": ("fpkg.a.b", ROOT_DISTRIBUTION),
        "fpkg/__init__.py": ("fpkg", ROOT_DISTRIBUTION),
    }
    for path, (module, distribution) in cases.items():
        assert layout.module_name(path) == module, path
        assert layout.distribution(path) == distribution, path
    assert layout.module_name("fpkg/data.json") is None
    for path in ("tests/test_x.py", "docs/conf.py", "src/other/mod.py", "packages/a/tests/test_x.py", "fpkg"):
        assert layout.module_name(path) is None, path
        with pytest.raises(ValueError):
            layout.distribution(path)
    assert PythonLayout().module_name("fpkg/a/b.py") is None


def test_tests_root_and_source_globs() -> None:
    """Root sources test under tests/; globs cover every layout's sources."""
    layout = PythonLayout(src_packages=("spkg",), flat_packages=("fpkg",))
    assert layout.tests_root(ROOT_DISTRIBUTION) == "tests"
    assert layout.tests_root("ai-parrot") == "packages/ai-parrot/tests"
    assert layout.source_globs() == ("packages/*/src/**/*.py", "src/spkg/**/*.py", "fpkg/**/*.py")
    assert PythonLayout().source_globs() == ("packages/*/src/**/*.py",)


def test_pythonpath_order_and_existing_only(tmp_path: Path) -> None:
    """packages/<first>/src first, other packages sorted, then src, then the checkout; missing dirs dropped."""
    for dist in ("b", "a", "c"):
        (tmp_path / "packages" / dist / "src").mkdir(parents=True)
    (tmp_path / "packages" / "nosrc").mkdir()
    (tmp_path / "src").mkdir()
    layout = PythonLayout(src_packages=("spkg",), flat_packages=("fpkg",))
    assert layout.pythonpath(tmp_path, first="c") == [
        str(tmp_path / "packages/c/src"),
        str(tmp_path / "packages/a/src"),
        str(tmp_path / "packages/b/src"),
        str(tmp_path / "src"),
        str(tmp_path),
    ]
    assert PythonLayout().pythonpath(tmp_path, first="missing") == [
        str(tmp_path / "packages/a/src"),
        str(tmp_path / "packages/b/src"),
        str(tmp_path / "packages/c/src"),
    ]
    assert PythonLayout().pythonpath(tmp_path / "empty") == []
