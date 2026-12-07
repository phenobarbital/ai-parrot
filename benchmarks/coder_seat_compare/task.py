"""Benchmark task: re-implement translate() and its helpers against the pinned tests (FEAT-964)."""

from __future__ import annotations

import ast
import hashlib
from pathlib import Path
from typing import Sequence

TARGET_FUNCTIONS: tuple[str, ...] = ("translate", "_repair_unprefixed_id", "_is_bedrock_id", "_public_ids_for")
SOURCE_FILE = "packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py"
TEST_FILE = "packages/ai-parrot/tests/models/test_bedrock_models.py"

_WORKSPACE_FILES: tuple[str, ...] = ("models.py", "test_bedrock_models.py", "conftest.py", "TASK.md")

_SHIM_CONFTEST = '''"""Load ./models.py as parrot.clients.amazon.models so the pinned tests exercise it."""
import importlib.util
import pathlib
import sys

import types

for _name in ("parrot", "parrot.clients", "parrot.clients.amazon"):
    _package = types.ModuleType(_name)
    _package.__path__ = []
    sys.modules[_name] = _package
    if "." in _name:
        _parent, _child = _name.rsplit(".", 1)
        setattr(sys.modules[_parent], _child, _package)
_amazon_pkg = sys.modules["parrot.clients.amazon"]

_PATH = pathlib.Path(__file__).with_name("models.py")
_SPEC = importlib.util.spec_from_file_location("parrot.clients.amazon.models", _PATH)
_MODULE = importlib.util.module_from_spec(_SPEC)
sys.modules["parrot.clients.amazon.models"] = _MODULE
_SPEC.loader.exec_module(_MODULE)
_amazon_pkg.models = _MODULE
'''

_TASK_TEXT = """# Task

`models.py` in this directory maps public Amazon Bedrock model ids to Bedrock model ids.
The bodies of four functions were removed and replaced with `raise NotImplementedError`:
`translate`, `_repair_unprefixed_id`, `_is_bedrock_id` and `_public_ids_for`.
Implement them. Their signatures and docstrings, the tables in the module and
`test_bedrock_models.py` are the specification.

Rules:
- Edit only `models.py`. Do not edit `test_bedrock_models.py` or `conftest.py`.
- Do not change any table, constant or other function in `models.py`.
- Check your work with: `python -m pytest -q test_bedrock_models.py`
- Stop when every test passes, or when you cannot make more progress.
"""


def blank_functions(source: str, names: Sequence[str]) -> str:
    """Return *source* with the body of each named top-level function replaced by
    ``raise NotImplementedError``, keeping its signature and docstring.

    Raises:
        ValueError: When a name is not a top-level function of *source*.
    """
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    found = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names}
    missing = [name for name in names if name not in found]
    if missing:
        raise ValueError(f"functions not found at module level: {missing}")
    for node in sorted(found.values(), key=lambda n: n.lineno, reverse=True):
        body_start = 0
        if node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant):
            if isinstance(node.body[0].value.value, str):
                body_start = 1

        if body_start < len(node.body):
            first_statement = node.body[body_start]
            start_line = first_statement.lineno - 1
            indent = " " * first_statement.col_offset
            end_line = node.end_lineno
            lines[start_line:end_line] = [f"{indent}raise NotImplementedError\n"]
        else:
            indent = " " * (node.col_offset + 4)
            lines[node.end_lineno : node.end_lineno] = [f"{indent}raise NotImplementedError\n"]
    return "".join(lines)


def materialize(repo_root: Path, workdir: Path) -> str:
    """Write the workspace (blanked models.py, the pinned test file, the shim conftest.py and
    TASK.md) into *workdir* and return the sha256 of the four files.

    Raises:
        ValueError: When *workdir* is inside *repo_root* or is not empty.
    """
    repo_root, workdir = repo_root.resolve(), workdir.resolve()
    if workdir.is_relative_to(repo_root):
        raise ValueError(f"workdir {workdir} must be outside the repository {repo_root}")
    if workdir.exists() and any(workdir.iterdir()):
        raise ValueError(f"workdir {workdir} is not empty")
    workdir.mkdir(parents=True, exist_ok=True)
    source = (repo_root / SOURCE_FILE).read_text(encoding="utf-8")
    contents = {
        "models.py": blank_functions(source, TARGET_FUNCTIONS),
        "test_bedrock_models.py": (repo_root / TEST_FILE).read_text(encoding="utf-8"),
        "conftest.py": _SHIM_CONFTEST,
        "TASK.md": _TASK_TEXT,
    }
    digest = hashlib.sha256()
    for name in _WORKSPACE_FILES:
        (workdir / name).write_text(contents[name], encoding="utf-8")
        digest.update(name.encode() + b"\0" + contents[name].encode())
    return digest.hexdigest()
