"""Offline tests of the FEAT-964 coder-seat comparison harness."""

from __future__ import annotations

import ast
import functools
import re
import tempfile
from pathlib import Path

import pytest

from benchmarks.coder_seat_compare.score import _sandbox_argv, score_candidate
from benchmarks.coder_seat_compare.task import SOURCE_FILE, TARGET_FUNCTIONS, blank_functions, materialize

REPO_ROOT = Path(__file__).resolve().parents[2]


@functools.cache
def _scoring_sandbox_unavailable() -> str | None:
    """Return why this host cannot host the scoring sandbox, or None when it can.

    Only the environment prerequisites ``_sandbox_argv`` checks count (Linux, Bubblewrap,
    system CPython under /usr and its shared libraries, the pytest runtime). CI's
    ``actions/setup-python`` interpreter lives outside /usr, so scoring refuses there by
    design. A preflight that fails on a capable host is a real failure, never a skip.
    """
    with tempfile.TemporaryDirectory(prefix="coder-seat-probe-") as tmp:
        directories = [Path(tmp) / name for name in ("inputs", "runtime", "results")]
        for directory in directories:
            directory.mkdir()
        try:
            _sandbox_argv(*directories)
        except RuntimeError as exc:
            return str(exc)
    return None


@pytest.fixture
def scoring_sandbox() -> None:
    """Skip a test that needs real Bubblewrap containment on a host that cannot provide it."""
    reason = _scoring_sandbox_unavailable()
    if reason is not None:
        pytest.skip(f"scoring sandbox unavailable on this host: {reason}")


def test_blank_functions_keeps_signature_and_docstring():
    source = (REPO_ROOT / SOURCE_FILE).read_text(encoding="utf-8")
    blanked = blank_functions(source, TARGET_FUNCTIONS)
    compile(blanked, "<blanked>", "exec")

    original_tree = ast.parse(source)
    blanked_tree = ast.parse(blanked)
    original = {node.name: node for node in original_tree.body if isinstance(node, ast.FunctionDef)}
    replacement = {node.name: node for node in blanked_tree.body if isinstance(node, ast.FunctionDef)}
    for name in TARGET_FUNCTIONS:
        original_node = original[name]
        replacement_node = replacement[name]
        assert ast.dump(replacement_node.args, include_attributes=False) == ast.dump(
            original_node.args, include_attributes=False
        )
        assert ast.get_docstring(replacement_node) == ast.get_docstring(original_node)
        body = replacement_node.body[1:] if ast.get_docstring(replacement_node) is not None else replacement_node.body
        assert len(body) == 1
        assert isinstance(body[0], ast.Raise)
        assert isinstance(body[0].exc, ast.Name)
        assert body[0].exc.id == "NotImplementedError"

    def find_assignment(tree: ast.Module, table: str) -> ast.Assign | ast.AnnAssign:
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == table for target in node.targets
            ):
                return node
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == table:
                return node
        raise AssertionError(f"missing assignment for {table}")

    for table in (
        "_REGION_PREFIXES",
        "_VENDOR_NAMESPACES",
        "_PREFIXABLE_NAMESPACES",
        "REQUIRES_REGION_PREFIX",
        "PUBLIC_TO_BEDROCK",
    ):
        original_assignment = find_assignment(original_tree, table)
        replacement_assignment = find_assignment(blanked_tree, table)
        assert ast.dump(original_assignment, include_attributes=False) == ast.dump(
            replacement_assignment, include_attributes=False
        )

    with pytest.raises(ValueError):
        blank_functions(source, (*TARGET_FUNCTIONS, "missing"))


def test_materialize_refuses_workdir_inside_repo(tmp_path):
    with pytest.raises(ValueError):
        materialize(REPO_ROOT, REPO_ROOT / "benchmarks" / "coder_seat_compare" / "_tmp_ws")

    non_empty = tmp_path / "non-empty"
    non_empty.mkdir()
    (non_empty / "existing.txt").write_text("occupied", encoding="utf-8")
    with pytest.raises(ValueError):
        materialize(REPO_ROOT, non_empty)

    workspace = tmp_path / "workspace"
    digest = materialize(REPO_ROOT, workspace)
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert {path.name for path in workspace.iterdir()} == {
        "models.py",
        "test_bedrock_models.py",
        "conftest.py",
        "TASK.md",
    }


