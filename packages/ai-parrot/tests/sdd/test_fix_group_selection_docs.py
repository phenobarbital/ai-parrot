"""FEAT-934 copy-to-fix selection and workflow distribution contracts."""

from __future__ import annotations

import ast
import importlib.util
import json
import re
import sys
from collections.abc import Iterator
from copy import deepcopy
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from parrot.knowledge.wiki.ledger.fix_planner import plan_fix_batch
from parrot.knowledge.wiki.ledger.listing import enrich_issue_listing

# Resolved from this file, not the process CWD: importing parrot may chdir() to the main checkout.
REPO_ROOT = Path(__file__).resolve().parents[4]
WORKFLOWS = (
    ".claude/commands/sdd-fix.md",
    ".agent/workflows/sdd-fix.md",
    ".agents/skills/sdd-fix/SKILL.md",
)
ASSETS_ROOT = "packages/ai-parrot/src/parrot/sdd/_assets"
PACKAGED = {
    ".claude/commands/sdd-fix.md": "claude/commands/sdd-fix.md",
    ".agent/workflows/sdd-fix.md": "agent/workflows/sdd-fix.md",
    ".agents/skills/sdd-fix/SKILL.md": "agents/skills/sdd-fix/SKILL.md",
}
ASSET_SYNC_SCRIPT = REPO_ROOT / "scripts" / "sdd" / "check_asset_sync.py"
GROUP_ID_RE = re.compile(r"fixgroup:[0-9a-f]{12}")
PYTHON_BLOCK_RE = re.compile(r"```python\n(?P<body>.*?)\n[ \t]*```", re.DOTALL)
ISSUE_SELECTOR = '`hits = [(g, i) for g in plan["groups"] for i in g["issues"] if i["issue_id"] == target]`'
TASK_FEATURES = {"TASK-111": "FEAT-900", "TASK-222": "FEAT-902"}
LINKED_MEMBERS = {"issue:000000000001", "issue:000000000002", "issue:000000000003"}
LIFECYCLE_RULES = (
    "a non-zero exit DROPS that issue and continues",
    "**Scope is fixed at claim time**",
    "**Close** — assert, prepare, confirm",
    "--action release-claim --root <root> --issue <issue-id>",
    "never pass `--force` and never add `--reviewed-orphan` automatically",
    "**SDD-lane hand-off**",
    "**Fast-lane failure**",
)


def _issue(
    number: int, kind: str, severity: str, discovered_from: str, about: list[str], status: str = "open"
) -> dict[str, Any]:
    """Build one synthetic ledger row in the shape ``LedgerService.list_issues`` returns.

    Args:
        number: Suffix of the 12-hex issue ID.
        kind: Ledger issue kind.
        severity: Ledger issue severity.
        discovered_from: Provenance reference.
        about: Symbol references that decide file grouping.
        status: Ledger status.

    Returns:
        The issue row.
    """
    return {
        "issue_id": f"issue:{number:012d}",
        "title": f"Synthetic issue {number}",
        "kind": kind,
        "severity": severity,
        "status": status,
        "discovered_from": discovered_from,
        "about": about,
        "claimed_by": "agent:other" if status == "claimed" else None,
    }


@pytest.fixture
def rows() -> list[dict[str, Any]]:
    """Return a transitive mixed-feature group, a second group, a singleton and a claimed row."""
    return [
        _issue(1, "bug", "major", "spec:FEAT-901", ["sym:packages/example/first.py#first"]),
        _issue(
            2,
            "tech_debt",
            "low",
            "task:TASK-111",
            ["sym:packages/example/first.py#second", "sym:packages/example/second.py#second"],
        ),
        _issue(3, "feature_gap", "minor", "review:TASK-222", ["sym:packages/example/second.py#third"]),
        _issue(4, "bug", "minor", "spec:FEAT-905", ["sym:packages/example/other.py#fourth"]),
        _issue(5, "tech_debt", "low", "spec:FEAT-905", ["sym:packages/example/other.py#fifth"]),
        _issue(6, "tech_debt", "low", "spec:FEAT-906", []),
        _issue(7, "bug", "minor", "spec:FEAT-907", ["sym:packages/example/first.py#claimed"], status="claimed"),
    ]


