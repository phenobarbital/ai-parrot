"""Roster probe + distinct-seat chunk assigner (spec §3 M2; G2, G6, G8)."""

from __future__ import annotations

import asyncio
import logging
import shutil
import time
import uuid
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from itertools import chain
from typing import Any, Awaitable, Callable, Dict, List, Literal, Mapping, Optional, Set, Tuple

from parrot import conf  # verified: navconfig `config` at parrot/conf.py
from parrot.flows.dev_loop.sdd_coder.codex_catalog import load_codex_catalog
from parrot.flows.dev_loop.task_scheduler import TaskRef, is_exclusive_batch, partition_wave
from parrot.flows.dev_loop.sdd_coder.models import PlanChunk, PlannedTask, RosterConfig, RosterSeat, SeatProbeResult
from parrot.flows.dev_loop.sdd_coder.complexity_models import CheapModelIdentity, ComplexityAssessment, ComplexityPolicy
from parrot.knowledge.wiki.ledger.coder_suspensions import ModelKey

SmokeFn = Callable[[RosterSeat, str], Awaitable[bool]]
_KEY_RULES: Dict[str, tuple[str, ...]] = {
    "nova": ("BEDROCK_MANTLE_API_KEY", "AWS_NOVA_API_KEY"),  # verified: mantle.py:110
    "google-compat": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "google_antigravity": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
}
_CLI_RULES: Dict[str, str] = {"codex": "codex", "google_coding": "agy"}
_LOGGER = logging.getLogger(__name__)
_SMOKE_HTTP_TIMEOUT_S = 4.0
"""Bound of the nova smoke POST (FEAT-1050 M8); below RosterConfig.smoke_timeout_s's minimum (5 s)."""
_UNKNOWN_MODEL_MARKERS: tuple[str, ...] = (
    "isn't supported",
    "not supported",
    "unsupported",
    "does not exist",
    "not found",
    "unknown model",
    "invalid model",
)


class _CodexCatalog:
    """Lazy snapshot shared by all Codex candidates in one sequential roster probe."""

    def __init__(self) -> None:
        self._models: dict[str, str] | None = None
        self._error = ""

    async def contains(self, model: str) -> bool:
        """Check the exact CLI slug, remembering lookup failures for this probe only."""
        if self._models is None and not self._error:
            try:
                self._models = await load_codex_catalog()
            except RuntimeError as exc:
                self._error = str(exc)
        if self._models is None:
            raise RuntimeError(f"{self._error}, cannot verify {model!r}")
        return model in self._models


async def default_smoke(seat: RosterSeat, model: str, *, codex_catalog: _CodexCatalog | None = None) -> bool:
    """Check Codex catalog membership or Nova endpoint support for the candidate model.

    Args:
        seat: The roster seat to smoke-check.
        model: The model ID to verify.
        codex_catalog: Optional snapshot shared across this probe's primary and fallback checks.

    Returns:
        False for absent Codex IDs and definitive Nova failures. Other backends pass through.

    Raises:
        RuntimeError: The CLI failed to provide a usable Codex catalog.
    """
    if seat.backend == "codex":
        return await (codex_catalog or _CodexCatalog()).contains(model)
    if (seat.backend or "") != "nova":
        return True
    import aiohttp  # noqa: PLC0415 — lazy, like the dev_loop HTTP nodes

    from parrot.flows.dev_loop.dispatchers.nova import NovaCodeDispatcher  # noqa: PLC0415 — like agy in _probe_one
    from parrot.flows.dev_loop.models.nova import bare_model_id  # noqa: PLC0415

    try:
        api_key = NovaCodeDispatcher._resolve_bedrock_api_key()
        base_url = NovaCodeDispatcher._resolve_base_url(model)
    except Exception as exc:  # noqa: BLE001 — an unresolvable key or endpoint makes the seat unusable
        _LOGGER.warning("nova smoke: cannot resolve the endpoint for %r: %s", model, exc)
        return False
    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {"model": model, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 1}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=_SMOKE_HTTP_TIMEOUT_S)) as session:
            async with session.post(url, json=payload, headers=headers) as resp:
                status = resp.status
                body = (await resp.text(errors="replace"))[:4000] if status == 400 else ""
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
        _LOGGER.warning("nova smoke: %s for %r failed (%s); transient, seat kept", url, model, type(exc).__name__)
        return True
    if 200 <= status < 300:
        return True
    text = body.lower()
    names_model = model.lower() in text or bare_model_id(model).lower() in text
    if status in (401, 403, 404) or (status == 400 and names_model and any(m in text for m in _UNKNOWN_MODEL_MARKERS)):
        _LOGGER.warning("nova smoke: %s answered HTTP %s for %r; seat unavailable", url, status, model)
        return False
    _LOGGER.warning("nova smoke: %s answered HTTP %s for %r; transient, seat kept", url, status, model)
    return True


