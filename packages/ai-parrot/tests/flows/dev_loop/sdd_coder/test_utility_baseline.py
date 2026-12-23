"""The spend baseline is produced by the host and read only from a protected folder (FEAT-1048)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from parrot.flows.dev_loop.sdd_coder.engine import _price_utility_exposure, _UtilityFallback
from parrot.flows.dev_loop.sdd_coder.utility_baseline import resolve_utility_baseline_dir
from parrot.observability.cost.calculator import CostCalculator
from scripts.sdd import token_audit


def _git_init(path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(path)], check=True)


def test_baseline_dir_is_in_the_main_checkout(tmp_path: Path) -> None:
    _git_init(tmp_path)
    base = tmp_path / ".parrot" / "worktrees"
    base.mkdir(parents=True)

    assert resolve_utility_baseline_dir(str(base)) == (tmp_path / ".parrot" / "utility-baselines").resolve()


def test_baseline_dir_under_the_worktree_base_is_refused(tmp_path: Path) -> None:
    _git_init(tmp_path)
    base = tmp_path / "worktrees"
    base.mkdir()
    _git_init(base)  # a repository planted where workers can write must not supply the budget

    assert resolve_utility_baseline_dir(str(base)) is None


def _transcript(projects: Path, session: str) -> None:
    directory = projects / "-home-x-ai-parrot"
    directory.mkdir(parents=True)

    def turn(number: int, minute: int, sidechain: bool = False) -> str:
        usage = {
            "input_tokens": 1_000,
            "output_tokens": 500,
            "cache_read_input_tokens": 20_000,
            "cache_creation_input_tokens": 100,
        }
        return json.dumps(
            {
                "type": "assistant",
                "timestamp": f"2026-12-23T10:{minute:02d}:00.000Z",
                "isSidechain": sidechain,
                "message": {"id": f"msg-{number}", "model": "claude-sonnet-5", "usage": usage},
            }
        )

    lines = [turn(1, 1), turn(1, 1), turn(2, 2), turn(3, 3, sidechain=True), turn(4, 10), turn(5, 20)]
    (directory / f"{session}.jsonl").write_text("\n".join(lines))


def test_producer_output_funds_a_priced_attempt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git_init(repo)
    _transcript(tmp_path / "projects", "abc-1")
    monkeypatch.setattr(token_audit, "PROJECTS", tmp_path / "projects")
    monkeypatch.setattr(token_audit, "REPO", repo)
    window = "abc-1,2026-12-23T10:{:02d}:00+00:00,2026-12-23T10:{:02d}:59+00:00".format
    monkeypatch.setattr(
        "sys.argv",
        [
            "token_audit.py",
            "baseline",
            "FEAT-1048",
            "--comparable",
            "--baseline",
            window(1, 3),
            "--overhead",
            window(10, 10),
            "--fallback",
            window(20, 20),
        ],
    )

    token_audit.main()

    folder = repo / ".parrot" / "utility-baselines"
    record = json.loads((folder / "FEAT-1048.json").read_text())
    # Repeated message lines count once and the sidechain turn is excluded.
    assert record["baseline"][0]["input_tokens"] == 2_000
    assert record["baseline"][0]["cache_creation_tokens"] == 200
    exposure, allowance = _price_utility_exposure(folder, "FEAT-1048", "nova", "zai.glm-4.7-flash", "log")
    assert exposure > 0 and allowance > 0


def test_missing_baseline_is_unverified(tmp_path: Path) -> None:
    with pytest.raises(_UtilityFallback) as error:
        _price_utility_exposure(tmp_path, "FEAT-1048", "nova", "zai.glm-4.7-flash", "log")

    assert error.value.reason == "budget_unverified"


def test_worker_model_is_priced_by_both_tables() -> None:
    priced = CostCalculator().price_call(
        provider="anthropic",
        model="claude-sonnet-5-6",
        input_tokens=2_000_000,
        output_tokens=1_000_000,
        cached_input_tokens=1_000_000,
    )

    assert priced.usd == pytest.approx(12.1)
    row = {"input": 1_000_000, "output": 1_000_000, "cw5": 0, "cw1": 0, "cr": 1_000_000}
    assert token_audit.price("claude-sonnet-5-6", row) == pytest.approx(12.1)
