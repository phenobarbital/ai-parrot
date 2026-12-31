"""Contract tests for standing lint."""

from pathlib import Path

import pytest
from parrot.memory.standing.store import StandingStore
from parrot.memory.standing.render import render_index
from parrot.memory.standing.lint import lint_store, LintFinding, StandingLintReport


def _write(root: Path, name: str, rule: str, extra: str = "", filename: str = "") -> None:
    """Write a note fixture."""
    notes = root / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    (notes / f"{filename or name}.md").write_text(f"---\nid: {name}\nrule: '{rule}'\n{extra}---\n", encoding="utf-8")


def _sync(store: StandingStore) -> str:
    """Write the index from valid notes."""
    rendered = render_index(store.load()[0])
    store.index_path.write_text(rendered, encoding="utf-8")
    return rendered


def _codes(store: StandingStore, **kwargs: object) -> list[str]:
    """Return the diagnostic codes."""
    return [finding.code for finding in lint_store(store, **kwargs).findings]


def test_lint_too_many_notes(tmp_path: Path) -> None:
    """Only counts above 60 fail, without dropping notes."""
    store = StandingStore(tmp_path)
    for i in range(60):
        _write(tmp_path, f"n-{i}", f"unique{i}")
    assert "too-many-notes" not in _codes(store)
    _write(tmp_path, "n-60", "unique60")
    assert "too-many-notes" in _codes(store)
    assert len(store.load()[0]) == 61


def test_lint_index_over_budget(tmp_path: Path) -> None:
    """The complete index is checked against the exact token limit."""
    store = StandingStore(tmp_path)
    for i in range(30):
        _write(tmp_path, f"n-{i}", f"unique{i}" + "x" * 120)
    rendered = _sync(store)
    assert len(rendered) // 4 > 800
    assert "index-over-budget" in _codes(store)
    assert store.index_path.read_text(encoding="utf-8") == rendered
    assert len(store.load()[0]) == 30


def test_lint_near_duplicate_rules(tmp_path: Path) -> None:
    """Word overlap at the threshold fails and empty rules are safe."""
    store = StandingStore(tmp_path)
    _write(tmp_path, "a", "one two three four five")
    _write(tmp_path, "b", "ONE two three four six")
    _write(tmp_path, "c", "")
    assert "near-duplicate" in _codes(store)
    _write(tmp_path, "b", "one two three six seven")
    assert "near-duplicate" not in _codes(store)


def test_lint_override_missing(tmp_path: Path) -> None:
    """Override targets must occur in the supplied pack ids."""
    store = StandingStore(tmp_path)
    _write(tmp_path, "a", "alpha", "overrides: pack-rule\n")
    assert "override-missing" in _codes(store)
    assert "override-missing" not in _codes(store, pack_note_ids={"pack-rule"})


def test_lint_adr_missing_and_not_accepted(tmp_path: Path) -> None:
    """ADR checks run only with a resolver."""
    store = StandingStore(tmp_path)
    _write(tmp_path, "a", "alpha", "source: adr:missing\n")
    _write(tmp_path, "b", "beta", "source: adr:draft\n")
    assert not {"adr-missing", "adr-not-accepted"}.intersection(_codes(store))
    codes = _codes(store, adr_status=lambda key: {"draft": "draft"}.get(key))
    assert "adr-missing" in codes and "adr-not-accepted" in codes


def test_lint_index_drift(tmp_path: Path) -> None:
    """Check bytes after the last note is retired, and skip an absent store."""
    store = StandingStore(tmp_path / "standing")
    assert "index-drift" not in _codes(store)
    _write(store.notes_dir.parent, "a", "alpha", "status: retired\n")
    assert "index-drift" in _codes(store)
    _sync(store)
    assert "index-drift" not in _codes(store)
    store.index_path.write_text("edited\n", encoding="utf-8")
    assert "index-drift" in _codes(store)


def test_lint_stale_glob_is_warning(tmp_path: Path) -> None:
    """Stale globs warn without failing the report."""
    store = StandingStore(tmp_path)
    _write(tmp_path, "a", "alpha", "applies_to: ['src/**/*.py']\n")
    _sync(store)
    report = lint_store(store, tracked_files=["elsewhere.txt"])
    assert report.ok and [f.code for f in report.findings] == ["stale-glob"]
    assert not lint_store(store, tracked_files=["src/main.py"]).findings


def test_invalid_and_duplicate_ids(tmp_path: Path) -> None:
    """A filename mismatch remains invalid and participates in duplicate checks."""
    store = StandingStore(tmp_path)
    _write(tmp_path, "a", "alpha")
    _write(tmp_path, "a", "alpha", filename="other")
    (store.notes_dir / "bad.md").write_text("no frontmatter", encoding="utf-8")
    codes = _codes(store)
    assert codes.count("invalid-note") == 2
    assert codes.count("duplicate-id") == 1


def test_lint_models_forbid_extra_fields() -> None:
    """The public diagnostic models reject unknown fields."""
    with pytest.raises(ValueError):
        StandingLintReport(extra_field=True)
    with pytest.raises(ValueError):
        LintFinding(code="stale-glob", severity="warning", message="x", extra_field=True)


def test_lint_glob_matches_nested_files(tmp_path: Path) -> None:
    """`**/` spans any number of directories, as in the conventions loader."""
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "nested.md").write_text(
        '---\nid: nested\nrule: Keep nested sources typed.\napplies_to: ["packages/**/*.py"]\n---\n',
        encoding="utf-8",
    )
    report = lint_store(StandingStore(tmp_path), tracked_files=["packages/a/src/x/y.py"])
    assert "stale-glob" not in {finding.code for finding in report.findings}
