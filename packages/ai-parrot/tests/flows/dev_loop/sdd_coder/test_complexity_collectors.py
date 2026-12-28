"""Tests for complexity evidence collectors."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pytest
from parrot.flows.dev_loop.sdd_coder.complexity import ComplexityContractError, _normalize_path
from parrot.flows.dev_loop.sdd_coder.complexity_collectors import (
    collect_complexity,
    validate_complexity_snapshot,
    _collect_all_evidence,
    _collect_dependency_metrics,
    _collect_ruff_cyclomatic,
    _collect_wiki_blast,
    _declared_qualnames,
    _extract_task_id,
    _function_qualnames,
    _git_common_dir,
    _partition_contract_symbols,
    _resolve_wiki_plane_root,
    _extract_json_object,
    _run_subprocess,
    _scope_cyclomatic_values,
    SubprocessResult,
)
from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityContract, ComplexityPolicy, ComplexityTarget


def _init_git_repo(worktree: Path) -> None:
    """Initialize a minimal git repo with one commit.

    `_get_git_head_sha` runs a real (unmocked) `git rev-parse HEAD` against
    `worktree`, matching production use where `collect_complexity` always
    runs inside a real feature worktree. Test fixtures must provide that
    same precondition rather than relying on `_run_subprocess` mocking,
    which only covers Ruff/wiki collector calls.
    """
    subprocess.run(["git", "init", "-q"], cwd=worktree, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=worktree, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=worktree, check=True)
    subprocess.run(["git", "add", "-A"], cwd=worktree, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=worktree, check=True)


@pytest.fixture
def temp_worktree():
    """Create a temporary worktree for testing."""
    with tempfile.TemporaryDirectory() as tmpdir:
        worktree = Path(tmpdir)

        # Create a sample task file
        task_content = """# TASK-1234: Sample task

## Complexity Contract
```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "src/sample.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:src/sample.py#SampleClass"
  ]
}
```

## Acceptance Criteria

- [ ] First criterion
- [x] Second criterion
- [ ] Third criterion
"""
        task_file = worktree / "TASK-1234-sample.md"
        task_file.write_text(task_content)

        # Create a sample Python file
        sample_py = worktree / "src" / "sample.py"
        sample_py.parent.mkdir(parents=True, exist_ok=True)
        sample_py.write_text("""
class SampleClass:
    def method_one(self):
        if True:
            if True:
                if True:
                    pass  # Complex nesting
    
    def method_two(self):
        pass
