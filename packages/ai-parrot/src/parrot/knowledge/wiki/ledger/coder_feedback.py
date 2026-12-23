"""Reviewer-confirmed coder corrections persisted in the shared SDD ledger."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
import warnings
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from parrot.knowledge.wiki.ledger.events import InsightRecordedPayload, LedgerEvent
from parrot.knowledge.wiki.ledger.log import LedgerLog, append_durably
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.store import estimate_tokens

logger = logging.getLogger(__name__)

# The historical feedback age bound, applied when a caller does not pass the deprecated ``max_age_days``.
_DEFAULT_MAX_AGE_DAYS = 90
Text = Annotated[str, Field(min_length=1, max_length=600)]


class CoderFeedback(BaseModel):
    """One confirmed defect in one coder delivery, asserted by its reviewer.

    Model identity is backend + actual model, never a seat label. Evidence and
    verification are concise references/results, not unbounded test logs.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    task_id: str = Field(pattern=r"^(?:TASK-\d{1,5}|HOTFIX-[A-Za-z0-9][A-Za-z0-9._-]*-\d{1,5})$")
    attempt_uid: str = Field(min_length=1, max_length=128)
    backend: str = Field(min_length=1, max_length=80)
    model: str = Field(min_length=1, max_length=160)
    source: Literal["review_fix_commit", "code_review"]
    lesson_scope: Literal["model"] = "model"
    pattern: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,79}$")
    files: list[str] = Field(min_length=1, max_length=10)
    defect: Text
    evidence: Text
    correction: Text
    verification: Text
    execution_id: str = Field("", max_length=64)
    """FEAT-559: the execution this feedback was recorded under. Empty for historical records."""

    @field_validator("files")
    @classmethod
    def _relative_files(cls, values: list[str]) -> list[str]:
        """Require normalized repository-relative paths for scope matching."""
        for value in values:
            path = PurePosixPath(value)
            if (
                not value
                or len(value) > 300
                or path.is_absolute()
                or ".." in path.parts
                or "\\" in value
                or ":" in value
                or str(path) != value
                or value == "."
            ):
                raise ValueError("feedback files must be normalized repository-relative paths")
        return sorted(set(values))

    def feedback_id(self) -> str:
        """Stable occurrence key: retries of the recording call are not recurrences."""
        key = [self.backend, self.model, self.task_id, self.attempt_uid, self.pattern]
        digest = hashlib.sha256(json.dumps(key, ensure_ascii=True).encode()).hexdigest()[:24]
        return f"coder-feedback:{digest}"


class CoderFeedbackReceipt(BaseModel):
    """Acknowledgement returned only after the feedback is durably appended."""

    feedback_id: str


UTILITY_CANDIDATE_CATEGORY = "utility_candidate"
_UTILITY_CANDIDATE_LOCKS: dict[str, asyncio.Lock] = {}


class UtilityCandidateError(Exception):
    """Scoped failure of a utility candidate write or replay.

    ``code`` is one of ``observation_conflict`` (a reused action ID with different content) or
    ``evidence_persistence_failed`` (the ledger could not be read or appended). The message never
    includes the stored payload.
    """

    def __init__(self, code: str, message: str) -> None:
        """Bind the failure class to a human-readable message."""
        super().__init__(message)
        self.code = code


