"""Contract tests for migration keeps every rule.

Covers AC28, AC29, AC30, AC40 and AC42 of the memory-design-standing spec (M12). Each test either reads the
repository's committed artifacts or builds an isolated fixture, so a developer's home directory, user packs or
local configuration cannot change the result.
"""

from __future__ import annotations

import json
import subprocess
from hashlib import sha256
from pathlib import Path

import pytest
from click.testing import CliRunner

from parrot.flows.conventions import load_project_conventions
from parrot.memory.standing.cli import standing
from parrot.sdd.conventions import generate as conventions_generate
from parrot.sdd.conventions.packs import load_packs
from parrot.sdd.installer import RECEIPT_PATH, install_sdd_integration

# packages/ai-parrot/tests/sdd/test_conventions_migration.py -> repository root
REPO_ROOT = Path(__file__).resolve().parents[4]
RULE_PATHS: tuple[str, ...] = (
    ".agent/rules/codebase-conventions.md",
    ".claude/rules/codebase-conventions.md",
    "packages/ai-parrot/src/parrot/flows/_rules_data/codebase-conventions.md",
)
RULE_MAX_BYTES: int = 8000
STANDING_DIR: str = "sdd/standing"
REFRESH_MARK: str = "(refreshed by the migration contract)"

# Labels of the three import rows of "Forbidden" that the migration retires (AC29).
RETIRED: list[str] = ["requests", "starlette", "langchain"]

# Static inventory of the pre-migration conventions file (git show 10806db002:.agent/rules/codebase-conventions.md).
# Each entry is (label, fingerprint): one short distinctive phrase per original bullet and table row. Paraphrased
# wording in a rendered pack still counts when the phrase survives. The fingerprints are hard-coded on purpose, so
# the check never compares the regenerated file against itself.
PRE_MIGRATION_INVENTORY: tuple[tuple[str, str], ...] = (
    # Stack
    ("http-stack", "**aiohttp** + **navigator-api**"),
    ("async-io", "never block the event loop"),
    ("client-boundary", "never call a provider SDK directly"),
    ("models-logging", "**Pydantic v2** models"),
    ("tool-registration", "`AbstractToolkit` for collections"),
    ("structured-charts", "never matplotlib/seaborn"),
    # Forbidden: the three import rows are retired (see RETIRED)
    ("requests", "`requests`, `httpx`"),
    ("starlette", "`starlette`, `fastapi`, `uvicorn`"),
    ("langchain", "`langchain`, `langchain_core`"),
    ("logger-output", "`print(...)` is forbidden"),
    ("dependency-tools", "`pip`, `poetry`, `requirements.txt` are forbidden"),
    ("formatters", "`isort`, `prettier`: nothing"),
    ("tid251", "`ruff check` enforces the import bans (rule TID251)"),
    # Reuse first
    ("reuse-infrastructure", "Database access and drivers: `asyncdb`"),
    ("reuse-config", "Settings, environment and configuration: `navconfig`"),
    ("reuse-auth", "Authentication, authorization and sessions: `navigator-auth`"),
    ("reuse-eventbus", "Events and pub/sub between components: `navigator-eventbus`"),
    ("reuse-orchestration", "Multi-agent orchestration: `AgentCrew`"),
    ("reuse-order", "Then the repository's own helpers"),
    ("reuse-services", "HTTP service integrations: `HTTPService`"),
    ("reuse-client", "LLM and model calls: `AbstractClient`"),
    ("reuse-tools", "Simple function tools: `@tool`"),
    ("reuse-tools-custom", "Custom single tools: `AbstractTool`"),
    ("reuse-toolkit", "Collections of related async tools: `AbstractToolkit`"),
    # Repository layout
    ("workspace-layout", "every distribution lives under `packages/<dist>/src/`"),
    ("workspace-core", "Core source root: `packages/ai-parrot/src/parrot/`"),
    ("concrete-tools", "Concrete tools live in `packages/ai-parrot-tools/src/parrot_tools/`"),
    ("tests-and-ui", "Tests live next to their distribution"),
    ("admin-ui", "Admin UI (Svelte 5 + Vite): `packages/ai-parrot-server/ui/`"),
    # Tooling
    ("interactive-shell", "**Interactive shell** (humans, Claude Code, codex, agy)"),
    ("tool-driven-coder", "**Tool-driven coder without a shell**"),
    ("validation-tools", "`black` (line-length 120) formats"),
    ("worktree-imports", "**Worktrees**: the shared `.venv`"),
    # Python
    ("python-docstrings", "Google-style docstrings and strict type hints"),
    ("python-naming", "snake_case for functions and variables"),
    ("python-resources", "context managers for resources"),
    ("python-secrets", "Secrets come only from environment variables"),
    ("python-complete", "Complete, working files"),
    ("python-minimal", "Minimal, focused diffs"),
    # Cython
    ("cython-cimport", "Prefer cimport over import"),
    ("cython-syntax", "rather than pure-Python-mode decorators"),
    ("cython-pxd", "Ship a .pxd for every reusable module"),
    # Rust
    ("rust-crate", 'crate-type = ["cdylib"]'),
    ("rust-pymodule", "#[pymodule] entry point"),
    ("rust-bound", "Bound<'py, T>"),
    ("rust-result", "return PyResult<T>"),
    ("rust-boundary", "boundary thin"),
    ("rust-cargo-test", "cargo test for internal logic"),
    # TypeScript + Svelte
    ("svelte-runes", "Svelte 5 runes only"),
    ("svelte-export-let", "never use export let"),
    ("ts-strict", "explicit types on component props"),
    ("ts-lib-alias", "the $lib alias"),
    ("ui-generated", "is produced by `pnpm generate`"),
    ("ui-tailwind", "Tailwind 4 utilities + `app.css`"),
    ("ui-pnpm", "Package manager is `pnpm`"),
)