class RosterProbe:
    """Decides which configured seats are usable right now. Never raises."""

    def __init__(
        self,
        *,
        config_getter: Callable[..., Any] = conf.config.get,
        which: Callable[[str], Optional[str]] = shutil.which,
        smoke: Optional[SmokeFn] = None,
        smoke_timeout_s: int = 60,
    ) -> None:
        self.logger = logging.getLogger(__name__)
        self._get, self._which, self._smoke, self._smoke_timeout_s = config_getter, which, smoke, smoke_timeout_s

    async def probe(self, roster: RosterConfig, *, excluded: Optional[Set[ModelKey]] = None) -> List[SeatProbeResult]:
        """One result per seat, roster order. Rules: spec §7 'Probe rules'.

        Args:
            roster: The roster configuration to probe.
            excluded: Set of ModelKey (backend, model) to skip for probing.
        """
        excluded = excluded or set()
        smoke = partial(default_smoke, codex_catalog=_CodexCatalog()) if self._smoke is default_smoke else self._smoke
        results: List[SeatProbeResult] = []
        for seat in roster.seats:
            try:
                results.append(await self._probe_one(seat, excluded, smoke))
            except Exception as exc:  # noqa: BLE001 — probe must never raise
                results.append(
                    SeatProbeResult(
                        label=seat.label,
                        kind=seat.kind,
                        backend=seat.backend,
                        available=False,
                        reason=str(exc),
                    )
                )
        return results

    def _is_excluded(self, backend: str, model: str, excluded: Set[ModelKey]) -> bool:
        """Check if a model is excluded. Normalizes native default to native/haiku."""
        if not model:
            return True  # Empty model ID is excluded (model_identity_required)
        # Normalize native default
        effective_backend = backend if backend else "native"
        effective_model = model if model else "haiku"
        key = ModelKey(backend=effective_backend, model=effective_model)
        return key in excluded

    async def _probe_one(self, seat: RosterSeat, excluded: Set[ModelKey], smoke: SmokeFn | None) -> SeatProbeResult:
        if seat.kind == "native":
            # Normalize native default identity
            model = seat.model if seat.model else "haiku"
            if self._is_excluded("native", model, excluded):
                return SeatProbeResult(
                    label=seat.label,
                    kind="native",
                    available=False,
                    reason="model excluded",
                )
            return SeatProbeResult(label=seat.label, kind="native", available=True, model_used=model)

        backend = seat.backend or ""
        static_available = True
        reason = ""

        if backend in _KEY_RULES:
            keys = _KEY_RULES[backend]
            if not any(self._get(key) for key in keys):
                static_available = False
                reason = f"none of {', '.join(keys)} is configured"
        elif backend in _CLI_RULES:
            binary = _CLI_RULES[backend]
            found = self._which(binary)
            if found is None:
                static_available = False
                reason = f"'{binary}' CLI not found on PATH"
            elif backend == "google_coding":
                try:
                    from parrot.flows.dev_loop.feature_launcher import (  # noqa: PLC0415
                        OFFICIAL_AGY_INSTALL,
                        agy_is_snap,
                    )

                    if agy_is_snap(Path(found)):
                        static_available = False
                        reason = f"snap 'agy' is unsupported; install the official build: {OFFICIAL_AGY_INSTALL}"
                except Exception as exc:  # noqa: BLE001 — probe must remain total
                    static_available = False
                    reason = f"unable to verify 'agy' CLI installation: {exc}"
        else:
            reason = "no probe rule; assumed available"

        if not static_available:
            return SeatProbeResult(label=seat.label, kind=seat.kind, backend=backend, available=False, reason=reason)

        if smoke is None:
            # No smoke check; still verify model is not excluded
            if self._is_excluded(backend, seat.model, excluded):
                return SeatProbeResult(
                    label=seat.label,
                    kind=seat.kind,
                    backend=backend,
                    available=False,
                    reason="model excluded",
                )
            return SeatProbeResult(
                label=seat.label,
                kind=seat.kind,
                backend=backend,
                available=True,
                model_used=seat.model,
                reason=reason,
            )

        # Check if primary model is excluded before making smoke call
        primary_excluded = self._is_excluded(backend, seat.model, excluded)

        if primary_excluded:
            # Primary is excluded; skip it and check fallback independently
            primary_probe_uid = ""
            primary_observed_at = ""
            primary_duration_s = 0.0
            primary_exception_class = ""
            primary_reason = "model excluded"
        else:
            # Primary is not excluded; probe it. `primary_reason`/`primary_exception_class`
            # are initialized here (not only inside `except`) because a smoke call that
            # simply *returns* False (no exception) must not leave them referenced-before-
            # assignment below -- that previously surfaced as an opaque UnboundLocalError
            # wrapped by `probe()`'s catch-all, masking every ordinary probe failure.
            primary_uid = str(uuid.uuid4())
            primary_start = time.monotonic()
            primary_observed_at = datetime.now(timezone.utc).isoformat()
            primary_reason = ""
            primary_exception_class = ""
            try:
                ok = await asyncio.wait_for(smoke(seat, seat.model), timeout=self._smoke_timeout_s)
            except Exception as exc:  # noqa: BLE001 — smoke failures are reported, not raised
                ok = False
                primary_exception_class = type(exc).__name__
                detail = str(exc)
                # Some exceptions (notably a bare `asyncio.TimeoutError`) stringify to "" --
                # always fall back to the exception's class name so the reason is never
                # silently empty (e.g. still surfaces "TimeoutError" for a smoke timeout).
                primary_reason = f"{primary_exception_class}: {detail}" if detail else primary_exception_class
            primary_duration_s = time.monotonic() - primary_start
            primary_probe_uid = primary_uid

            if ok:
                return SeatProbeResult(
                    label=seat.label,
                    kind=seat.kind,
                    backend=backend,
                    available=True,
                    model_used=seat.model,
                    probe_uid=primary_uid,
                    probe_observed_at=primary_observed_at,
                    probe_duration_s=primary_duration_s,
                    probe_exception_class=primary_exception_class,
                )

        # Primary failed or was excluded; try fallback if configured
        if not seat.fallback_model:
            # No fallback; report primary failure (even if excluded, for tracking)
            return SeatProbeResult(
                label=seat.label,
                kind=seat.kind,
                backend=backend,
                available=False,
                reason=primary_reason or f"smoke call rejected model {seat.model!r}",
                probe_uid=primary_probe_uid,
                probe_observed_at=primary_observed_at,
                probe_duration_s=primary_duration_s,
                probe_exception_class=primary_exception_class,
            )

        # Check if fallback model is excluded
        fallback_excluded = self._is_excluded(backend, seat.fallback_model, excluded)

        if fallback_excluded:
            # Fallback is excluded; report primary failure
            return SeatProbeResult(
                label=seat.label,
                kind=seat.kind,
                backend=backend,
                available=False,
                reason=primary_reason or f"smoke call rejected model {seat.model!r}; fallback excluded",
                probe_uid=primary_probe_uid,
                probe_observed_at=primary_observed_at,
                probe_duration_s=primary_duration_s,
                probe_exception_class=primary_exception_class,
            )

        # Probe the fallback
        try:
            fallback_ok = await asyncio.wait_for(smoke(seat, seat.fallback_model), timeout=self._smoke_timeout_s)
        except Exception:  # noqa: BLE001 — smoke failures are reported, not raised
            fallback_ok = False

        if fallback_ok:
            # Fallback succeeded; report primary failure metadata alongside success
            return SeatProbeResult(
                label=seat.label,
                kind=seat.kind,
                backend=backend,
                available=True,
                model_used=seat.fallback_model,
                fallback_used=True,
                probe_uid=primary_probe_uid,
                probe_observed_at=primary_observed_at,
                probe_duration_s=primary_duration_s,
                probe_exception_class=primary_exception_class,
            )

        # Both failed; report primary failure (more useful for debugging)
        return SeatProbeResult(
            label=seat.label,
            kind=seat.kind,
            backend=backend,
            available=False,
            reason=primary_reason or f"smoke call rejected both {seat.model!r} and fallback {seat.fallback_model!r}",
            probe_uid=primary_probe_uid,
            probe_observed_at=primary_observed_at,
            probe_duration_s=primary_duration_s,
            probe_exception_class=primary_exception_class,
        )


