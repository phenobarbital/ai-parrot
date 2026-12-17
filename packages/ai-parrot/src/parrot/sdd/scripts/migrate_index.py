"""One-shot migration: monolithic ``sdd/tasks/.index.json`` → per-spec index files.

The script reads the legacy monolith, groups tasks by their ``feature`` slug
(NOT ``feature_id`` — multiple specs share a numeric ID in the wild, so the
slug is the disambiguator), and writes one JSON file per feature into
``sdd/tasks/index/<feature>.json``. Tasks without a resolvable feature go to
``_orphans.json`` with a stderr warning per orphan.

The script is **idempotent** — re-running on the same input produces
byte-equivalent output. It NEVER modifies or deletes the source monolith;
removing the source is a separate, explicit step performed by a human after
verifying the migration.

Usage:
    python -m scripts.sdd.migrate_index [--source PATH] [--dest DIR] [--root DIR] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from parrot.knowledge.wiki.ledger.sdd_meta import read_declared_base_branch
from parrot.sdd.config import (
    SddConfig,
    SddConfigError,
    default_sdd_config,
    find_repo_root,
    load_sdd_config,
)


def _completed_at_of_group(tasks: list[dict[str, Any]]) -> str | None:
    """Return the maximum ``completed_at`` across a group, or ``None``.

    A group is considered complete only when *every* task in it has
    ``status == "done"``. Reading the timestamp from the task entries
    themselves (instead of ``datetime.now()``) keeps the script
    byte-stable across reruns.
    """
    if not tasks or not all(t.get("status") == "done" for t in tasks):
        return None
    stamps = [t.get("completed_at") for t in tasks if t.get("completed_at")]
    return max(stamps) if stamps else None


def _build_meta_registry(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Build a slug → header-metadata map from the monolith.

    Combines the current top-level feature with the ``previous_features``
    registry so every historic feature has a metadata source for its
    per-spec index header.
    """
    meta: dict[str, dict[str, Any]] = {}

    current_slug = raw.get("feature")
    if current_slug:
        meta[current_slug] = {
            "feature": current_slug,
            "feature_id": raw.get("feature_id"),
            "spec": raw.get("spec"),
            "created_at": raw.get("created_at"),
        }

    for prev in raw.get("previous_features", []) or []:
        slug = prev.get("feature")
        if slug and slug not in meta:
            meta[slug] = {
                "feature": slug,
                "feature_id": prev.get("feature_id"),
                "spec": prev.get("spec"),
                "created_at": prev.get("created_at"),
            }

    return meta


def _resolve_spec(root: Path | None, slug: str, declared: str | None) -> str | None:
    """Return the header ``spec`` for feature ``slug``.

    ``declared`` (monolith registry or first task) wins when non-empty. With ``root is None``
    return ``declared`` (or ``None``) without touching the filesystem. Otherwise return
    ``sdd/specs/<slug>.spec.md`` when that file exists, else the single ``sdd/specs/`` file
    whose name matches ``^[A-Z][A-Z0-9]+-[0-9]+-<re.escape(slug)>\\.spec\\.md$``, as a
    repo-relative POSIX path. Several matches: print
    ``WARN: <slug>: several specs match (<sorted names>); spec left null`` on stderr and
    return ``None``. No match: return ``None``.
    """
    if declared:
        return declared
    if root is None:
        return None
    specs = root / "sdd" / "specs"
    exact = specs / f"{slug}.spec.md"
    if exact.is_file():
        return exact.relative_to(root).as_posix()
    if not specs.is_dir():
        return None
    pattern = re.compile(rf"[A-Z][A-Z0-9]+-[0-9]+-{re.escape(slug)}\.spec\.md")
    names = sorted(p.name for p in specs.iterdir() if p.is_file() and pattern.fullmatch(p.name))
    if len(names) == 1:
        return (specs / names[0]).relative_to(root).as_posix()
    if names:
        print(
            f"WARN: {slug}: several specs match ({', '.join(names)}); spec left null",
            file=sys.stderr,
        )
    return None


def _resolve_base_branch(root: Path | None, spec: str | None, config: SddConfig) -> str:
    """Return the base branch the spec frontmatter declares, else ``config.base_branch``.

    Uses ``read_declared_base_branch(root / spec)`` when both ``root`` and ``spec`` are set;
    that call never raises, so a missing, unreadable or frontmatter-less spec falls back to
    the configuration.
    """
    if root is not None and spec:
        declared = read_declared_base_branch(root / spec)
        if declared:
            return declared
    return config.base_branch