@pytest.mark.usefixtures("scoring_sandbox")
def test_reference_candidate_scores_full_pass(tmp_path):
    pristine = tmp_path / "pristine"
    materialize(REPO_ROOT, pristine)
    score = score_candidate("reference", REPO_ROOT / SOURCE_FILE, pristine)
    assert score.deterministic_pass and score.tests_total > 0


@pytest.mark.usefixtures("scoring_sandbox")
def test_blanked_candidate_fails_deterministic_checks(tmp_path):
    pristine = tmp_path / "pristine"
    materialize(REPO_ROOT, pristine)
    score = score_candidate("blank", pristine / "models.py", pristine)
    assert not score.deterministic_pass
    assert score.tests_total > 0 and score.tests_passed < score.tests_total
    assert score.changed_lines == 0


def test_packet_hides_provenance():
    from benchmarks.coder_seat_compare.judge import build_packet
    from benchmarks.coder_seat_compare.models import Score

    source = "\n\n".join(f"def {name}():\n    return True" for name in TARGET_FUNCTIONS)
    candidates = dict.fromkeys(("reference", "ergo", "codex", "agy"), source)
    scores = [
        Score(
            arm=arm,
            tests_passed=10,
            tests_total=10,
            lint_clean=True,
            changed_lines=index + 1,
            deterministic_pass=True,
        )
        for index, arm in enumerate(candidates)
    ]

    packet, label_map = build_packet(candidates, scores, seed=964)
    _, same_map = build_packet(candidates, scores, seed=964)
    for forbidden in ("reference", "ergo", "codex", "agy", "gpt-5.6", "gemini", "global.amazon", "/packages"):
        assert forbidden not in packet.lower()
    assert set(label_map) == {"A", "B", "C", "D"}
    assert set(label_map.values()) == set(candidates)
    assert label_map == same_map


@pytest.mark.asyncio
async def test_missing_usage_is_none_not_zero(tmp_path):
    import sys

    from benchmarks.coder_seat_compare.arms import run_cli_arm

    workdir = tmp_path / "codex"
    workdir.mkdir()
    run = await run_cli_arm("codex", [sys.executable, "-c", "pass"], workdir)
    assert run.launched and run.failure_reason is None
    assert run.input_tokens is None and run.output_tokens is None and run.cost_usd is None


@pytest.mark.usefixtures("scoring_sandbox")
def test_offline_run_makes_no_subprocess_for_model_arms(tmp_path, monkeypatch):
    import json
    import os

    from benchmarks.coder_seat_compare import __main__ as cli
    from benchmarks.coder_seat_compare import arms, judge

    async def unexpected_call(*args, **kwargs):
        raise AssertionError("offline mode called a model arm or judge")

    monkeypatch.delenv("WORKTREE_BASE_PATH", raising=False)
    monkeypatch.setattr(arms, "run_cli_arm", unexpected_call)
    monkeypatch.setattr(arms, "run_ergo_arm", unexpected_call)
    monkeypatch.setattr(judge, "judge", unexpected_call)

    assert cli.main(["--output-dir", str(tmp_path)]) == 0
    payload = json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))
    assert len(payload["runs"]) == 1 and payload["runs"][0]["arm"] == "reference"
    assert payload["scores"][0]["deterministic_pass"] is True
    assert payload["verdict"] is None
    assert "WORKTREE_BASE_PATH" not in os.environ


def test_judge_rejects_unknown_label():
    import json

    from benchmarks.coder_seat_compare.judge import _parse_verdict

    with pytest.raises(ValueError):
        _parse_verdict("not json", ("A", "B"))
    with pytest.raises(ValueError):
        _parse_verdict(json.dumps({"result": '{"ranking": ["A", "E"]}'}), ("A", "B"))
    with pytest.raises(ValueError):
        _parse_verdict(
            json.dumps({"result": '{"ranking": ["A", "B"], "notes": {"E": "unknown"}}'}),
            ("A", "B"),
        )

    result = _parse_verdict(
        json.dumps({"result": '```json\n{"ranking": ["B", "A"], "notes": {"A": "x"}}\n```'}),
        ("A", "B"),
    )
    assert result.ranking == ["B", "A"] and result.notes == {"A": "x"}