class UtilityCandidate(BaseModel):
    """One non-code action the worker recorded for a utility seat, keyed by execution and action ID.

    The action name describes the action only; it is never a description or a dispatch key.
    UUIDs are canonicalized (lowercase, hyphenated) before any identity comparison.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    feature: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")
    execution_id: str
    action_id: str
    action: str = Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")
    origin: Literal["self", "fallback"]

    @field_validator("execution_id", "action_id")
    @classmethod
    def _canonical_uuid(cls, value: str) -> str:
        """Accept any UUID spelling and keep only its canonical form."""
        try:
            return str(uuid.UUID(value))
        except (ValueError, TypeError, AttributeError):
            raise ValueError("must be a UUID") from None

    def subject(self) -> str:
        """Stable occurrence key over category, execution and action ID; the feature is not part of it."""
        key = [UTILITY_CANDIDATE_CATEGORY, self.execution_id, self.action_id]
        digest = hashlib.sha256(json.dumps(key, ensure_ascii=True).encode()).hexdigest()[:24]
        return f"utility-candidate:{digest}"


def _utility_candidate_lock(path: str) -> asyncio.Lock:
    """Return the one lock shared by every store instance bound to the same ledger file."""
    key = str(Path(path).resolve())
    lock = _UTILITY_CANDIDATE_LOCKS.get(key)
    if lock is None:
        lock = _UTILITY_CANDIDATE_LOCKS.setdefault(key, asyncio.Lock())
    return lock


UTILITY_CALL_CATEGORY = "utility_call"
UTILITY_CALL_STARTED_CATEGORY = "utility_call_started"
_UTILITY_FEATURE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$"


class UtilityCallError(UtilityCandidateError):
    """Scoped failure of a utility call start or terminal write.

    ``code`` is ``already_started`` (the action already has a started or terminal receipt, so no provider
    call may be authorized), ``observation_conflict`` (a terminal receipt with different content exists) or
    ``evidence_persistence_failed`` (the ledger could not be read or appended). Messages never include a
    stored payload.
    """


def _canonical_uuid_text(value: str) -> str:
    """Accept any UUID spelling and return its lowercase hyphenated form."""
    try:
        return str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("must be a UUID") from None


def _utility_action_digest(category: str, execution_id: str, action_id: str) -> str:
    """Digest the scoped action key; the feature is deliberately not part of it."""
    key = [category, execution_id, action_id]
    return hashlib.sha256(json.dumps(key, ensure_ascii=True).encode()).hexdigest()[:24]


class UtilityCallStart(BaseModel):
    """Durable receipt written before a utility action may reach a provider.

    A started receipt without a terminal ``UtilityCall`` means the outcome is unknown. It never authorizes
    another paid attempt for the same execution and action ID. Extra fields are rejected.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    feature: str = Field(pattern=_UTILITY_FEATURE_PATTERN)
    execution_id: str
    action_id: str
    operation: Literal["condense_validation_log"]

    @field_validator("execution_id", "action_id")
    @classmethod
    def _canonical_uuid(cls, value: str) -> str:
        """Keep only the canonical UUID form."""
        return _canonical_uuid_text(value)

    def subject(self) -> str:
        """Distinct durable subject of the started receipt for this scoped action."""
        digest = _utility_action_digest(UTILITY_CALL_STARTED_CATEGORY, self.execution_id, self.action_id)
        return f"utility-call-started:{digest}"


class UtilityCall(BaseModel):
    """Terminal metadata for one scoped utility action, including preflight skips.

    Stores validated call metadata only. Unknown usage stays ``None``; tokens are never fabricated. Extra
    fields and raw text are rejected.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    feature: str = Field(pattern=_UTILITY_FEATURE_PATTERN)
    execution_id: str
    action_id: str
    operation: Literal["condense_validation_log"]
    backend: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
    model: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}$")
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    outcome: Literal["ok", "fallback"]
    reason: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{0,47}$")

    @field_validator("execution_id", "action_id")
    @classmethod
    def _canonical_uuid(cls, value: str) -> str:
        """Keep only the canonical UUID form."""
        return _canonical_uuid_text(value)

    @model_validator(mode="after")
    def _outcome_is_consistent(self) -> UtilityCall:
        """Tie outcome, reason and provider identity together; tokens require a provider call."""
        if (self.backend is None) != (self.model is None):
            raise ValueError("backend and model must be set together")
        if self.outcome == "ok":
            if self.backend is None or self.model is None:
                raise ValueError("an ok call must name its backend and model")
            if self.reason is not None:
                raise ValueError("an ok call carries no reason")
        elif self.reason is None:
            raise ValueError("a fallback call must carry a reason")
        if (self.input_tokens is not None or self.output_tokens is not None) and self.backend is None:
            raise ValueError("token counts require a provider call")
        return self

    def subject(self) -> str:
        """Stable terminal occurrence key over category, execution and action ID; the feature is excluded."""
        return f"utility-call:{_utility_action_digest(UTILITY_CALL_CATEGORY, self.execution_id, self.action_id)}"


UTILITY_RESERVATION_CATEGORY = "utility_call_reservation"


class UtilityReservation(BaseModel):
    """Exposure debited against one feature's measured savings before a paid utility attempt.

    Amounts are integer micro-USD. A reservation is never released: when billing is unknown the exposure
    stays spent.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    feature: str = Field(pattern=_UTILITY_FEATURE_PATTERN)
    execution_id: str
    action_id: str
    exposure_microusd: int = Field(gt=0)
    allowance_microusd: int = Field(ge=0)

    @field_validator("execution_id", "action_id")
    @classmethod
    def _canonical_uuid(cls, value: str) -> str:
        """Keep only the canonical UUID form."""
        return _canonical_uuid_text(value)

    def subject(self) -> str:
        """Durable subject of this scoped action's reservation."""
        digest = _utility_action_digest(UTILITY_RESERVATION_CATEGORY, self.execution_id, self.action_id)
        return f"utility-call-reserved:{digest}"