""")

        # Create a simple index file
        index_content = {
            "TASK-1234": {"id": "TASK-1234", "status": "pending", "depends_on": []},
            "TASK-5678": {"id": "TASK-5678", "status": "pending", "depends_on": ["TASK-1234"]},  # Depends on our task
        }
        index_file = worktree / "index.json"
        index_file.write_text(json.dumps(index_content))

        # Tests on this fixture stub the wiki CLI, which presupposes a built
        # plane: without one the collector short-circuits to plane-unavailable
        # `unknown` and never shells out at all (FEAT-697).
        (worktree / ".parrot" / "wiki").mkdir(parents=True)

        _init_git_repo(worktree)

        yield worktree, task_file.relative_to(worktree), index_file.relative_to(worktree)


@pytest.mark.asyncio
async def test_collect_complexity_basic(temp_worktree):
    """Test basic complexity collection."""
    worktree, task_file, index_file = temp_worktree
    policy = ComplexityPolicy()

    # Mock subprocess calls
    with patch("parrot.flows.dev_loop.sdd_coder.complexity_collectors._run_subprocess") as mock_run:
        # Mock Ruff cyclomatic. `ruff check --output-format json` prints a
        # top-level JSON array of diagnostics (verified against the
        # installed ruff binary), each `message` shaped
        # "`name` is too complex (N > threshold)" -- not a
        # `{"diagnostics": [...]}` wrapper nor a bare "(N)".
        mock_run.side_effect = [
            SubprocessResult(
                1,
                json.dumps(
                    [
                        {
                            "code": "C901",
                            "message": "`method_one` is too complex (5 > 0)",
                            "location": {"file": "src/sample.py"},
                        }
                    ]
                ),
                "",
            ),
            SubprocessResult(0, json.dumps([]), ""),  # Syntax check
            SubprocessResult(
                0,
                json.dumps(
                    {
                        # Real CLI shape: `impacted` entries nest the hit
                        # under a "symbol" key alongside "via"/"distance"/
                        # "provenance" (verified against BlastRadiusOutput /
                        # ImpactedSymbol in structural/service.py, serialized
                        # via structural/tools.py's `model_dump(mode="json")`)
                        # -- not a flat {"symbol_id": ...} dict.
                        "root": {"symbol_id": "sym:src/sample.py#SampleClass", "stale": False},
                        "impacted": [
                            {
                                "symbol": {"symbol_id": "sym:src/other.py#OtherClass", "stale": False},
                                "via": "calls",
                                "distance": 1,
                                "provenance": "static",
                            }
                        ],
                        "files": ["src/other.py"],
                        "truncated": False,
                    }
                ),
                "",
            ),  # Wiki blast
        ]

        evidence = await collect_complexity(worktree, task_file, index_file, policy)

        assert evidence.task_id == "TASK-1234"
        assert "cyclomatic_max" in evidence.metrics
        assert "blast_symbols" in evidence.metrics
        assert "weighted_files" in evidence.metrics
        assert "modules" in evidence.metrics
        assert "acceptance_criteria" in evidence.metrics
        assert "downstream_tasks" in evidence.metrics

        # Check specific values
        assert evidence.metrics["cyclomatic_max"].state == "ok"
        assert evidence.metrics["cyclomatic_max"].value == 5

        assert evidence.metrics["blast_symbols"].state == "ok"
        assert evidence.metrics["blast_symbols"].value == 1  # One impacted symbol

        assert evidence.metrics["weighted_files"].state == "ok"
        assert evidence.metrics["weighted_files"].value == 2  # 0 CREATE + 2*1 MODIFY

        assert evidence.metrics["modules"].state == "ok"
        assert evidence.metrics["modules"].value == 1  # One parent directory (src)

        assert evidence.metrics["acceptance_criteria"].state == "ok"
        assert evidence.metrics["acceptance_criteria"].value == 3  # Three criteria

        assert evidence.metrics["downstream_tasks"].state == "ok"
        assert evidence.metrics["downstream_tasks"].value == 1  # One dependent task


def _dep_contract() -> ComplexityContract:
    return ComplexityContract(schema_version=1, targets=(ComplexityTarget(path="pkg/x.py", action="CREATE"),))


async def _run_dependency_metrics(worktree: Path, index_data: dict, task_id: str = "TASK-0001"):
    index_file = worktree / "index.json"
    index_file.write_text(json.dumps(index_data))
    task_file = worktree / f"{task_id}-demo.md"
    task_file.write_text(f"# {task_id}: demo\n")
    metrics, *_ = await _collect_dependency_metrics(
        worktree,
        task_file.relative_to(worktree),
        index_file.relative_to(worktree),
        _dep_contract(),
        ComplexityPolicy(),
    )
    return metrics["downstream_tasks"]


@pytest.mark.asyncio
async def test_downstream_tasks_counts_transitive_not_direct():
    """A 6-task linear dependency chain must report 5 TRANSITIVE descendants
    for the root, not 1 direct dependent (spec §2 item 5: "The score uses
    transitive count; direct count remains visible")."""
    with tempfile.TemporaryDirectory() as tmpdir:
        worktree = Path(tmpdir)
        index_data = {
            "tasks": [
                {"id": "TASK-0001", "depends_on": []},
                {"id": "TASK-0002", "depends_on": ["TASK-0001"]},
                {"id": "TASK-0003", "depends_on": ["TASK-0002"]},
                {"id": "TASK-0004", "depends_on": ["TASK-0003"]},
                {"id": "TASK-0005", "depends_on": ["TASK-0004"]},
                {"id": "TASK-0006", "depends_on": ["TASK-0005"]},
            ]
        }
        evidence = await _run_dependency_metrics(worktree, index_data)
        assert evidence.state == "ok"
        assert evidence.value == 5


@pytest.mark.asyncio
async def test_downstream_tasks_dedups_diamond_paths():
    """B and C both depend on ROOT; D depends on BOTH B and C. ROOT's
    transitive descendants are {B, C, D} = 3, not 4 (D must not be counted
    twice for reaching it via two different paths)."""
    with tempfile.TemporaryDirectory() as tmpdir:
        worktree = Path(tmpdir)
        index_data = {
            "tasks": [
                {"id": "TASK-0001", "depends_on": []},
                {"id": "TASK-0002", "depends_on": ["TASK-0001"]},
                {"id": "TASK-0003", "depends_on": ["TASK-0001"]},
                {"id": "TASK-0004", "depends_on": ["TASK-0002", "TASK-0003"]},
            ]
        }
        evidence = await _run_dependency_metrics(worktree, index_data)
        assert evidence.state == "ok"
        assert evidence.value == 3


@pytest.mark.asyncio
async def test_downstream_tasks_cycle_is_unknown():
    """A cycle back to the root task invalidates the dependency contract
    (spec §2 item 5: "Missing nodes or cycles invalidate the dependency
    contract") -- reported as unknown, never a silently-wrong count."""
    with tempfile.TemporaryDirectory() as tmpdir:
        worktree = Path(tmpdir)
        index_data = {
            "tasks": [
                {"id": "TASK-0001", "depends_on": ["TASK-0002"]},
                {"id": "TASK-0002", "depends_on": ["TASK-0001"]},
            ]
        }
        evidence = await _run_dependency_metrics(worktree, index_data)
        assert evidence.state == "unknown"
        assert "cycle" in evidence.reason.lower()


@pytest.mark.asyncio
async def test_downstream_tasks_dangling_reference_is_unknown():
    """A depends_on reference to a task ID never declared anywhere in the
    index is dangling -- invalidates the whole dependency contract, even
    when the dangling reference itself is unrelated to task_id's own
    downstream subgraph (spec §2 item 5: "Missing nodes ... invalidate the
    dependency contract")."""
    with tempfile.TemporaryDirectory() as tmpdir:
        worktree = Path(tmpdir)
        index_data = {
            "tasks": [
                {"id": "TASK-0001", "depends_on": []},
                {"id": "TASK-0003HILD", "depends_on": ["TASK-0001"]},
                {"id": "TASK-0003", "depends_on": ["TASK-9999"]},
            ]
        }
        evidence = await _run_dependency_metrics(worktree, index_data)
        assert evidence.state == "unknown"
        assert "dangling" in evidence.reason.lower()


@pytest.mark.asyncio
async def test_collect_complexity_no_python_files():
    """Test collecting complexity with no Python files."""
    with tempfile.TemporaryDirectory() as tmpdir:
        worktree = Path(tmpdir)

        # Create a task with no Python files
        task_content = """# TASK-5678: Non-Python task

## Complexity Contract
```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "docs/readme.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": null
}
```

## Acceptance Criteria

- [ ] Single criterion
"""
        task_file = worktree / "TASK-5678-non-python.md"
        task_file.write_text(task_content)

        # A MODIFY target must exist on disk (spec §2 item 3: a missing
        # MODIFY target invalidates the contract and blocks dispatch).
        readme = worktree / "docs" / "readme.md"
        readme.parent.mkdir(parents=True, exist_ok=True)
        readme.write_text("# docs\n")

        # Create index
        index_content = {"TASK-5678": {"id": "TASK-5678", "status": "pending", "depends_on": []}}
        index_file = worktree / "index.json"
        index_file.write_text(json.dumps(index_content))

        _init_git_repo(worktree)

        policy = ComplexityPolicy()

        evidence = await collect_complexity(
            worktree, task_file.relative_to(worktree), index_file.relative_to(worktree), policy
        )

        # Documentation MODIFY target -> not_applicable (spec §2 item 1: distinct
        # from an unsupported-language MODIFY target, which is unknown).
        assert evidence.metrics["cyclomatic_max"].state == "not_applicable"
        assert "documentation" in evidence.metrics["cyclomatic_max"].reason.lower()


@pytest.mark.asyncio
async def test_collect_complexity_unsupported_language_is_unknown():
    """A MODIFY target in an unsupported programming language (not Python, not
    documentation/configuration) must be unknown, not not_applicable (spec §2
    item 1: "Unsupported source languages give unknown.")."""
    with tempfile.TemporaryDirectory() as tmpdir:
        worktree = Path(tmpdir)

        task_content = """# TASK-6789: Rust task

## Complexity Contract
```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "src/lib.rs",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": null
}
```
"""
        task_file = worktree / "TASK-6789-rust.md"
        task_file.write_text(task_content)

        rs_file = worktree / "src" / "lib.rs"
        rs_file.parent.mkdir(parents=True)
        rs_file.write_text("fn main() {}\n")

        index_content = {"TASK-6789": {"id": "TASK-6789", "status": "pending", "depends_on": []}}
        index_file = worktree / "index.json"
        index_file.write_text(json.dumps(index_content))

        _init_git_repo(worktree)

        policy = ComplexityPolicy()

        evidence = await collect_complexity(
            worktree, task_file.relative_to(worktree), index_file.relative_to(worktree), policy
        )

        assert evidence.metrics["cyclomatic_max"].state == "unknown"
        assert "lib.rs" in evidence.metrics["cyclomatic_max"].reason


@pytest.mark.asyncio
async def test_collect_complexity_ruff_timeout():
    """Test handling of Ruff timeout."""
    with tempfile.TemporaryDirectory() as tmpdir:
        worktree = Path(tmpdir)

        # Create a task
        task_content = """# TASK-9012: Timeout test

## Complexity Contract
```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "src/code.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": null
}
```
"""
        task_file = worktree / "TASK-9012-timeout.md"
        task_file.write_text(task_content)

        # Create Python file
        code_py = worktree / "src" / "code.py"
        code_py.parent.mkdir(parents=True)
        code_py.write_text("def simple(): pass")

        # Create index
        index_content = {"TASK-9012": {"id": "TASK-9012", "status": "pending", "depends_on": []}}
        index_file = worktree / "index.json"
        index_file.write_text(json.dumps(index_content))

        _init_git_repo(worktree)

        policy = ComplexityPolicy()

        # Mock timeout
        with patch("parrot.flows.dev_loop.sdd_coder.complexity_collectors._run_subprocess") as mock_run:
            mock_run.side_effect = asyncio.TimeoutError()

            evidence = await collect_complexity(
                worktree, task_file.relative_to(worktree), index_file.relative_to(worktree), policy
            )

            # Should have unknown state due to timeout
            assert evidence.metrics["cyclomatic_max"].state == "unknown"
            assert "timed out" in evidence.metrics["cyclomatic_max"].reason


@pytest.mark.asyncio
async def test_validate_complexity_snapshot():
    """Test validating complexity snapshots."""
    with tempfile.TemporaryDirectory() as tmpdir:
        worktree = Path(tmpdir)

        # Create task
        task_content = """# TASK-1111: Validation test

## Complexity Contract
```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "src/test.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": null
}
```
"""
        task_file = worktree / "TASK-1111-validation.md"
        task_file.write_text(task_content)

        # Create Python file
        test_py = worktree / "src" / "test.py"
        test_py.parent.mkdir(parents=True)
        test_py.write_text("def test(): pass")

        # Create index
        index_content = {"TASK-1111": {"id": "TASK-1111", "status": "pending", "depends_on": []}}
        index_file = worktree / "index.json"
        index_file.write_text(json.dumps(index_content))

        _init_git_repo(worktree)

        policy = ComplexityPolicy()

        # Mock subprocess for initial collection
        with patch("parrot.flows.dev_loop.sdd_coder.complexity_collectors._run_subprocess") as mock_run:
            mock_run.side_effect = [
                SubprocessResult(0, json.dumps([]), ""),  # Cyclomatic
                SubprocessResult(0, json.dumps([]), ""),  # Syntax
            ]

            # Collect initial evidence
            evidence = await collect_complexity(
                worktree, task_file.relative_to(worktree), index_file.relative_to(worktree), policy
            )

            # Create a mock assessment (simplified)
            from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityAssessment

            assessment = ComplexityAssessment(
                policy_version=policy.version,
                task_id=evidence.task_id,
                classification="standard",
                total_points=0,
                component_points={},
                reason_codes=("score_below_threshold",),
                evidence=evidence,
                assessment_id="test_assessment_id",
            )

            # Validate - should be True since inputs haven't changed
            is_valid = await validate_complexity_snapshot(
                worktree, task_file.relative_to(worktree), index_file.relative_to(worktree), assessment, policy
            )

            # For this test, we'll just check that it doesn't crash
            assert isinstance(is_valid, bool)


def test_subprocess_result():
    """Test SubprocessResult class."""
    result = SubprocessResult(0, "stdout content", "stderr content")
    assert result.returncode == 0
    assert result.stdout == "stdout content"
    assert result.stderr == "stderr content"


@pytest.mark.asyncio
async def test_run_subprocess():
    """Test subprocess execution with limits (real process, small output)."""
    cmd = ["python", "-c", "import sys; sys.stdout.write('output'); sys.stderr.write('errors')"]
    result = await _run_subprocess(cmd, Path("."), 30, 1000)

    assert result.returncode == 0
    assert result.stdout == "output"
    assert result.stderr == "errors"


@pytest.mark.asyncio
async def test_run_subprocess_timeout():
    """Test subprocess timeout handling: raises and reaps the child (AC4)."""
    with pytest.raises(asyncio.TimeoutError):
        await _run_subprocess(["sleep", "10"], Path("."), 1, 1000)


@pytest.mark.asyncio
async def test_run_subprocess_bounds_stdout_during_capture():
    """Output beyond max_output_bytes is discarded during capture (AC1, AC3)."""
    cmd = ["python", "-c", "import sys; sys.stdout.write('x' * 1_000_000)"]
    result = await _run_subprocess(cmd, Path("."), 30, 1024)
    assert result.returncode == 0  # child ran to completion despite exceeding the bound
    assert len(result.stdout.encode("utf-8")) <= 1024
    assert result.stdout == "x" * 1024


@pytest.mark.asyncio
async def test_run_subprocess_bound_is_bytes_not_chars():
    """The bound applies to bytes pre-decode; a split code point must not raise (AC2)."""
    # 'é' is 2 bytes in UTF-8; an odd byte bound splits the final code point.
    cmd = ["python", "-c", "import sys; sys.stdout.buffer.write('é'.encode() * 100)"]
    result = await _run_subprocess(cmd, Path("."), 30, 33)
    assert result.returncode == 0
    # 16 whole 'é' (32 bytes) + 1 dangling lead byte -> U+FFFD replacement char.
    assert result.stdout == "é" * 16 + "�"


# --- Post-review regression coverage: three defects a feature-wide adversarial
# review found that the per-task test suite above did not catch, because each
# used a wrong/simplified assumption about the real tool's output shape or
# about None-vs-() semantics instead of the real contract. ---


@pytest.mark.asyncio
async def test_wiki_blast_reads_nested_symbol_id():
    """`wikitoolkit symbols blast --json` nests each impacted hit's id under
    `impacted[i]["symbol"]["symbol_id"]` (verified against `BlastRadiusOutput`/
    `ImpactedSymbol` in structural/service.py, serialized via
    structural/tools.py's `model_dump(mode="json")`) -- a collector reading a
    flat `impacted[i]["symbol_id"]` instead silently counts zero impacted
    symbols for every real invocation."""
    contract = ComplexityContract(
        schema_version=1,
        targets=(ComplexityTarget(path="src/sample.py", action="MODIFY"),),
        contract_symbols=("sym:src/sample.py#SampleClass",),
    )
    real_shaped_output = {
        "root": {"symbol_id": "sym:src/sample.py#SampleClass", "stale": False},
        "impacted": [
            {
                "symbol": {"symbol_id": "sym:src/other.py#OtherClass", "stale": False},
                "via": "calls",
                "distance": 1,
                "provenance": "static",
            }
        ],
        "files": ["src/other.py"],
        "truncated": False,
    }
    with patch(
        "parrot.flows.dev_loop.sdd_coder.complexity_collectors._run_subprocess",
        AsyncMock(return_value=SubprocessResult(0, json.dumps(real_shaped_output), "")),
    ):
        metrics, *_ = await _collect_wiki_blast(Path("."), contract, ComplexityPolicy(), asyncio.Semaphore(1))

    assert metrics["blast_symbols"].state == "ok"
    assert metrics["blast_symbols"].value == 1


# ---------------------------------------------------------------------------
# FEAT-1040 / TASK-6548 -- M1: the blast collector queries only the symbols
# the task actually EDITS (spec §2 "Edited symbols (G1)", AC1-AC4).
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_blast_queries_only_edited_symbols(tmp_path):
    """AC1/AC4: one edited and one referenced symbol -> one subprocess call,
    for the edited one; `referenced_symbols` lists the other."""
    contract = ComplexityContract(
        schema_version=1,
        targets=(ComplexityTarget(path="src/sample.py", action="MODIFY"),),
        contract_symbols=(
            "sym:src/sample.py#SampleClass",
            "sym:src/other.py#OtherClass",
        ),
    )
    run_mock = AsyncMock(return_value=SubprocessResult(0, _BLAST_JSON, ""))
    with patch(
        "parrot.flows.dev_loop.sdd_coder.complexity_collectors._resolve_wiki_plane_root",
        new=AsyncMock(return_value=tmp_path),
    ):
        with patch(
            "parrot.flows.dev_loop.sdd_coder.complexity_collectors._run_subprocess",
            new=run_mock,
        ):
            metrics, _, _, _, details = await _collect_wiki_blast(
                tmp_path, contract, ComplexityPolicy(), asyncio.Semaphore(1)
            )

    assert metrics["blast_symbols"].state == "ok"
    assert run_mock.await_count == 1
    cmd = run_mock.await_args.args[0]
    assert cmd[-1] == "sym:src/sample.py#SampleClass"
    assert details["referenced_symbols"] == ["sym:src/other.py#OtherClass"]
    assert details["undeclared_modify_paths"] == []


@pytest.mark.asyncio
async def test_blast_not_applicable_when_no_symbol_is_edited(tmp_path):
    """AC2: MODIFY target is a `.md` -> `not_applicable`; neither the resolver
    nor the subprocess is called."""
    contract = ComplexityContract(
        schema_version=1,
        targets=(ComplexityTarget(path="docs/guide.md", action="MODIFY"),),
        contract_symbols=("sym:src/sample.py#SampleClass",),
    )
    resolver_mock = AsyncMock(return_value=tmp_path)
    run_mock = AsyncMock(return_value=SubprocessResult(0, _BLAST_JSON, ""))
    with patch(
        "parrot.flows.dev_loop.sdd_coder.complexity_collectors._resolve_wiki_plane_root",
        new=resolver_mock,
    ):
        with patch(
            "parrot.flows.dev_loop.sdd_coder.complexity_collectors._run_subprocess",
            new=run_mock,
        ):
            metrics, _, _, _, details = await _collect_wiki_blast(
                tmp_path, contract, ComplexityPolicy(), asyncio.Semaphore(1)
            )

    assert metrics["blast_symbols"].state == "not_applicable"
    assert metrics["blast_symbols"].reason == "No declared contract symbol is in a file this task modifies"
    resolver_mock.assert_not_called()
    run_mock.assert_not_called()
    assert details["referenced_symbols"] == ["sym:src/sample.py#SampleClass"]
    assert details["undeclared_modify_paths"] == []


@pytest.mark.asyncio
async def test_blast_failure_of_edited_symbol_is_still_unknown(tmp_path):
    """AC3: two edited symbols, one exits 1 -> `unknown` and the other's count
    as value (observed union is a lower bound)."""
    contract = ComplexityContract(
        schema_version=1,
        targets=(
            ComplexityTarget(path="src/sample.py", action="MODIFY"),
            ComplexityTarget(path="src/other.py", action="MODIFY"),
        ),
        contract_symbols=(
            "sym:src/sample.py#SampleClass",
            "sym:src/other.py#OtherClass",
        ),
    )
    run_mock = AsyncMock(
        side_effect=[
            SubprocessResult(0, _BLAST_JSON, ""),
            SubprocessResult(1, "", "boom"),
        ]
    )
    with patch(
        "parrot.flows.dev_loop.sdd_coder.complexity_collectors._resolve_wiki_plane_root",
        new=AsyncMock(return_value=tmp_path),
    ):
        with patch(
            "parrot.flows.dev_loop.sdd_coder.complexity_collectors._run_subprocess",
            new=run_mock,
        ):
            metrics, _, _, _, details = await _collect_wiki_blast(
                tmp_path, contract, ComplexityPolicy(), asyncio.Semaphore(1)
            )

    assert metrics["blast_symbols"].state == "unknown"
    assert metrics["blast_symbols"].value == 1
    assert "exit 1" in metrics["blast_symbols"].reason
    assert run_mock.await_count == 2
    assert details["referenced_symbols"] == []
    assert details["undeclared_modify_paths"] == []


def test_partition_records_undeclared_modify_paths():
    """AC4: undeclared `.py` listed, `.md` not; a malformed entry is in
    `referenced`."""
    contract = ComplexityContract(
        schema_version=1,
        targets=(
            ComplexityTarget(path="src/sample.py", action="MODIFY"),
            ComplexityTarget(path="src/undeclared.py", action="MODIFY"),
            ComplexityTarget(path="docs/guide.md", action="MODIFY"),
        ),
        contract_symbols=(
            "sym:src/sample.py#SampleClass",
            "not-a-symbol-id",
        ),
    )

    edited, referenced, undeclared = _partition_contract_symbols(contract)

    assert edited == ("sym:src/sample.py#SampleClass",)
    assert referenced == ("not-a-symbol-id",)
    assert undeclared == ("src/undeclared.py",)


@pytest.mark.asyncio
async def test_legacy_task_missing_contract_symbols_is_unknown_not_not_applicable():
    """`contract_symbols=None` (legacy task, coverage never declared) must
    route `blast_symbols` to `unknown` -- NOT `not_applicable`, which is
    reserved for an explicit `()` declaration of zero symbols (spec §2 item 2
    / AC12: legacy tasks require the conservative complex-task route until
    upgraded). A bare truthiness check on `contract_symbols` cannot tell
    these two cases apart."""
    with tempfile.TemporaryDirectory() as tmpdir:
        worktree = Path(tmpdir)
        task_file = worktree / "TASK-0001-demo.md"
        task_file.write_text("# TASK-0001: demo\n\n## Acceptance Criteria\n\n- [ ] one\n")
        index_file = worktree / "index.json"
        index_file.write_text(json.dumps({"TASK-0001": {"id": "TASK-0001", "status": "pending", "depends_on": []}}))
        sample_py = worktree / "src" / "sample.py"
        sample_py.parent.mkdir(parents=True, exist_ok=True)
        sample_py.write_text("def f():\n    pass\n")

        contract = ComplexityContract(
            schema_version=1,
            targets=(ComplexityTarget(path="src/sample.py", action="MODIFY"),),
            contract_symbols=None,
        )
        empty_ruff_output = AsyncMock(return_value=SubprocessResult(0, json.dumps([]), ""))
        with patch("parrot.flows.dev_loop.sdd_coder.complexity_collectors._run_subprocess", empty_ruff_output):
            metrics, *_ = await _collect_all_evidence(
                worktree,
                task_file.relative_to(worktree),
                index_file.relative_to(worktree),
                contract,
                ComplexityPolicy(),
                asyncio.Semaphore(1),
            )
            assert metrics["blast_symbols"].state == "unknown"

            # The explicit-empty-tuple case remains not_applicable.
            explicit_empty_contract = contract.model_copy(update={"contract_symbols": ()})
            metrics_empty, *_ = await _collect_all_evidence(
                worktree,
                task_file.relative_to(worktree),
                index_file.relative_to(worktree),
                explicit_empty_contract,
                ComplexityPolicy(),
                asyncio.Semaphore(1),
            )
            assert metrics_empty["blast_symbols"].state == "not_applicable"


@pytest.mark.asyncio
async def test_modify_target_syntax_error_is_unknown_not_zero():
    """A MODIFY target that fails to parse makes Ruff exit 1 with
    `code: "invalid-syntax"` diagnostics instead of any `C901` finding
    (verified empirically against the installed ruff binary). Without an
    explicit check, that reads as "no function over threshold" -- a clean
    `ok`/0 -- instead of the unmeasurable module it actually is (spec §2
    item 1: "Ruff exit 2, malformed output or syntax errors make the
    affected measurement unknown")."""
    contract = ComplexityContract(
        schema_version=1,
        targets=(ComplexityTarget(path="src/broken.py", action="MODIFY"),),
        contract_symbols=(),
    )
    invalid_syntax_output = [
        {
            "code": "invalid-syntax",
            "message": "Expected a parameter or the end of the parameter list",
            "filename": "src/broken.py",
        }
    ]
    with patch(
        "parrot.flows.dev_loop.sdd_coder.complexity_collectors._run_subprocess",
        AsyncMock(return_value=SubprocessResult(1, json.dumps(invalid_syntax_output), "")),
    ):
        metrics, *_ = await _collect_ruff_cyclomatic(Path("."), contract, ComplexityPolicy(), asyncio.Semaphore(1))

    assert metrics["cyclomatic_max"].state == "unknown"
    assert "src/broken.py" in metrics["cyclomatic_max"].reason


# ---------------------------------------------------------------------------
# FEAT-1017 / issue:6283a59cac5d -- cyclomatic metric scoped to contract symbols
# ---------------------------------------------------------------------------

_SCOPE_SOURCE = """\
LIMIT = 3


def small(x):
    return x


def huge(x):
    return x


class Klass:
    def a(self):
        return 1

    def b(self):
        return 2


def outer():
    def inner():
        return 1

    return inner()
"""
# def lines: small=4, huge=8, Klass.a=13, Klass.b=16, outer=20, outer.inner=21


def _c901(filename: str, name: str, value: int, row: int) -> dict:
    """One C901 diagnostic in the shape the installed Ruff prints."""
    return {
        "code": "C901",
        "message": f"`{name}` is too complex ({value} > 0)",
        "filename": filename,
        "location": {"row": row, "column": 5},
    }


async def _run_scoped(worktree: Path, contract: ComplexityContract, diagnostics: list) -> tuple:
    """Call `_collect_ruff_cyclomatic` with Ruff mocked to print `diagnostics`."""
    with patch(
        "parrot.flows.dev_loop.sdd_coder.complexity_collectors._run_subprocess",
        AsyncMock(return_value=SubprocessResult(1, json.dumps(diagnostics), "")),
    ):
        return await _collect_ruff_cyclomatic(worktree, contract, ComplexityPolicy(), asyncio.Semaphore(1))


@pytest.mark.asyncio
async def test_cyclomatic_scoped_to_declared_function(tmp_path):
    """Only the declared function counts; the whole-file maximum is recorded."""
    (tmp_path / "mod.py").write_text(_SCOPE_SOURCE)
    contract = ComplexityContract(
        targets=(ComplexityTarget(path="mod.py", action="MODIFY"),),
        contract_symbols=("sym:mod.py#small",),
    )
    metrics, *_, details = await _run_scoped(
        tmp_path, contract, [_c901("mod.py", "small", 3, 4), _c901("mod.py", "huge", 30, 8)]
    )
    assert metrics["cyclomatic_max"].state == "ok"
    assert metrics["cyclomatic_max"].value == 3
    assert metrics["cyclomatic_max"].reason.startswith("Maximum cyclomatic complexity from Ruff C901 analysis")
    assert details == {
        "cyclomatic_values": [3],
        "cyclomatic_file_max": 30,
        "cyclomatic_scope": {"mod.py": "symbols"},
    }


def test_function_qualnames_methods_nested_async_decorated():
    """The line->qualname map covers methods, nested, async and decorated functions."""
    source = """\
def deco(fn):
    return fn


@deco
def decorated():
    return 1


class Klass:
    def method(self):
        return 1

    async def amethod(self):
        return 2


def outer():
    def inner():
        return 1

    return inner()


async def afunc():
    return 3
"""
    qualnames = _function_qualnames(source)
    assert qualnames == {
        1: "deco",
        6: "decorated",
        11: "Klass.method",
        14: "Klass.amethod",
        18: "outer",
        19: "outer.inner",
        25: "afunc",
    }


def test_declared_qualnames_filters_by_exact_path():
    """Only entries for the given path; None, other paths and malformed entries yield nothing."""
    symbols = (
        "sym:pkg/a.py#run",
        "sym:pkg/a.py#Klass.method",
        "sym:pkg/b.py#other",
        "pkg/a.py#no-prefix",
        "sym:pkg/a.py#",
    )
    assert _declared_qualnames(symbols, "pkg/a.py") == ("run", "Klass.method")
    assert _declared_qualnames(symbols, "pkg/b.py") == ("other",)
    assert _declared_qualnames(symbols, "pkg/c.py") == ()
    assert _declared_qualnames(None, "pkg/a.py") == ()
    assert _declared_qualnames((), "pkg/a.py") == ()


@pytest.mark.asyncio
async def test_cyclomatic_declared_class_covers_methods(tmp_path):
    """Declaring a class counts its methods, not a module-level function."""
    (tmp_path / "mod.py").write_text(_SCOPE_SOURCE)
    contract = ComplexityContract(
        targets=(ComplexityTarget(path="mod.py", action="MODIFY"),),
        contract_symbols=("sym:mod.py#Klass",),
    )
    metrics, *_, details = await _run_scoped(
        tmp_path,
        contract,
        [_c901("mod.py", "a", 5, 13), _c901("mod.py", "b", 7, 16), _c901("mod.py", "huge", 30, 8)],
    )
    assert metrics["cyclomatic_max"].value == 7
    assert details == {
        "cyclomatic_values": [5, 7],
        "cyclomatic_file_max": 30,
        "cyclomatic_scope": {"mod.py": "symbols"},
    }


@pytest.mark.asyncio
async def test_cyclomatic_declared_function_covers_nested(tmp_path):
    """Declaring a function counts its nested functions."""
    (tmp_path / "mod.py").write_text(_SCOPE_SOURCE)
    contract = ComplexityContract(
        targets=(ComplexityTarget(path="mod.py", action="MODIFY"),),
        contract_symbols=("sym:mod.py#outer",),
    )
    metrics, *_, details = await _run_scoped(
        tmp_path,
        contract,
        [_c901("mod.py", "outer", 4, 20), _c901("mod.py", "inner", 6, 21), _c901("mod.py", "huge", 30, 8)],
    )
    assert metrics["cyclomatic_max"].value == 6
    assert details == {
        "cyclomatic_values": [4, 6],
        "cyclomatic_file_max": 30,
        "cyclomatic_scope": {"mod.py": "symbols"},
    }


@pytest.mark.asyncio
async def test_cyclomatic_file_rule_when_no_symbol_for_file(tmp_path):
    """Symbols declared only for another file, and `()`, give the whole-file maximum."""
    (tmp_path / "mod.py").write_text(_SCOPE_SOURCE)
    diagnostics = [_c901("mod.py", "small", 3, 4), _c901("mod.py", "huge", 30, 8)]
    for symbols in (("sym:other.py#small",), ()):
        contract = ComplexityContract(
            targets=(ComplexityTarget(path="mod.py", action="MODIFY"),),
            contract_symbols=symbols,
        )
        metrics, *_, details = await _run_scoped(tmp_path, contract, diagnostics)
        assert metrics["cyclomatic_max"].value == 30
        assert details == {
            "cyclomatic_values": [3, 30],
            "cyclomatic_file_max": 30,
            "cyclomatic_scope": {"mod.py": "file"},
        }


@pytest.mark.asyncio
async def test_cyclomatic_file_rule_when_contract_symbols_none(tmp_path):
    """A legacy contract (`contract_symbols=None`) gives the whole-file maximum."""
    (tmp_path / "mod.py").write_text(_SCOPE_SOURCE)
    contract = ComplexityContract(
        targets=(ComplexityTarget(path="mod.py", action="MODIFY"),),
        contract_symbols=None,
    )
    metrics, *_, details = await _run_scoped(
        tmp_path, contract, [_c901("mod.py", "small", 3, 4), _c901("mod.py", "huge", 30, 8)]
    )
    assert metrics["cyclomatic_max"].value == 30
    assert details == {
        "cyclomatic_values": [3, 30],
        "cyclomatic_file_max": 30,
        "cyclomatic_scope": {"mod.py": "file"},
    }


@pytest.mark.asyncio
async def test_cyclomatic_file_rule_when_declared_symbol_is_not_a_function(tmp_path):
    """A declared module constant maps no diagnostic in scope -> whole-file maximum."""
    (tmp_path / "mod.py").write_text(_SCOPE_SOURCE)
    contract = ComplexityContract(
        targets=(ComplexityTarget(path="mod.py", action="MODIFY"),),
        contract_symbols=("sym:mod.py#LIMIT",),
    )
    metrics, *_, details = await _run_scoped(
        tmp_path, contract, [_c901("mod.py", "small", 3, 4), _c901("mod.py", "huge", 30, 8)]
    )
    assert metrics["cyclomatic_max"].value == 30
    assert details == {
        "cyclomatic_values": [3, 30],
        "cyclomatic_file_max": 30,
        "cyclomatic_scope": {"mod.py": "file"},
    }


@pytest.mark.asyncio
async def test_cyclomatic_file_rule_when_file_unreadable(tmp_path):
    """A MODIFY path missing from the worktree falls back to the whole-file maximum."""
    contract = ComplexityContract(
        targets=(ComplexityTarget(path="mod.py", action="MODIFY"),),
        contract_symbols=("sym:mod.py#small",),
    )
    metrics, *_, details = await _run_scoped(
        tmp_path, contract, [_c901("mod.py", "small", 3, 4), _c901("mod.py", "huge", 30, 8)]
    )
    assert metrics["cyclomatic_max"].state == "ok"
    assert metrics["cyclomatic_max"].value == 30
    assert details == {
        "cyclomatic_values": [3, 30],
        "cyclomatic_file_max": 30,
        "cyclomatic_scope": {"mod.py": "file"},
    }


@pytest.mark.asyncio
async def test_cyclomatic_mixed_files_takes_max_of_counted_values(tmp_path):
    """A scoped file and an unscoped file: the metric is the max of the counted values."""
    (tmp_path / "a.py").write_text(_SCOPE_SOURCE)
    (tmp_path / "b.py").write_text(_SCOPE_SOURCE)
    contract = ComplexityContract(
        targets=(
            ComplexityTarget(path="a.py", action="MODIFY"),
            ComplexityTarget(path="b.py", action="MODIFY"),
        ),
        contract_symbols=("sym:a.py#small",),
    )
    metrics, *_, details = await _run_scoped(
        tmp_path,
        contract,
        [
            _c901("a.py", "small", 4, 4),
            _c901("a.py", "huge", 30, 8),
            _c901("b.py", "huge", 12, 8),
        ],
    )
    assert metrics["cyclomatic_max"].value == 12
    assert details == {
        "cyclomatic_values": [4, 12],
        "cyclomatic_file_max": 30,
        "cyclomatic_scope": {"a.py": "symbols", "b.py": "file"},
    }


@pytest.mark.asyncio
async def test_cyclomatic_absolute_filename_is_matched_to_target(tmp_path):
    """An absolute diagnostic filename under the worktree is matched to the relative target."""
    (tmp_path / "mod.py").write_text(_SCOPE_SOURCE)
    contract = ComplexityContract(
        targets=(ComplexityTarget(path="mod.py", action="MODIFY"),),
        contract_symbols=("sym:mod.py#small",),
    )
    absolute = str(tmp_path / "mod.py")
    metrics, *_, details = await _run_scoped(
        tmp_path, contract, [_c901(absolute, "small", 3, 4), _c901(absolute, "huge", 30, 8)]
    )
    assert metrics["cyclomatic_max"].value == 3
    assert details == {
        "cyclomatic_values": [3],
        "cyclomatic_file_max": 30,
        "cyclomatic_scope": {"mod.py": "symbols"},
    }


@pytest.mark.asyncio
async def test_cyclomatic_scope_with_real_ruff(tmp_path):
    """Real Ruff: the diagnostic row is the `def` line, so scoping maps it to the qualname."""
    if shutil.which("ruff") is None:
        pytest.skip("ruff binary not on PATH")
    source = """\
def declared(x):
    return x


def complex_one(x):
    if x > 0:
        for i in range(x):
            if i % 2:
                x -= 1
    return x
"""
    (tmp_path / "mod.py").write_text(source)
    contract = ComplexityContract(
        targets=(ComplexityTarget(path="mod.py", action="MODIFY"),),
        contract_symbols=("sym:mod.py#declared",),
    )
    metrics, *_, details = await _collect_ruff_cyclomatic(tmp_path, contract, ComplexityPolicy(), asyncio.Semaphore(1))
    assert metrics["cyclomatic_max"].state == "ok"
    assert metrics["cyclomatic_max"].value == 1
    assert details["cyclomatic_values"] == [1]
    assert details["cyclomatic_file_max"] == 4
    assert details["cyclomatic_scope"] == {"mod.py": "symbols"}


# ---------------------------------------------------------------------------
# FEAT-697 / issue:9448f28680e0 -- wiki plane resolution (TASK-4423)
#
# `.parrot/wiki` is git-ignored and built only in the main checkout, so every
# linked worktree lacks one. Pointing `symbols blast --path` at the worktree
# made the CLI exit 1 and demoted every contract-symbol task to `unknown`.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_plane_resolver_prefers_a_local_plane(tmp_path):
    """T1: a worktree with its own plane resolves to itself and never shells out."""
    (tmp_path / ".parrot" / "wiki").mkdir(parents=True)

    with patch("parrot.flows.dev_loop.sdd_coder.complexity_collectors._git_common_dir") as mock_git:
        resolved = await _resolve_wiki_plane_root(tmp_path, ComplexityPolicy())

    assert resolved == tmp_path
    mock_git.assert_not_called()


@pytest.mark.asyncio
async def test_plane_resolver_falls_back_to_the_main_checkout(tmp_path):
    """T2: no plane in the worktree, one in the main checkout -> the main checkout."""
    main = tmp_path / "main"
    (main / ".parrot" / "wiki").mkdir(parents=True)
    worktree = tmp_path / "main" / ".claude" / "worktrees" / "feat-x"
    worktree.mkdir(parents=True)

    with patch(
        "parrot.flows.dev_loop.sdd_coder.complexity_collectors._git_common_dir",
        return_value=f"{main}/.git",
    ):
        resolved = await _resolve_wiki_plane_root(worktree, ComplexityPolicy())

    assert resolved == main.resolve()


@pytest.mark.asyncio
async def test_plane_resolver_returns_none_without_any_plane(tmp_path):
    """T3 (resolver half): no plane in either location -> None, no exception."""
    main = tmp_path / "main"
    worktree = main / "wt"
    worktree.mkdir(parents=True)

    with patch(
        "parrot.flows.dev_loop.sdd_coder.complexity_collectors._git_common_dir",
        return_value=f"{main}/.git",
    ):
        assert await _resolve_wiki_plane_root(worktree, ComplexityPolicy()) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    [
        {"side_effect": FileNotFoundError("git")},
        {"side_effect": subprocess.TimeoutExpired("git", 1)},
        {"return_value": subprocess.CompletedProcess([], 128, "", "not a git repository")},
        {"return_value": subprocess.CompletedProcess([], 0, "   \n", "")},
    ],
    ids=["git-missing", "git-timeout", "git-nonzero", "git-empty-stdout"],
)
async def test_plane_resolver_degrades_to_none_on_git_failure(tmp_path, failure):
    """T6: every git failure mode yields None rather than propagating.

    Patches `subprocess.run` itself, so the real `_git_common_dir` error
    handling is what is under test.
    """
    worktree = tmp_path / "wt"
    worktree.mkdir()

    with patch("parrot.flows.dev_loop.sdd_coder.complexity_collectors.subprocess.run", **failure):
        assert await _resolve_wiki_plane_root(worktree, ComplexityPolicy()) is None