def _seat_identity(seat: RosterSeat) -> Tuple[str, str]:
    """The ``(backend, model)`` pair a policy names a seat by; native seats use ``backend="native"``."""
    return ("native" if seat.kind == "native" else (seat.backend or ""), seat.model or "")


def is_strong_seat(seat: RosterSeat, policy: ComplexityPolicy) -> bool:
    """Return True when `seat` is one of `policy.strong_models` (FEAT-987).

    A seat is strong when its exact `(backend, model)` pair -- `backend="native"`
    for `kind="native"` seats -- matches a configured strong-model identity. A
    strong seat serves only complex/unknown tasks; every other seat serves only
    standard tasks. Never matches a seat label or an inferred alias.

    Args:
        seat: The roster seat to test.
        policy: The complexity policy holding `strong_models`.

    Returns:
        True when the seat is a strong seat.
    """
    identity = _seat_identity(seat)
    return any((sm.backend, sm.model) == identity for sm in policy.strong_models)


def is_cheap_seat(seat: RosterSeat, policy: ComplexityPolicy) -> bool:
    """Return True when `seat` is one of `policy.cheap_models` (FEAT-1047).

    A seat is cheap when its exact `(backend, model)` pair -- `backend="native"`
    for `kind="native"` seats -- matches a configured cheap-model identity. A
    cheap seat is preferred for fully measured zero-point standard tasks and
    admitted, under its ceiling, for low-scoring standard tasks.

    Args:
        seat: The roster seat to test.
        policy: The complexity policy holding `cheap_models`.

    Returns:
        True when the seat is a cheap seat.
    """
    return _cheap_identity(seat, policy) is not None


