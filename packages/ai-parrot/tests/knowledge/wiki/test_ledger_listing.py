"""FEAT-934 pure listing and rendering contracts."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from parrot.knowledge.wiki.ledger.fix_planner import plan_fix_batch
from parrot.knowledge.wiki.ledger.listing import enrich_issue_listing, render_issue_listing


@pytest.fixture
def rows() -> list[dict[str, Any]]:
    """Return a synthetic open chain, singleton and non-open rows."""
    return [
        {
            "issue_id": "issue:000000000001",
            "title": "First linked issue",
            "kind": "bug",
            "severity": "major",
            "status": "open",
            "discovered_from": "spec:FEAT-901",
            "about": ["sym:packages/example/first.py#first"],
            "claimed_by": None,
        },
        {
            "issue_id": "issue:000000000002",
            "title": "Second linked issue",
            "kind": "tech_debt",
            "severity": "low",
            "status": "open",
            "discovered_from": "task:TASK-111",
            "about": ["sym:packages/example/first.py#second", "sym:packages/example/second.py#second"],
            "claimed_by": None,
        },
        {
            "issue_id": "issue:000000000003",
            "title": "Third linked issue",
            "kind": "feature_gap",
            "severity": "minor",
            "status": "open",
            "discovered_from": "review:TASK-222",
            "about": ["sym:packages/example/second.py#third"],
            "claimed_by": None,
        },
        {
            "issue_id": "issue:000000000004",
            "title": "Singleton with a deliberately long title that must never be truncated during rendering",
            "kind": "tech_debt",
            "severity": "low",
            "status": "open",
            "discovered_from": "spec:FEAT-902",
            "about": [],
            "claimed_by": None,
        },
        {
            "issue_id": "issue:000000000005",
            "title": "Claimed issue",
            "kind": "bug",
            "severity": "minor",
            "status": "claimed",
            "discovered_from": "spec:FEAT-903",
            "about": ["sym:packages/example/first.py#claimed"],
            "claimed_by": "agent:other",
        },
        {
            "issue_id": "issue:000000000006",
            "title": "Closed issue",
            "kind": "bug",
            "severity": "minor",
            "status": "closed",
            "discovered_from": "task:TASK-333",
            "about": ["sym:packages/example/closed.py#closed"],
            "claimed_by": None,
        },
        {
            "issue_id": "issue:000000000007",
            "title": "Superseded issue",
            "kind": "bug",
            "severity": "minor",
            "status": "superseded",
            "discovered_from": "review:TASK-444",
            "about": ["sym:packages/example/superseded.py#superseded"],
            "claimed_by": None,
        },
        {
            "issue_id": "issue:000000000008",
            "title": "Malformed source",
            "kind": "bug",
            "severity": "minor",
            "status": "open",
            "discovered_from": "spec:feat-904",
            "about": ["sym:packages/example/malformed.py#source"],
            "claimed_by": None,
        },
        {
            "issue_id": "issue:000000000009",
            "title": "Planner rejected issue",
            "kind": "unsupported",
            "severity": "minor",
            "status": "open",
            "discovered_from": "task:TASK-999",
            "about": ["sym:packages/example/rejected.py#kind"],
            "claimed_by": None,
        },
    ]


def test_enrichment_matches_full_open_plan(rows: list[dict[str, Any]]) -> None:
    """Match canonical planner IDs including transitive members and singletons."""
    expected = {
        issue.issue_id: group.group_id
        for group in plan_fix_batch([row for row in rows if row["status"] == "open"]).groups
        for issue in group.issues
    }

    enriched = enrich_issue_listing(rows, task_features={})

    assert [row["issue_id"] for row in enriched] == [row["issue_id"] for row in rows]
    assert {row["issue_id"]: row["fix_group_id"] for row in enriched if row["status"] == "open"} == {
        row["issue_id"]: expected.get(row["issue_id"]) for row in rows if row["status"] == "open"
    }
    assert enriched[0]["fix_group_id"] == enriched[1]["fix_group_id"] == enriched[2]["fix_group_id"]
    assert enriched[3]["fix_group_id"] != enriched[0]["fix_group_id"]
    assert all(row["fix_group_id"] is None for row in enriched if row["status"] != "open")
    assert enriched[-1]["fix_group_id"] is None


def test_source_feature_identity(rows: list[dict[str, Any]]) -> None:
    """Resolve direct and mapped sources independently of group membership."""
    enriched = enrich_issue_listing(
        rows,
        task_features={
            "TASK-111": "FEAT-911",
            "TASK-222": "FEAT-912",
            "TASK-333": "not-a-feature",
            "TASK-444": "FEAT-914",
            "TASK-999": "FEAT-919",
        },
    )

    assert [row["feature_id"] for row in enriched] == [
        "FEAT-901",
        "FEAT-911",
        "FEAT-912",
        "FEAT-902",
        "FEAT-903",
        None,
        "FEAT-914",
        None,
        "FEAT-919",
    ]


def test_input_immutability(rows: list[dict[str, Any]]) -> None:
    """Keep inputs unchanged across enrichment and rendering."""
    original = deepcopy(rows)

    enriched = enrich_issue_listing(rows, task_features={"TASK-111": "FEAT-911"})
    render_issue_listing(enriched)

    assert rows == original
    assert [row["issue_id"] for row in rows] == [row["issue_id"] for row in original]
    assert all(result is not source for result, source in zip(enriched, rows, strict=True))


def test_render_issue_listing(rows: list[dict[str, Any]]) -> None:
    """Render all identifiers, claim information and exactly one group hint."""
    enriched = enrich_issue_listing(rows, task_features={"TASK-111": "FEAT-911", "TASK-222": "FEAT-912"})
    group_id = enriched[0]["fix_group_id"]
    singleton_group_id = enriched[3]["fix_group_id"]

    rendered = render_issue_listing(enriched)

    assert rendered == (
        f"issue:000000000001 [major] open First linked issue (bug) group={group_id} feature=FEAT-901\n"
        f"issue:000000000002 [low] open Second linked issue (tech_debt) group={group_id} feature=FEAT-911\n"
        f"issue:000000000003 [minor] open Third linked issue (feature_gap) group={group_id} feature=FEAT-912\n"
        "issue:000000000004 [low] open Singleton with a deliberately long title that must never be truncated during "
        f"rendering (tech_debt) group={singleton_group_id} feature=FEAT-902\n"
        "issue:000000000005 [minor] claimed Claimed issue (bug) — claimed by agent:other group=- feature=FEAT-903\n"
        "issue:000000000006 [minor] closed Closed issue (bug) group=- feature=-\n"
        "issue:000000000007 [minor] superseded Superseded issue (bug) group=- feature=-\n"
        "issue:000000000008 [minor] open Malformed source (bug) group=fixgroup:76235a981515 feature=-\n"
        "issue:000000000009 [minor] open Planner rejected issue (unsupported) group=- feature=-\n"
        "Fix a group: $sdd-fix <fixgroup:id> (all open members; list filters do not limit the fix)."
    )
    assert rendered.count("Fix a group:") == 1
    assert not rendered.endswith("\n")


def test_render_empty_and_legacy_rows() -> None:
    """Handle no matches and missing additive keys without misleading IDs."""
    assert render_issue_listing([]) == "No matching issues."
    assert (
        render_issue_listing(
            [
                {
                    "issue_id": "issue:legacy",
                    "severity": "minor",
                    "status": "claimed",
                    "title": "Legacy row",
                    "kind": "bug",
                    "claimed_by": "agent:legacy",
                }
            ]
        )
        == "issue:legacy [minor] claimed Legacy row (bug) — claimed by agent:legacy group=- feature=-"
    )