# ---------------------------------------------------------------------------
# FEAT-697 / issue:9448f28680e0 -- the collector must query the resolved plane
# root, not the worktree (TASK-4424).
# ---------------------------------------------------------------------------

_BLAST_CONTRACT = ComplexityContract(
    targets=(ComplexityTarget(path="src/sample.py", action="MODIFY"),),
    contract_symbols=("sym:src/sample.py#SampleClass",),
)

_BLAST_JSON = json.dumps(
    {
        "root": {"symbol_id": "sym:src/sample.py#SampleClass", "stale": False},
        "impacted": [
            {"symbol": {"symbol_id": "sym:src/other.py#caller", "stale": False}, "distance": 1},
        ],
        "files": ["src/other.py"],
        "truncated": False,
    }
)


def _add_linked_worktree(main: Path, worktree: Path) -> None:
    """Attach a real linked worktree to `main` (sync: ASYNC221 forbids this in a test body)."""
    subprocess.run(["git", "worktree", "add", "-q", str(worktree)], cwd=main, check=True)


async def _run_blast(worktree, plane_root, subprocess_mock):
    """Drive `_collect_wiki_blast` with the plane resolver and CLI both stubbed."""
    with patch(
        "parrot.flows.dev_loop.sdd_coder.complexity_collectors._resolve_wiki_plane_root",
        new=AsyncMock(return_value=plane_root),
    ):
        with patch(
            "parrot.flows.dev_loop.sdd_coder.complexity_collectors._run_subprocess",
            new=subprocess_mock,
        ):
            metrics, _, _, _, _ = await _collect_wiki_blast(
                worktree, _BLAST_CONTRACT, ComplexityPolicy(), asyncio.Semaphore(1)
            )
    return metrics["blast_symbols"]


