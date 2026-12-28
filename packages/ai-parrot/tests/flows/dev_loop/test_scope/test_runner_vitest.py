"""Tests for the FEAT-709 Vitest runner adapter."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from parrot.flows.dev_loop.test_scope.datatypes import Invocation, TestTarget
from parrot.flows.dev_loop.test_scope.policy import ScopePolicy
from parrot.flows.dev_loop.test_scope.runners.vitest import ADAPTER

FIXTURES = Path(__file__).parent / "fixtures"


def test_vitest_invocation_uses_spec_argv_and_configured_cwd(tmp_path: Path) -> None:
    """The adapter runs the worktree-local binary with stable, de-duplicated paths."""
    targets = (
        TestTarget("src/z.test.ts", "admin-ui", "declared", runner="vitest"),
        TestTarget("src/a.test.ts", "admin-ui", "mirror", runner="vitest"),
        TestTarget("src/a.test.ts", "admin-ui", "declared", runner="vitest"),
    )

    invocation = ADAPTER.invocation(
        targets,
        distribution="admin-ui",
        worktree=tmp_path,
        settings={"cwd": "packages/ui"},
        policy=ScopePolicy(),
        report_path="/tmp/vitest.xml",
    )

    assert invocation.argv == (
        str(tmp_path / "packages/ui/node_modules/.bin/vitest"),
        "run",
        "--reporter=junit",
        "--outputFile=/tmp/vitest.xml",
        "src/a.test.ts",
        "src/z.test.ts",
    )
    assert invocation.cwd == "packages/ui"
    assert invocation.targets == targets
    assert invocation.runner == "vitest"


def _scoped_invocation(worktree: Path) -> Invocation:
    """Build a one-file invocation for the ``packages/ui`` cwd of ``worktree``."""
    return ADAPTER.invocation(
        (TestTarget("src/a.test.ts", "admin-ui", "declared", runner="vitest"),),
        distribution="admin-ui",
        worktree=worktree,
        settings={"cwd": "packages/ui"},
        policy=ScopePolicy(),
        report_path=str(worktree / "vitest.xml"),
    )


def _fake_vitest(path: Path, marker: Path) -> None:
    """Write an executable that records that it ran."""
    path.parent.mkdir(parents=True)
    path.write_text(f'#!/bin/sh\ntouch "{marker}"\n')
    path.chmod(0o755)


@pytest.mark.parametrize("linked", ["node_modules", "node_modules/.bin/vitest"])
def test_vitest_binary_linked_outside_worktree_is_never_run(tmp_path: Path, linked: str) -> None:
    """A link leading out of the worktree yields environment_error without running the target."""
    worktree = tmp_path / "worktree"
    outside = tmp_path / "outside"
    marker = tmp_path / "ran"
    _fake_vitest(outside / "node_modules/.bin/vitest", marker)
    link = worktree / "packages/ui" / linked
    link.parent.mkdir(parents=True)
    link.symlink_to(outside / linked)

    invocation = _scoped_invocation(worktree)
    result = subprocess.run(invocation.argv, capture_output=True, text=True, check=False)
    report = ADAPTER.parse_report(
        report_path=worktree / "vitest.xml",
        exit_code=result.returncode,
        stdout=result.stdout,
        stderr=result.stderr,
        duration_s=0.1,
        timed_out=False,
        suite="vitest:admin-ui",
    )

    assert not marker.exists()
    assert report.status == "environment_error"
    assert "outside the worktree" in report.diagnostic


def test_vitest_binary_linked_inside_worktree_is_run_directly(tmp_path: Path) -> None:
    """Package-manager links that stay inside the worktree are still executed."""
    target = tmp_path / "packages/ui/node_modules/vitest/vitest.mjs"
    _fake_vitest(target, tmp_path / "ran")
    executable = tmp_path / "packages/ui/node_modules/.bin/vitest"
    executable.parent.mkdir(parents=True)
    executable.symlink_to(target)

    assert _scoped_invocation(tmp_path).argv[0] == str(executable)


def test_vitest_broadness_uses_positional_operands() -> None:
    """Vitest and ``vitest run`` are broad only when no file operand exists."""
    assert ADAPTER.is_broad(["vitest"], worktree=None)
    assert ADAPTER.is_broad(["vitest", "run", "--reporter=junit"], worktree=None)
    assert not ADAPTER.is_broad(["vitest", "run", "src/form.test.ts"], worktree=None)
    assert ADAPTER.operands(["pytest", "test_form.py"]) is None


def test_vitest_mirror_targets_are_existing_files_relative_to_cwd(tmp_path: Path) -> None:
    """UI sources map only to existing sibling tests beneath the configured cwd."""
    cwd = tmp_path / "packages" / "ui"
    source_dir = cwd / "src" / "lib"
    source_dir.mkdir(parents=True)
    (source_dir / "form.test.ts").write_text("test")
    (source_dir / "panel.spec.ts").write_text("test")
    (source_dir / "widget.test.js").write_text("test")
    outside = tmp_path / "src"
    outside.mkdir()
    (outside / "ignored.test.ts").write_text("test")

    targets = ADAPTER.mirror_targets(
        [
            "packages/ui/src/lib/form.ts",
            "packages/ui/src/lib/panel.svelte",
            "packages/ui/src/lib/widget.svelte.ts",
            "packages/ui/src/lib/form.ts",
            "src/ignored.ts",
            "packages/ui/src/lib/readme.md",
        ],
        worktree=tmp_path,
        settings={"cwd": "packages/ui"},
    )

    assert targets == ["src/lib/form.test.ts", "src/lib/panel.spec.ts", "src/lib/widget.test.js"]


def test_vitest_junit_fixture_parses_nodes_and_failure_text() -> None:
    """The shared Vitest fixture yields three nodes and one detailed failure."""
    report = ADAPTER.parse_report(
        report_path=FIXTURES / "vitest-junit.xml",
        exit_code=1,
        stdout="",
        stderr="",
        duration_s=0.42,
        timed_out=False,
        suite="vitest:admin-ui",
    )

    assert report.tests == 3
    assert len(report.nodes) == 3
    assert report.failed == 1
    assert report.status == "failed"
    nodeid = "src/lib/form.test.ts::validates required"
    assert "expected true to be false" in report.failure_text[nodeid]


def test_vitest_report_without_file_attribute_maps_from_classname(tmp_path: Path) -> None:
    """Vitest's default junit output has only ``classname`` (the relative test path) and ``name``."""
    path = tmp_path / "vitest.xml"
    path.write_text(
        '<testsuites><testsuite name="src/a.test.ts" tests="4" failures="0" errors="0" skipped="0">'
        '<testcase classname="src/a.test.ts" name="Panel &gt; renders" time="0.1"/>'
        '<testcase classname="../other/a.test.ts" name="outside" time="0.1"/>'
        '<testcase classname="/abs/a.test.ts" name="absolute" time="0.1"/>'
        '<testcase classname="Panel" name="not a path" time="0.1"/>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    report = ADAPTER.parse_report(
        report_path=path,
        exit_code=0,
        stdout="",
        stderr="",
        duration_s=0.1,
        timed_out=False,
        suite="vitest:admin-ui",
    )

    assert report.nodes == (("src/a.test.ts::Panel > renders", "passed"),)
    assert report.unmapped == 3