@pytest.fixture(scope="module")
def asset_sync() -> Iterator[ModuleType]:
    """Load the stdlib-only repository packaging helper under a private module name.

    Yields:
        The loaded ``scripts/sdd/check_asset_sync.py`` module.
    """
    assert ASSET_SYNC_SCRIPT.is_file(), ASSET_SYNC_SCRIPT
    name = "_feat934_check_asset_sync"
    spec = importlib.util.spec_from_file_location(name, ASSET_SYNC_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses resolve annotations through sys.modules
    try:
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.modules.pop(name, None)


def _read(relative: str) -> str:
    """Read a repository file as UTF-8 text.

    Args:
        relative: Path relative to the repository root.

    Returns:
        The file contents.
    """
    return (REPO_ROOT / relative).read_text(encoding="utf-8")


def _section(text: str, start: str, end: str) -> str:
    """Return the text from the unique ``start`` marker up to the first ``end`` marker after it.

    Args:
        text: Workflow document.
        start: Marker that opens the section; it must occur exactly once.
        end: Marker that closes the section.

    Returns:
        The section, including ``start``.
    """
    assert text.count(start) == 1, start
    begin = text.index(start)
    return text[begin : text.index(end, begin)]


def _published_selector(text: str) -> str:
    """Extract the group-selection statement published as the workflow's Python example.

    Args:
        text: Workflow document.

    Returns:
        The source of the single ``matches = ...`` statement.
    """
    statements = [
        line.strip()
        for match in PYTHON_BLOCK_RE.finditer(text)
        for line in match.group("body").splitlines()
        if line.strip().startswith("matches =")
    ]
    assert len(statements) == 1, statements
    return statements[0]


def _check_selector_shape(source: str) -> ast.Module:
    """Require ``matches = [g for g in plan["groups"] if g["group_id"] == target]`` up to formatting.

    Args:
        source: The extracted statement.

    Returns:
        The parsed module, safe to evaluate against a controlled plan and target.
    """
    tree = ast.parse(source, mode="exec")
    assert len(tree.body) == 1 and isinstance(tree.body[0], ast.Assign)
    statement = tree.body[0]
    assert [ast.dump(target) for target in statement.targets] == [ast.dump(ast.Name("matches", ast.Store()))]
    comprehension = statement.value
    assert isinstance(comprehension, ast.ListComp)
    assert ast.dump(comprehension.elt) == ast.dump(ast.Name("g", ast.Load()))
    assert len(comprehension.generators) == 1
    generator = comprehension.generators[0]
    assert ast.dump(generator.target) == ast.dump(ast.Name("g", ast.Store()))
    assert ast.dump(generator.iter) == ast.dump(
        ast.Subscript(ast.Name("plan", ast.Load()), ast.Constant("groups"), ast.Load())
    )
    assert not generator.is_async and len(generator.ifs) == 1
    condition = generator.ifs[0]
    assert isinstance(condition, ast.Compare)
    assert [type(op) for op in condition.ops] == [ast.Eq]
    assert ast.dump(condition.left) == ast.dump(
        ast.Subscript(ast.Name("g", ast.Load()), ast.Constant("group_id"), ast.Load())
    )
    assert [ast.dump(node) for node in condition.comparators] == [ast.dump(ast.Name("target", ast.Load()))]
    assert not any(isinstance(node, (ast.Call, ast.Attribute)) for node in ast.walk(tree))
    return tree


def _select(tree: ast.Module, plan: dict[str, Any], target: str) -> list[dict[str, Any]]:
    """Evaluate the checked selector with only ``plan`` and ``target`` in scope.

    Args:
        tree: Selector module returned by ``_check_selector_shape``.
        plan: FixPlan as the workflow parses it from JSON.
        target: Copied group target.

    Returns:
        The ``matches`` list the workflow would see.
    """
    namespace: dict[str, Any] = {"__builtins__": {}, "plan": plan, "target": target}
    exec(compile(tree, "<sdd-fix group selector>", "exec"), namespace)  # noqa: S102 - AST-checked above
    return namespace["matches"]


def _member_ids(group: dict[str, Any]) -> set[str]:
    """Return the issue IDs of one plan group.

    Args:
        group: FixPlan group as JSON.

    Returns:
        Member issue IDs.
    """
    return {issue["issue_id"] for issue in group["issues"]}


def _fresh_plan(rows: list[dict[str, Any]], **filters: Any) -> dict[str, Any]:
    """Build the FixPlan JSON that ``wikitoolkit ledger plan-fix --json`` prints for the open rows.

    Args:
        rows: Ledger snapshot.
        **filters: Planner filters; a group target uses none.

    Returns:
        The plan as parsed JSON.
    """
    open_rows = [row for row in rows if row["status"] == "open"]
    return plan_fix_batch(open_rows, generated_at="2026-12-02T00:00:00+00:00", **filters).model_dump(mode="json")


@pytest.mark.parametrize("relative", WORKFLOWS)
def test_copied_group_selects_all_members(relative: str, rows: list[dict[str, Any]]) -> None:
    """Evaluate the documented selector using a canonical copied listing ID."""
    selector = _check_selector_shape(_published_selector(_read(relative)))

    enriched = enrich_issue_listing(rows, task_features=TASK_FEATURES)
    displayed = [row for row in enriched if row["kind"] == "tech_debt"]  # a filtered `ledger list`
    copied = {row["issue_id"]: row["fix_group_id"] for row in displayed}
    target = copied["issue:000000000002"]
    assert GROUP_ID_RE.fullmatch(target), target

    plan = _fresh_plan(rows)
    assert plan["planner_version"] == "2"
    matches = _select(selector, plan, target)
    assert len(matches) == 1
    assert _member_ids(matches[0]) == LINKED_MEMBERS  # members hidden by the display filter are still selected
    assert {row["feature_id"] for row in enriched if row["issue_id"] in LINKED_MEMBERS} == {
        "FEAT-900",
        "FEAT-901",
        "FEAT-902",
    }
    unrelated = {issue for group in plan["groups"] if group is not matches[0] for issue in _member_ids(group)}
    assert unrelated == {"issue:000000000004", "issue:000000000005", "issue:000000000006"}
    assert not unrelated & _member_ids(matches[0])

    # A filtered plan regroups a subset under another ID, so the copied ID must never be looked up there.
    assert _select(selector, _fresh_plan(rows, kind="tech_debt"), target) == []

    group = matches[0]
    for wrong in (
        target[:-1],
        target.upper(),
        target.removeprefix("fixgroup:"),
        f"{target} ",
        group["suggested_slug"],
        "issue:000000000002",
        "FEAT-901",
    ):
        assert _select(selector, plan, wrong) == [], wrong

    stale_rows = deepcopy(rows)
    stale_rows[2]["status"] = "claimed"  # issue 3 leaves the open pool, so the group's membership hash changes
    stale_plan = _fresh_plan(stale_rows)
    assert _select(selector, stale_plan, target) == []
    refreshed = {row["issue_id"]: row["fix_group_id"] for row in enrich_issue_listing(stale_rows, task_features={})}
    renewed = _select(selector, stale_plan, refreshed["issue:000000000002"])
    assert [_member_ids(match) for match in renewed] == [{"issue:000000000001", "issue:000000000002"}]

    duplicated = deepcopy(plan)
    duplicated["groups"].append(deepcopy(group))
    assert len(_select(selector, duplicated, target)) == 2  # the workflow must stop on more than one match


@pytest.mark.parametrize("relative", WORKFLOWS)
def test_group_selection_guards(relative: str) -> None:
    """Keep version, argument, missing/duplicate-match and claim guards explicit."""
    text = _read(relative)
    prefix = "$" if relative.startswith(".agents/") else "/"

    usage = _section(text, "## Usage", "## Steps")
    for form in (
        "sdd-fix                          # interactive picker",
        "sdd-fix <issue-id>               # non-interactive: that issue's whole group",
        "sdd-fix fixgroup:<12 lowercase hex>  # non-interactive: that exact whole open group",
        "sdd-fix --top N                  # non-interactive: first N groups",
        "sdd-fix ... --kind K --severity S --lane fast|sdd",
    ):
        assert f"\n{prefix}{form}" in usage, form
    assert "a fixgroup: target is never combined with --kind/--severity/--top/--lane" in usage

    plan_select = _section(text, "1. **Plan**", "3. **Claim**")
    ordered_guards = (
        're.fullmatch(r"fixgroup:[0-9a-f]{12}", target)',
        "`--kind`, `--severity`, `--top` or `--lane` is refused with a non-zero exit before anything is claimed",
        "with no filter and no lane override — a fresh unfiltered plan",
        "never pass it through `normalize_issue_id()`",
        ISSUE_SELECTOR,
        "```python\n",
        'Require a successful exit and `planner_version == "2"` before selecting or claiming anything.',
        "stop with an error before evaluating the selection expression",
        "2. **Select**",
        "check `len(matches)` before selecting anything",
        "`0`: a no-op, not an error",
        "rerun `wikitoolkit ledger list`",
        "more than `1`: a malformed or ambiguous plan. Stop with an error and claim nothing.",
        "exactly `1`: select every issue of that group and nothing from any other group.",
    )
    positions = []
    for guard in ordered_guards:
        assert plan_select.count(guard) == 1, guard
        positions.append(plan_select.index(guard))
    assert positions == sorted(positions)
    assert "pass\n   `--kind/--severity/--lane` through" in plan_select  # legacy forms keep their filters

    claim_onward = text[text.index("3. **Claim**") :]
    for rule in LIFECYCLE_RULES:
        assert rule in claim_onward, rule
    assert "fixgroup" not in claim_onward  # the per-issue lifecycle is shared, never forked for group targets


@pytest.mark.parametrize("relative", WORKFLOWS)
def test_packaged_group_selection_matches_source(relative: str, asset_sync: ModuleType) -> None:
    """Require the corresponding packaged bytes and preserved lifecycle protocol."""
    asset = REPO_ROOT / ASSETS_ROOT / PACKAGED[relative]
    source_bytes = (REPO_ROOT / relative).read_bytes()
    asset_bytes = asset.read_bytes()
    assert asset_bytes == asset_sync.packaged_bytes(source_bytes)

    shipped = asset_bytes.decode("utf-8")
    assert _published_selector(shipped) == _published_selector(source_bytes.decode("utf-8"))
    assert "fixgroup:<12 lowercase hex>" in shipped
    for rule in LIFECYCLE_RULES:
        assert rule in shipped, rule

    manifest = json.loads((REPO_ROOT / ASSETS_ROOT / "manifest.json").read_text(encoding="utf-8"))
    shipped_targets = {entry["source"]: entry["target"] for entry in manifest["assets"]}
    assert shipped_targets[PACKAGED[relative]] == relative
