"""Application lifecycle adapter for process-local dataset refresh polling."""
from __future__ import annotations

import logging
from aiohttp import web
from parrot.scheduler.base import SchedulerManager, ScheduleType
from parrot.scheduler.manager import schedule
from parrot.tools.dataset_manager.refresh import DatasetRefreshService


class DatasetRefreshScheduler:
    """Borrow an existing scheduler and service; own only one polling job."""

    def __init__(self, service: DatasetRefreshService, scheduler: SchedulerManager, *, name: str) -> None:
        """Store borrowed resources and a stable application-unique name.

        Args:
            service: The dataset refresh service to poll.
            scheduler: The scheduler manager to register the job with.
            name: Application-unique name for this adapter instance.
        """
        self.logger = logging.getLogger(__name__)
        self.service = service
        self.scheduler = scheduler
        self.name = name
        # Private idempotency/ownership state
        self._job_id: str | None = None
        self._registered = False

    def install(self, app: web.Application) -> None:
        """Attach ordered lifecycle hooks after scheduler.setup(app).

        Args:
            app: The aiohttp application to register hooks with.

        The scheduler starts first and the adapter stops first.
        """
        # Record the service in the app for later access
        app["dataset_refresh_scheduler"] = self

        # Append startup after scheduler setup
        if "on_startup" not in app:
            app["on_startup"] = []
        app["on_startup"].append(self._startup)

        # Prepend shutdown before scheduler stop
        if "on_cleanup" not in app:
            app["on_cleanup"] = []
        app["on_cleanup"].insert(0, self._shutdown)

    async def _startup(self) -> None:
        """Register the polling job on scheduler start."""
        await self.start()

    async def _shutdown(self) -> None:
        """Remove the polling job on scheduler stop."""
        await self.stop()

    async def start(self) -> None:
        """Register one stable process-local polling job on a running scheduler.

        Raises:
            RuntimeError: If the scheduler is not running, a job-ID collision exists,
                or the registration count is not exactly one.
        """
        if not self.scheduler.app:
            raise RuntimeError("Cannot start: scheduler is not installed on an application")

        if self._registered:
            self.logger.info("DatasetRefreshScheduler '%s' already registered, skipping", self.name)
            return

        # Check for job-ID collision
        if self._job_id is not None:
            existing_jobs = self.scheduler.scheduler.get_jobs(job_id=self._job_id)
            if existing_jobs:
                raise RuntimeError(
                    f"Job-ID collision: {self._job_id} already exists in scheduler"
                )

        # Register with coordinated=False using the stable auto_{name}_refresh_due ID
        self._job_id = f"auto_{self.name}_refresh_due"
        registered = self.scheduler.register_object_schedules(
            self,
            self.name,
            coordinated=False,
        )

        if registered != 1:
            raise RuntimeError(
                f"Expected exactly 1 job to be registered, got {registered}"
            )

        self._registered = True
        self.logger.info(
            "DatasetRefreshScheduler '%s' registered polling job '%s' with local executor",
            self.name,
            self._job_id,
        )

    @schedule(ScheduleType.INTERVAL, seconds=5)
    async def refresh_due(self) -> None:
        """Dispatch due bindings without awaiting their source fetches."""
        await self.service.run_due()

    async def stop(self) -> None:
        """Remove the owned polling job and drain the service, leaving borrowed resources open.

        The method is idempotent and tolerates a stopped scheduler.
        """
        if not self._registered:
            self.logger.info("DatasetRefreshScheduler '%s' not registered, nothing to stop", self.name)
            return

        # Remove only the owned job/record
        if self._job_id is not None:
            try:
                self.scheduler.unregister_object_schedules(self.name)
            except Exception as exc:  # noqa: BLE001
                self.logger.warning(
                    "Failed to unregister job '%s' for scheduler '%s': %s",
                    self._job_id,
                    self.name,
                    exc,
                )
            finally:
                self._job_id = None

        self._registered = False
        self.logger.info("DatasetRefreshScheduler '%s' stopped", self.name)

        # Drain service work in finally block
        try:
            await self.service.close()
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("Error draining service '%s': %s", self.name, exc)
