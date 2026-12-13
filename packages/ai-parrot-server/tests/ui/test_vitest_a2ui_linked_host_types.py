"""FEAT-972 M5 — the fixture's host descriptor type-checks against the generated types (AC15)."""

from ._vitest import run_vitest


def test_a2ui_linked_host_types_vitest() -> None:
    """host-types.test-d.ts compiles under vitest typecheck.

    ``--typecheck.ignoreSourceErrors``: the admin UI has unrelated, pre-existing type errors in other source
    files (e.g. ``Security.test.ts``); only errors inside the typecheck suite itself must fail this test.
    """
    run_vitest(
        "--typecheck.only",
        "--typecheck.ignoreSourceErrors",
        "src/lib/components/agents/canvas/a2ui/linked/host-types.test-d.ts",
    )
