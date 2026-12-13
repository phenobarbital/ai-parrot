"""Regressions for issue:f82571ff889e and issue:0f0861c130bc: `parrot sdd` without a navconfig project (no ``env/``).

A wheel-only foreign repository has no navconfig ``env/`` directory, so ``navconfig.bootstrap()`` raises
``FileExistsError``. The helpers never use navconfig; they reached it only through eager package ``__init__``
modules, and the procedure-plane build reached it again at run time through the skill token limit. Each
subprocess check runs in a fresh interpreter (pytest itself has usually bootstrapped navconfig already) that
inherits this process's environment, so ``PYTHONPATH`` points it at the tree under test.
"""

from __future__ import annotations

import importlib
import importlib.abc
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import parrot.sdd
from parrot.skills.models import SkillDefinition
from parrot.skills.parsers import resolve_skill_max_tokens

#: navconfig behaves as in a repository without ``env/``: every lazy-name access (``config``, ``BASE_DIR``…) raises.
PRELUDE = textwrap.dedent("""
    import navconfig

    def _no_project():
        raise FileExistsError("NavConfig initialization failed: environment assets are missing (test)")

    navconfig.bootstrap = _no_project
    """)
HELPERS = ("procedure", "finalize_task", "review_checkpoint")
PACKAGED_MANIFEST = Path(parrot.sdd.__file__).resolve().parent / "_assets" / "sdd" / "procedures" / "sdd-workflow.yaml"
#: Package roots on the helpers' import paths; each resolves its exports lazily (PEP 562).
LAZY_PACKAGES = (
    "parrot.skills",
    "parrot.memory",
    "parrot.memory.episodic",
    "parrot.bots",
    "parrot.bots.flows",
    "parrot.bots.flows.core",
    "parrot.human",
)
#: One cheap, always-installed export per lazy package, and the submodule that defines it.
REPRESENTATIVE_EXPORTS = (
    ("parrot.skills", "SkillDefinition", "parrot.skills.models"),
    ("parrot.memory", "ConversationTurn", "parrot.memory.abstract"),
    ("parrot.memory.episodic", "MemoryNamespace", "parrot.memory.episodic.models"),
    ("parrot.bots", "AbstractBot", "parrot.bots.abstract"),
    ("parrot.bots.flows", "FlowDefinition", "parrot.bots.flows.flow.definition"),
    ("parrot.bots.flows.core", "Node", "parrot.bots.flows.core.node"),
    ("parrot.human", "HumanInteraction", "parrot.human.models"),
)


def _run(code: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    """Run ``code`` in a fresh interpreter that inherits this process's environment."""
    return subprocess.run([sys.executable, "-c", code], cwd=cwd, capture_output=True, text=True, check=False)


@pytest.mark.parametrize("helper", HELPERS)
def test_helper_runs_help_without_navconfig_project(helper: str, tmp_path: Path) -> None:
    """``<helper> --help`` exits 0 with no traceback when navconfig cannot bootstrap."""
    code = PRELUDE + textwrap.dedent(f"""
        from parrot.sdd.scripts import {helper} as helper

        try:
            code = helper.main(["--help"])
        except SystemExit as exc:
            code = exc.code
        print("EXIT", code)
        """)
    proc = _run(code, tmp_path)
    assert "Traceback" not in proc.stderr, proc.stderr[-2000:]
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert proc.stdout.strip().splitlines()[-1] in ("EXIT 0", "EXIT None"), proc.stdout[-1000:]


@pytest.mark.parametrize("helper", HELPERS)
def test_helper_import_does_not_bootstrap_navconfig(helper: str, tmp_path: Path) -> None:
    """Importing a helper never touches navconfig's lazy names, so the bootstrap never runs."""
    code = textwrap.dedent(f"""
        import parrot.sdd.scripts.{helper}  # noqa: F401
        import navconfig

        print("BOOTSTRAPPED", navconfig._bootstrapped)
        """)
    proc = _run(code, tmp_path)
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert proc.stdout.strip().splitlines()[-1] == "BOOTSTRAPPED False", proc.stdout[-1000:]


@pytest.mark.parametrize("package", LAZY_PACKAGES)
def test_package_exports_resolve_lazily(package: str) -> None:
    """Every name in ``__all__`` is still reachable: bound already or listed in the package's lazy maps."""
    module = importlib.import_module(package)
    lazy: set[str] = set()
    for attr in ("_LAZY_EXPORTS", "_LAZY_ATTRS", "_DREAM_EXPORTS"):
        lazy |= set(getattr(module, attr, {}))
    exported = set(module.__all__)
    missing = sorted(name for name in exported if name not in lazy and name not in vars(module))
    assert not missing, f"{package}: __all__ names with no binding and no lazy entry: {missing}"
    assert exported <= set(dir(module))
    unknown = "_definitely_not_an_export"
    with pytest.raises(AttributeError):
        getattr(module, unknown)


@pytest.mark.parametrize(("package", "name", "owner"), REPRESENTATIVE_EXPORTS)
def test_lazy_export_is_the_submodule_object(package: str, name: str, owner: str) -> None:
    """A lazily resolved export is the very object its defining submodule exposes, and it is cached."""
    module = importlib.import_module(package)
    value = getattr(module, name)
    assert value is getattr(importlib.import_module(owner), name)
    assert vars(module)[name] is value


def test_procedure_index_builds_without_navconfig_project(tmp_path: Path) -> None:
    """The install step builds the procedure plane from a deployed manifest when navconfig cannot bootstrap."""
    root = tmp_path / "repo"
    (root / "sdd" / "procedures").mkdir(parents=True)
    (root / "sdd" / "procedures" / PACKAGED_MANIFEST.name).write_bytes(PACKAGED_MANIFEST.read_bytes())
    code = PRELUDE + textwrap.dedent(f"""
        from pathlib import Path

        from parrot.sdd.installer import _install_procedure_index_step

        print("ACTION", _install_procedure_index_step(Path({str(root)!r}), {{}})[0])
        """)
    proc = _run(code, tmp_path)
    assert proc.returncode == 0, proc.stderr[-2000:]
    action = proc.stdout.strip().splitlines()[-1]
    assert action.startswith("ACTION .parrot/procedure/procedures.json — built"), action
    assert (root / ".parrot" / "procedure" / "procedures.json").is_file()


class _NoProjectConf(importlib.abc.MetaPathFinder):
    """Make ``import parrot.conf`` fail the way navconfig does in a repository without ``env/``."""

    def find_spec(self, fullname: str, path: object = None, target: object = None) -> None:
        """Raise navconfig's missing-assets error for ``parrot.conf``; defer every other import."""
        if fullname == "parrot.conf":
            raise FileExistsError("NavConfig initialization failed: environment assets are missing (test)")
        return None


def test_skill_max_tokens_falls_back_when_navconfig_cannot_bootstrap(monkeypatch: pytest.MonkeyPatch) -> None:
    """No deployment setting can be read, so the class default applies; an explicit limit still wins."""
    monkeypatch.delitem(sys.modules, "parrot.conf", raising=False)
    monkeypatch.setattr(sys, "meta_path", [_NoProjectConf(), *sys.meta_path])
    assert resolve_skill_max_tokens() == SkillDefinition.MAX_TOKENS
    assert resolve_skill_max_tokens(42) == 42
