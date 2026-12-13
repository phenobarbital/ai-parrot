"""FEAT-966 M10: offline tests of the Tier 2 verification script."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[5] / "scripts" / "sdd" / "verify_antigravity_coder_live.py"


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("verify_antigravity_coder_live", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def test_parser_defaults(script) -> None:
    """The default invocation covers both seats and writes to the log artifacts directory."""
    args = script.build_parser().parse_args([])
    assert args.backend == "both"
    assert args.out == Path("artifacts/logs")
    assert args.keep is False


def test_write_reports_labels_estimates(script, tmp_path) -> None:
    """Cost estimates and incomplete coverage are explicit, while missing values remain JSON null."""
    rows = [
        {
            "backend": "google_antigravity",
            "outcome": "merged",
            "tests_passed": True,
            "cost_usd": None,
            "cost_source": "unavailable",
            "cost_coverage": "unknown",
        },
        {
            "backend": "google_coding",
            "outcome": "merged",
            "tests_passed": True,
            "cost_usd": 0.12,
            "cost_source": "provider",
            "cost_coverage": "partial",
        },
    ]
    json_path, markdown_path = script.write_reports(rows, tmp_path)
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["pricing_table_estimate"]["label"] == "estimate (model tokens only; excludes tool usage)"
    assert payload["rows"][0]["cost_usd"] is None
    markdown = markdown_path.read_text(encoding="utf-8")
    assert "estimate" in markdown
    assert "partial — not the billed total" in markdown


def test_missing_prerequisite_exits_2(script, monkeypatch) -> None:
    """A missing API key is reported before provisioning or starting an MCP server."""
    _clear_api_keys(monkeypatch)
    monkeypatch.setattr(script, "_configured_api_key", lambda name: None)
    monkeypatch.setattr(script, "provision_repo", lambda *args, **kwargs: pytest.fail("server setup started"))
    assert script.main(["--backend", "google_antigravity"]) == 2


def _clear_api_keys(monkeypatch) -> None:
    """Remove both API keys, restoring the original environment even if the script exports one."""
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)


def test_configured_api_key_is_exported_and_out_stays_relative_to_the_caller(script, tmp_path, monkeypatch) -> None:
    """A key known only to navconfig is accepted; loading it (which changes cwd) does not move ``--out``."""
    caller, elsewhere = tmp_path / "caller", tmp_path / "elsewhere"
    caller.mkdir()
    elsewhere.mkdir()
    monkeypatch.chdir(caller)
    _clear_api_keys(monkeypatch)

    def configured(name: str):
        os.chdir(elsewhere)
        return "configured-key" if name == "GOOGLE_API_KEY" else None

    async def run_backend(repo, backend):
        assert os.environ["GOOGLE_API_KEY"] == "configured-key"
        return {"backend": backend, "outcome": "merged", "cost_usd": None}

    monkeypatch.setattr(script, "_configured_api_key", configured)
    monkeypatch.setattr(script, "provision_repo", lambda root, **kwargs: root)
    monkeypatch.setattr(script, "run_backend", run_backend)

    assert script.main(["--backend", "google_antigravity"]) == 0
    assert list((caller / "artifacts" / "logs").glob("antigravity-coder-*.json"))


def test_waits_until_job_leaves_running(script, monkeypatch) -> None:
    """One expired coder_wait slice is not treated as a finished job."""
    states = iter(["running", "running", "done"])

    async def call_tool(session, name, arguments):
        return {"state": next(states)}

    monkeypatch.setattr(script, "_call_tool", call_tool)

    assert asyncio.run(script._wait_for_job(None, "job-1")) == {"state": "done"}


def test_native_agy_is_refused(script) -> None:
    """The unimplemented parity probe never reports success."""
    assert script.main(["--native-agy"]) == 2


def _deliver_mini_feature(checkout: Path) -> None:
    """Write what a seat is asked to deliver for the script's mini task."""
    (checkout / "mini_feature.py").write_text(
        'def greet(name: str) -> str:\n    """Greet ``name``."""\n    return f"Hello, {name}!"\n', encoding="utf-8"
    )
    (checkout / "test_mini_feature.py").write_text(
        'from mini_feature import greet\n\n\ndef test_greet() -> None:\n    assert greet("Ada") == "Hello, Ada!"\n',
        encoding="utf-8",
    )