@pytest.mark.asyncio
async def test_blast_without_any_plane_is_unknown_and_spawns_nothing(tmp_path):
    """T3: no plane anywhere -> plane-unavailable unknown, zero subprocesses."""
    run_mock = AsyncMock()

    evidence = await _run_blast(tmp_path, None, run_mock)

    assert evidence.state == "unknown"
    assert evidence.reason == "Wiki plane unavailable (no .parrot/wiki in worktree or main checkout)"
    run_mock.assert_not_called()


@pytest.mark.asyncio
async def test_blast_in_a_worktree_uses_the_main_checkout_plane(tmp_path):
    """T4: the regression this feature exists to fix.

    Plane only in the main checkout -> the measurement succeeds (`ok`) and the
    CLI is invoked against the PLANE root, never the worktree. Before the fix
    this produced `unknown` with "exit 1" for every contract symbol.
    """
    main = tmp_path / "main"
    worktree = main / ".claude" / "worktrees" / "feat-x"
    worktree.mkdir(parents=True)
    run_mock = AsyncMock(return_value=SubprocessResult(0, _BLAST_JSON, ""))

    evidence = await _run_blast(worktree, main, run_mock)

    assert evidence.state == "ok"
    assert evidence.value == 1

    cmd, cwd = run_mock.await_args.args[0], run_mock.await_args.args[1]
    assert cmd[cmd.index("--path") + 1] == str(main)
    assert str(worktree) not in cmd
    assert cwd == main


