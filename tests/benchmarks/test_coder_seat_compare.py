"""Offline tests of the FEAT-964 coder-seat comparison harness."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from benchmarks.coder_seat_compare.score import score_candidate
from benchmarks.coder_seat_compare.task import SOURCE_FILE, TARGET_FUNCTIONS, blank_functions, materialize

REPO_ROOT = Path(__file__).resolve().parents[2]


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


def test_reference_candidate_scores_full_pass(tmp_path):
    pristine = tmp_path / "pristine"
    materialize(REPO_ROOT, pristine)
    score = score_candidate("reference", REPO_ROOT / SOURCE_FILE, pristine)
    assert score.deterministic_pass and score.tests_total > 0


def test_blanked_candidate_fails_deterministic_checks(tmp_path):
    pristine = tmp_path / "pristine"
    materialize(REPO_ROOT, pristine)
    score = score_candidate("blank", pristine / "models.py", pristine)
    assert not score.deterministic_pass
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


def test_scoring_hides_later_environment_from_the_candidate(tmp_path, monkeypatch):
    import subprocess
    from pathlib import Path

    from benchmarks.coder_seat_compare import score

    seen = []

    def fake_run(argv, **kwargs):
        seen.append((argv, kwargs.get("env")))
        return subprocess.CompletedProcess(argv, 0, "", "")

    for name in ("models.py", "test_bedrock_models.py", "conftest.py"):
        (Path(tmp_path) / name).write_text("", encoding="utf-8")
    monkeypatch.setenv("LOADED_AFTER_IMPORT_SECRET", "x")
    monkeypatch.setattr(score.subprocess, "run", fake_run)
    score.score_candidate("ergo", tmp_path / "models.py", tmp_path)
    env = next(env for argv, env in seen if "pytest" in argv)
    assert env is not None and "LOADED_AFTER_IMPORT_SECRET" not in env
