"""Bounded spawn execution for trusted WhatIf jobs.

Every async simulation is solved in a dedicated ``spawn`` child process so the
event loop stays responsive and a job can really be stopped (``Future.cancel``
cannot stop CPU work in Python 3.12). The child receives only data and
host-approved *descriptors* (names, versions, digests, an importable factory
reference); it rebuilds the curated catalog itself and verifies every identity
before running anything. Process isolation here bounds time, memory handling
and cleanup; it is NOT a security sandbox for untrusted code.
"""

from __future__ import annotations

import asyncio
import importlib
import logging
import multiprocessing
import os
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Deque, Dict, Mapping, Optional, Sequence, Tuple

import pandas as pd

from parrot_tools.whatif import (
    CuratedTransformRegistration,
    DerivedMetric,
    ScenarioResult,
    WhatIfConstraint,
    WhatIfDSL,
    WhatIfObjective,
)
from parrot_tools.whatif_models import ExecutionLimits, ScenarioDefinition, TransformProvenance

logger = logging.getLogger(__name__)

#: Seconds the parent waits for the child's handshake (imports + payload load).
_STARTUP_TIMEOUT_S = 60.0
#: Extra seconds after ``timeout_s`` before the parent kills a child that did not answer.
_DEADLINE_GRACE_S = 1.0
#: Async polling interval of the supervision loop.
_POLL_S = 0.01
#: Seconds granted to ``terminate``/``kill`` before the next escalation.
_REAP_GRACE_S = 2.0
#: Child-side parent-liveness/cancellation check interval.
_WATCHDOG_S = 0.2


# ===== Job payload (data and descriptors only) =====


@dataclass(frozen=True)
class _JobSpec:
    """Picklable job: frames, definitions and descriptors; never catalogs, agents or credentials."""

    df: pd.DataFrame
    name: str
    definition: Optional[ScenarioDefinition]
    derived_metrics: Tuple[DerivedMetric, ...]
    legacy_actions: Tuple[Any, ...]
    objectives: Tuple[WhatIfObjective, ...]
    constraints: Tuple[WhatIfConstraint, ...]
    algorithm: str
    max_actions: int
    mode: str
    limits: ExecutionLimits
    pins: Tuple[TransformProvenance, ...]
    factory: Optional[Tuple[str, str]]


@dataclass(eq=False)
class _RunJob:
    """Parent-side bookkeeping of one admitted job (identity-hashed)."""

    cancel_requested: bool = False


# ===== DSL assembly (shared by the toolkit's validation probe and the child) =====


def _apply_goals(
    dsl: WhatIfDSL, objectives: Sequence[WhatIfObjective], constraints: Sequence[WhatIfConstraint]
) -> None:
    """Map objectives and constraints onto DSL calls."""
    for obj in objectives:
        obj_type = obj.type.lower()
        if obj_type == "minimize":
            dsl.minimize(obj.metric, weight=obj.weight)
        elif obj_type == "maximize":
            dsl.maximize(obj.metric, weight=obj.weight)
        elif obj_type == "target":
            dsl.target(obj.metric, obj.target_value, weight=obj.weight)
    for con in constraints:
        con_type = con.type.lower()
        if con_type == "max_change":
            dsl.constrain_change(con.metric, con.value)
        elif con_type == "min_value":
            dsl.constrain_min(con.metric, con.value)
        elif con_type == "max_value":
            dsl.constrain_max(con.metric, con.value)
        elif con_type == "ratio":
            dsl.constrain_ratio(con.metric, con.reference_metric, con.value)