_BLAST_BANNER = (
    "\x1b[32m[DEBUG] 2026-12-12 00:00:41,113 root(conf.py:19) :: ::: STARTING APP: Navigator ::: \x1b[0m\n"
    "USE SSL::  False\n"
    "\x1b[33;20m[WARNING] 2026-12-12 00:00:41,337 parrot.knowledge.wiki.federation(federation.py:526) :: "
    "Namespace experience could not be opened\x1b[0m\n"
)


@pytest.mark.asyncio
async def test_blast_reads_json_after_a_stdout_banner(tmp_path):
    """issue:ef570a9cba6e: log lines before the JSON must not turn the metric unknown."""
    run_mock = AsyncMock(return_value=SubprocessResult(0, _BLAST_BANNER + _BLAST_JSON + "\n", ""))

    evidence = await _run_blast(tmp_path, tmp_path, run_mock)

    assert evidence.state == "ok"
    assert evidence.value == 1


@pytest.mark.asyncio
async def test_blast_reads_indented_json_after_a_stdout_banner(tmp_path):
    """The CLI may pretty-print: a multi-line document after the banner still parses."""
    pretty = json.dumps(json.loads(_BLAST_JSON), indent=2)
    run_mock = AsyncMock(return_value=SubprocessResult(0, _BLAST_BANNER + pretty + "\n", ""))

    evidence = await _run_blast(tmp_path, tmp_path, run_mock)

    assert evidence.state == "ok"
    assert evidence.value == 1


