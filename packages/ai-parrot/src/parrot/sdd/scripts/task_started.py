"""Record a best-effort ``task.started`` event in the shared SDD ledger (FEAT-1043; replaces the /sdd-start heredoc)."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path


def main(argv: Sequence[str] | None = None) -> int:
    """``parrot sdd task started <TASK-ID> <feature-slug>``: best-effort task.started ledger event; always 0."""
    parser = argparse.ArgumentParser(prog="task_started", description=__doc__)
    parser.add_argument("task_id")
    parser.add_argument("feature_slug")
    args = parser.parse_args(argv)
    try:
        from parrot.knowledge.wiki.ledger.events import LedgerEvent
        from parrot.knowledge.wiki.ledger.log import LedgerLog
        from parrot.knowledge.wiki.project import find_shared_root

        shared_root = find_shared_root(Path.cwd()) or Path.cwd()
        ledger_dir = shared_root / ".parrot" / "ledger"
        ledger_dir.mkdir(parents=True, exist_ok=True)
        event = LedgerEvent(
            kind="task.started",
            subject=f"task:{args.task_id}",
            actor="agent:sdd-start",
            payload={"feature": args.feature_slug},
        )
        LedgerLog(str(ledger_dir / "events.jsonl")).append(event)
    except Exception as exc:  # noqa: BLE001 — ledger emission never blocks /sdd-start
        print(f"⚠️  task.started ledger emission skipped: {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