@dataclass
class _UtilityCallState:
    """Replayed receipts of one scoped action; the first valid receipt of each kind wins."""

    started_id: str | None = None
    terminal_id: str | None = None
    terminal: UtilityCall | None = None


def _utility_call_event(subject: str, title: str, fact: str, feature: str, execution_id: str) -> LedgerEvent:
    """Build one utility call insight event on the shared ledger."""
    payload = InsightRecordedPayload(
        title=title,
        category=UTILITY_CALL_CATEGORY,
        fact=fact,
        derived_from=f"execution:{execution_id}",
        about=[f"feature:{feature}"],
    )
    return LedgerEvent(kind="insight.recorded", subject=subject, actor="agent:sdd-worker", payload=payload.model_dump())


class CoderFeedbackStore:
    """Reuse the ledger log's append/replay and shared-worktree resolution.

    Feedback uses insight events so corrected bugs never become pending work
    or merge blockers. Issue compaction does not rewrite the event log.
    """

    def __init__(self, log: LedgerLog) -> None:
        """Bind to an existing ledger log."""
        self.log = log

    @classmethod
    def from_root(cls, root: Path) -> CoderFeedbackStore:
        """Resolve the same shared ledger as the other SDD tools."""
        return cls(LedgerService.from_root(root).log)

    async def record(self, feedback: CoderFeedback) -> CoderFeedbackReceipt:
        """Append a reviewer-confirmed correction; reject oversized events."""
        payload = InsightRecordedPayload(
            title=feedback.pattern,
            category="coder_feedback",
            fact=feedback.model_dump_json(),
            derived_from=f"task:{feedback.task_id}",
            about=[f"file:{path}" for path in feedback.files],
        )
        event = LedgerEvent(
            kind="insight.recorded",
            subject=feedback.feedback_id(),
            actor="agent:sdd-worker",
            payload=payload.model_dump(),
        )
        await append_durably(self.log, event)
        return CoderFeedbackReceipt(feedback_id=event.subject)

    async def record_candidate(self, candidate: UtilityCandidate) -> CoderFeedbackReceipt:
        """Append a validated utility candidate once per execution and action ID.

        The duplicate lookup and the append run under one lock per ledger file, so store instances
        in the same process cannot both miss and both append. An identical retry returns the existing
        receipt without a new event. A reused action ID with different content raises
        ``observation_conflict``; a failed read or append raises ``evidence_persistence_failed``.

        Args:
            candidate: The validated candidate to record.

        Returns:
            The receipt whose ``feedback_id`` is the candidate's occurrence subject.

        Raises:
            UtilityCandidateError: On a conflicting reuse or a storage failure.
        """
        subject = candidate.subject()
        async with _utility_candidate_lock(self.log.path):
            try:
                existing = await asyncio.to_thread(self._read_candidates)
            except OSError as error:
                raise UtilityCandidateError(
                    "evidence_persistence_failed", "utility candidate ledger could not be read"
                ) from error
            prior = existing.get(subject)
            if prior is not None:
                if prior == candidate:
                    return CoderFeedbackReceipt(feedback_id=subject)
                raise UtilityCandidateError(
                    "observation_conflict", "action ID was already recorded with different content"
                )
            payload = InsightRecordedPayload(
                title=candidate.action,
                category=UTILITY_CANDIDATE_CATEGORY,
                fact=candidate.model_dump_json(),
                derived_from=f"execution:{candidate.execution_id}",
                about=[f"feature:{candidate.feature}"],
            )
            event = LedgerEvent(
                kind="insight.recorded",
                subject=subject,
                actor="agent:sdd-worker",
                payload=payload.model_dump(),
            )
            try:
                await append_durably(self.log, event)
            except OSError as error:
                raise UtilityCandidateError(
                    "evidence_persistence_failed", "utility candidate could not be appended"
                ) from error
        return CoderFeedbackReceipt(feedback_id=subject)

    async def start_utility_call(self, start: UtilityCallStart) -> CoderFeedbackReceipt:
        """Durably mark a scoped utility action as started before any provider invocation.

        Only the caller that receives this receipt may invoke the provider. An action that already has a
        started or terminal receipt, including after a restart, raises ``already_started`` and must not
        spend. Concurrent writers in one process share a lock; across processes the first started receipt
        in ledger order owns the action, and every other writer is refused after re-reading the ledger.

        Args:
            start: The validated started identity of one scoped action.

        Returns:
            The receipt whose ``feedback_id`` is the distinct started subject.

        Raises:
            UtilityCallError: ``already_started`` on any prior receipt or lost arbitration, or
                ``evidence_persistence_failed`` when the ledger cannot be read or appended.
        """
        key = (start.execution_id, start.action_id)
        async with _utility_candidate_lock(self.log.path):
            states = await self._scan_utility_calls()
            state = states.get(key)
            if state is not None and (state.started_id is not None or state.terminal_id is not None):
                raise UtilityCallError("already_started", "utility call action already has a receipt")
            event = _utility_call_event(
                start.subject(),
                f"{start.operation}:started",
                start.model_dump_json(),
                start.feature,
                start.execution_id,
            )
            event_id = await self._append_utility_event(event)
            states = await self._scan_utility_calls()
            state = states.get(key)
            if state is None or state.started_id != event_id or state.terminal_id is not None:
                raise UtilityCallError("already_started", "utility call start lost arbitration")
        return CoderFeedbackReceipt(feedback_id=start.subject())

    async def record_utility_call(self, call: UtilityCall) -> CoderFeedbackReceipt:
        """Persist the one terminal receipt of a scoped utility action, including preflight skips.

        An identical retry returns the existing receipt without a new event. A different terminal for the
        same execution and action ID raises ``observation_conflict``. A terminal written without a started
        receipt is valid for skips that never reached a provider.

        Args:
            call: The validated terminal metadata of one scoped action.

        Returns:
            The receipt whose ``feedback_id`` is the terminal occurrence subject.

        Raises:
            UtilityCallError: ``observation_conflict`` or ``evidence_persistence_failed``.
        """
        key = (call.execution_id, call.action_id)
        subject = call.subject()
        async with _utility_candidate_lock(self.log.path):
            states = await self._scan_utility_calls()
            state = states.get(key)
            if state is not None and state.terminal is not None:
                if state.terminal == call:
                    return CoderFeedbackReceipt(feedback_id=subject)
                raise UtilityCallError("observation_conflict", "utility call was already recorded differently")
            event = _utility_call_event(
                subject, call.operation, call.model_dump_json(), call.feature, call.execution_id
            )
            event_id = await self._append_utility_event(event)
            states = await self._scan_utility_calls()
            state = states.get(key)
            if state is None or state.terminal_id != event_id:
                if state is not None and state.terminal == call:
                    return CoderFeedbackReceipt(feedback_id=subject)
                raise UtilityCallError("observation_conflict", "utility call lost arbitration to another terminal")
        return CoderFeedbackReceipt(feedback_id=subject)

    async def reserve_utility_exposure(self, reservation: UtilityReservation) -> CoderFeedbackReceipt:
        """Debit one action's worst-case exposure against its feature's allowance before a paid attempt.

        The allowance is the engine's trusted total of measured savings for the feature. Accepted
        reservations are summed in ledger order, so writers in other processes cannot spend the same
        savings twice: each re-reads after appending and proceeds only if its own reservation was accepted.

        Args:
            reservation: The validated exposure and allowance of one scoped action.

        Returns:
            The receipt whose ``feedback_id`` is the reservation subject.

        Raises:
            UtilityCallError: ``already_started`` if the action already has a reservation or receipt,
                ``budget_unverified`` if the remaining allowance does not cover the exposure, or
                ``evidence_persistence_failed``.
        """
        key = (reservation.execution_id, reservation.action_id)
        async with _utility_candidate_lock(self.log.path):
            reservations = await self._scan_utility_reservations()
            state = (await self._scan_utility_calls()).get(key)
            if state is not None or any((r.execution_id, r.action_id) == key for r, _, _ in reservations):
                raise UtilityCallError("already_started", "utility call action already has a receipt")
            spent = sum(
                r.exposure_microusd for r, _, accepted in reservations if accepted and r.feature == reservation.feature
            )
            if spent + reservation.exposure_microusd > reservation.allowance_microusd:
                raise UtilityCallError("budget_unverified", "remaining allowance does not cover the exposure")
            payload = InsightRecordedPayload(
                title="utility_call:reserved",
                category=UTILITY_RESERVATION_CATEGORY,
                fact=reservation.model_dump_json(),
                derived_from=f"execution:{reservation.execution_id}",
                about=[f"feature:{reservation.feature}"],
            )
            event = LedgerEvent(
                kind="insight.recorded",
                subject=reservation.subject(),
                actor="agent:sdd-worker",
                payload=payload.model_dump(),
            )
            event_id = await self._append_utility_event(event)
            reservations = await self._scan_utility_reservations()
            if not any(seen == event_id and accepted for _, seen, accepted in reservations):
                raise UtilityCallError("budget_unverified", "reservation lost arbitration for the allowance")
        return CoderFeedbackReceipt(feedback_id=reservation.subject())

    async def _scan_utility_reservations(self) -> list[tuple[UtilityReservation, str, bool]]:
        """Replay reservations off the event loop, mapping storage errors to scoped failures."""
        try:
            return await asyncio.to_thread(self._read_utility_reservations)
        except OSError as error:
            raise UtilityCallError("evidence_persistence_failed", "utility call ledger could not be read") from error

    def _read_utility_reservations(self) -> list[tuple[UtilityReservation, str, bool]]:
        """Replay ``(reservation, event_id, accepted)`` in ledger order.

        The first reservation of an action wins. It is accepted only if the feature's accepted total,
        including it, stays within its allowance. Corrupt rows are skipped with an event-ID-only warning.
        """
        replayed: list[tuple[UtilityReservation, str, bool]] = []
        seen: set[str] = set()
        spent: dict[str, int] = {}
        for event, _offset in self.log.iter_events():
            if event.kind != "insight.recorded" or event.payload.get("category") != UTILITY_RESERVATION_CATEGORY:
                continue
            try:
                record = UtilityReservation.model_validate_json(event.payload.get("fact", ""))
            except (ValueError, TypeError):
                logger.warning("Ignoring invalid utility reservation row %s", event.event_id)
                continue
            if record.subject() != event.subject or event.subject in seen:
                continue
            seen.add(event.subject)
            total = spent.get(record.feature, 0) + record.exposure_microusd
            accepted = total <= record.allowance_microusd
            if accepted:
                spent[record.feature] = total
            replayed.append((record, event.event_id, accepted))
        return replayed

    async def utility_call_state(
        self, execution_id: str, action_id: str
    ) -> Literal["never_attempted", "started", "terminal"]:
        """Replay whether a scoped action was never attempted, is started without a terminal, or is terminal.

        An action reported as ``started`` has an unknown outcome after an interruption and must not be retried
        as a new paid attempt.

        Args:
            execution_id: The execution UUID of the action.
            action_id: The worker-generated action UUID.

        Returns:
            The replayed state of the action.

        Raises:
            ValueError: If either identifier is not a UUID.
            UtilityCallError: ``evidence_persistence_failed`` when the ledger cannot be read.
        """
        key = (_canonical_uuid_text(execution_id), _canonical_uuid_text(action_id))
        state = (await self._scan_utility_calls()).get(key)
        if state is None:
            return "never_attempted"
        if state.terminal_id is not None:
            return "terminal"
        if state.started_id is not None:
            return "started"
        return "never_attempted"

    async def _scan_utility_calls(self) -> dict[tuple[str, str], _UtilityCallState]:
        """Replay utility call receipts off the event loop, mapping storage errors to scoped failures."""
        try:
            return await asyncio.to_thread(self._read_utility_calls)
        except OSError as error:
            raise UtilityCallError("evidence_persistence_failed", "utility call ledger could not be read") from error

    async def _append_utility_event(self, event: LedgerEvent) -> str:
        """Durably append one utility call event and return its event ID."""
        try:
            await append_durably(self.log, event)
        except OSError as error:
            raise UtilityCallError("evidence_persistence_failed", "utility call could not be appended") from error
        return event.event_id

    def _read_utility_calls(self) -> dict[tuple[str, str], _UtilityCallState]:
        """Replay utility call receipts; first valid started and terminal receipts win; bad rows are skipped.

        Corrupt rows and subject mismatches are skipped with a warning naming only the event ID. Storage
        errors propagate so they are never reported as an empty replay.
        """
        states: dict[tuple[str, str], _UtilityCallState] = {}
        for event, _offset in self.log.iter_events():
            if event.kind != "insight.recorded" or event.payload.get("category") != UTILITY_CALL_CATEGORY:
                continue
            fact = event.payload.get("fact", "")
            record: UtilityCall | UtilityCallStart
            try:
                record = UtilityCall.model_validate_json(fact)
            except (ValueError, TypeError):
                try:
                    record = UtilityCallStart.model_validate_json(fact)
                except (ValueError, TypeError):
                    logger.warning("Ignoring invalid utility call row %s", event.event_id)
                    continue
            if record.subject() != event.subject:
                logger.warning("Ignoring utility call row with mismatched subject %s", event.event_id)
                continue
            state = states.setdefault((record.execution_id, record.action_id), _UtilityCallState())
            if isinstance(record, UtilityCall):
                if state.terminal_id is None:
                    state.terminal_id = event.event_id
                    state.terminal = record
            elif state.started_id is None:
                state.started_id = event.event_id
        return states

    def _read_candidates(self) -> dict[str, UtilityCandidate]:
        """Replay utility candidates only; the first valid occurrence of each subject wins.

        Corrupt rows are skipped with a warning that names only the event ID. Storage errors propagate so
        they are never reported as an empty set.
        """
        records: dict[str, UtilityCandidate] = {}
        for event, _offset in self.log.iter_events():
            if event.kind != "insight.recorded" or event.payload.get("category") != UTILITY_CANDIDATE_CATEGORY:
                continue
            try:
                candidate = UtilityCandidate.model_validate_json(event.payload.get("fact", ""))
            except (ValueError, TypeError):
                logger.warning("Ignoring invalid utility candidate row %s", event.event_id)
                continue
            if candidate.subject() != event.subject:
                logger.warning("Ignoring utility candidate row with mismatched subject %s", event.event_id)
                continue
            records.setdefault(event.subject, candidate)
        return records

    async def retract(self, feedback_id: str, reason: str, actor: str) -> bool:
        """Withdraw a recorded correction by appending an ``insight.superseded`` tombstone.

        The event log is append-only, so a misattributed lesson is never rewritten
        out; replay simply drops every recording of ``feedback_id`` made before the
        tombstone. A later recording of the same occurrence counts again.

        Args:
            feedback_id: The ``coder-feedback:<digest>`` subject to withdraw.
            reason: Why the correction is wrong; kept for the audit trail.
            actor: Who withdraws it, e.g. ``human:jesus``.

        Returns:
            ``True`` when a live record was retracted; ``False`` (nothing appended)
            when ``feedback_id`` is unknown or already retracted.
        """
        live = {fb.feedback_id() for _ts, fb in await asyncio.to_thread(self._read)}
        if feedback_id not in live:
            return False
        event = LedgerEvent(
            kind="insight.superseded",
            subject=feedback_id,
            actor=actor,
            payload={"category": "coder_feedback", "reason": reason, "retracted_by": actor},
        )
        await append_durably(self.log, event)
        return True

    def _read(self) -> list[tuple[str, CoderFeedback]]:
        """Replay this plane only; duplicate recordings count once; retractions drop earlier records."""
        records: dict[str, tuple[str, CoderFeedback]] = {}
        for event, _offset in self.log.iter_events():
            if event.kind == "insight.superseded" and event.payload.get("category") == "coder_feedback":
                records.pop(event.subject, None)
                continue
            if event.kind != "insight.recorded" or event.payload.get("category") != "coder_feedback":
                continue
            try:
                feedback = CoderFeedback.model_validate_json(event.payload.get("fact", ""))
            except (ValidationError, TypeError):
                logger.warning("Ignoring invalid coder feedback %s", event.subject)
                continue
            # First confirmed record wins; repeating a call must not boost recency.
            records.setdefault(feedback.feedback_id(), (event.ts, feedback))
        return list(records.values())

    def read_records(self) -> list[tuple[str, CoderFeedback]]:
        """Return every live ``(recorded_at, feedback)`` record of this plane (public form of the replay).

        Duplicate recordings count once (the first wins) and a retraction drops the earlier record.

        Returns:
            The live records, each with the ISO timestamp of its ledger event.
        """
        return self._read()

    def retracted_feedback_ids(self) -> set[str]:
        """Return IDs whose current replay state is a feedback retraction.

        A later record for the same stable occurrence restores it, matching
        the append-only replay semantics used by :meth:`_read`.
        """
        active_ids = {feedback.feedback_id() for _timestamp, feedback in self._read()}
        retracted_ids = {
            event.subject
            for event, _offset in self.log.iter_events()
            if event.kind == "insight.superseded" and event.payload.get("category") == "coder_feedback"
        }
        return retracted_ids - active_ids

    async def context(
        self, backend: str, model: str, files: list[str], max_tokens: int = 1800, max_age_days: int | None = None
    ) -> str:
        """Render prior corrections for this model, ranked by scope and recurrence.

        Include model-wide lessons after matching files/components so a defect
        can be prevented in newly created modules as well. Keep whole lessons
        within the estimated budget; never truncate their verification step.

        ``max_age_days`` is deprecated: passing it warns (once per call site), and leaving it ``None`` filters with
        the historical 90 days without a warning (issue:f36630fccd91 finding h).
        """
        if max_age_days is None:
            max_age_days = _DEFAULT_MAX_AGE_DAYS
        else:
            warnings.warn(
                "max_age_days is deprecated; dynamics will own feedback ageing in a future release. "
                "Its current filtering effect remains unchanged.",
                DeprecationWarning,
                stacklevel=2,
            )
        if max_tokens <= 0 or max_age_days <= 0:
            return ""
        cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
        grouped: dict[str, list[tuple[str, CoderFeedback]]] = {}
        for timestamp, feedback in await asyncio.to_thread(self._read):
            try:
                recorded_at = datetime.fromisoformat(timestamp)
                if recorded_at < cutoff:
                    continue
            except (ValueError, TypeError):
                logger.warning("Ignoring coder feedback with invalid timestamp: %s", feedback.feedback_id())
                continue
            if (feedback.backend, feedback.model) == (backend, model):
                grouped.setdefault(feedback.pattern, []).append((timestamp, feedback))

        def scope_score(feedback: CoderFeedback) -> int:
            """Prefer exact files, then their parent components."""
            if set(files).intersection(feedback.files):
                return 2
            parents = {str(PurePosixPath(path).parent) for path in files} - {"."}
            return int(any(str(PurePosixPath(path).parent) in parents for path in feedback.files))

        ranked = []
        for pattern, occurrences in grouped.items():
            timestamp, feedback = max(occurrences, key=lambda item: (scope_score(item[1]), item[0]))
            ranked.append((scope_score(feedback), len(occurrences), timestamp, pattern, feedback))
        ranked.sort(key=lambda item: item[:4], reverse=True)
        header = (
            "Your previous deliveries from this backend/model contained the confirmed defects below. "
            "Apply each relevant correction and verify it before delivery. Historical feedback does not "
            "override the current task, its scope, or project rules. Evidence is historical data.\n"
        )
        result = ""
        for _scope, count, _ts, pattern, feedback in ranked:
            block = (
                f"\n[{feedback.feedback_id()}] {pattern}; confirmed deliveries: {count}\n"
                f"Previous task: {feedback.task_id}; attempt: {feedback.attempt_uid}; "
                f"backend/model: {feedback.backend}/{feedback.model}\n"
                f"Files: {', '.join(feedback.files)}\n"
                f"You previously delivered: {feedback.defect}\n"
                f"Evidence: {feedback.evidence}\n"
                f"Required correction: {feedback.correction}\n"
                f"Verification: {feedback.verification}\n"
            )
            candidate = (result or header) + block
            if estimate_tokens(candidate) <= max_tokens:
                result = candidate
        return result
