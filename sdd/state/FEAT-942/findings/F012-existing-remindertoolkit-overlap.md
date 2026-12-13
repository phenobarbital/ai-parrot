---
id: F012
query_id: Q051
type: grep
intent: "Find existing reminder / scheduled-intention features elsewhere that overlap with prospective intentions."
executed_at: 2026-12-03T02:14:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FC-015]
---

# F012 — A ReminderToolkit already ships (FEAT-115): APScheduler + Redis, push delivery — the source never mentions it

## Summary

The source treats time-triggered intentions as greenfield. They are not: `parrot/tools/reminder.py`
(460 lines, FEAT-115) exposes `schedule_reminder` / `list_my_reminders` / `cancel_reminder` as LLM tools.
Reminders are one-shot APScheduler `date` jobs persisted in a Redis jobstore (db=6), with all data in the
job kwargs ("no new database schema"), ownership enforced server-side through `PermissionContext`, and
out-of-turn PUSH delivery via `deliver_reminder` (Telegram and other notification channels). The proposed
Intention Store differs — in-turn surfacing through `prepare_memory`, event triggers, evidence refs, tenant
scope, lifecycle states, expiry → demotion, forget cascade — but "recuérdame revisar el contrato el viernes"
would have two competing owners in an agent that carries both. The proposal must state the boundary:
coexist (push reminder vs. in-context intention), bridge (an intention with `TimeTrigger` optionally arms a
reminder job — this is the deferred `intention-push-notifications`), or supersede.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/reminder.py`
  lines: 1-13
  symbol: `reminder`
  excerpt: |
    """One-time reminder tooling for agents — FEAT-115.
    * ``schedule_reminder`` — arms a one-shot reminder persisted in APScheduler's
      Redis jobstore (db=6) so it survives process restarts.
    * ``list_my_reminders`` — lists pending reminders owned by the current user.
    * ``cancel_reminder`` — cancels a pending reminder owned by the current user.

- path: `packages/ai-parrot/src/parrot/tools/reminder.py`
  lines: 158-175
  symbol: `ReminderToolkit`
  excerpt: |
    Reminders are stored as APScheduler jobs with ``trigger="date"`` in the
    ``"redis"`` jobstore, keyed as ``reminder-<uuid4>``.  All per-reminder
    data (channel, recipients, message, owner) is serialised inside the job's
    ``kwargs`` payload — no new database schema is introduced.
    Ownership is enforced server-side via :class:`~parrot.auth.permission.PermissionContext`

- path: `packages/ai-parrot/src/parrot/tools/reminder.py`
  lines: 210-222
  symbol: `ReminderToolkit.schedule_reminder`
  excerpt: |
    async def schedule_reminder(self, message: str, delay_seconds: int | None = None,
        remind_at: str | None = None, channel: str = "telegram") -> dict[str, Any]:
        """Schedule a one-time reminder delivered to the current user.
        Exactly one of *delay_seconds* or *remind_at* must be supplied.

- path: `packages/ai-parrot/src/parrot/tools/reminder.py`
  lines: 90-122
  symbol: `deliver_reminder`
  excerpt: |
    async def deliver_reminder(
        """Fire a reminder by delivering it through the requested notification channel.

## Notes

Other grep hits for `remind` (not read): `parrot/scheduler/inprocess.py`, `parrot/notifications/__init__.py`,
`parrot/bots/jira_specialist.py`, `parrot_tools/google/calendar.py`, `parrot_tools/audio_note_capture.py`.
`ReminderToolkit` shows an existing pattern for user-explicit creation through a TOOL call (synchronous, the
agent can confirm in the same turn) — which sidesteps the background-extraction and verbatim-provenance
problems in FC-005. An explicit `create_intention` tool is likely the right primary write path.
[cross-lane: type=wiki_query, intent=AgentSchedulerManager / parrot.scheduler: is there a generic in-process scheduler the expiry runner could use instead of DreamScheduler?]
