"""FEAT-950 TASK-5974: committed catalog artifact, version lock and the trusted-baseline guard."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from parrot.outputs.a2ui.catalog import parrot as _register_parrot_components  # noqa: F401
from parrot.outputs.a2ui.catalog.base import PARROT_CATALOG_VERSION
from parrot.outputs.a2ui.catalog.basic import load_spec, schema_registry
from parrot.outputs.a2ui.catalog.export import export_catalog_definition, main, schema_sha256

_SPEC_REL = Path("packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec")


def _repo_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "scripts" / "a2ui" / "check_catalog_version.py").is_file():
            return parent
    raise AssertionError("repository root not found")


ROOT = _repo_root()
ARTIFACT = ROOT / _SPEC_REL / "parrot_catalog.json"
LOCK = ROOT / _SPEC_REL / "version.lock"


def _guard():
    spec = importlib.util.spec_from_file_location("check_catalog_version", ROOT / "scripts/a2ui/check_catalog_version.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_committed_artifact_is_fresh():
    assert main(["--check", str(ARTIFACT)]) == 0


def test_artifact_validates_and_carries_the_version():
    document = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    schema = load_spec("catalog_definition")
    validator_cls = jsonschema.validators.validator_for(schema)
    validator_cls(schema, registry=schema_registry()).validate(document)
    assert document["title"] == f"parrot-catalog@{PARROT_CATALOG_VERSION}" == "parrot-catalog@1.1.0"


def test_lock_is_consistent_with_the_artifact():
    document = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    assert lock == {"version": PARROT_CATALOG_VERSION, "schema_sha256": schema_sha256(document)}


def test_closed_gate_artifact_offers_no_interactions():
    document = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    assert not {"setFilter", "select", "openOverlay", "drillInto", "selectTab", "back", "clear"} & set(document["functions"])
    for name in ("Chart", "DataTable", "KPICard", "Map"):
        assert "interactions" not in document["components"][name].get("properties", {})
    assert "aggregate" not in document["components"]["KPICard"]["properties"]


def test_hash_ignores_the_title_only():
    document = export_catalog_definition()
    assert schema_sha256(document) == schema_sha256({**document, "title": "anything"})
    assert schema_sha256(document) != schema_sha256({**document, "protocolVersion": "9.9"})


def test_version_bump_tied_to_schema_hash():
    """Mutation test: a changed schema with a regenerated lock at the same version is rejected."""
    guard = _guard()
    document = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    mutated = {**document, "instructions": document["instructions"] + " (changed)"}
    assert schema_sha256(mutated) != schema_sha256(document)
    lock = {"version": PARROT_CATALOG_VERSION, "schema_sha256": schema_sha256(mutated)}
    # internally consistent, but the version did not move: the guard compares against a baseline (below)
    assert guard._load_pair(json.dumps(mutated), json.dumps(lock), where="mutated")[1] == schema_sha256(mutated)


# --------------------------------------------------------------------------- guard on a temporary git repo


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def _write_pair(repo: Path, *, version: str, mutate: str = "", lock_hash: str | None = None, title: str | None = None):
    document: dict[str, Any] = {"protocolVersion": "1.0", "catalogId": "x", "instructions": "base" + mutate}
    document["title"] = title if title is not None else f"parrot-catalog@{version}"
    lock = {"version": version, "schema_sha256": lock_hash or schema_sha256(document)}
    target = repo / _SPEC_REL
    target.mkdir(parents=True, exist_ok=True)
    (target / "parrot_catalog.json").write_text(json.dumps(document), encoding="utf-8")
    (target / "version.lock").write_text(json.dumps(lock), encoding="utf-8")


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q")
    (tmp_path / "README").write_text("x", encoding="utf-8")
    return tmp_path


def _run(repo: Path, base: str) -> int:
    return _guard().main(["--repo", str(repo), "--base-commit", base])


def test_version_guard_cli_history(repo: Path):
    guard_no_pair = _commit(repo, "no pair yet")
    _write_pair(repo, version="1.1.0")
    first = _commit(repo, "first pair")

    # bootstrap: baseline has neither file, current is consistent at 1.1.0
    assert _run(repo, guard_no_pair) == 0
    # unchanged schema, same version
    assert _run(repo, first) == 0

    # changed schema + regenerated lock at an unchanged version -> rejected
    _write_pair(repo, version="1.1.0", mutate="!")
    assert _run(repo, first) == 1
    # greater version -> passes (and a patch bump counts)
    _write_pair(repo, version="1.1.1", mutate="!")
    assert _run(repo, first) == 0
    _write_pair(repo, version="1.2.0", mutate="!")
    assert _run(repo, first) == 0
    second = _commit(repo, "bump")

    # version decrease, even with an unchanged schema
    _write_pair(repo, version="1.1.9", mutate="!")
    assert _run(repo, second) == 1
    # stale lock (hash does not match the artifact)
    _write_pair(repo, version="1.3.0", mutate="!", lock_hash="0" * 63 + "1")
    assert _run(repo, second) == 1
    # title that does not carry the lock version
    _write_pair(repo, version="1.3.0", mutate="!", title="parrot-catalog@9.9.9")
    assert _run(repo, second) == 1
    # malformed version
    _write_pair(repo, version="1.3", mutate="!")
    assert _run(repo, second) == 1
    _write_pair(repo, version="1.2.0", mutate="!")

    # bootstrap at a version other than 1.1.0 is rejected
    assert _run(repo, guard_no_pair) == 1
    # half a pair at the baseline
    (repo / _SPEC_REL / "version.lock").unlink()
    half = _commit(repo, "half pair")
    _write_pair(repo, version="1.2.0", mutate="!")
    assert _run(repo, half) == 1


@pytest.mark.parametrize("bad", ["", "0" * 40, "HEAD", "abc123", "f" * 40])
def test_guard_fails_closed_on_unusable_baseline(repo: Path, bad: str):
    _write_pair(repo, version="1.1.0")
    _commit(repo, "pair")
    assert _run(repo, bad) == 1
