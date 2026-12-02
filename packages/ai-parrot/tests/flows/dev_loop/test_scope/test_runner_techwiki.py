"""Documentation commands must survive graph admission, selection and execution."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from parrot.flows.dev_loop.test_scope.contract import (
    contract_from_index_header,
    contract_to_header,
    parse_spec_contract,
)
from parrot.flows.dev_loop.test_scope.datatypes import RunReport
from parrot.flows.dev_loop.test_scope.runners.registry import load_registry
from parrot.flows.dev_loop.test_scope.runners.techwiki import ADAPTER
from parrot.flows.dev_loop.test_scope.select import plan_tests
from parrot.flows.dev_loop.test_scope.verdict import build_verdict
from parrot.sdd.scripts.techwiki_check import main as check_docs


def _report(stdout: str, *, exit_code: int = 0, timed_out: bool = False) -> RunReport:
    """Normalize captured documentation output with realistic process metadata."""
    return ADAPTER.parse_report(
        report_path=None,
        exit_code=exit_code,
        stdout=stdout,
        stderr="",
        duration_s=0.1,
        timed_out=timed_out,
        suite="spec.md",
    )


def _payload(status: str, policy: str = "required") -> str:
    """Return the JSON shape emitted by the existing advisory CLI."""
    return json.dumps(dict(policy=policy, status=status, present=[], missing=[], empty=[], reason_codes=[]))


@pytest.mark.parametrize("spec_option", [["--spec", "sdd/specs/demo.spec.md"], ["--spec=sdd/specs/demo.spec.md"]])
def test_registry_resolves_scoped_documentation_command(tmp_path: Path, spec_option: list[str]) -> None:
    """Launcher normalization and both option forms preserve the declared spec."""
    registry = load_registry(tmp_path)
    raw = ["uv", "run", "--no-sync", "parrot", "sdd", "techwiki", "check", *spec_option, "--root", "."]
    adapter = registry.adapter_for_argv(raw)
    assert adapter is not None and adapter.kind == "parrot-techwiki"
    argv = registry.normalize(raw)
    assert adapter.operands(argv) == ["sdd/specs/demo.spec.md"]
    assert not adapter.is_broad(argv, worktree=tmp_path)
    assert registry.tiers_for(adapter.kind) == frozenset({"task", "merge", "feature"})
    assert registry.adapter_for_argv(["parrot", "sdd", "techwiki", "bundle"]) is None
    assert adapter.operands(["parrot", "e2e", "run"]) is None


@pytest.mark.parametrize(
    "options",
    [
        [],
        ["--spec"],
        ["--spec="],
        ["--spec", "--root", "."],
        ["--spec", "one.md", "--spec", "two.md"],
        ["--spec", "one.md", "--unknown"],
        ["--spec", "one.md", "--root", "other-checkout"],
    ],
)
def test_invalid_or_different_root_commands_are_not_rewritten(tmp_path: Path, options: list[str]) -> None:
    """Reject commands the planner cannot faithfully rebuild rather than drop their arguments."""
    command = ["parrot", "sdd", "techwiki", "check", *options]
    assert ADAPTER.is_broad(command, worktree=tmp_path)
    plan = plan_tests(worktree=tmp_path, changed_files=[], tier="task", declared=[command])
    assert not plan.invocations
    assert any("over-broad" in note for note in plan.notes)


def test_two_specs_with_same_filename_get_separate_checks(tmp_path: Path) -> None:
    """A task with two specs must not accidentally validate only the first one."""
    specs = ["sdd/specs/one/demo.md", "sdd/specs/two/demo.md"]
    commands = [["parrot", "sdd", "techwiki", "check", "--spec", spec, "--root", str(tmp_path)] for spec in specs]
    plan = plan_tests(worktree=tmp_path, changed_files=[], tier="task", declared=commands)
    assert len(plan.invocations) == 2
    for spec, invocation in zip(specs, plan.invocations, strict=True):
        assert invocation.runner == "parrot-techwiki"
        assert invocation.targets[0].path == spec
        assert invocation.argv == ("parrot", "sdd", "techwiki", "check", "--spec", spec, "--root", ".", "--json")


def test_schema_two_techwiki_contract_roundtrip(tmp_path: Path) -> None:
    """Spec runner blocks are accepted both with and without a loaded registry."""
    spec = "### Validation Contract\nrunners:\n- kind: parrot-techwiki\n  tests:\n  - sdd/specs/demo.md\n"
    contract = parse_spec_contract(spec)
    registered = parse_spec_contract(spec, registry=load_registry(tmp_path))
    assert contract is not None and registered == contract
    assert contract.runners[0].targets == ("sdd/specs/demo.md",)
    assert contract_from_index_header({"test_contract": contract_to_header(contract)}) == contract


@pytest.mark.parametrize("state", ["ok", "warning", "skipped"])
def test_advisory_results_keep_existing_cli_semantics(state: str) -> None:
    """Documentation warnings stay advisory and explicit policy skips remain distinguishable."""
    report = _report(_payload(state, "none" if state == "skipped" else "required"))
    assert report.status == "ok"
    assert report.skipped == int(state == "skipped")
    assert report.passed == int(state != "skipped")
    assert build_verdict(reports=[report], tier="task").status == "passed"


@pytest.mark.parametrize("stdout", ["", "not json", "[]", "{}", '{"status":"ok"}', _payload("unknown")])
def test_missing_or_malformed_json_never_becomes_green(stdout: str) -> None:
    """A zero process exit without valid JSON cannot fabricate successful evidence."""
    report = _report(stdout)
    assert report.status == "no_report"
    assert report.errors == 1
    assert build_verdict(reports=[report], tier="task").status == "failed"


def test_invalid_failed_and_timed_out_checks_fail_validation() -> None:
    """Both JSON invalidity and process failures override an otherwise successful check."""
    for report in (_report(_payload("invalid")), _report(_payload("ok"), exit_code=2)):
        assert build_verdict(reports=[report], tier="task").status == "failed"
    timed_out = _report(_payload("ok"), exit_code=124, timed_out=True)
    assert build_verdict(reports=[timed_out], tier="task").status == "timed_out"


def test_selected_command_executes_real_docs_checker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Run the selected arguments through the real CLI with a missing then present page."""
    monkeypatch.chdir(tmp_path)
    spec = tmp_path / "demo.spec.md"
    spec.write_text("---\ndocs:\n  policy: required\n  pages: [wiki/demo.md]\n---\n# Demo\n")
    command = ["parrot", "sdd", "techwiki", "check", "--spec", spec.name, "--root", "."]
    plan = plan_tests(worktree=tmp_path, changed_files=[], tier="task", declared=[command])
    (invocation,) = plan.invocations
    assert check_docs(invocation.argv[4:]) == 0
    missing = capsys.readouterr().out
    assert json.loads(missing)["status"] == "warning"
    assert _report(missing).passed == 1
    (tmp_path / "wiki").mkdir()
    (tmp_path / "wiki/demo.md").write_text("# Demo\n\nDocumented behavior.\n")
    assert check_docs(invocation.argv[4:]) == 0
    present = capsys.readouterr().out
    assert json.loads(present)["status"] == "ok"
    assert _report(present).passed == 1


def test_adapter_imports_without_parrot_or_third_party_packages() -> None:
    """The vendorable kernel must not acquire the CLI's yaml/parrot dependencies."""
    import parrot.flows.dev_loop.test_scope.runners.techwiki as module

    dev_loop = Path(module.__file__).resolve().parents[2]
    code = (
        f"import sys; sys.path.insert(0, {str(dev_loop)!r}); "
        "from test_scope.runners.registry import RunnerRegistry; "
        "assert RunnerRegistry({}, {}).adapter_for_kind('parrot-techwiki').kind == 'parrot-techwiki'; "
        "assert 'parrot' not in sys.modules; assert 'yaml' not in sys.modules; assert 'pydantic' not in sys.modules"
    )
    result = subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