def _cheap_identity(seat: RosterSeat, policy: ComplexityPolicy) -> Optional[CheapModelIdentity]:
    """The `policy.cheap_models` entry matching *seat*'s exact `(backend, model)` pair, if any."""
    identity = _seat_identity(seat)
    return next((cm for cm in policy.cheap_models if (cm.backend, cm.model) == identity), None)


def _ceiling(identity: CheapModelIdentity, policy: ComplexityPolicy) -> int:
    """*identity*'s own `max_points` (explicit zero included), else the policy-wide ceiling."""
    return identity.max_points if identity.max_points is not None else policy.cheap_max_points


def routing_band(
    assessment: ComplexityAssessment, policy: ComplexityPolicy
) -> Literal["trivial", "cheap_eligible", "plain_only"] | None:
    """Apply §2 to validated evidence. Fail closed on inconsistent scored metrics.

    Derive a routing band from a validated complexity assessment and active policy.
    Band calculation is independent of seat health, preference and live pricing.

    Args:
        assessment: The validated complexity assessment with scored metrics.
        policy: The complexity policy with `cheap_models` and band definitions.

    Returns:
        - None when no cheap policy is configured, or for complex/unknown tasks.
        - "trivial" for fully measured standard-zero tasks.
        - "cheap_eligible" for standard tasks with positive scores under all ceilings.
        - "plain_only" for other measured standard tasks.

    Raises:
        ValueError: When standard evidence is inconsistent (missing scored metrics
            with state "ok" or "not_applicable", or component points not matching
            the assessment's total_points).
    """
    # No cheap policy → no band
    if not policy.cheap_models:
        return None

    # Complex/unknown tasks never get a band
    if assessment.classification in ("complex", "unknown"):
        return None

    # Only standard tasks can have a band
    if assessment.classification != "standard":
        return None

    # Collect scored metric keys from policy.bands
    scored_keys = set(policy.bands.keys())

    # Check that all scored metrics have valid evidence (ok or not_applicable)
    # and collect component points for verification
    total_component_points = 0
    for key in scored_keys:
        evidence = assessment.evidence.metrics.get(key)
        if evidence is None:
            # Missing scored metric evidence is inconsistent
            raise ValueError(f"missing scored metric evidence for {key!r}")
        if evidence.state not in ("ok", "not_applicable"):
            # unknown state is inconsistent for standard tasks
            raise ValueError(f"scored metric {key!r} has state {evidence.state!r}, expected ok or not_applicable")
        # A missing score is missing evidence, never a measured zero.
        if key not in assessment.component_points:
            raise ValueError(f"missing component points for scored metric {key!r}")
        total_component_points += assessment.component_points[key]

    # Verify component points match total_points
    if total_component_points != assessment.total_points:
        raise ValueError(
            f"component points ({total_component_points}) do not match total_points ({assessment.total_points})"
        )

    # Now determine the band
    # Trivial: fully measured zero (all metrics ok or not_applicable, total_points == 0)
    if assessment.total_points == 0:
        # Check that all metrics are either ok or not_applicable (already verified above)
        # and that there are no unknown states
        return "trivial"

    # Positive scores: check if cheap_eligible or plain_only
    # cheap_eligible: positive, every component below two, at least one configured ceiling admits
    # plain_only: other measured standard

    # Check if any two-point component exists
    has_two_point_component = any(assessment.component_points.get(key, 0) >= 2 for key in scored_keys)

    if has_two_point_component:
        return "plain_only"

    # Check if at least one cheap identity admits (under its ceiling)
    # A cheap identity admits if its max_points ceiling (policy or per-identity) is >= total_points
    # and there's no two-point veto
    if any(_ceiling(cm, policy) >= assessment.total_points for cm in policy.cheap_models):
        return "cheap_eligible"

    # No cheap identity admits, or all have zero ceiling but total_points > 0
    return "plain_only"


