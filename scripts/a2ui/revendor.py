#!/usr/bin/env python3
"""Re-vendor the Parrot A2UI catalog into a renderer checkout (FEAT-950 M5).

Copies the committed ``parrot_catalog.json`` + ``version.lock``, the valid agent-output fixtures rendered from
``guide_examples.EXAMPLES`` (one file per example, plus ``expected.json``) and the lowered goldens into the
target checkout, and merges a generated block into the target's ``SOURCE.md`` between the markers below.
It never runs git there: the target repository commits the result in its own PR. Vendoring a candidate into a
development checkout is renderer evidence, not production enablement (the D25 guard gates production).

Usage::

    python scripts/a2ui/revendor.py --target svelte --path <checkout>
    python scripts/a2ui/revendor.py --target report-builder --path <checkout> --subdir <dir>
    python scripts/a2ui/revendor.py --target svelte --path <checkout> --render-fixtures
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from parrot.outputs.a2ui.catalog.base import PARROT_CATALOG_VERSION
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES

REPO_ROOT = Path(__file__).resolve().parents[2]
SPEC_DIR = REPO_ROOT / "packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec"
GOLDEN_DIR = REPO_ROOT / "packages/ai-parrot/tests/outputs/a2ui/golden"
FIXTURES_DIR = REPO_ROOT / "packages/ai-parrot/tests/outputs/a2ui/fixtures/agent_output"

_SVELTE_A2UI = "src/lib/components/agents/canvas/a2ui"
TARGETS: dict[str, dict[str, str]] = {
    "svelte": {"schema": f"{_SVELTE_A2UI}/schema", "fixtures": f"{_SVELTE_A2UI}/__fixtures__/agent-output"},
    # report-builder has no fixed layout: the schema and fixtures directories hang off --subdir.
    "report-builder": {},
}
SHARED_GOLDEN = ("cross_filter", "interactions-agent-authored.json")
#: FEAT-967: the FilterBar shared with navigator-svelte FEAT-1078 (example name, path under the svelte checkout).
SVELTE_FILTERBAR_GOLDEN = ("filterbar_derived", f"{_SVELTE_A2UI}/__fixtures__/filterbar-derived.json")


def filterbar_golden() -> dict[str, Any]:
    """The FilterBar component of ``EXAMPLES['filterbar_derived']`` (the svelte golden)."""
    components = EXAMPLES[SVELTE_FILTERBAR_GOLDEN[0]]["surface"]["createSurface"]["components"]
    return next(c for c in components if c.get("component") == "FilterBar")


def _read_json(path: Path) -> Any:
    """Parsed JSON of ``path``, or ``None`` when absent or unparsable."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _is_golden_wrapper(doc: Any) -> bool:
    """True for svelte's ``{bar, dataModel}`` wrapper form of the shared FilterBar golden."""
    return isinstance(doc, dict) and set(doc) == {"bar", "dataModel"}


def _golden_bar(doc: Any) -> Any:
    """The FilterBar component of an existing svelte golden: the wrapper's ``bar``, or the bare component itself."""
    return doc["bar"] if _is_golden_wrapper(doc) else doc


BEGIN = "<!-- BEGIN ai-parrot parrot-catalog -->"
END = "<!-- END ai-parrot parrot-catalog -->"
PHASE1_FEATURES = frozenset({"cross-filter"})


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def merge_source_md(existing: str | None, block: str) -> str:
    """Return ``existing`` with ``block`` between the markers (replaced when present, appended otherwise).

    Everything outside the markers is preserved byte-for-byte; a second merge replaces, never duplicates.
    """
    wrapped = f"{BEGIN}\n{block.rstrip()}\n{END}"
    if existing is None:
        return wrapped + "\n"
    start = existing.find(BEGIN)
    end = existing.find(END, start + len(BEGIN)) if start != -1 else -1
    if start != -1 and end != -1:
        return existing[:start] + wrapped + existing[end + len(END) :]
    separator = "" if not existing or existing.endswith("\n\n") else ("\n" if existing.endswith("\n") else "\n\n")
    return existing + separator + wrapped + "\n"


def fixture_text(name: str) -> str:
    """Deterministic JSON text of example ``name`` (sorted keys; the byte-identical shared golden)."""
    return json.dumps(EXAMPLES[name]["surface"], indent=2, sort_keys=True) + "\n"