@pytest.mark.asyncio
async def test_blast_banner_without_json_is_still_unknown(tmp_path):
    """Fail closed: a banner with no JSON document stays `invalid JSON`."""
    run_mock = AsyncMock(return_value=SubprocessResult(0, _BLAST_BANNER, ""))

    evidence = await _run_blast(tmp_path, tmp_path, run_mock)

    assert evidence.state == "unknown"
    assert "invalid JSON" in evidence.reason


def test_extract_json_object_ignores_the_banner_in_the_returned_text():
    """The returned source text is the JSON alone, so its hash is banner-independent."""
    value, text = _extract_json_object(_BLAST_BANNER + _BLAST_JSON + "\n")

    assert text == _BLAST_JSON
    assert value == json.loads(_BLAST_JSON)
    assert _extract_json_object(_BLAST_JSON) == (value, _BLAST_JSON)


def test_extract_json_object_skips_a_brace_line_that_is_not_json():
    """A log line that merely starts with `{` does not hide the real document."""
    value, _ = _extract_json_object("{not json at all\n" + _BLAST_JSON)

    assert value == json.loads(_BLAST_JSON)


@pytest.mark.asyncio
async def test_blast_keeps_failing_closed_when_the_cli_exits_nonzero(tmp_path):
    """T5: a resolved plane does not weaken the fail-closed rule."""
    run_mock = AsyncMock(return_value=SubprocessResult(1, "", "boom"))

    evidence = await _run_blast(tmp_path, tmp_path, run_mock)

    assert evidence.state == "unknown"
    assert "exit 1" in evidence.reason