def test_vitest_missing_report_is_red() -> None:
    """A missing report path cannot produce a green result."""
    report = ADAPTER.parse_report(
        report_path=None,
        exit_code=1,
        stdout="",
        stderr="failure",
        duration_s=0.1,
        timed_out=False,
        suite="vitest:admin-ui",
    )
    assert report.status == "no_report"
    assert report.tests == 0


def test_vitest_missing_executable_is_environment_error_with_bounded_diagnostic(tmp_path: Path) -> None:
    """Exit 127 plus launch evidence identifies unavailable worktree tooling."""
    report_path = tmp_path / "reports" / "vitest.xml"
    stderr = "\n".join([*(f"context {number}" for number in range(40)), "[Errno 2] No such file: vitest"])

    report = ADAPTER.parse_report(
        report_path=report_path,
        exit_code=127,
        stdout="",
        stderr=stderr,
        duration_s=0.1,
        timed_out=False,
        suite="vitest:admin-ui",
    )

    assert report.status == "environment_error"
    assert str(report_path) in report.diagnostic
    assert "No such file: vitest" in report.diagnostic
    assert len(report.diagnostic.splitlines()) <= 32


def test_vitest_timeout_precedes_environment_error(tmp_path: Path) -> None:
    """A timeout keeps its established status even when the process exits 127."""
    report = ADAPTER.parse_report(
        report_path=tmp_path / "missing.xml",
        exit_code=127,
        stdout="",
        stderr="[Errno 2] No such file: vitest",
        duration_s=120.0,
        timed_out=True,
        suite="vitest:admin-ui",
    )

    assert report.status == "timed_out"