def eligible_seats(
    assessment: ComplexityAssessment, seats: List[RosterSeat], policy: ComplexityPolicy
) -> List[RosterSeat]:
    """Filter `seats` to those permitted for `assessment`'s classification (spec §2).

    `standard` tasks may use only seats that are not configured in
    `policy.strong_models`, keeping their supplied roster order.

    `complex` AND `unknown` tasks are both restricted to seats whose exact
    `(backend, model)` pair -- `backend="native"` for `kind="native"` seats --
    matches one of `policy.strong_models`'s configured identities (spec §2:
    "Both complex and unknown require the strong-model allowlist"; §"Models and
    dispatch rules": "Complex/unknown tasks may use only a matching, available
    model"). `unknown` means an applicable signal could not be measured, and an
    unmeasured task may well be a complex one, so it is routed conservatively
    rather than defaulting to the full roster.

    This restriction MUST stay in step with `SddCoderEngine._run_attempt`'s admission check: complex/unknown on a
    non-strong seat is refused (`complex_model_unavailable`), and so is a standard task on a strong seat
    (`standard_seat_unavailable`, FEAT-987) unless the attempt is a FEAT-1040 escalation (`escalated_from`). While this
    function was the looser of the two, every `unknown` task was planned onto a seat that dispatch refused.

    Retries use this filter only when `policy.strong_models` is empty. Otherwise `_eligible_retry_labels` returns the
    strong seats for every classification (FEAT-1040), so a failed standard task escalates to a strong seat.

    Never matches a seat nickname or an inferred alias, and never overrides
    seat availability or suspension: `seats` is expected to already be the
    caller's available/unsuspended subset.

    FEAT-1047 (spec §2, AC3): for a `standard` task a cheap seat is admitted
    only under its individual ceiling -- the per-identity `max_points` when
    set (an explicit zero narrows the identity to fully measured zero-point
    tasks), otherwise the policy-wide `cheap_max_points` -- compared against
    the assessment's `total_points` with an explicit ``is not None`` check,
    so a configured ceiling of 0 still admits measured zeroes while an
    unconfigured (None) ceiling admits nothing. The ceiling is enforced with
    the same fail-closed rule dispatch-time admission uses: preference is a
    subset of permission and never bypasses it.
    """
    if assessment.classification == "standard":
        # The band carries the two-point veto and the evidence checks; inconsistent
        # evidence fails closed for cheap seats only.
        try:
            band = routing_band(assessment, policy)
        except ValueError:
            band = None
        out: List[RosterSeat] = []
        for seat in seats:
            if is_strong_seat(seat, policy):
                continue
            identity = _cheap_identity(seat, policy)
            if identity is not None:
                if band not in ("trivial", "cheap_eligible") or assessment.total_points > _ceiling(identity, policy):
                    continue
            out.append(seat)
        return out

    return [seat for seat in seats if is_strong_seat(seat, policy)]


def available_seats(roster: RosterConfig, results: List[SeatProbeResult]) -> List[RosterSeat]:
    """Seats with available=True, roster order, `model` replaced by `model_used`."""
    by_label = {r.label: r for r in results}
    out: List[RosterSeat] = []
    for seat in roster.seats:
        result = by_label.get(seat.label)
        if result is not None and result.available:
            out.append(seat.model_copy(update={"model": result.model_used}))
    return out


