# packages/ai-parrot/tests/sdd/test_scripts_task_state.py
"""FEAT-633 move B1: task-state helpers live in parrot.sdd.scripts; scripts/sdd shims alias them."""
from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
SRC = REPO_ROOT / "packages" / "ai-parrot" / "src"
MOVED = ("finalize_task", "check_task_state", "check_task_graph", "worktree_status", "review_checkpoint")


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(SRC), str(REPO_ROOT), env.get("PYTHONPATH", "")])
    return env


@pytest.mark.parametrize("name", MOVED)
def test_module_help_from_foreign_cwd(name: str, tmp_path: Path) -> None:
    proc = subprocess.run(
        [sys.executable, "-m", f"parrot.sdd.scripts.{name}", "--help"],
        cwd=tmp_path, env=_env(), capture_output=True, text=True,
    )
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize("name", MOVED)
def test_shim_aliases_package_module(name: str) -> None:
    assert importlib.import_module(f"scripts.sdd.{name}") is importlib.import_module(f"parrot.sdd.scripts.{name}")


def test_check_task_graph_kernel_is_package_relative() -> None:
    import parrot
    from parrot.sdd.scripts import check_task_graph

    assert check_task_graph._KERNEL_DIR == Path(parrot.__file__).resolve().parent / "flows" / "dev_loop"
    assert (check_task_graph._KERNEL_DIR / "test_scope" / "contract.py").is_file()
    assert check_task_graph._load_contract() is not None


def test_worktree_status_main_takes_argv() -> None:
    import inspect

    from parrot.sdd.scripts import worktree_status

    assert list(inspect.signature(worktree_status.main).parameters) == ["argv"]  # C30: mounted verbs call main(list)


def _graph(tmp_path: Path, tasks: list[dict], header: dict | None = None) -> list:
    """Write a minimal per-spec index plus task files and return the graph findings."""
    from parrot.sdd.scripts.check_task_graph import check_graph

    entries = []
    for task in tasks:
        rows = "\n".join(f"| `{path}` | CREATE | x |" for path in task["files"])
        command = task.get("validation", "pytest tests/test_demo.py -q")
        name = f"{task['id']}.md"
        (tmp_path / name).write_text(
            f"## Files to Create / Modify\n\n{rows}\n\n## Validation Commands\n\n- `{command}`\n",
            encoding="utf-8",
        )
        entries.append(
            {
                "id": task["id"],
                "file": name,
                "depends_on": task.get("depends_on", []),
                "parallel": task.get("parallel", True),
            }
        )
    index = tmp_path / "index.json"
    index.write_text(
        json.dumps({"parallel_semantics": "exclusive", **(header or {}), "tasks": entries}), encoding="utf-8"
    )
    return check_graph(index, tmp_path).findings


@pytest.mark.parametrize("path", ["migrations/<NNN>/init.sql", "migrations/<NNN>_<NNN>.sql"])
def test_graph_flags_invalid_placeholder(tmp_path: Path, path: str) -> None:
    findings = _graph(tmp_path, [{"id": "TASK-1", "files": [path]}])

    assert [(f.level, f.tasks) for f in findings if f.code == "invalid-path-placeholder"] == [("error", ["TASK-1"])]


def test_graph_flags_placeholder_validation_operand(tmp_path: Path) -> None:
    task = {"id": "TASK-1", "files": ["tests/test_<NNN>.py"], "validation": "pytest 'tests/test_<NNN>.py' -q"}

    findings = _graph(tmp_path, [task])

    assert [f.level for f in findings if f.code == "validation-path-placeholder"] == ["error"]
    assert not [f for f in findings if f.code == "validation-path-unknown"]


def test_graph_resolves_concrete_operand_against_placeholder_declaration(tmp_path: Path) -> None:
    task = {"id": "TASK-1", "files": ["tests/test_<NNN>.py"], "validation": "pytest tests/test_0042.py -q"}

    findings = _graph(tmp_path, [task])

    assert not [f for f in findings if f.code.startswith("validation-path")]


@pytest.mark.parametrize(
    ("operand", "codes"),
    [("tests/test_<NNN>.py", ["test-contract-placeholder"]), ("tests/test_0042.py", [])],
)
def test_graph_test_contract_operand_placeholder(tmp_path: Path, operand: str, codes: list[str]) -> None:
    from parrot.sdd.scripts.check_task_graph import _load_contract

    contract = _load_contract()
    normalized = contract.parse_spec_contract(
        f"### Validation Contract\n\ntests:\n- {operand}\nmarkers: none\n"
    )
    header = {"test_contract": contract.contract_to_header(normalized)}

    findings = _graph(tmp_path, [{"id": "TASK-1", "files": ["tests/test_<NNN>.py"]}], header)

    errors = [f.code for f in findings if f.code in {"test-contract-placeholder", "test-contract-operand-missing"}]
    assert errors == codes


@pytest.mark.parametrize(
    ("second", "warns"),
    [
        ({}, True),
        ({"depends_on": ["TASK-1"]}, False),
        ({"parallel": False}, False),
        ({"files": ["other/<NNN>_b.sql"]}, False),
        ({"files": ["migrations/<NNN>_a.sql"]}, False),
    ],
    ids=["independent", "depends-on", "exclusive", "other-directory", "same-path-is-file-overlap"],
)
def test_graph_parallel_placeholder_collision(tmp_path: Path, second: dict, warns: bool) -> None:
    tasks = [
        {"id": "TASK-1", "files": ["migrations/<NNN>_a.sql"]},
        {"id": "TASK-2", "files": ["migrations/<NNN>_b.sql"], **second},
    ]

    findings = _graph(tmp_path, tasks)

    collisions = [(f.level, f.tasks) for f in findings if f.code == "parallel-placeholder-collision"]
    assert collisions == ([("warning", ["TASK-1", "TASK-2"])] if warns else [])