def test_vitest_exit_127_without_launch_evidence_stays_no_report(tmp_path: Path) -> None:
    """An ordinary missing report is not promoted without failure-to-start evidence."""
    report = ADAPTER.parse_report(
        report_path=tmp_path / "missing.xml",
        exit_code=127,
        stdout="",
        stderr="",
        duration_s=0.1,
        timed_out=False,
        suite="vitest:admin-ui",
    )

    assert report.status == "no_report"


def test_vitest_settings_require_cwd_with_package_json(tmp_path: Path) -> None:
    """Settings validation requires a cwd containing a package manifest."""
    assert ADAPTER.validate_settings({}, worktree=tmp_path) == ["vitest: cwd is required"]
    assert ADAPTER.validate_settings({"cwd": "ui"}, worktree=tmp_path)
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "package.json").write_text("{}")
    assert ADAPTER.validate_settings({"cwd": "ui"}, worktree=tmp_path) == []


def test_vitest_distribution_defaults_to_admin_ui() -> None:
    """Distribution settings override the stable admin UI default."""
    assert ADAPTER.distribution_of("src/form.test.ts", settings={}) == "admin-ui"
    assert ADAPTER.distribution_of("src/form.test.ts", settings={"distribution": "web"}) == "web"


@pytest.mark.parametrize("cwd", ["/etc", "../outside", "ui/../../outside"])
def test_vitest_rejects_cwd_outside_worktree(tmp_path: Path, cwd: str) -> None:
    """mirror_targets and invocation refuse an escaping cwd; validate_settings reports it."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    settings = {"cwd": cwd}
    with pytest.raises(ValueError, match="must stay inside the worktree"):
        ADAPTER.mirror_targets(["ui/src/a.ts"], worktree=worktree, settings=settings)
    with pytest.raises(ValueError, match="must stay inside the worktree"):
        ADAPTER.invocation(
            (TestTarget("src/a.test.ts", "admin-ui", "declared", runner="vitest"),),
            distribution="admin-ui",
            worktree=worktree,
            settings=settings,
            policy=ScopePolicy(),
            report_path="/tmp/vitest.xml",
        )
    assert ADAPTER.validate_settings(settings, worktree=worktree) == ["vitest: cwd must stay inside the worktree"]


def test_vitest_rejects_symlinked_cwd_outside_worktree(tmp_path: Path) -> None:
    """A cwd that is a symlink pointing outside the worktree is refused too."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (tmp_path / "outside").mkdir()
    (worktree / "ui").symlink_to(tmp_path / "outside")
    with pytest.raises(ValueError, match="must stay inside the worktree"):
        ADAPTER.mirror_targets(["ui/src/a.ts"], worktree=worktree, settings={"cwd": "ui"})


@pytest.mark.parametrize("option", [["-t", "some name"], ["-t=some name"], ["--reporter=junit"]])
def test_vitest_option_values_are_not_file_operands(option: list[str]) -> None:
    """A name filter must not be mistaken for a test file and reordered into the file list."""
    assert ADAPTER.operands(["vitest", "run", "src/a.test.ts", *option]) == ["src/a.test.ts"]


def _fake_pnpm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> Path:
    """Put a local fake ``pnpm`` first on PATH; it logs its arguments to the returned calls file, then runs ``body``."""
    calls = tmp_path / "calls"
    pnpm = tmp_path / "bin/pnpm"
    pnpm.parent.mkdir(exist_ok=True)
    pnpm.write_text(f'#!/bin/sh\necho "$*" >> "{calls}"\n{body}')
    pnpm.chmod(0o755)
    monkeypatch.setenv("PATH", f"{pnpm.parent}:/usr/bin:/bin")
    return calls


