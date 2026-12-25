"""KnowFlow AI background worker process.

A separate, long-running process. On start it validates its configuration and refuses to run
unless the database is reachable, pgvector is installed and the schema is at the latest
migration. Then it loops until SIGINT/SIGTERM:

* claims due jobs from the PostgreSQL queue (``FOR UPDATE SKIP LOCKED``) and runs the handler
  registered for each job kind; failures are retried with back-off, then marked dead;
* every five minutes runs housekeeping (stale jobs, stuck documents, expired sessions, auth
  tokens and rate-limit counters, old metrics);
* logs a heartbeat with the number of queued jobs.

Job payloads and error messages are never logged: email jobs contain one-time links. Log lines
about a job carry the ID of the request that queued it.
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import sys
import threading
import time
from collections.abc import Callable
from types import FrameType

from knowflow_api.ai.service import build_ai_service
from knowflow_api.core.config import ConfigError
from knowflow_api.core.logging import configure_logging
from knowflow_api.core.request_context import reset_request_id, set_request_id
from knowflow_api.db.session import create_db_engine, create_session_factory
from knowflow_api.email.mailer import build_mailer
from knowflow_api.jobs import queue
from knowflow_api.jobs.documents import DOCUMENT_INGEST, STORAGE_DELETE, DocumentJobs
from knowflow_api.jobs.email import EMAIL_SEND, handle_email_send
from knowflow_api.jobs.housekeeping import run_housekeeping
from knowflow_api.models import Job, JobStatus
from knowflow_api.services.health import HealthService
from knowflow_api.storage.backends import build_storage
from pydantic import ValidationError
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from knowflow_worker.config import WorkerSettings

logger = logging.getLogger("knowflow.worker")

Handler = Callable[[queue.ClaimedJob], None]
HOUSEKEEPING_INTERVAL_SECONDS = 300.0


class WorkerNotReady(RuntimeError):
    pass


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def default_handlers(
    settings: WorkerSettings, engine: Engine, sessions: sessionmaker[Session]
) -> dict[str, Handler]:
    mailer = build_mailer(settings)
    documents = DocumentJobs(
        settings, sessions, build_storage(settings, engine), build_ai_service(settings, engine)
    )
    return {
        EMAIL_SEND: lambda job: handle_email_send(job.payload, mailer),
        DOCUMENT_INGEST: documents.handle_ingest,
        STORAGE_DELETE: documents.handle_delete,
    }


class Worker:
    def __init__(
        self,
        settings: WorkerSettings,
        engine: Engine,
        clock: Callable[[], float] = time.monotonic,
        handlers: dict[str, Handler] | None = None,
    ) -> None:
        self.settings = settings
        self.engine = engine
        self.clock = clock
        self.id = worker_id()
        self.sessions: sessionmaker[Session] = create_session_factory(engine)
        self.handlers = (
            handlers if handlers is not None else default_handlers(settings, engine, self.sessions)
        )
        self._last_heartbeat: float | None = None
        self._last_housekeeping: float | None = None

    def check_ready(self) -> None:
        """Fail fast if the database, pgvector or the schema version is not as expected."""
        readiness = HealthService(self.engine).readiness()
        if readiness.status != "ok":
            checks = readiness.checks
            named = {
                "database": checks.database,
                "pgvector": checks.pgvector,
                "migrations": checks.migrations,
            }
            problems = {name: check.detail for name, check in named.items() if check.status != "ok"}
            raise WorkerNotReady(f"dependencies not ready: {problems}")

    def queued_job_count(self) -> int:
        with self.engine.connect() as conn:
            query = select(func.count()).select_from(Job).where(Job.status == JobStatus.QUEUED)
            return int(conn.execute(query).scalar_one())

    def process_batch(self) -> int:
        """Run up to ``worker_batch_size`` due jobs, claimed one at a time so that a slow document
        does not hold locks on jobs that are still waiting. Returns how many ran."""
        for done in range(self.settings.worker_batch_size):
            with self.sessions() as db:
                jobs = queue.claim(db, self.id, limit=1)
            if not jobs:
                return done
            context = set_request_id(jobs[0].request_id)
            try:
                self._run_job(jobs[0])
            finally:
                reset_request_id(context)
        return self.settings.worker_batch_size

    def _run_job(self, job: queue.ClaimedJob) -> None:
        fields = {"job_id": str(job.id), "kind": job.kind, "attempt": job.attempts}
        handler = self.handlers.get(job.kind)
        if handler is None:
            with self.sessions() as db:
                queue.fail(db, job, f"no handler for job kind '{job.kind}'", permanent=True)
            logger.error("Unknown job kind", extra=fields)
            return
        started = time.perf_counter()
        try:
            handler(job)
        except Exception as exc:
            with self.sessions() as db:
                status = queue.fail(
                    db,
                    job,
                    f"{type(exc).__name__}: {exc}",
                    permanent=isinstance(exc, queue.PermanentJobError),
                    delay_seconds=exc.delay_seconds if isinstance(exc, queue.RetryLater) else None,
                )
            logger.warning(
                "Job failed",
                extra={**fields, "error_type": type(exc).__name__, "next_status": status.value},
            )
            return
        with self.sessions() as db:
            queue.complete(db, job.id)
        duration = round((time.perf_counter() - started) * 1000, 1)
        logger.info("Job succeeded", extra={**fields, "duration_ms": duration})

    def housekeeping_if_due(self) -> None:
        now = self.clock()
        if (
            self._last_housekeeping is not None
            and now - self._last_housekeeping < HOUSEKEEPING_INTERVAL_SECONDS
        ):
            return
        self._last_housekeeping = now
        with self.sessions() as db:
            logger.info("Housekeeping", extra={"worker_id": self.id, **run_housekeeping(db)})

    def heartbeat_if_due(self) -> None:
        now = self.clock()
        if (
            self._last_heartbeat is None
            or now - self._last_heartbeat >= self.settings.worker_heartbeat_seconds
        ):
            self._last_heartbeat = now
            logger.info(
                "Worker heartbeat", extra={"worker_id": self.id, "queued_jobs": self.queued_job_count()}
            )

    def tick(self) -> int:
        """One loop iteration. Returns the number of jobs claimed."""
        self.heartbeat_if_due()
        self.housekeeping_if_due()
        return self.process_batch()

    def run(self, stop: threading.Event) -> None:
        logger.info(
            "Worker started",
            extra={
                "worker_id": self.id,
                "database": self.settings.database_host,
                "poll_interval_s": self.settings.worker_poll_interval_seconds,
                "job_kinds": sorted(self.handlers),
            },
        )
        while not stop.is_set():
            claimed = 0
            try:
                claimed = self.tick()
            except Exception:  # keep the process alive through transient database errors
                logger.exception("Worker loop iteration failed", extra={"worker_id": self.id})
            # A full batch means more work is probably waiting: go again without sleeping.
            if claimed < self.settings.worker_batch_size:
                stop.wait(self.settings.worker_poll_interval_seconds)
        logger.info("Worker stopped", extra={"worker_id": self.id})


def install_signal_handlers(stop: threading.Event) -> None:
    def _handle(signum: int, _frame: FrameType | None) -> None:
        logger.info("Shutdown signal received", extra={"signal": signal.Signals(signum).name})
        stop.set()

    signal.signal(signal.SIGINT, _handle)
    signal.signal(signal.SIGTERM, _handle)


def main() -> int:
    try:
        settings = WorkerSettings()
    except ValidationError as exc:
        fields = ", ".join(".".join(str(p) for p in e["loc"]).upper() for e in exc.errors())
        print(f"Invalid worker configuration: {fields}", file=sys.stderr)
        return 2
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    configure_logging(settings.log_level, settings.effective_log_format)
    engine = create_db_engine(settings)
    worker = Worker(settings, engine)
    try:
        worker.check_ready()
    except WorkerNotReady as exc:
        logger.error("Worker cannot start", extra={"reason": str(exc)})
        engine.dispose()
        return 1

    stop = threading.Event()
    install_signal_handlers(stop)
    try:
        worker.run(stop)
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
