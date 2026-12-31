"""Compatibilidad de los manifiestos y el lock de Navigator."""

from pathlib import Path
import tomllib
from typing import Any

from packaging.requirements import Requirement
from packaging.version import Version

ROOT = Path(__file__).resolve().parents[4]
AUTH_RANGE = ">=1.1.1,<2"
SESSION_RANGE = ">=1.2.0"
API_VERSION = Version("4.0.1")


def _load(relative: str) -> dict[str, Any]:
    """Leer un fichero TOML del workspace."""
    with (ROOT / relative).open("rb") as source:
        return tomllib.load(source)


def _declared(entries: list[str], name: str) -> list[Requirement]:
    """Devolver las declaraciones de una distribución en una lista de dependencias."""
    found = [requirement for requirement in map(Requirement, entries) if requirement.name == name]
    assert found, f"{name} no está declarada"
    return found


def _assert_range(requirements: list[Requirement], expected: str) -> None:
    """Exigir exactamente el rango acordado en cada declaración."""
    expected_set = Requirement(f"x{expected}").specifier
    for requirement in requirements:
        assert requirement.specifier == expected_set, str(requirement)


def test_navigator_auth_lock() -> None:
    """Contrastar las cuatro declaraciones con todas las resoluciones del lock."""
    constraints = _load("pyproject.toml")["tool"]["uv"]["constraint-dependencies"]
    core = _load("packages/ai-parrot/pyproject.toml")["project"]["dependencies"]
    server = _load("packages/ai-parrot-server/pyproject.toml")["project"]["optional-dependencies"]["passkey"]
    forms = _load("packages/parrot-formdesigner/pyproject.toml")["project"]["dependencies"]

    for entries in (constraints, core, server, forms):
        _assert_range(_declared(entries, "navigator-auth"), AUTH_RANGE)
    for entries in (constraints, core):
        _assert_range(_declared(entries, "navigator-session"), SESSION_RANGE)
    assert all("passkey" in requirement.extras for requirement in _declared(server, "navigator-auth"))

    apis = _declared(core, "navigator-api")
    assert all(API_VERSION in requirement.specifier for requirement in apis)
    assert {frozenset(requirement.extras) for requirement in apis} == {
        frozenset({"locale"}),
        frozenset({"uvloop", "google"}),
    }
    gated = next(requirement for requirement in apis if "uvloop" in requirement.extras)
    assert str(gated.marker) == 'sys_platform != "win32" and sys_platform != "darwin"'

    packages = _load("uv.lock")["package"]
    for name in ("navigator-auth", "navigator-session", "navigator-api", "webauthn"):
        entries = [package for package in packages if package["name"] == name]
        assert entries, f"{name} falta en uv.lock"
        for package in entries:
            version = Version(package["version"])
            if name.startswith("navigator-"):
                assert set(package["source"]) == {"registry"}, f"{name}: origen local {package['source']}"
            if name == "navigator-auth":
                assert version in Requirement(f"x{AUTH_RANGE}").specifier, str(version)
            elif name == "navigator-session":
                assert version in Requirement(f"x{SESSION_RANGE}").specifier, str(version)
            elif name == "navigator-api":
                assert version == API_VERSION, str(version)
