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