def migrate(source: Path, dest: Path, dry_run: bool = False, *, root: Path | None = None) -> int:
    """Split the monolithic ``source`` index into per-spec files under ``dest``.

    Args:
        source: Path to the legacy ``sdd/tasks/.index.json``.
        dest: Directory where per-spec ``<feature>.json`` files are written
            (created if missing).
        dry_run: Write nothing. Print one line per planned file on stdout:
            ``PLAN <file>: feature_id=<id|null> base_branch=<branch> spec=<path|null> tasks=<n>``.
            Orphan warnings are still emitted on stderr.
        root: Repository root holding ``sdd/config.json`` and ``sdd/specs/``. ``None`` means
            ``find_repo_root(source.resolve().parent)``. When that is ``None`` too, no spec
            lookup happens and ``default_sdd_config()`` supplies the base, never the current
            directory's repository.

    Returns:
        Process exit code: ``0`` on success.

    Raises:
        SddConfigError: ``sdd/config.json`` exists but is invalid. Raised before any file is written.
    """
    raw = json.loads(source.read_text(encoding="utf-8"))
    feat_meta = _build_meta_registry(raw)
    if root is None:
        root = find_repo_root(source.resolve().parent)
    # Never load_sdd_config(None): it would read the current directory's repository.
    config = load_sdd_config(root) if root is not None else default_sdd_config()

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    orphans: list[dict[str, Any]] = []
    for task in raw.get("tasks", []) or []:
        slug = task.get("feature")
        if not slug:
            orphans.append(task)
            continue
        grouped[slug].append(task)

    if not dry_run:
        dest.mkdir(parents=True, exist_ok=True)

    for slug in sorted(grouped):
        tasks = grouped[slug]
        meta = feat_meta.get(slug) or {
            "feature": slug,
            "feature_id": tasks[0].get("feature_id"),
            "spec": tasks[0].get("spec"),
            "created_at": None,
        }
        spec = _resolve_spec(root, slug, meta.get("spec"))
        index_doc = {
            "feature": meta["feature"],
            "feature_id": meta.get("feature_id"),
            "spec": spec,
            "type": "feature",
            "base_branch": _resolve_base_branch(root, spec, config),
            "created_at": meta.get("created_at"),
            "completed_at": _completed_at_of_group(tasks),
            "tasks": tasks,
        }
        if dry_run:
            print(
                f"PLAN {slug}.json: feature_id={meta.get('feature_id') or 'null'} "
                f"base_branch={index_doc['base_branch']} spec={spec or 'null'} tasks={len(tasks)}"
            )
        if not dry_run:
            (dest / f"{slug}.json").write_text(
                json.dumps(index_doc, indent=2, sort_keys=False) + "\n",
                encoding="utf-8",
            )

    if orphans:
        for o in orphans:
            print(
                f"WARN: TASK-{o.get('id', '?')} has no feature; routed to _orphans.json",
                file=sys.stderr,
            )
        orph_doc = {
            "feature": "_orphans",
            "feature_id": None,
            "spec": None,
            "type": "feature",
            "base_branch": config.base_branch,
            "created_at": None,
            "completed_at": None,
            "tasks": orphans,
        }
        if dry_run:
            print(
                f"PLAN _orphans.json: feature_id=null base_branch={config.base_branch} spec=null tasks={len(orphans)}"
            )
        if not dry_run:
            (dest / "_orphans.json").write_text(
                json.dumps(orph_doc, indent=2, sort_keys=False) + "\n",
                encoding="utf-8",
            )

    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Adds ``--root PATH`` (default: discovered from ``--source``).

    Prints ``ERROR: <message>`` on stderr and returns ``2`` on ``SddConfigError``.
    """
    parser = argparse.ArgumentParser(
        description="Migrate monolithic SDD index to per-spec index files.",
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=Path("sdd/tasks/.index.json"),
        help="Path to the legacy monolithic index (default: sdd/tasks/.index.json)",
    )
    parser.add_argument(
        "--dest",
        type=Path,
        default=Path("sdd/tasks/index"),
        help="Destination directory for per-spec index files (default: sdd/tasks/index)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Plan only — do not write files (orphan warnings still emitted).",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Repository root holding sdd/config.json and sdd/specs/ (default: discovered from --source).",
    )
    args = parser.parse_args(argv)
    try:
        return migrate(args.source, args.dest, args.dry_run, root=args.root)
    except SddConfigError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