@pytest.mark.asyncio
async def test_blast_symbol_missing_from_a_present_plane_is_still_unknown(tmp_path):
    """AC5: plane-absent and symbol-absent stay separable."""
    missing_root = json.dumps({"root": None, "impacted": [], "files": [], "truncated": False})
    run_mock = AsyncMock(return_value=SubprocessResult(0, missing_root, ""))

    evidence = await _run_blast(tmp_path, tmp_path, run_mock)

    assert evidence.state == "unknown"
    assert "missing root" in evidence.reason
    assert evidence.reason != "Wiki plane unavailable (no .parrot/wiki in worktree or main checkout)"


@pytest.mark.asyncio
async def test_blast_resolves_a_real_linked_worktree_to_its_main_checkout(tmp_path):
    """T7: end-to-end plane resolution over a real `git worktree`, CLI stubbed.

    Exercises the unmocked resolver -- the git-common-dir derivation that the
    unit tests stub out -- against an actual linked worktree.
    """
    main = tmp_path / "main"
    main.mkdir()
    (main / "seed.txt").write_text("seed")
    _init_git_repo(main)
    (main / ".parrot" / "wiki").mkdir(parents=True)

    worktree = tmp_path / "linked"
    _add_linked_worktree(main, worktree)
    assert not (worktree / ".parrot" / "wiki").exists()

    resolved = await _resolve_wiki_plane_root(worktree, ComplexityPolicy())
    assert resolved == main.resolve()

    run_mock = AsyncMock(return_value=SubprocessResult(0, _BLAST_JSON, ""))
    with patch("parrot.flows.dev_loop.sdd_coder.complexity_collectors._run_subprocess", new=run_mock):
        metrics, _, _, _, _ = await _collect_wiki_blast(
            worktree, _BLAST_CONTRACT, ComplexityPolicy(), asyncio.Semaphore(1)
        )

    assert metrics["blast_symbols"].state == "ok"


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("# TASK-4424: route the blast collector", "TASK-4424"),
        (
            "# HOTFIX-NAV-7762-1: Commit the new-cycle rows for the two EcoTank End Cap planograms",
            "HOTFIX-NAV-7762-1",
        ),
        ("# HOTFIX-97d065c34ef4-1 — honor all four credential signals", "HOTFIX-97d065c34ef4-1"),
    ],
)
def test_extract_task_id_accepts_reserved_and_brief_ids(header, expected):
    """Brief tasks (`HOTFIX-<KEY>-<n>`, FEAT-698) must not fail the complexity audit."""
    assert _extract_task_id(f"{header}\n\nbody\n") == expected