def _provisioning_body(calls: Path) -> str:
    """Return a fake install body that creates a runner binary which records that it ran."""
    return (
        "mkdir -p node_modules/.bin\n"
        f"printf '#!/bin/sh\\necho ran >> \"{calls}\"\\n' > node_modules/.bin/vitest\n"
        "chmod +x node_modules/.bin/vitest\n"
    )


_INSTALL_CALL = "install --offline --frozen-lockfile --ignore-scripts"


@pytest.mark.parametrize("partial", [False, True], ids=["node_modules_absent", "node_modules_partial"])
def test_vitest_installs_from_the_local_store_when_node_modules_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, partial: bool
) -> None:
    """A worktree lacking the runner binary installs offline once, then runs the worktree binary.

    Covers both a fresh worktree (no ``node_modules``) and a partial install that has ``node_modules`` but no
    ``.bin/vitest``.
    """
    worktree = tmp_path / "worktree"
    cwd = worktree / "packages/ui"
    cwd.mkdir(parents=True)
    (cwd / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n")
    if partial:
        (cwd / "node_modules/.bin").mkdir(parents=True)
    calls = _fake_pnpm(tmp_path, monkeypatch, _provisioning_body(tmp_path / "calls"))

    result = subprocess.run(_scoped_invocation(worktree).argv, cwd=cwd, capture_output=True, text=True, check=False)

    assert result.returncode == 0, result.stderr
    assert calls.read_text().splitlines() == [_INSTALL_CALL, "ran"]


def test_vitest_present_binary_skips_provisioning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An installed runner runs directly: no pnpm install, and the original argv is used."""
    worktree = tmp_path / "worktree"
    cwd = worktree / "packages/ui"
    cwd.mkdir(parents=True)
    (cwd / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n")
    _fake_vitest(cwd / "node_modules/.bin/vitest", tmp_path / "ran")
    calls = _fake_pnpm(tmp_path, monkeypatch, "exit 99\n")

    invocation = _scoped_invocation(worktree)
    result = subprocess.run(invocation.argv, cwd=cwd, capture_output=True, text=True, check=False)

    assert invocation.argv[0] == str(cwd / "node_modules/.bin/vitest")
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "ran").exists()
    assert not calls.exists()


def test_vitest_silent_install_failure_is_environment_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed offline install with no output still yields a bounded environment_error diagnostic."""
    worktree = tmp_path / "worktree"
    cwd = worktree / "packages/ui"
    cwd.mkdir(parents=True)
    (cwd / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n")
    calls = _fake_pnpm(tmp_path, monkeypatch, "exit 1\n")

    result = subprocess.run(_scoped_invocation(worktree).argv, cwd=cwd, capture_output=True, text=True, check=False)
    report = ADAPTER.parse_report(
        report_path=worktree / "vitest.xml",
        exit_code=result.returncode,
        stdout=result.stdout,
        stderr=result.stderr,
        duration_s=0.1,
        timed_out=False,
        suite="vitest:admin-ui",
    )

    assert calls.read_text().splitlines() == [_INSTALL_CALL]
    assert report.status == "environment_error"
    assert "offline pnpm install failed" in report.diagnostic
    assert len(report.diagnostic.splitlines()) <= 32


def test_vitest_install_without_runner_binary_is_environment_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An install that succeeds but leaves no runner binary reports environment_error, not a test result."""
    worktree = tmp_path / "worktree"
    cwd = worktree / "packages/ui"
    cwd.mkdir(parents=True)
    (cwd / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n")
    calls = _fake_pnpm(tmp_path, monkeypatch, "exit 0\n")

    result = subprocess.run(_scoped_invocation(worktree).argv, cwd=cwd, capture_output=True, text=True, check=False)
    report = ADAPTER.parse_report(
        report_path=worktree / "vitest.xml",
        exit_code=result.returncode,
        stdout=result.stdout,
        stderr=result.stderr,
        duration_s=0.1,
        timed_out=False,
        suite="vitest:admin-ui",
    )

    assert result.returncode == 127
    assert calls.read_text().splitlines() == [_INSTALL_CALL]
    assert report.status == "environment_error"
    assert "missing or not executable" in report.diagnostic
