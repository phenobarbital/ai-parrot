"""OCA field-service activities (FEAT-1044): probe, snapshot, refusal rules and approval text.

Private helpers of ``OdooFieldServiceToolkit``; no tools live here. Write helpers are added by TASK-6570.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal

from pydantic import ValidationError

from .fieldservice_returns import Execute
from .models.fieldservice_entities import FsmActivity
from .models.fieldservice_envelopes import FsmActivityOutcome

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


async def representative_user(execute: Execute, person_id: int) -> tuple[int | None, str | None, str | None]:
    """``(user_id, display name, warning)`` for the order's fsm.person (§2.8).

    fsm.person.partner_id → res.users [("partner_id", "=", partner), ("share", "=", False)] (active by default).
    Exactly one → that user; zero/several or no partner → (None, None, "completed_by_unresolved");
    any read exception → (None, None, "completed_by_unreadable").
    """
    try:
        rows = await execute("fsm.person", "read", [[person_id]], {"fields": ["partner_id"]})
        partner = (rows[0].get("partner_id") if rows else None) or None
        partner_id = partner[0] if isinstance(partner, (list, tuple)) and partner else None
        if not isinstance(partner_id, int) or isinstance(partner_id, bool):
            return None, None, "completed_by_unresolved"
        users = await execute(
            "res.users",
            "search_read",
            [[("partner_id", "=", partner_id), ("share", "=", False)]],
            {"fields": ["name"], "limit": 2},
        )
    except Exception:  # noqa: BLE001 — any read problem (ACL, transport) is reported, never guessed around
        return None, None, "completed_by_unreadable"
    if not isinstance(users, list) or len(users) != 1:
        return None, None, "completed_by_unresolved"
    return users[0]["id"], clean_name(users[0].get("name")) or None, None


async def _read_state(execute: Execute, activity_id: int) -> str | None:
    """The activity's state after action_done; None when the record is missing. Raises on read failure."""
    rows = await execute("fsm.activity", "read", [[activity_id]], {"fields": ["state"]})
    return rows[0].get("state") if rows else None


async def _one_activity(
    execute: Execute,
    activity: FsmActivity,
    *,
    answered: Callable[[Exception], bool],
    user_message: Callable[[Exception], str | None],
) -> FsmActivityOutcome:
    """One action_done + mandatory read-back, mapped by the §2.9 matrix (never retried)."""
    raised: Exception | None = None
    try:
        await execute("fsm.activity", "action_done", [[activity.id]])
    except Exception as exc:  # noqa: BLE001 — XML-RPC faults AFTER committing (F008): read back decides
        raised = exc
    name = clean_name(activity.name) or None

    def outcome(kind: str, warnings: list[str] | None = None, detail: str | None = None) -> FsmActivityOutcome:
        return FsmActivityOutcome(
            activity_id=activity.id, name=name, outcome=kind, warnings=warnings or [], detail=detail  # type: ignore[arg-type]
        )

    try:
        state = await _read_state(execute, activity.id)
    except Exception:  # noqa: BLE001
        return outcome("unknown", ["verification_failed"])
    if state == "done":
        return outcome("done", ["action_done_no_response"] if raised else [])
    if state != "todo":
        return outcome("unknown", [f"unexpected_state:{state}" if state else "activity_missing"])
    if raised is None:
        return outcome("error", ["action_done_no_effect"])
    if answered(raised):
        return outcome("error", [], user_message(raised))
    return outcome("unknown", ["outcome_unknown"])


async def _attribute(execute: Execute, outcome: FsmActivityOutcome, author_id: int) -> FsmActivityOutcome:
    """Write completed_by after a verified done, ALWAYS read it back (§2.9 step 2)."""
    try:
        await execute("fsm.activity", "write", [[outcome.activity_id], {"completed_by": author_id}])
    except Exception:  # noqa: BLE001 — the read-back below decides, even when the write raised
        pass
    try:
        rows = await execute("fsm.activity", "read", [[outcome.activity_id]], {"fields": ["completed_by"]})
    except Exception:  # noqa: BLE001
        return outcome.model_copy(update={"warnings": [*outcome.warnings, "author_unverified"]})
    value = rows[0].get("completed_by") if rows else None
    current = value[0] if isinstance(value, (list, tuple)) and value else value
    if current == author_id:
        return outcome.model_copy(update={"completed_by": value})
    return outcome.model_copy(update={"warnings": [*outcome.warnings, "author_not_set"]})


async def apply_activities(
    execute: Execute,
    activities: Sequence[FsmActivity],
    requested: Sequence[int],
    *,
    author_id: int | None,
    answered: Callable[[Exception], bool],
    user_message: Callable[[Exception], str | None],
) -> list[FsmActivityOutcome]:
    """§2.9. Never retries; always reads back after action_done; stops at the first error/unknown;
    never calls action_cancel. Requested ids are processed in snapshot order."""
    wanted = set(requested)
    results: list[FsmActivityOutcome] = []
    stopped = False
    for activity in activities:
        if activity.id not in wanted:
            continue
        if stopped:
            results.append(
                FsmActivityOutcome(
                    activity_id=activity.id, name=clean_name(activity.name) or None, outcome="not_attempted"
                )
            )
            continue
        result = await _one_activity(execute, activity, answered=answered, user_message=user_message)
        if result.outcome == "done" and author_id is not None:
            result = await _attribute(execute, result, author_id)
        stopped = result.outcome != "done"
        results.append(result)
    return results
