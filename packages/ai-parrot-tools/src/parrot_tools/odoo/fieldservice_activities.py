"""OCA field-service activities (FEAT-1044): probe, snapshot, refusal rules and approval text.

Private helpers of ``OdooFieldServiceToolkit``; no tools live here. Write helpers are added by TASK-6570.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import ValidationError

from .fieldservice_returns import Execute
from .models.fieldservice_entities import FsmActivity

ACTIVITY_FIELDS = ["name", "required", "state", "sequence", "completed_by", "completed_on", "fsm_order_id"]
NAME_MAX = 80
_DETAIL_MAX = 200
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_NULLABLE = ("name", "completed_by", "completed_on", "sequence")


def support_status(metadata: Mapping[str, Any] | Exception) -> Literal["supported", "unsupported", "unreadable"]:
    """Classify the ``fields_get('fsm.activity')`` outcome (§2.1).

    An exception → "unreadable" (never cached by the caller); a mapping missing any ACTIVITY_FIELDS (including an
    empty or non-mapping answer) → "unsupported"; otherwise "supported".
    """
    if isinstance(metadata, Exception):
        return "unreadable"
    if not isinstance(metadata, Mapping) or any(field not in metadata for field in ACTIVITY_FIELDS):
        return "unsupported"
    return "supported"


def to_activity(row: Mapping[str, Any]) -> FsmActivity:
    """Normalize one wire row: Odoo ``False`` → None for _NULLABLE; drop ``fsm_order_id``; keep other extras."""
    data = dict(row)
    data.pop("fsm_order_id", None)
    for key in _NULLABLE:
        if data.get(key) is False:
            data[key] = None
    return FsmActivity.model_validate(data)


async def read_activities(execute: Execute, order_id: int) -> list[FsmActivity]:
    """ONE unpaginated search_read of the order's activities, ordered ``sequence, id``.

    Raises ``ValueError`` when a row does not validate (e.g. unknown state) so the caller reports "unreadable".
    """
    rows = await execute(
        "fsm.activity",
        "search_read",
        [[("fsm_order_id", "=", order_id)]],
        {"fields": ACTIVITY_FIELDS, "order": "sequence, id"},
    )
    try:
        return [to_activity(row) for row in rows or []]
    except ValidationError as exc:
        raise ValueError("unreadable fsm.activity row") from exc


def pending_required(activities: Sequence[FsmActivity]) -> list[FsmActivity]:
    """Required activities in state ``todo``, snapshot order."""
    return [a for a in activities if a.required and a.state == "todo"]


def clean_name(name: str | None) -> str:
    """Strip control characters, collapse whitespace, cut to NAME_MAX with "…"; "" when nothing is left."""
    if not name:
        return ""
    text = " ".join(_CONTROL.sub(" ", str(name)).split())
    if len(text) > NAME_MAX:
        text = text[: NAME_MAX - 1].rstrip() + "…"
    return text


def refuse_activities(
    activities: Sequence[FsmActivity], requested: Sequence[int], *, require_all_required: bool
) -> tuple[str, list[str], str | None] | None:
    """§2.4 rules in order; None = may proceed, else ``(status, warnings, detail)``.

    not in snapshot → ("conflict", ["activity_not_in_order:<id>"]); not todo → ("conflict", ["activity_not_todo:<id>"]);
    clean_name empty → ("conflict", ["activity_unreadable:<id>"]); require_all_required and a required todo
    activity not requested → ("blocked", ["activities_pending"], "Pending required activities: <names>") with the
    detail cut to 200 chars. Atomic: the first failing rule decides, nothing is partly accepted.
    """
    by_id = {a.id: a for a in activities}
    for rid in requested:
        if rid not in by_id:
            return "conflict", [f"activity_not_in_order:{rid}"], None
    for rid in requested:
        if by_id[rid].state != "todo":
            return "conflict", [f"activity_not_todo:{rid}"], None
    for rid in requested:
        if not clean_name(by_id[rid].name):
            return "conflict", [f"activity_unreadable:{rid}"], None
    if require_all_required:
        missing = [a for a in pending_required(activities) if a.id not in set(requested)]
        if missing:
            names = ", ".join(clean_name(a.name) or f"#{a.id}" for a in missing)
            return "blocked", ["activities_pending"], f"Pending required activities: {names}"[:_DETAIL_MAX]
    return None


def summary_items(activities: Sequence[FsmActivity], requested: Sequence[int]) -> str:
    """``"<a> (#<id>); <b> (#<id>)"`` — clean names in snapshot order, each with its id (§2.6)."""
    wanted = set(requested)
    return "; ".join(f"{clean_name(a.name)} (#{a.id})" for a in activities if a.id in wanted)


def changed_after_approval(
    before: Sequence[FsmActivity],
    after: Sequence[FsmActivity] | None,
    requested: Sequence[int],
    *,
    compare_required: bool,
) -> bool:
    """Exactly §2.7 (the only definition).

    ``after`` None (unreadable) → True; a requested id missing, its clean_name changed or not ``todo`` → True;
    ``compare_required`` (complete_fso only) and the ``(id, state)`` set of required activities differs → True.
    Unrequested optional activities are ignored.
    """
    if after is None:
        return True
    old = {a.id: a for a in before}
    new = {a.id: a for a in after}
    for rid in requested:
        now, was = new.get(rid), old.get(rid)
        if now is None or was is None or clean_name(now.name) != clean_name(was.name) or now.state != "todo":
            return True
    if compare_required:
        return {(a.id, a.state) for a in before if a.required} != {(a.id, a.state) for a in after if a.required}
    return False
