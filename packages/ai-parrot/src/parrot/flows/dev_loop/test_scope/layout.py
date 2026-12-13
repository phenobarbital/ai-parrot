"""Python source-layout detection for test selection (FEAT-916). Stdlib only.

Three layouts are recognised:

* ``packages/<dist>/src/<top>/…`` — ai-parrot's uv workspace, always on; its tests live under
  ``packages/<dist>/tests``;
* ``src/<pkg>/…`` — a repository-root ``src`` layout;
* ``<pkg>/…`` — a flat layout, where ``<pkg>`` is the normalized ``[project].name`` of the repository-root
  ``pyproject.toml``.

Sources of the src and flat layouts belong to the single ``root`` distribution, whose tests live under the
repository-root ``tests/`` tree.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ROOT_DISTRIBUTION: str = "root"


def _normalize(name: str) -> str:
    """Map a project name to its importable directory name (``navigator-auth`` → ``navigator_auth``).

    Args:
        name: The ``[project].name`` value.

    Returns:
        The name lower-cased with every run of ``-``, ``_`` and ``.`` replaced by ``_``.
    """
    return re.sub(r"[-_.]+", "_", name).lower()


def _project_name(worktree: Path) -> str | None:
    """Return ``[project].name`` of ``worktree/pyproject.toml``, or None when absent or unreadable.

    Args:
        worktree: Repository root.

    Returns:
        The name, or None for a missing, unreadable or invalid file and a missing or non-string name.
    """
    try:
        data = tomllib.loads((worktree / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    project = data.get("project")
    name = project.get("name") if isinstance(project, dict) else None
    return name if isinstance(name, str) and name.strip() else None


@dataclass(frozen=True)
class PythonLayout:
    """Where a tree's importable Python sources live (FEAT-916).

    Attributes:
        src_packages: Top-level packages under a repository-root ``src/`` directory.
        flat_packages: Top-level package directories at the repository root.
    """

    src_packages: tuple[str, ...] = ()
    flat_packages: tuple[str, ...] = ()

    @classmethod
    def detect(cls, worktree: Path) -> PythonLayout:
        """Detect the src and flat packages of ``worktree``; never raises for missing or invalid files.

        Args:
            worktree: Repository root.

        Returns:
            The detected layout. ``packages/<dist>/src`` needs no detection and is always recognised.
        """
        src_dir = worktree / "src"
        try:
            src_packages = tuple(sorted(child.name for child in src_dir.iterdir() if (child / "__init__.py").is_file()))
        except OSError:
            src_packages = ()
        flat_packages: tuple[str, ...] = ()
        name = _project_name(worktree)
        if name is not None:
            package = _normalize(name)
            if (worktree / package / "__init__.py").is_file():
                flat_packages = (package,)
        return cls(src_packages=src_packages, flat_packages=flat_packages)

    def _split(self, path: str) -> tuple[str, tuple[str, ...]] | None:
        """Classify a source path.

        Args:
            path: A repo-relative path.

        Returns:
            ``(distribution, module parts from the top package to the file)``, or None when the path is not a
            source path of this layout.
        """
        parts = PurePosixPath(path).parts
        if len(parts) >= 5 and parts[0] == "packages" and parts[2] == "src":
            return parts[1], parts[3:]
        if len(parts) >= 3 and parts[0] == "src" and parts[1] in self.src_packages:
            return ROOT_DISTRIBUTION, parts[1:]
        if len(parts) >= 2 and parts[0] in self.flat_packages:
            return ROOT_DISTRIBUTION, parts
        return None

    def module_name(self, path: str) -> str | None:
        """Return the dotted module of a source ``.py`` path (``__init__.py`` → its package).

        Args:
            path: A repo-relative path.

        Returns:
            The dotted module name, or None for a non-source or non-Python path.
        """
        split = self._split(path)
        if split is None or not path.endswith(".py"):
            return None
        dotted = list(split[1])
        dotted[-1] = dotted[-1][:-3]
        if dotted[-1] == "__init__":
            dotted.pop()
        return ".".join(dotted) or None

    def distribution(self, path: str) -> str:
        """Return the distribution owning a source path.

        Args:
            path: A repo-relative path.

        Returns:
            ``<dist>`` for ``packages/<dist>/src/…``, ``root`` for src and flat sources.

        Raises:
            ValueError: When the path is not a source path of this layout.
        """
        split = self._split(path)
        if split is None:
            raise ValueError(f"not a Python source path: {path}")
        return split[0]

    def tests_root(self, distribution: str) -> str:
        """Return the repo-relative tests root of a distribution.

        Args:
            distribution: A distribution name, or ``root``.

        Returns:
            ``tests`` for the root distribution, else ``packages/<dist>/tests``.
        """
        return "tests" if distribution == ROOT_DISTRIBUTION else f"packages/{distribution}/tests"

    def source_globs(self) -> tuple[str, ...]:
        """Return glob patterns, relative to the repository root, covering every source file of this layout.

        Returns:
            ``packages/*/src/**/*.py``, then one pattern per src package, then one per flat package.
        """
        return (
            "packages/*/src/**/*.py",
            *(f"src/{package}/**/*.py" for package in self.src_packages),
            *(f"{package}/**/*.py" for package in self.flat_packages),
        )

    def pythonpath(self, checkout: Path, *, first: str | None = None) -> list[str]:
        """Return the existing import roots of ``checkout``, in import-precedence order.

        Args:
            checkout: Root of the tree whose code must be imported.
            first: Distribution whose ``packages/<first>/src`` goes first, when it exists.

        Returns:
            ``packages/<first>/src``, every other ``packages/*/src`` (sorted), ``src`` when this layout has src
            packages, and ``checkout`` itself when it has flat packages; missing directories are dropped.
        """
        leading = checkout / "packages" / first / "src" if first else None
        entries: list[Path] = [leading] if leading is not None and leading.is_dir() else []
        entries += sorted(path for path in (checkout / "packages").glob("*/src") if path.is_dir() and path != leading)
        if self.src_packages and (checkout / "src").is_dir():
            entries.append(checkout / "src")
        if self.flat_packages:
            entries.append(checkout)
        return [str(path) for path in entries]