def test_codex_argv_shape(tmp_path):
    from benchmarks.coder_seat_compare.arms import CODEX_MODEL, codex_argv

    argv = codex_argv(tmp_path, "do it")
    assert argv[:2] == ["codex", "exec"] and "--skip-git-repo-check" in argv
    assert argv[argv.index("-m") + 1] == CODEX_MODEL and argv[-1] == "do it"


async def test_timeout_kills_descendants_holding_the_pipes(tmp_path, monkeypatch):
    import sys
    import time

    from benchmarks.coder_seat_compare import arms

    monkeypatch.setattr(arms, "ARM_TIMEOUT_S", 1.0)
    workdir = tmp_path / "codex"
    workdir.mkdir()
    script = (
        "import subprocess, sys, time\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
        "time.sleep(30)\n"
    )
    started = time.monotonic()
    run = await arms.run_cli_arm("codex", [sys.executable, "-c", script], workdir)
    assert time.monotonic() - started < 8
    assert run.failure_reason is not None and run.failure_reason.startswith("timed out")


@pytest.mark.usefixtures("scoring_sandbox")
def test_live_run_reports_an_arm_without_models_py(tmp_path, monkeypatch):
    import json

    from benchmarks.coder_seat_compare import __main__ as cli
    from benchmarks.coder_seat_compare import arms, judge
    from benchmarks.coder_seat_compare.__main__ import main
    from benchmarks.coder_seat_compare.models import ArmRun

    async def fake_cli(arm, argv, workdir):
        if arm == "codex":
            (workdir / "models.py").unlink()
        return ArmRun(arm=arm, launched=True)

    async def fake_ergo(workdir, prompt):
        return ArmRun(arm="ergo", launched=True)

    async def fake_judge(packet):
        raise ValueError("offline test")

    monkeypatch.setenv("WORKTREE_BASE_PATH", "restored-after-test")
    monkeypatch.setattr(arms, "run_cli_arm", fake_cli)
    monkeypatch.setattr(arms, "run_ergo_arm", fake_ergo)
    monkeypatch.setattr(judge, "judge", fake_judge)
    monkeypatch.setattr(cli, "_preflight", lambda: None)
    monkeypatch.chdir(tmp_path)

    assert main(["--live", "--output-dir", "out"]) == 0
    report = json.loads((tmp_path / "out" / "results.json").read_text(encoding="utf-8"))
    scores = {score["arm"]: score for score in report["scores"]}
    assert set(scores) == {"reference", "ergo", "codex", "agy"}
    assert not scores["codex"]["deterministic_pass"]
    assert any("codex arm left no readable models.py" in limit for limit in report["limits"])


def test_preflight_refuses_a_foreign_parrot(tmp_path, monkeypatch):
    from benchmarks.coder_seat_compare import __main__ as cli

    monkeypatch.setattr(cli, "_REPO_ROOT", tmp_path)
    with pytest.raises(RuntimeError, match="is imported from"):
        cli._preflight()