def _configure_actions(dsl: WhatIfDSL, actions: Sequence[Any]) -> None:
    """Map legacy ``WhatIfAction`` objects/dicts onto DSL ``can_*`` calls."""
    for action in actions:
        if isinstance(action, dict):
            action_type = action.get("type", "").lower()
            params = action.get("parameters", {})
            target = action.get("target", "")
        else:
            action_type = action.type.lower()
            params = action.parameters if hasattr(action, "parameters") else {}
            target = action.target if hasattr(action, "target") else ""

        if action_type == "close_region":
            dsl.can_close_regions(params.get("regions"))
        elif action_type == "exclude_values":
            dsl.can_exclude_values(params.get("column", target), params.get("values"))
        elif action_type == "adjust_metric":
            dsl.can_adjust_metric(
                metric=target,
                min_pct=params.get("min_pct", -50),
                max_pct=params.get("max_pct", 50),
                group_by=params.get("group_by"),
            )
        elif action_type == "scale_proportional":
            dsl.can_scale_proportional(
                base_column=target,
                affected_columns=params.get("affected_columns", []),
                min_pct=params.get("min_pct", -50),
                max_pct=params.get("max_pct", 100),
                group_by=params.get("group_by"),
            )
        elif action_type == "scale_entity":
            dsl.can_scale_entity(
                entity_column=params.get("entity_column", target),
                target_columns=params.get("target_columns", []),
                entities=params.get("entities"),
                min_pct=params.get("min_pct", -100),
                max_pct=params.get("max_pct", 0),
            )


def _build_dsl(spec: _JobSpec, transforms: Mapping[str, CuratedTransformRegistration]) -> WhatIfDSL:
    """Assemble the DSL of one job from its descriptors (child side)."""
    if spec.definition is None:
        dsl = WhatIfDSL(spec.df, name=spec.name)
    else:
        dsl = WhatIfDSL(spec.df, name=spec.name, definition=spec.definition, transforms=dict(transforms))
    for metric in spec.derived_metrics:
        dsl.register_derived_metric(metric.name, metric.formula, metric.description or "")
    dsl.initialize_optimizer()
    _apply_goals(dsl, spec.objectives, spec.constraints)
    _configure_actions(dsl, spec.legacy_actions)
    return dsl


# ===== Factory references =====


def _factory_reference(factory: Any) -> Tuple[str, str]:
    """Return ``(module, qualname)`` of an importable module-level factory; reject closures/lambdas."""
    qualname = getattr(factory, "__qualname__", "")
    module_name = getattr(factory, "__module__", None)
    problem: Optional[str] = None
    if not callable(factory) or not qualname or not module_name:
        problem = "transform_catalog_factory must be an importable module-level function"
    elif "<lambda>" in qualname or "<locals>" in qualname:
        problem = "transform_catalog_factory must not be a lambda or closure"
    elif module_name == "__main__":
        problem = "transform_catalog_factory cannot live in __main__; a spawned child cannot import it"
    else:
        try:
            target: Any = importlib.import_module(module_name)
            for part in qualname.split("."):
                target = getattr(target, part)
        except Exception:  # noqa: BLE001 - any import problem means "not rebuildable"
            target = None
        if target is not factory:
            problem = "transform_catalog_factory cannot be rebuilt by import"
    if problem:
        raise ValueError(f"INVALID_TRANSFORM_CONFIG: {problem}")
    return module_name, qualname  # type: ignore[return-value]


def _rebuild_catalog(
    factory: Optional[Tuple[str, str]], pins: Sequence[TransformProvenance]
) -> Dict[str, CuratedTransformRegistration]:
    """Child side: run the host factory once and verify every pinned identity.

    Raises:
        ValueError: ``TRANSFORM_NOT_AVAILABLE`` for a missing/foreign registration or
            ``TRANSFORM_VERSION_MISMATCH`` when version, code digest or contract digest differ.
    """
    if not pins:
        return {}
    if factory is None:
        raise ValueError("TRANSFORM_NOT_AVAILABLE: no curated transform catalog is configured.")
    target: Any = importlib.import_module(factory[0])
    for part in factory[1].split("."):
        target = getattr(target, part)
    catalog = dict(target())
    rebuilt: Dict[str, CuratedTransformRegistration] = {}
    for pin in pins:
        registration = catalog.get(pin.transformer)
        if not isinstance(registration, CuratedTransformRegistration) or registration.name != pin.transformer:
            raise ValueError(
                f"TRANSFORM_NOT_AVAILABLE: Transformer '{pin.transformer}' is not available in this scope."
            )
        if (
            registration.version != pin.version
            or registration.code_digest != pin.code_digest
            or registration.contract_digest != pin.contract_digest
        ):
            raise ValueError(
                f"TRANSFORM_VERSION_MISMATCH: Transformer '{pin.transformer}' no longer matches the pinned "
                "version, code digest and contract."
            )
        rebuilt[pin.transformer] = registration
    return rebuilt


