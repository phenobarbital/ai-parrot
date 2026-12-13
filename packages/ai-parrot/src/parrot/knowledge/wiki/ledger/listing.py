"""Pure ledger listing metadata and text rendering."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from parrot.knowledge.wiki.ledger.fix_planner import plan_fix_batch

_SPEC_SOURCE_RE = re.compile(r"^spec:(FEAT-\d+)$")
_TASK_SOURCE_RE = re.compile(r"^(?:task|review):(TASK-\d+)$")
_FEATURE_ID_RE = re.compile(r"^FEAT-\d+$")
_GROUP_FIX_HINT = "Fix a group: $sdd-fix <fixgroup:id> (all open members; list filters do not limit the fix)."
# One run of line breaks (every boundary str.splitlines() honours) with the blanks around it.
_LINE_BREAK_RUN_RE = re.compile(r"(?:[ \t]*[\n\r\v\f\x1c\x1d\x1e\x85  ])+[ \t]*")


def _single_line(text: Any) -> str:
    """Flatten free text so one issue always renders as exactly one output line.

    Args:
        text: A free-text row value such as a title or claimant.

    Returns:
        The text unchanged when it has no line break; otherwise each run of line
        breaks (with its surrounding blanks) collapsed to one space, then stripped.
    """
    value = str(text)
    if not _LINE_BREAK_RUN_RE.search(value):
        return value
    return _LINE_BREAK_RUN_RE.sub(" ", value).strip()


def enrich_issue_listing(
    rows: Sequence[Mapping[str, Any]], *, task_features: Mapping[str, str]
) -> list[dict[str, Any]]:
    """Copy issue rows and add canonical open-pool group and source feature IDs.

    Args:
        rows: Complete issue snapshot before display filtering.
        task_features: Unambiguous task-to-feature ownership mapping.

    Returns:
        Rows in original order with nullable fix_group_id and feature_id.
    """
    open_rows = [row for row in rows if row.get("status") == "open"]
    plan = plan_fix_batch(open_rows)
    group_ids = {issue.issue_id: group.group_id for group in plan.groups for issue in group.issues}

    enriched_rows: list[dict[str, Any]] = []
    for row in rows:
        copied_row = dict(row)
        discovered_from = row.get("discovered_from")
        feature_id: str | None = None
        if isinstance(discovered_from, str):
            if match := _SPEC_SOURCE_RE.fullmatch(discovered_from):
                feature_id = match.group(1)
            elif match := _TASK_SOURCE_RE.fullmatch(discovered_from):
                mapped_feature = task_features.get(match.group(1))
                if isinstance(mapped_feature, str) and _FEATURE_ID_RE.fullmatch(mapped_feature):
                    feature_id = mapped_feature

        copied_row["fix_group_id"] = group_ids.get(row.get("issue_id")) if row.get("status") == "open" else None
        copied_row["feature_id"] = feature_id
        enriched_rows.append(copied_row)
    return enriched_rows


def render_issue_listing(rows: Sequence[Mapping[str, Any]]) -> str:
    """Render issue rows and one optional group-fix hint without a trailing newline.

    Args:
        rows: Display-selected rows; legacy rows may lack the additive keys.

    Returns:
        Spec §2 text, or 'No matching issues.' when empty. Line breaks inside a
        title or claimant are flattened so every issue stays on one line.
    """
    if not rows:
        return "No matching issues."

    rendered_rows: list[str] = []
    has_group = False
    for row in rows:
        group_id = row.get("fix_group_id") or "-"
        feature_id = row.get("feature_id") or "-"
        has_group = has_group or group_id != "-"
        claimed = f" — claimed by {_single_line(row['claimed_by'])}" if row["status"] == "claimed" else ""
        rendered_rows.append(
            f"{row['issue_id']} [{row['severity']}] {row['status']} {_single_line(row['title'])} ({row['kind']}){claimed} "
            f"group={group_id} feature={feature_id}"
        )
    if has_group:
        rendered_rows.append(_GROUP_FIX_HINT)
    return "\n".join(rendered_rows)