def _bubblewrap_works() -> bool:
    """Whether the sandbox the task gate runs tests in can start here."""
    bwrap = shutil.which("bwrap")
    probe = (bwrap, "--unshare-user", "--ro-bind", "/", "/", "true")
    return bwrap is not None and subprocess.run(probe, capture_output=True, check=False).returncode == 0


def test_seeded_test_path_imports_its_module_as_the_task_gate_runs_it(script, tmp_path) -> None:
    """The gate runs the bare ``pytest`` command with no PYTHONPATH; the declared test must import its module."""
    repo = script.provision_repo(tmp_path / "repo", with_agy_hook=False)
    task = (repo / "sdd" / "tasks" / "active" / f"{script.TASK_ID}-mini-feature.md").read_text(encoding="utf-8")
    declared = re.search(r"`python -m pytest -q (\S+)`", task).group(1)
    _deliver_mini_feature(repo)
    env = {key: value for key, value in os.environ.items() if key not in {"PYTHONPATH", "PYTEST_ADDOPTS"}}
    command = (str(Path(sys.executable).with_name("pytest")), "-q", "-p", "no:cacheprovider")

    completed = subprocess.run(
        (*command, "--confcutdir", str(repo), "--rootdir", str(repo), declared),
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stdout[-2000:]


@pytest.mark.asyncio
async def test_provisioned_repo_merges_a_delivery_with_the_script_config(script, tmp_path, monkeypatch) -> None:
    """The script's own repository and config take a delivery through the task gate to a merge, offline.

    Only the seat is replaced (a native one needs no provider); every other toolkit setting comes from the script.
    """
    import uuid

    import yaml

    from parrot.flows.dev_loop.sdd_coder.toolkit import SddCoderToolkit

    repo = script.provision_repo(tmp_path / "google_antigravity" / "repo", with_agy_hook=False)
    config = yaml.safe_load(script._write_toolkit_config(repo, "google_antigravity").read_text(encoding="utf-8"))
    kwargs = {**config["toolkits"]["sdd-coder"]["kwargs"], "roster": [{"label": "offline", "kind": "native"}]}
    # The real server process runs inside the disposable repository, which decides the default telemetry root.
    monkeypatch.chdir(repo)
    toolkit = SddCoderToolkit(**kwargs)
    execution_id = str(uuid.uuid4())
    scope = (script.FEATURE_ID, str(repo))

    begin = await toolkit.coder_begin_execution(*scope, execution_id)
    assert begin.status == "ok", begin.error
    plan = await toolkit.coder_plan(*scope, execution_id)
    assert plan.status == "ok", plan.error
    assert [item["task_id"] for item in plan.data["chunks"][0]["tasks"]] == [script.TASK_ID]

    prepared = await toolkit.coder_prepare_native(*scope, script.TASK_ID, execution_id)
    assert prepared.status == "ok", prepared.error
    delivery = Path(prepared.data["worktree_path"])
    _deliver_mini_feature(delivery)
    script._run_checked(("git", "add", "mini_feature.py", "test_mini_feature.py"), cwd=delivery)
    script._run_checked(("git", "commit", "-m", "feat: greet"), cwd=delivery)

    merged = await toolkit.coder_merge(*scope, script.TASK_ID, execution_id)
    assert merged.status == "ok", merged.error
    assert "no validation supervisor" not in str(merged.data)
    if not _bubblewrap_works():
        pytest.skip("bubblewrap cannot create namespaces here, so the task gate cannot run the delivery's test")
    assert merged.data["outcome"] == "merged", merged.data
    ended = await toolkit.coder_end_execution(execution_id)
    assert ended.status == "ok", ended.error


def test_report_without_any_cost_is_not_complete(script, tmp_path) -> None:
    """An unknown cost is never labelled complete."""
    json_path, _ = script.write_reports([{"backend": "google_coding", "cost_usd": None}], tmp_path)

    assert json.loads(json_path.read_text(encoding="utf-8"))["coverage"] == script.UNKNOWN_LABEL
