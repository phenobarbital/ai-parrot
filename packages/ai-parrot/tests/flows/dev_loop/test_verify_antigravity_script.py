"""FEAT-966 M10: offline tests of the Tier 2 verification script."""

from __future__ import annotations

import asyncio
import importlib.util
import json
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
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setattr(script, "provision_repo", lambda *args, **kwargs: pytest.fail("server setup started"))
    assert script.main(["--backend", "google_antigravity"]) == 2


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


@pytest.mark.asyncio
async def test_provisioned_repo_is_accepted_by_the_toolkit(script, tmp_path, monkeypatch) -> None:
    """The disposable repository and its config pass begin_execution and plan, offline."""
    import uuid

    import yaml

    from parrot.flows.dev_loop.sdd_coder.toolkit import SddCoderToolkit

    monkeypatch.setenv("GEMINI_API_KEY", "offline-test-key")
    repo = script.provision_repo(tmp_path / "google_antigravity" / "repo", with_agy_hook=False)
    config = yaml.safe_load(script._write_toolkit_config(repo, "google_antigravity").read_text(encoding="utf-8"))
    toolkit = SddCoderToolkit(**config["toolkits"]["sdd-coder"]["kwargs"], telemetry_dir=str(tmp_path / "telemetry"))
    execution_id = str(uuid.uuid4())

    begin = await toolkit.coder_begin_execution(script.FEATURE_ID, str(repo), execution_id)
    assert begin.status == "ok", begin.error
    plan = await toolkit.coder_plan(script.FEATURE_ID, str(repo), execution_id)
    assert plan.status == "ok", plan.error
    assert [item["task_id"] for item in plan.data["chunks"][0]["tasks"]] == [script.TASK_ID]
    ended = await toolkit.coder_end_execution(execution_id)
    assert ended.status == "ok", ended.error


def test_report_without_any_cost_is_not_complete(script, tmp_path) -> None:
    """An unknown cost is never labelled complete."""
    json_path, _ = script.write_reports([{"backend": "google_coding", "cost_usd": None}], tmp_path)

    assert json.loads(json_path.read_text(encoding="utf-8"))["coverage"] == script.UNKNOWN_LABEL