def render_fixtures(out_dir: Path) -> None:
    """Write ``valid/<name>.json`` for every example and merge their ``valid`` entries into ``expected.json``.

    Hand-written valid fixtures and the ``invalid`` set already present in ``expected.json`` are preserved.
    ``degrades`` is recorded for the phase-1 gate only: fixtures that need a later feature are not rendered in
    phase 1, so they carry an empty ``degrades``.
    """
    valid_dir = out_dir / "valid"
    valid_dir.mkdir(parents=True, exist_ok=True)
    valid: dict[str, Any] = {}
    for name in sorted(EXAMPLES):
        (valid_dir / f"{name}.json").write_text(fixture_text(name), encoding="utf-8")
        requires = sorted(EXAMPLES[name]["requires"])
        in_phase1 = set(requires) <= PHASE1_FEATURES
        valid[name] = {"requires": requires, "degrades": {"phase1": 0} if in_phase1 else {}}
    expected_path = out_dir / "expected.json"
    expected: dict[str, Any] = {}
    if expected_path.is_file():
        expected = json.loads(expected_path.read_text(encoding="utf-8"))
    expected.setdefault("valid", {}).update(valid)
    expected_path.write_text(json.dumps(expected, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _copy_tree(src: Path, dest: Path, skip: frozenset[str] = frozenset()) -> list[Path]:
    copied: list[Path] = []
    if not src.is_dir():
        return copied
    for path in sorted(src.rglob("*")):
        if path.is_file() and path.relative_to(src).as_posix() not in skip:
            target = dest / path.relative_to(src)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            copied.append(target)
    return copied


def _layout(target: str, root: Path, subdir: str | None) -> tuple[Path, Path]:
    if target == "svelte":
        layout = TARGETS["svelte"]
        return root / layout["schema"], root / layout["fixtures"]
    if not subdir:
        raise SystemExit("--target report-builder requires --subdir")
    base = (root / subdir).resolve()
    if not base.is_relative_to(root.resolve()):
        raise SystemExit("--subdir must stay inside --path")
    return base, base / "__fixtures__" / "agent-output"


def _source_block(schema_dir: Path, files: list[Path]) -> str:
    lines = [
        "## parrot-catalog (generated by ai-parrot `scripts/a2ui/revendor.py` - do not edit by hand)",
        "",
        f"- title: `parrot-catalog@{PARROT_CATALOG_VERSION}`",
    ]
    lock = json.loads((SPEC_DIR / "version.lock").read_text(encoding="utf-8"))
    lines.append(f"- schema_sha256: `{lock['schema_sha256']}`")
    lines.append("- files (sha256):")
    for path in files:
        lines.append(f"  - `{path.name}`: `{_sha256(path.read_bytes())}`")
    return "\n".join(lines)


def revendor(target: str, root: Path, subdir: str | None = None) -> None:
    """Vendor the artifact, lock, valid fixtures and lowered goldens into ``root`` and merge ``SOURCE.md``."""
    if target == "svelte":
        # The two repositories share ONE FilterBar golden: a different file already there means they disagree on
        # the contract. Checked before any write so a refused run leaves the target tree untouched.
        golden_path = root / SVELTE_FILTERBAR_GOLDEN[1]
        if golden_path.is_file():
            try:
                existing_golden = json.loads(golden_path.read_text(encoding="utf-8"))
            except ValueError:
                existing_golden = None
            if _golden_bar(existing_golden) != filterbar_golden():
                print(
                    f"revendor: {golden_path} differs from ai-parrot's filterbar_derived golden (guide_examples.py); "
                    "nothing was written",
                    file=sys.stderr,
                )
                raise SystemExit(1)
    schema_dir, fixtures_dir = _layout(target, root, subdir)
    schema_dir.mkdir(parents=True, exist_ok=True)
    vendored: list[Path] = []
    for name in ("parrot_catalog.json", "version.lock"):
        dest = schema_dir / name
        shutil.copyfile(SPEC_DIR / name, dest)
        vendored.append(dest)
    render_fixtures(fixtures_dir)
    # Hand-written fixtures (system_a_page, the invalid set) live only in this repository's tests. Names that
    # EXAMPLES renders are never copied: the freshly rendered fixture wins over a stale checked-in copy.
    _copy_tree(FIXTURES_DIR / "valid", fixtures_dir / "valid", skip=frozenset(f"{n}.json" for n in EXAMPLES))
    _copy_tree(FIXTURES_DIR / "invalid", fixtures_dir / "invalid")
    repo_expected = FIXTURES_DIR / "expected.json"
    if repo_expected.is_file():
        merged = json.loads((fixtures_dir / "expected.json").read_text(encoding="utf-8"))
        source = json.loads(repo_expected.read_text(encoding="utf-8"))
        hand_written = {k: v for k, v in source.get("valid", {}).items() if k not in EXAMPLES}
        merged.setdefault("valid", {}).update(hand_written)
        if "invalid" in source:
            merged["invalid"] = source["invalid"]
        (fixtures_dir / "expected.json").write_text(
            json.dumps(merged, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    _copy_tree(GOLDEN_DIR, fixtures_dir / "lowered")
    if target == "svelte":
        shared = fixtures_dir / SHARED_GOLDEN[1]
        shared.write_bytes((fixtures_dir / "valid" / f"{SHARED_GOLDEN[0]}.json").read_bytes())
        golden_path = root / SVELTE_FILTERBAR_GOLDEN[1]
        golden_path.parent.mkdir(parents=True, exist_ok=True)
        if not _is_golden_wrapper(_read_json(golden_path)):  # a verified {bar, dataModel} wrapper is svelte's; keep it
            golden_path.write_text(json.dumps(filterbar_golden(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    source_md = schema_dir / "SOURCE.md"
    existing = source_md.read_text(encoding="utf-8") if source_md.is_file() else None
    source_md.write_text(merge_source_md(existing, _source_block(schema_dir, vendored)), encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry; returns 0 on success. Never runs git."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--target", required=True, choices=sorted(TARGETS))
    parser.add_argument("--path", required=True, help="the target checkout (never modified with git)")
    parser.add_argument("--subdir", help="directory inside the checkout (required for report-builder)")
    parser.add_argument(
        "--render-fixtures", action="store_true", help="also write the valid fixtures into this repository's tests"
    )
    args = parser.parse_args(argv)
    root = Path(args.path)
    if not root.is_dir():
        print(f"revendor: {root} is not a directory", file=sys.stderr)
        return 1
    if args.render_fixtures:
        render_fixtures(FIXTURES_DIR)
    revendor(args.target, root, args.subdir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
