"""One long-running write per project at a time, and closure checks that run in the background.

Ingestion, applying a change request and the closure check (which re-ingests) all rewrite a project's
requirement versions, links and findings. Two of them at once on the same project collide on unique keys,
so each takes the project's slot first; a second request gets 409 instead of a half-done write.

A closure check re-ingests with the project's AI provider, which can take many minutes with a rate-limited
model - longer than a browser or proxy keeps a request open. It therefore runs in a background thread with
its own database session; the API returns at once and the UI polls the handoff until the check is done.

State is kept in process memory: the app runs as a single uvicorn process (`hve-assurance serve`). After a
restart nothing is running, and a check that was interrupted simply has to be run again.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone

log = logging.getLogger("hve_assurance.api.jobs")

KIND_LABEL = {"ingestion": "an ingestion", "change-request": "a change request",
              "closure-check": "a closure check"}


class ProjectBusy(Exception):
    """Another long-running write is in progress for this project."""


@dataclass
class Job:
    project_id: str
    kind: str
    subject: str | None
    actor: str | None
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def describe(self) -> str:
        what = KIND_LABEL.get(self.kind, self.kind) + (f" for {self.subject}" if self.subject else "")
        who = f" by {self.actor}" if self.actor else ""
        return (f"{what[0].upper()}{what[1:]} is already running in this project{who} "
                f"(started {self.started_at.strftime('%H:%M:%S')} UTC). Wait for it to finish, then try again.")


class ProjectJobs:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._running: dict[str, Job] = {}
        self._errors: dict[tuple[str, str], str] = {}     # (project, subject) -> last background failure

    def running(self, project_id: str) -> Job | None:
        with self._lock:
            return self._running.get(project_id)

    def last_error(self, project_id: str, subject: str) -> str | None:
        with self._lock:
            return self._errors.get((project_id, subject))

    def acquire(self, project_id: str, kind: str, subject: str | None = None, actor: str | None = None) -> Job:
        with self._lock:
            current = self._running.get(project_id)
            if current is not None:
                raise ProjectBusy(current.describe())
            job = Job(project_id, kind, subject, actor)
            self._running[project_id] = job
            if subject:
                self._errors.pop((project_id, subject), None)
            return job

    def release(self, job: Job, error: str | None = None) -> None:
        with self._lock:
            if self._running.get(job.project_id) is job:
                del self._running[job.project_id]
            if error and job.subject:
                self._errors[(job.project_id, job.subject)] = error

    @contextmanager
    def guard(self, project_id: str, kind: str, subject: str | None = None, actor: str | None = None) -> Iterator[Job]:
        """Hold the project's slot for a synchronous request."""
        job = self.acquire(project_id, kind, subject, actor)
        try:
            yield job
        finally:
            self.release(job)

    def start(self, job: Job, work: Callable[[], None], public_errors: tuple[type[BaseException], ...] = ()) -> None:
        """Run ``work`` in a background thread; the slot is released when it ends.

        Messages of ``public_errors`` are shown to the user as they are; any other failure is logged in full and
        reported only by type, so no internal detail reaches the page.
        """
        def run() -> None:
            error = None
            try:
                work()
            except public_errors as exc:
                error = str(exc)[:500]
            except Exception as exc:  # noqa: BLE001 - a background thread must not die silently
                log.exception("%s for %s in %s failed", job.kind, job.subject, job.project_id)
                error = f"The {job.kind.replace('-', ' ')} failed ({type(exc).__name__}). The server log has the details."
            finally:
                self.release(job, error)

        threading.Thread(target=run, name=f"{job.kind}:{job.project_id}:{job.subject}", daemon=True).start()