def _is_weighted(ring: List[RosterSeat]) -> bool:
    """Whether *ring* needs quota accounting; all-one and all-zero rings keep plain successor rotation."""
    return {seat.weight for seat in ring} not in (set(), {0}, {1})


def reservation_order(ring: List[RosterSeat], used: Mapping[str, int]) -> List[RosterSeat]:
    """Selection order of one ring: seats with quota left, then spent ones, then zero-weight seats.

    Ring order is kept inside each group. An all-one ring is returned as it is.

    Args:
        ring: One reservation ring, head first.
        used: label -> turns consumed in the current weighted cycle.

    Returns:
        The seats in the order a selector must try them.
    """
    if not _is_weighted(ring):
        return list(ring)
    return sorted(ring, key=lambda seat: int(used.get(seat.label, 0) >= seat.weight) if seat.weight else 2)


def advance_reservation_ring(
    rings: List[List[RosterSeat]],
    label: str,
    used: Optional[Dict[str, int]] = None,
    live: Optional[Set[str]] = None,
) -> None:
    """Record one turn of *label* in its ring.

    A weighted seat stays at the head until its quota is spent; otherwise the ring
    starts at the seat's successor. A cycle ends once the positive live seats took as
    many turns as their weights add up to; turns beyond a quota are carried into the
    next cycle and unused quota is dropped.

    Args:
        rings: Reservation rings, rotated in place.
        label: The selected seat.
        used: label -> consumed turns, updated in place; ``None`` rotates only.
        live: Labels that can still be selected; ``None`` means every seat.
    """
    for ring in rings:
        for index, seat in enumerate(ring):
            if seat.label != label:
                continue
            if used is not None and seat.weight and _is_weighted(ring):
                used[label] = used.get(label, 0) + 1
                keep = used[label] < seat.weight
                active = [s for s in ring if s.weight and (live is None or s.label in live)]
                # Counted in turns, not per seat: an ineligible or busy seat that never spends its
                # quota must not keep the cycle open and freeze the weights of the others.
                if sum(used.get(s.label, 0) for s in active) >= sum(s.weight for s in active):
                    for member in ring:
                        carried = min(member.weight, used.pop(member.label, 0) - member.weight)
                        if carried > 0:
                            used[member.label] = carried
                if keep:
                    ring[:] = ring[index:] + ring[:index]
                    return
            ring[:] = ring[index + 1 :] + ring[: index + 1]
            return


