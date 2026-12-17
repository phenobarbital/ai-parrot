"""Write the /sdd-done closeout hook context JSON (FEAT-1043; replaces the inline python3 heredoc)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

_REQUIRED = ("FEAT_ID", "SPEC_PATH", "BRANCH", "BASE_BRANCH", "WORKTREE_PATH")


def _text(path: str | None) -> str | None:
    """Return file contents if path is a readable file, else None."""
    if not path:
        return None
    p = Path(path)
    return p.read_text(encoding="utf-8") if p.is_file() else None


def _gate(raw: str | None) -> Any:
    """Parse JSON string, returning None on empty or parse error."""
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def build_context(env: Mapping[str, str]) -> dict[str, Any]:
    """Return the /sdd-done hook context: the keys of spec §2 Data Models, from the heredoc's env variables.

    Raises:
        KeyError: a required variable (FEAT_ID, SPEC_PATH, BRANCH, BASE_BRANCH, WORKTREE_PATH) is missing.
    """
    for key in _REQUIRED:
        if key not in env:
            raise KeyError(key)

    return {
        "feat_id": env["FEAT_ID"],
        "spec_path": env["SPEC_PATH"],
        "branch": env["BRANCH"],
        "base_branch": env["BASE_BRANCH"],
        "worktree": env["WORKTREE_PATH"],
        "pr_url": env["PR_URL"] or None,
        "merge_sha": env["MERGE_SHA"] or None,
        "test_report_md": _text(env.get("TEST_REPORT_MD")),
        "e2e_gate": _gate(env.get("GATE_JSON")),
        "abort_reason": env.get("HOOK_ABORT_REASON") or None,
        "dry_run": env.get("DRY_RUN") == "1",
    }


def main(argv: Sequence[str] | None = None) -> int:
    """``parrot sdd closeout context <out.json>``: write ``build_context(os.environ)``; 0, or 2 with ``ERROR:`` on a missing variable."""
    parser = argparse.ArgumentParser(prog="hook_context", description=__doc__)
    parser.add_argument("out", type=Path)
    args = parser.parse_args(argv)
    try:
        ctx = build_context(os.environ)
    except KeyError as exc:
        print(f"ERROR: missing environment variable {exc}", file=sys.stderr)
        return 2
    args.out.write_text(json.dumps(ctx), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