# ===== Child process =====


def _watchdog(cancel_conn: Any, parent_pid: int) -> None:
    """Exit the child as soon as the parent closes the cancel channel or disappears.

    The channel is a pipe, not a ``multiprocessing.Event``: ``Event.set()`` blocks forever when a
    waiter was killed while sleeping, and EOF also fires when the parent process itself dies.
    """
    while True:
        try:
            if cancel_conn.poll(_WATCHDOG_S) or os.getppid() != parent_pid:
                os._exit(0)
        except (OSError, EOFError):
            os._exit(0)


def _child_main(conn: Any, cancel_conn: Any, parent_pid: int, spec: _JobSpec) -> None:
    """Spawned entry point: handshake, rebuild the catalog, solve, answer once."""
    try:
        threading.Thread(target=_watchdog, args=(cancel_conn, parent_pid), daemon=True).start()
        conn.send(("hello", os.getpid()))
        transforms = _rebuild_catalog(spec.factory, spec.pins)
        dsl = _build_dsl(spec, transforms)
        result = dsl.solve(spec.max_actions, spec.algorithm, mode=spec.mode, limits=spec.limits)
        conn.send(("result", result))
    except ValueError as exc:
        _answer(conn, ("error", str(exc)))
    except BaseException as exc:  # noqa: BLE001 - the parent only needs the exception type
        _answer(conn, ("failed", type(exc).__name__))
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001 - nothing left to report to
            pass


def _answer(conn: Any, message: Tuple[str, str]) -> None:
    """Send a failure message; a broken channel leaves the parent to detect the exit."""
    try:
        conn.send(message)
    except Exception:  # noqa: BLE001 - parent detects the dead channel
        pass


def _reap(proc: Any, *resources: Any) -> None:
    """Terminate, collect and release one worker process and its channel ends."""
    try:
        if proc.pid is not None:
            if proc.is_alive():
                proc.terminate()
                proc.join(_REAP_GRACE_S)
                if proc.is_alive():
                    proc.kill()
                    proc.join(_REAP_GRACE_S)
            else:
                proc.join(0)
            if not proc.is_alive():
                proc.close()
    except Exception as exc:  # noqa: BLE001 - cleanup is best effort
        logger.warning("WhatIfRuntime: could not reap worker: %s", type(exc).__name__)
    for resource in resources:
        try:
            resource.close()
        except Exception:  # noqa: BLE001 - already closed
            pass


# ===== Runtime =====