class ChunkAssigner:
    """Distinct-seat chunking with a rotating start index (spec G2)."""

    def __init__(
        self,
        seats: List[RosterSeat],
        *,
        start: int = 0,
        reservation_rings: Optional[List[List[RosterSeat]]] = None,
        reservation_used: Optional[Mapping[str, int]] = None,
        live_labels: Optional[Set[str]] = None,
    ) -> None:
        """Build an assigner over the seats that can take a task now.

        Args:
            seats: Free seats tasks may be placed on.
            start: Rotation position of the first chunk (pool-less, all-one path).
            reservation_rings: A pool's rings; `assign` projects on a copy.
            reservation_used: The pool's consumed weighted turns, projected on a copy.
            live_labels: Healthy ring seats, busy ones included; ``None`` means every ring seat.
        """
        if not seats:
            raise ValueError("ChunkAssigner needs at least one seat")
        self._seats, self._start = list(seats), start % len(seats)
        # A pool-less weighted assigner has no admission hook: it owns one ring and advances it itself.
        self._owns_ring = reservation_rings is None and _is_weighted(self._seats)
        self._reservation_rings = [list(seats)] if self._owns_ring else reservation_rings
        self._used: Dict[str, int] = dict(reservation_used or {})
        self._live = live_labels

    @property
    def start(self) -> int:
        """Rotation position of the next chunk, so a rebuilt assigner can carry it on."""
        return self._start

    @property
    def seat_labels(self) -> Set[str]:
        """Labels of the seats this assigner can place a task on."""
        return {seat.label for seat in self._seats}

    def placeable_labels(self, allowed: Optional[Set[str]]) -> Set[str]:
        """Free seats of *allowed* a task may be placed on, honouring zero weight.

        While a healthy allowed seat of positive weight exists, busy or not, only
        positive seats qualify, so the result is empty when all of them are busy.

        Args:
            allowed: The task's eligible labels; ``None`` means unrestricted.

        Returns:
            The labels that can take the task now.
        """
        free = self.seat_labels if allowed is None else allowed & self.seat_labels
        known = chain(self._seats, chain.from_iterable(self._reservation_rings or []))
        positive = {
            seat.label
            for seat in known
            if seat.weight and (self._live is None or seat.label in self._live or seat.label in self.seat_labels)
        }
        if positive if allowed is None else positive & allowed:
            return free & positive
        return free

    def assign(
        self,
        wave: List[TaskRef],
        task_files: Dict[str, str],
        *,
        eligible_labels: Optional[Dict[str, Set[str]]] = None,
        preferred_labels: Optional[Dict[str, Set[str]]] = None,
    ) -> List[PlanChunk]:
        """Batches come from `partition_wave` (id order, each exclusive task alone first);
        the parallel batch is re-chunked as shared[k*n:(k+1)*n];
        task j ↦ seats[(start+j) % n]; start
        advances by one for each chunk produced, so consecutive chunks begin on a
        different seat even when every chunk is a full `n`-sized batch (a `+= len(chunk)`
        step would be a no-op mod `n` whenever the batch is full-sized).

        Execution pools supply reservation rings instead: each placement advances its
        own group in a plan-local projection. Only admission advances the pool.

        `eligible_labels`, when given, maps each wave task's ID to the set of seat
        labels it may be dispatched to (spec "Models and dispatch rules"): every
        task in `wave` must have a non-empty entry, or this raises `ValueError`.
        Seats are still assigned by the same rotating cyclic order and
        one-seat-per-chunk rule, restricted to each task's eligible set. When the
        next task's only eligible seats are already used in the current chunk,
        that chunk is closed early and a new one (on the next rotation) continues
        with that task, rather than ever dispatching it to an ineligible seat.

        `preferred_labels` (FEAT-1047, spec §2: trivial standard tasks prefer a
        cheap seat), when given, maps a task's ID to the seat labels it prefers.
        Preference is a subset of permission and never bypasses it: at each seat
        search the unused ``preferred ∩ allowed`` seats are scanned first, in the
        same cyclic rotation order, and only when that intersection is empty does
        the ordinary unused-allowed pass run -- so an occupied cheap seat never
        closes a chunk while free plain capacity remains, and a preferred label
        outside the allowed set is never assigned. An empty preferred set means
        "no preference", never "unrestricted".
        """
        if eligible_labels is not None:
            for task in wave:
                if not eligible_labels.get(task.id):
                    raise ValueError(f"task {task.id!r} has no eligible seat labels")

        rings, used = self._reservation_rings, self._used
        if rings is not None and not self._owns_ring:
            rings, used = [ring.copy() for ring in rings], dict(used)
        n = len(self._seats)
        # Exclusive tasks (`parallel: false` under the index's exclusive semantics) get a
        # chunk of their own and come first: the orchestrator dispatches only chunks[0]
        # per round, so an exclusive task queued behind shared batches could starve while
        # new shared tasks keep unblocking. `partition_wave` owns that split (FEAT-560 AC-3);
        # only its parallel batch is re-chunked by seat count here.
        batches: List[List[TaskRef]] = []
        for group in partition_wave(wave):
            if is_exclusive_batch(group):
                batches.append(group)
            else:
                batches.extend(group[k : k + n] for k in range(0, len(group), n))
        chunks: List[PlanChunk] = []
        for batch in batches:
            planned_tasks: List[PlannedTask] = []
            used_labels: Set[str] = set()
            for task in batch:
                allowed = self.placeable_labels(eligible_labels.get(task.id) if eligible_labels is not None else None)
                preferred = preferred_labels.get(task.id) if preferred_labels is not None else None
                seat = self._preferred_seat(used_labels, allowed, preferred, rings, used)
                if seat is None and planned_tasks:
                    # No unused eligible seat left in this chunk: close it and
                    # retry this task against a freshly-rotated, empty chunk
                    # instead of ever dispatching it to an ineligible seat.
                    chunks.append(PlanChunk(index=len(chunks), tasks=planned_tasks))
                    self._start = (self._start + 1) % n
                    planned_tasks = []
                    used_labels = set()
                    seat = self._preferred_seat(used_labels, allowed, preferred, rings, used)
                if seat is None:
                    raise ValueError(f"no eligible seat available for task {task.id!r}")
                planned_tasks.append(
                    PlannedTask(
                        task_id=task.id,
                        task_file=task_files.get(task.id, task.file),
                        title=task.title,
                        seat_label=seat.label,
                        native=(seat.kind == "native"),
                        backend=seat.backend,
                        model=seat.model,
                    )
                )
                if rings is not None:
                    advance_reservation_ring(rings, seat.label, used, self._live)
                used_labels.add(seat.label)
            if planned_tasks:
                chunks.append(PlanChunk(index=len(chunks), tasks=planned_tasks))
                self._start = (self._start + 1) % n
        return chunks

    def _next_seat(
        self,
        used_labels: Set[str],
        allowed: Optional[Set[str]],
        rings: Optional[List[List[RosterSeat]]],
        used: Mapping[str, int],
    ) -> Optional[RosterSeat]:
        """First seat, in current rotation order, not in `used_labels` and (when
        `allowed` is given) within that eligible set."""
        n = len(self._seats)
        candidates = (
            chain.from_iterable(reservation_order(ring, used) for ring in rings)
            if rings is not None
            else (self._seats[(self._start + offset) % n] for offset in range(n))
        )
        for candidate in candidates:
            if candidate.label in used_labels or candidate.label not in self.seat_labels:
                continue
            if allowed is not None and candidate.label not in allowed:
                continue
            return candidate
        return None

    def _preferred_seat(
        self,
        used_labels: Set[str],
        allowed: Optional[Set[str]],
        preferred: Optional[Set[str]],
        rings: Optional[List[List[RosterSeat]]],
        used: Mapping[str, int],
    ) -> Optional[RosterSeat]:
        """First unused preferred ∩ allowed seat, else the ordinary unused allowed seat.

        Preference is a subset of permission (FEAT-1047, spec §2): the preferred
        scan is restricted to the same `allowed` set the ordinary pass uses, so a
        preferred label outside the eligible set is never assigned, and an empty
        intersection falls through to the ordinary pass instead of closing the
        chunk while free plain capacity remains. Both passes keep the cyclic
        cursor's rotation order; `self._start` is untouched here -- it advances
        only when `assign` closes a chunk.
        """
        if preferred:
            narrowed = preferred if allowed is None else (preferred & allowed)
            if narrowed:
                seat = self._next_seat(used_labels, narrowed, rings, used)
                if seat is not None:
                    return seat
        return self._next_seat(used_labels, allowed, rings, used)

    def retry_seat(
        self, failed_label: str, exclude: Set[str], *, eligible_labels: Optional[Set[str]] = None
    ) -> Optional[RosterSeat]:
        """Next MCP seat after `failed_label` in roster order not in `exclude`; None when none left.

        Never returns a `kind="native"` seat: the retry ladder (`SddCoderEngine._run_task`)
        only ever calls this after an MCP-seat dispatch attempt failed, and re-dispatches via
        `dispatcher.dispatch()` — a native seat has no dispatcher (it is a Claude Code
        `Agent` call `sdd-worker` makes itself via `coder_prepare_native`), so returning one
        here would hit `_run_attempt`'s `assert seat.backend is not None` instead of
        performing a real retry (code review finding, FEAT-549).

        `eligible_labels`, when given, restricts the candidate to that set (spec:
        "Probe fallbacks, retry_seat and native preparation apply the same model
        restriction" -- a failed strong-model attempt cannot retry through a
        weak seat).

        Zero-weight seats are candidates only when no positive one is. A weighted
        assigner picks by remaining quota and counts the retry as a turn.
        """
        n = len(self._seats)
        try:
            failed_index = next(i for i, seat in enumerate(self._seats) if seat.label == failed_label)
        except StopIteration:
            failed_index = -1
        excluded = exclude | {failed_label}
        candidates: List[RosterSeat] = []
        for offset in range(1, n + 1):
            candidate = self._seats[(failed_index + offset) % n]
            if candidate.label in excluded or candidate.kind == "native":
                continue
            if eligible_labels is not None and candidate.label not in eligible_labels:
                continue
            candidates.append(candidate)
        candidates = [seat for seat in candidates if seat.weight] or candidates
        if not candidates:
            return None
        if not self._owns_ring:
            return candidates[0]
        labels = {seat.label for seat in candidates}
        chosen = next(s for s in reservation_order(self._reservation_rings[0], self._used) if s.label in labels)
        advance_reservation_ring(self._reservation_rings, chosen.label, self._used)
        return chosen