def _regenerated_rule() -> str:
    """Return the committed, migrated agent rule file of this repository."""
    return (REPO_ROOT / ".agent/rules/codebase-conventions.md").read_text(encoding="utf-8")


def _sha(data: bytes) -> str:
    """Return the sha256 hex digest that the receipt stores."""
    return sha256(data).hexdigest()


def _package_only_packs(user_dir: Path | None = None):  # type: ignore[no-untyped-def]
    """Load packaged packs only, ignoring any developer user packs under the real home."""
    return load_packs(None)


def _clone_head(dest: Path) -> Path:
    """Clone the committed HEAD into ``dest``: a fresh checkout with no uncommitted state."""
    subprocess.run(
        ["git", "clone", "--quiet", "--local", "--no-hardlinks", str(REPO_ROOT), str(dest)],
        check=True,
    )
    return dest


def test_migration_keeps_every_rule() -> None:
    """Every fingerprint of the pre-migration file is in the regenerated file, or in `RETIRED`."""
    text = _regenerated_rule()
    missing = sorted(label for label, fingerprint in PRE_MIGRATION_INVENTORY if fingerprint not in text)
    assert sorted(RETIRED) == sorted(missing), f"unexpected lost rules: {missing}"
    for language in ("## Python", "## Cython", "## Rust", "## TypeScript + Svelte"):
        assert language in text, f"language section missing: {language}"


def test_repository_store_lints_clean() -> None:
    """This repository's `sdd/standing/` passes `lint_store` with no error (the CLI wraps the same check)."""
    runner = CliRunner()
    lint = runner.invoke(standing, ["lint", "--path", str(REPO_ROOT)])
    assert lint.exit_code == 0, lint.output
    assert "error" not in lint.output
    index = runner.invoke(standing, ["index", "--check", "--path", str(REPO_ROOT)])
    assert index.exit_code == 0, index.output


def test_migration_refreshes_from_clean_checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Committed receipt matches all three copies. A note change refreshes them without force and keeps the
    unrelated receipt data."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(conventions_generate, "load_packs", _package_only_packs)

    # The committed receipt records the three copies and the selected packs.
    committed = json.loads((REPO_ROOT / RECEIPT_PATH).read_text(encoding="utf-8"))
    copies = [(REPO_ROOT / path).read_bytes() for path in RULE_PATHS]
    assert len(set(copies)) == 1, "the three migrated copies must be byte-identical"
    assert len(copies[0]) <= RULE_MAX_BYTES
    for path, data in zip(RULE_PATHS, copies, strict=True):
        assert committed["generated"][path] == _sha(data)
    assert committed["packs"], "the receipt must record the selected packs"

    checkout = _clone_head(tmp_path / "checkout")
    # First install on a fresh clone settles one-off effects (e.g. creating the base branch and its receipt entry),
    # so the snapshot below isolates what a later note change alone does.
    install_sdd_integration(checkout, agy_permissions=False)
    before = json.loads((checkout / RECEIPT_PATH).read_text(encoding="utf-8"))
    note = checkout / STANDING_DIR / "notes" / "tests-and-ui.md"
    original = note.read_text(encoding="utf-8")
    edited = original.replace("`packages/<dist>/tests/`.", f"`packages/<dist>/tests/` {REFRESH_MARK}.", 1)
    assert edited != original
    note.write_text(edited, encoding="utf-8")

    install_sdd_integration(checkout, agy_permissions=False)

    after = json.loads((checkout / RECEIPT_PATH).read_text(encoding="utf-8"))
    refreshed = [(checkout / path).read_bytes() for path in RULE_PATHS]
    assert len(set(refreshed)) == 1, "the three copies must stay byte-identical after a refresh"
    assert REFRESH_MARK.encode() in refreshed[0]
    for path, data in zip(RULE_PATHS, refreshed, strict=True):
        assert after["generated"][path] == _sha(data)
    assert after["packs"] == before["packs"]
    # The manifest `files` hashes are refreshed for stale parrot-owned assets (the committed receipt already
    # lags the packaged assets), so only its path set is pinned; every other unrelated section must survive.
    assert set(after) == set(before)
    assert set(after["files"]) == set(before["files"])
    for key in before:
        if key not in ("generated", "packs", "files"):
            assert after[key] == before[key], f"unrelated receipt entry changed: {key}"

    # A second install with no change is stable: same copies, same receipt bytes.
    receipt_bytes = (checkout / RECEIPT_PATH).read_bytes()
    install_sdd_integration(checkout, agy_permissions=False)
    assert [(checkout / path).read_bytes() for path in RULE_PATHS] == refreshed
    assert (checkout / RECEIPT_PATH).read_bytes() == receipt_bytes


def test_package_fallback_has_title_and_ai_parrot_rule() -> None:
    """The packaged fallback carries the rule title and an ai-parrot-specific rule when no checkout is given."""
    text = load_project_conventions(None)
    assert "# Codebase conventions" in text
    assert "navigator-api" in text
    assert "<!-- standing:section" not in text


def test_empty_repository_gets_neutral_block(tmp_path: Path) -> None:
    """A checkout without a local rule receives the neutral block, never ai-parrot's local policy."""
    text = load_project_conventions(tmp_path)
    assert "This repository has no `.agent/rules/codebase-conventions.md`" in text
    assert "`sdd/CONVENTIONS.md`" in text
    assert "AI-Parrot" not in text
    assert "navigator-api" not in text
