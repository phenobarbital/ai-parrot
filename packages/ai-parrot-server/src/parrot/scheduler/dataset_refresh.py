"""Application lifecycle adapter for process-local dataset refresh polling."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from aiohttp import web
from parrot.scheduler.base import SchedulerManager, ScheduleType
from parrot.scheduler.manager import schedule
from parrot.tools.dataset_manager.refresh import DatasetRefreshService

if TYPE_CHECKING:
    from parrot.tools.dataset_manager.catalog_snapshots import CatalogSnapshotCache


class DatasetRefreshScheduler:
    """Borrow an existing scheduler and service; own only one polling job."""

    def __init__(
        self,
        service: DatasetRefreshService | CatalogSnapshotCache,
        scheduler: SchedulerManager,
        *,
        name: str,
    ) -> None:
        """Store borrowed resources and a stable application-unique name.

        Args:
            service: The dataset refresh service or catalog snapshot cache to poll.
            scheduler: The scheduler manager that runs the polling job.
            name: Application-unique name; the job id is ``auto_{name}_refresh_due``.
        """
        self.logger = logging.getLogger(__name__)
        self.service = service
        self.scheduler = scheduler
        self.name = name
        self._job_id = f"auto_{name}_refresh_due"
        self._owns_job = False
        self._installed_on: web.Application | None = None

    def install(self, app: web.Application) -> None:
        """Attach ordered lifecycle hooks; call it after ``scheduler.setup(app)``.

        Startup is appended after the scheduler's own handler (so the scheduler runs first) and
        shutdown is inserted at the front (so polling and claims stop before the scheduler does).
        ``app.cleanup_ctx`` is never used: aiohttp enters it before every startup handler, when the
        scheduler is not running yet.

        Args:
            app: The aiohttp application the scheduler was set up on.

        Raises:
            RuntimeError: If the scheduler was not set up on ``app``, or this adapter is already
                installed on a different application.
        """
        if self.scheduler.app is not app:
            raise RuntimeError("DatasetRefreshScheduler.install() requires scheduler.setup(app) on the same app first")
        if self._installed_on is app:
            return
        if self._installed_on is not None:
            raise RuntimeError("DatasetRefreshScheduler is already installed on another application")
        self._installed_on = app
        app.on_startup.append(self._on_startup)
        app.on_shutdown.insert(0, self._on_shutdown)

    async def _on_startup(self, app: web.Application) -> None:
        """Aiohttp startup hook: register the polling job."""
        await self.start()

    async def _on_shutdown(self, app: web.Application) -> None:
        """Aiohttp shutdown hook: stop polling and drain the service."""
        await self.stop()

    async def start(self) -> None:
        """Register one stable process-local polling job on a running scheduler.

        Idempotent after a successful start. Also usable by a headless host.

        Raises:
            RuntimeError: If the scheduler is not running, the job id is already taken, or the
                registration count is not exactly one (the owned partial registration is removed).
        """
        if self._owns_job:
            return
        if not self.scheduler.scheduler.running:
            raise RuntimeError("DatasetRefreshScheduler.start() requires a running scheduler")
        if self._job_id in self.scheduler._code_jobs or self.scheduler.scheduler.get_job(self._job_id) is not None:
            raise RuntimeError(f"scheduler job id {self._job_id!r} is already registered")
        try:
            registered = self.scheduler.register_object_schedules(self, self.name, coordinated=False)
        except BaseException:
            self._remove_owned_job()
            raise
        if registered != 1:
            self._remove_owned_job()
            raise RuntimeError(f"expected exactly one polling job for {self.name!r}, registered {registered}")
        self._owns_job = True
        self.logger.info("Dataset refresh polling job %s registered", self._job_id)

    # shortcut: five-second process-local polling, so a due refresh starts within one poll
    # interval plus the queueing delay of the attempts already running; revisit for
    # cross-worker coordination or a push-based trigger when that latency matters.
    @schedule(ScheduleType.INTERVAL, seconds=5)
    async def refresh_due(self) -> None:
        """Dispatch due bindings or cache refreshes without awaiting their source fetches."""
        await self.service.run_due()

    def _remove_owned_job(self) -> None:
        """Remove only this adapter's job and record, tolerating a stopped scheduler."""
        try:
            self.scheduler.unregister_object_schedules(self.name)
        except Exception as exc:  # noqa: BLE001 - shutdown must continue
            self.logger.warning("Dataset refresh polling job could not be removed (%s)", type(exc).__name__)

    async def stop(self) -> None:
        """Remove the owned polling job and drain the service, leaving borrowed resources open.

        Idempotent; tolerates a scheduler that already stopped. The service is closed even when
        the job was never registered or its removal failed.
        """
        try:
            if self._owns_job:
                self._owns_job = False
                self._remove_owned_job()
        finally:
            await self.service.close()
