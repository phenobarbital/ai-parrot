"""CLI shim for ``parrot sdd jira``: prepare, dispatch or reconcile automatic Jira publication."""

from __future__ import annotations

from typing import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    """Run one ``parrot.sdd.jira_auto`` command in the publishing checkout.

    Args:
        argv: Optional command-line arguments, starting with the command name.

    Returns:
        The process exit code.
    """
    from parrot.sdd.jira_auto import main as jira_main

    return jira_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