class ScenarioRuntime:
    """Bound CPU work and cleanup; do not pass catalogs/credentials as arguments; this is not a security sandbox."""

    def __init__(
        self,
        limits: ExecutionLimits,
        *,
        transform_catalog_factory: Callable[[], Mapping[str, CuratedTransformRegistration]] | None = None,
    ) -> None:
        """Validate the host factory's importability; create lazy state without spawning at construction time.

        Args:
            limits: Host execution limits (workers, queue, rows, bytes, timeout).
            transform_catalog_factory: Importable module-level zero-argument function returning
                ``{name: CuratedTransformRegistration}``; rebuilt inside every child.

        Raises:
            ValueError: ``INVALID_TRANSFORM_CONFIG`` for closures, lambdas or non-importable factories.
        """
        self._limits = limits
        self._factory_ref: Optional[Tuple[str, str]] = (
            _factory_reference(transform_catalog_factory) if transform_catalog_factory is not None else None
        )
        self._active = 0
        self._pending = 0
        self._idle = asyncio.Event()
        self._idle.set()
        self._closing = False
        self._waiters: Deque["asyncio.Future[None]"] = deque()
        self._jobs: set = set()

    # -- admission and capacity ------------------------------------------------

    def _validate_input(self, df: pd.DataFrame) -> None:
        """Reject oversized input before anything is serialized."""
        if len(df) > self._limits.max_rows:
            raise ValueError("RESOURCE_LIMIT: input exceeds the configured row/byte limits")
        if int(df.memory_usage(index=True, deep=True).sum()) > self._limits.max_input_bytes:
            raise ValueError("RESOURCE_LIMIT: input exceeds the configured row/byte limits")

    def _admit(self) -> _RunJob:
        """Take a bounded queue position (active + waiting) or reject; synchronous, so race-free."""
        if self._closing:
            raise ValueError("CANCELLED: the scenario runtime is closing")
        if self._pending >= self._limits.max_workers + self._limits.queue_size:
            raise ValueError("RESOURCE_LIMIT: the execution queue is full; retry later")
        self._pending += 1
        self._idle.clear()
        job = _RunJob()
        self._jobs.add(job)
        return job

    async def _acquire(self) -> None:
        """Wait for one of ``max_workers`` slots; cancellation/closing leaves no slot behind."""
        if self._active < self._limits.max_workers and not self._waiters:
            self._active += 1
            return
        waiter: "asyncio.Future[None]" = asyncio.get_running_loop().create_future()
        self._waiters.append(waiter)
        try:
            await waiter
        except BaseException:
            if waiter in self._waiters:
                self._waiters.remove(waiter)
            elif waiter.done() and not waiter.cancelled() and waiter.exception() is None:
                self._release_slot()  # the slot was handed to us just before the interruption
            raise

    def _release_slot(self) -> None:
        """Free a slot and hand it to the first live waiter."""
        self._active -= 1
        while self._waiters:
            waiter = self._waiters.popleft()
            if not waiter.done():
                self._active += 1
                waiter.set_result(None)
                return

    # -- public API ------------------------------------------------------------

    async def run(
        self,
        df: pd.DataFrame,
        definition: ScenarioDefinition | None,
        *,
        objectives: list[WhatIfObjective],
        constraints: list[WhatIfConstraint],
        algorithm: str,
        max_actions: int,
        authorized_transforms: tuple[TransformProvenance, ...] = (),
        mode: str = "auto",
        name: str = "scenario",
        derived_metrics: Sequence[DerivedMetric] = (),
        legacy_actions: Sequence[Any] = (),
    ) -> ScenarioResult:
        """Rebuild/verify approved transforms, run copied snapshot and reap on cancellation, deadline or failure.

        Args:
            df: Immutable base snapshot (copied into the child by serialization).
            definition: Effective canonical definition, or ``None`` for legacy-only scenarios.
            objectives: Optimization objectives.
            constraints: Optimization constraints.
            algorithm: ``greedy`` / ``exhaustive`` (``genetic`` is a deprecated alias).
            max_actions: Maximum number of legacy actions / greedy rounds.
            authorized_transforms: Pinned curated identities captured by the host before the call.
            mode: ``auto`` / ``simulate`` / ``optimize``.
            name: Scenario name forwarded to the DSL.
            derived_metrics: Derived metrics to register.
            legacy_actions: Legacy ``WhatIfAction`` objects/dicts.

        Returns:
            The solver's :class:`ScenarioResult`, computed inside the child.

        Raises:
            ValueError: Coded failures: ``RESOURCE_LIMIT``, ``TIMEOUT``, ``WORKER_FAILED``,
                ``CANCELLED``, ``TRANSFORM_*`` or the solver's own coded errors.
            asyncio.CancelledError: The caller was cancelled; the child is terminated and collected.
        """
        self._validate_input(df)
        spec = _JobSpec(
            df=df,
            name=name,
            definition=definition,
            derived_metrics=tuple(derived_metrics),
            legacy_actions=tuple(legacy_actions),
            objectives=tuple(objectives),
            constraints=tuple(constraints),
            algorithm=algorithm,
            max_actions=max_actions,
            mode=mode,
            limits=self._limits,
            pins=tuple(authorized_transforms),
            factory=self._factory_ref,
        )
        job = self._admit()
        try:
            await self._acquire()
            try:
                return await self._execute(job, spec)
            finally:
                self._release_slot()
        finally:
            self._jobs.discard(job)
            self._pending -= 1
            if not self._pending:
                self._idle.set()

    async def close(self) -> None:
        """Cancel/reap active work and drain queued jobs; remain safe on repeated calls."""
        self._closing = True
        try:
            for job in list(self._jobs):
                job.cancel_requested = True
            while self._waiters:
                waiter = self._waiters.popleft()
                if not waiter.done():
                    waiter.set_exception(ValueError("CANCELLED: the scenario runtime was closed"))
            await self._idle.wait()
        finally:
            self._closing = False

    # -- child lifecycle -------------------------------------------------------

    async def _execute(self, job: _RunJob, spec: _JobSpec) -> ScenarioResult:
        """Spawn one dedicated process, supervise it and always reap it before releasing capacity."""
        ctx = multiprocessing.get_context("spawn")
        recv, send = ctx.Pipe(duplex=False)
        cancel_recv, cancel_send = ctx.Pipe(duplex=False)
        proc = ctx.Process(
            target=_child_main,
            args=(send, cancel_recv, os.getpid(), spec),
            name="whatif-scenario-worker",
            daemon=True,
        )
        try:
            await self._start(proc)
            send.close()  # only the child holds the writing end, so its exit shows up as EOF
            cancel_recv.close()
            return await self._supervise(job, proc, recv, spec.limits)
        finally:
            _reap(proc, cancel_send, recv, send, cancel_recv)

    @staticmethod
    async def _start(proc: Any) -> None:
        """Start off the event loop (the payload is written to the child while it boots)."""
        starting = asyncio.ensure_future(asyncio.to_thread(proc.start))
        try:
            await asyncio.shield(starting)
        except asyncio.CancelledError:
            # The thread cannot be interrupted: let it finish, then the caller reaps what it started.
            while not starting.done():
                try:
                    await asyncio.wait({starting})
                except asyncio.CancelledError:
                    continue
            if not starting.cancelled():
                starting.exception()
            raise
        except Exception as exc:  # noqa: BLE001 - e.g. an unserializable payload
            logger.warning("WhatIfRuntime: could not start worker: %s", type(exc).__name__)
            raise ValueError("WORKER_FAILED: the scenario worker could not be started") from exc

    @staticmethod
    def _poll(recv: Any) -> Optional[Tuple[Any, ...]]:
        """Return one pending child message, or ``None``; a broken channel is a worker failure."""
        try:
            if recv.poll(0):
                return recv.recv()
        except Exception as exc:  # noqa: BLE001 - EOF, truncated or undecodable message
            logger.warning("WhatIfRuntime: worker channel failed: %s", type(exc).__name__)
            raise ValueError("WORKER_FAILED: the scenario worker failed") from exc
        return None

    async def _supervise(self, job: _RunJob, proc: Any, recv: Any, limits: ExecutionLimits) -> ScenarioResult:
        """Poll the child with a deadline and cancellation; only a verified answer is returned."""
        begun = time.monotonic()
        deadline = begun + _STARTUP_TIMEOUT_S
        greeted = False
        while True:
            if job.cancel_requested:
                raise ValueError("CANCELLED: the scenario run was cancelled")
            if time.monotonic() >= deadline:
                raise ValueError(f"TIMEOUT: scenario execution exceeded {limits.timeout_s:g}s")
            message = self._poll(recv)
            if message is None and not proc.is_alive():
                message = self._poll(recv)  # final drain: the answer may precede the exit
                if message is None:
                    raise ValueError("WORKER_FAILED: the scenario worker exited unexpectedly")
            if message is not None:
                kind = message[0] if message else None
                if kind == "hello":
                    greeted = True
                    deadline = time.monotonic() + limits.timeout_s + _DEADLINE_GRACE_S
                    continue
                if kind == "result" and greeted and isinstance(message[1], ScenarioResult):
                    return message[1]
                if kind == "error" and isinstance(message[1], str):
                    raise ValueError(message[1])
                if kind == "failed":
                    logger.warning("WhatIfRuntime: worker failed with %s", message[1])
                raise ValueError("WORKER_FAILED: the scenario worker failed")
            await asyncio.sleep(_POLL_S)


__all__ = ["ScenarioRuntime"]