async def test_ergo_arm_uses_the_coder_prompt_and_keeps_usage(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from typing import get_args

    from parrot import conf
    from parrot.flows.dev_loop import dispatchers
    from parrot.flows.dev_loop.session_state import NodeId

    from benchmarks.coder_seat_compare import arms

    seen = {}

    class FakeDispatcher:
        def __init__(self, **kwargs):
            pass

        async def dispatch(self, *, profile, session_host, node_id, **kwargs):
            seen["subagent"] = profile.subagent
            seen["node_id"] = node_id
            session_host.on_attempt_telemetry(
                SimpleNamespace(
                    turns=3, provider_input_tokens=100, provider_output_tokens=20, turns_with_unknown_usage=0
                )
            )

    monkeypatch.setattr(conf, "WORKTREE_BASE_PATH", str(tmp_path))
    monkeypatch.setattr(dispatchers, "NovaCodeDispatcher", FakeDispatcher)
    run = await arms.run_ergo_arm(tmp_path / "ergo", "do it")
    assert seen["subagent"] == "sdd-coder"
    assert seen["node_id"].split(".", 1)[0] in get_args(NodeId)
    assert (run.turns, run.input_tokens, run.output_tokens) == (3, 100, 20)


def test_live_setup_leaves_asyncio_subprocesses_working():
    """A fresh interpreter: parrot's import installs uvloop, which must happen before the loop starts."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    paths = [root, root / "packages/ai-parrot/src", root / "packages/ai-parrot-client-amazon/src"]
    code = """
import asyncio, importlib, sys
from benchmarks.coder_seat_compare import __main__ as cli

async def fake_amain(args, work_root):
    importlib.import_module("parrot.conf")
    process = await asyncio.create_subprocess_exec(sys.executable, "-c", "pass")
    print("SPAWNED", await process.wait(), flush=True)
    raise RuntimeError("stop before the report")

cli._amain = fake_amain
cli.main(["--live"])
"""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, paths)), "AWS_NOVA_API_KEY": "fake-key"}
    done = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True, timeout=120)
    assert "SPAWNED 0" in done.stdout, done.stderr[-2000:]


def test_terminal_result_usage_is_not_added_to_the_steps():
    import json

    from benchmarks.coder_seat_compare.arms import _parse_usage

    events = [
        {"event": "step_update", "step_update": {"usage": {"input_tokens": 30, "output_tokens": 3}}},
        {"event": "step_update", "step_update": {"usage": {"input_tokens": 10, "output_tokens": 4}}},
        {"event": "result", "result": {"num_turns": 1, "usage": {"input_tokens": 40, "output_tokens": 7}}},
    ]
    stdout = "\n".join(json.dumps(event) for event in events).encode()
    assert _parse_usage(stdout) == (40, 7, 1)


@pytest.mark.usefixtures("scoring_sandbox")
def test_scoring_contains_host_access(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A real candidate cannot reach host secrets, files, imports or loopback sockets."""
    import socket

    secret = tmp_path / "host-secret.env"
    secret.write_text("HOST_ONLY_SECRET=canary", encoding="utf-8")
    monkeypatch.setenv("HOST_ONLY_SECRET", "canary")
    monkeypatch.setenv("PYTHONPATH", str(REPO_ROOT / "packages/ai-parrot/src"))
    monkeypatch.setenv("PYTEST_ADDOPTS", "--deliberately-invalid-host-option")
    pristine = tmp_path / "pristine"
    materialize(REPO_ROOT, pristine)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        checks = f"""
import importlib
import os
import pathlib
import socket
assert 'HOST_ONLY_SECRET' not in os.environ
assert 'PYTEST_ADDOPTS' not in os.environ
assert 'PYTHONPATH' not in os.environ
for target in ({str(secret)!r}, {str(REPO_ROOT)!r}, '/proc/1/root' + {str(secret)!r}):
    assert not pathlib.Path(target).exists(), target
try:
    pathlib.Path({str(secret)!r}).write_text('changed')
except OSError:
    pass
else:
    raise AssertionError('host write succeeded')
try:
    pathlib.Path('/work/models.py').write_text('changed')
except OSError:
    pass
else:
    raise AssertionError('input write succeeded')
try:
    importlib.import_module('parrot.conf')
except ModuleNotFoundError:
    pass
else:
    raise AssertionError('real project configuration loaded')
with socket.socket() as probe:
    probe.settimeout(0.5)
    assert probe.connect_ex(('127.0.0.1', {port})) != 0
"""
        candidate = tmp_path / "candidate.py"
        candidate.write_text((REPO_ROOT / SOURCE_FILE).read_text() + checks, encoding="utf-8")
        result = score_candidate("containment", candidate, pristine)
    assert result.deterministic_pass and result.tests_total > 0
    assert secret.read_text() == "HOST_ONLY_SECRET=canary"


@pytest.mark.parametrize("binary", [None, "/usr/bin/false"])
def test_scoring_refuses_unavailable_sandbox(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, binary: str | None
) -> None:
    """Neither absent nor failing Bubblewrap can execute a candidate on the host."""
    from benchmarks.coder_seat_compare import score

    marker = tmp_path / "must-not-execute"
    pristine = tmp_path / "pristine"
    materialize(REPO_ROOT, pristine)
    candidate = tmp_path / "candidate.py"
    candidate.write_text(f"from pathlib import Path; Path({str(marker)!r}).touch()")
    original_which = score.shutil.which
    monkeypatch.setattr(score.shutil, "which", lambda name: binary if name == "bwrap" else original_which(name))
    with pytest.raises(RuntimeError, match="requires Linux|requires system CPython|preflight failed"):
        score_candidate("refused", candidate, pristine)
    assert not marker.exists()


@pytest.mark.usefixtures("scoring_sandbox")
def test_scoring_timeout_cannot_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A timeout cannot use a partial or forged passing result."""
    from benchmarks.coder_seat_compare import score

    pristine = tmp_path / "pristine"
    materialize(REPO_ROOT, pristine)
    candidate = tmp_path / "candidate.py"
    candidate.write_text("import time; time.sleep(30)")
    monkeypatch.setattr(score, "_PYTEST_TIMEOUT_S", 0.5)
    result = score_candidate("timeout", candidate, pristine)
    assert not result.deterministic_pass and result.tests_total == 0


@pytest.mark.usefixtures("scoring_sandbox")
def test_sandbox_timeout_kills_detached_descendants(tmp_path: Path) -> None:
    """A setsid child in the scoring namespace stops when its sandbox times out."""
    import subprocess
    import time

    from benchmarks.coder_seat_compare.score import _run_sandbox, _sandbox_argv

    work, runtime, results = (tmp_path / name for name in ("inputs", "runtime", "results"))
    for directory in (work, runtime, results):
        directory.mkdir()
    code = """
import os, time
if os.fork() == 0:
    os.setsid()
    while True:
        with open('/results/heartbeat', 'a') as stream:
            stream.write('x')
        time.sleep(0.01)
else:
    time.sleep(30)
"""
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        _run_sandbox([*_sandbox_argv(work, runtime, results), code], 0.5)
    assert time.monotonic() - started < 5
    heartbeat = results / "heartbeat"
    assert heartbeat.stat().st_size > 0
    time.sleep(0.1)
    count = heartbeat.stat().st_size
    time.sleep(0.2)
    assert heartbeat.stat().st_size == count


def test_junit_reader_rejects_symlinks_and_fifos(tmp_path: Path) -> None:
    """Candidate results cannot redirect the host parser or block it on a FIFO."""
    import os

    from benchmarks.coder_seat_compare.score import _junit_counts

    host = tmp_path / "host.xml"
    host.write_text('<testsuite tests="1"/>')
    link = tmp_path / "junit.xml"
    link.symlink_to(host)
    assert _junit_counts(link) is None
    fifo = tmp_path / "pipe.xml"
    os.mkfifo(fifo)
    assert _junit_counts(fifo) is None
    assert _junit_counts(host) == (1, 0, 0, 0)


@pytest.mark.usefixtures("scoring_sandbox")
def test_nonzero_pytest_cannot_pass_with_green_junit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A test process that exits abnormally cannot pass from report counts alone."""
    from benchmarks.coder_seat_compare import score

    pristine = tmp_path / "pristine"
    materialize(REPO_ROOT, pristine)
    real_run = score._run_sandbox

    def fail_after_tests(argv: list[str], timeout: float, *, diagnostic: bool = False) -> int:
        code = real_run(argv, timeout, diagnostic=diagnostic)
        return 2 if "pytest.main" in argv[-1] else code

    monkeypatch.setattr(score, "_run_sandbox", fail_after_tests)
    result = score_candidate("abnormal-exit", REPO_ROOT / SOURCE_FILE, pristine)
    assert result.tests_total > 0 and result.tests_passed == result.tests_total
    assert not result.deterministic_pass