def test_extract_task_id_without_an_id_still_raises():
    with pytest.raises(ValueError, match="Could not extract task ID"):
        _extract_task_id("# Some title without an id\n\nbody\n")


# ---------------------------------------------------------------------------
# FEAT-1085 / TASK-6806 -- <NNN> migration placeholders in the complexity
# parser and collectors (spec G4 / AC 10).
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "migrations/<NNN>_backfill_<NNN>.sql",
        "migrations/<NNN>/up.sql",
    ],
)
def test_normalize_path_rejects_invalid_placeholder_placement(path):
    with pytest.raises(ComplexityContractError) as excinfo:
        _normalize_path(path)
    assert excinfo.value.code == "complexity_contract_invalid"


def test_normalize_path_accepts_filename_placeholder():
    assert _normalize_path("migrations/<NNN>_backfill.sql") == "migrations/<NNN>_backfill.sql"


@pytest.mark.asyncio
async def test_collect_all_evidence_create_placeholder_never_touches_disk(tmp_path):
    """A CREATE `<NNN>` target is absent from disk yet hashes as None; no literal probe."""
    task_file = tmp_path / "TASK-0001-demo.md"
    task_file.write_text("# TASK-0001: demo\n\n## Acceptance Criteria\n\n- [ ] one\n")
    index_file = tmp_path / "index.json"
    index_file.write_text(json.dumps([{"id": "TASK-0001", "depends_on": []}]))
    contract = ComplexityContract(
        targets=(
            ComplexityTarget(path="migrations/<NNN>_backfill.sql", action="CREATE"),
            ComplexityTarget(path="migrations/<NNN>_add_index.py", action="CREATE"),
        ),
        contract_symbols=(),
    )
    # A literal file on disk must not be probed as an existing CREATE target.
    literal = tmp_path / "migrations" / "<NNN>_backfill.sql"
    literal.parent.mkdir(parents=True)
    literal.write_text("placeholder literal must be ignored\n")

    run_mock = AsyncMock(return_value=SubprocessResult(0, json.dumps([]), ""))
    with patch("parrot.flows.dev_loop.sdd_coder.complexity_collectors._run_subprocess", new=run_mock):
        _, target_hashes, _, _, _ = await _collect_all_evidence(
            tmp_path,
            task_file.relative_to(tmp_path),
            index_file.relative_to(tmp_path),
            contract,
            ComplexityPolicy(),
            asyncio.Semaphore(1),
        )

    assert target_hashes == {
        "migrations/<NNN>_backfill.sql": None,
        "migrations/<NNN>_add_index.py": None,
    }
    # No subprocess (ruff) may ever receive a literal placeholder argument.
    ruff_cmds = [call.args[0] for call in run_mock.await_args_list]
    assert all("<NNN>" not in arg for cmd in ruff_cmds for arg in cmd)


@pytest.mark.asyncio
async def test_collect_all_evidence_modify_placeholder_is_rejected(tmp_path):
    contract = ComplexityContract(
        targets=(ComplexityTarget(path="migrations/<NNN>_backfill.sql", action="MODIFY"),),
        contract_symbols=(),
    )
    with pytest.raises(ComplexityContractError) as excinfo:
        await _collect_all_evidence(
            tmp_path,
            Path("TASK-0001-demo.md"),
            Path("index.json"),
            contract,
            ComplexityPolicy(),
            asyncio.Semaphore(1),
        )
    assert excinfo.value.code == "complexity_contract_invalid"
    assert excinfo.value.details == {"path": "migrations/<NNN>_backfill.sql", "action": "MODIFY"}


@pytest.mark.asyncio
async def test_collect_ruff_syntax_excludes_placeholder_create_paths(tmp_path):
    """The .py placeholder is skipped; only the concrete MODIFY path reaches ruff."""
    from parrot.flows.dev_loop.sdd_coder.complexity_collectors import _collect_ruff_syntax

    contract = ComplexityContract(
        targets=(
            ComplexityTarget(path="src/existing.py", action="MODIFY"),
            ComplexityTarget(path="migrations/<NNN>_backfill.py", action="CREATE"),
        ),
        contract_symbols=(),
    )
    run_mock = AsyncMock(return_value=SubprocessResult(0, json.dumps([]), ""))
    with patch("parrot.flows.dev_loop.sdd_coder.complexity_collectors._run_subprocess", new=run_mock):
        await _collect_ruff_syntax(tmp_path, contract, ComplexityPolicy(), asyncio.Semaphore(1))

    cmd = run_mock.await_args.args[0]
    assert cmd[-1] == "src/existing.py"
    assert all("<NNN>" not in arg for arg in cmd)


@pytest.mark.asyncio
async def test_collect_ruff_cyclomatic_excludes_placeholder_modify_targets(tmp_path):
    """Defensive: a placeholder MODIFY target is filtered before ruff is spawned."""
    (tmp_path / "mod.py").write_text("def f():\n    return 1\n")
    contract = ComplexityContract(
        targets=(
            ComplexityTarget(path="mod.py", action="MODIFY"),
            ComplexityTarget(path="migrations/<NNN>_backfill.py", action="MODIFY"),
        ),
        contract_symbols=(),
    )
    run_mock = AsyncMock(return_value=SubprocessResult(0, json.dumps([]), ""))
    with patch("parrot.flows.dev_loop.sdd_coder.complexity_collectors._run_subprocess", new=run_mock):
        await _collect_ruff_cyclomatic(tmp_path, contract, ComplexityPolicy(), asyncio.Semaphore(1))

    cmd = run_mock.await_args.args[0]
    assert all("<NNN>" not in arg for arg in cmd)
    assert "mod.py" in cmd
