"""Analysis jobs that keep nothing (ADR 0005): the phone uploads a small proxy of one clip, the
server builds its profile (ADR 0004) and the phone downloads it, then confirms with DELETE.
Every job's files are deleted on that DELETE, on "delete my data", and in any case once the job
is older than `job_ttl_s` (≤ 1 hour), whatever its state. Nothing about the clip outlives that.

Development runner: one worker, files under `dev_analysis_dir`, the upload through a dev-only
transfer route (production: short-lived signed GCS URLs and a queue, not wired yet).
Logs carry ids only.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse

from .auth import CurrentUser
from .config import Settings, get_settings

log = logging.getLogger("copycut.api.jobs")

ANALYSE_TIMEOUT_S = 1800
PROXY = "proxy.mp4"


@dataclass(frozen=True, slots=True)
class AnalysisJob:
    id: str
    owner_id: str
    created: float  # wall clock, seconds
    status: str  # "awaiting_upload" | "analysing" | "ready" | "failed"


class LocalAnalysisRunner:
    def __init__(
        self,
        work_dir: Path,
        ttl_s: int,
        command: list[str] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._dir = work_dir
        self._ttl = ttl_s
        self._cmd = command or [sys.executable, "-m", "copycut_footage.analyse"]
        self._clock = clock
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="analysis")
        self._jobs: dict[str, AnalysisJob] = {}

    def _folder(self, job_id: str) -> Path:
        return self._dir / job_id

    def create(self, owner_id: str) -> AnalysisJob:
        self.sweep()
        job = AnalysisJob(uuid.uuid4().hex, owner_id, self._clock(), "awaiting_upload")
        self._folder(job.id).mkdir(parents=True)
        with self._lock:
            self._jobs[job.id] = job
        return job

    def get(self, owner_id: str, job_id: str) -> AnalysisJob | None:
        """The job if it exists and is this owner's (missing and not-yours look the same)."""
        self.sweep()
        with self._lock:
            job = self._jobs.get(job_id)
        return job if job is not None and job.owner_id == owner_id else None

    def proxy_path(self, job: AnalysisJob) -> Path:
        return self._folder(job.id) / PROXY

    def start(self, job: AnalysisJob) -> AnalysisJob:
        """The proxy is in place: analyse it (once)."""
        with self._lock:
            current = self._jobs.get(job.id)
            if current is None or current.status != "awaiting_upload":
                return current or job
            current = replace(current, status="analysing")
            self._jobs[job.id] = current
        self._pool.submit(self._analyse, job.id)
        return current

    def result(self, job: AnalysisJob) -> Path | None:
        """The profile as a zip, once ready."""
        if job.status != "ready":
            return None
        path = self._folder(job.id) / "profile.zip"
        return path if path.is_file() else None

    def delete(self, job_id: str) -> None:
        with self._lock:
            self._jobs.pop(job_id, None)
        shutil.rmtree(self._folder(job_id), ignore_errors=True)

    def forget_owner(self, owner_id: str) -> int:
        with self._lock:
            mine = [j.id for j in self._jobs.values() if j.owner_id == owner_id]
        for job_id in mine:
            self.delete(job_id)
        return len(mine)

    def sweep(self) -> int:
        """Delete every job older than the TTL, and leftover folders (e.g. from a restart)."""
        cutoff = self._clock() - self._ttl
        with self._lock:
            old = [j.id for j in self._jobs.values() if j.created < cutoff]
            known = set(self._jobs)
        for job_id in old:
            self.delete(job_id)
        gone = len(old)
        if self._dir.is_dir():
            for folder in self._dir.iterdir():
                if folder.name not in known and folder.stat().st_mtime < cutoff:
                    shutil.rmtree(folder, ignore_errors=True)
                    gone += 1
        return gone

    def _analyse(self, job_id: str) -> None:
        folder = self._folder(job_id)
        ok = False
        try:
            subprocess.run(
                [*self._cmd, "--video", str(folder / PROXY), "--out", str(folder / "profile")],
                check=True, timeout=ANALYSE_TIMEOUT_S, capture_output=True,
            )  # fmt: skip
            with zipfile.ZipFile(folder / "profile.tmp", "w", zipfile.ZIP_DEFLATED) as z:
                for f in sorted((folder / "profile").rglob("*")):
                    if f.is_file():
                        z.write(f, f.relative_to(folder / "profile"))
            ok = True
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
            pass
        finally:
            (folder / PROXY).unlink(missing_ok=True)  # the clip is not needed any more
            shutil.rmtree(folder / "profile", ignore_errors=True)
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:  # deleted while analysing: publish nothing
                shutil.rmtree(folder, ignore_errors=True)
                return
            if ok:
                (folder / "profile.tmp").replace(folder / "profile.zip")
            self._jobs[job_id] = replace(job, status="ready" if ok else "failed")
        log.info("analysis.done job_id=%s ok=%s", job_id, ok)


# --- routes -------------------------------------------------------------------------------------

router = APIRouter()
Config = Annotated[Settings, Depends(get_settings)]


@cache
def _local(work_dir: Path, ttl_s: int) -> LocalAnalysisRunner:
    return LocalAnalysisRunner(work_dir, ttl_s)


def analysis_runner(
    settings: Annotated[Settings, Depends(get_settings)],
) -> LocalAnalysisRunner | None:
    """Development runner; production goes through the job queue (not wired): None there."""
    if settings.env != "dev":
        return None
    return _local(settings.dev_analysis_dir, settings.job_ttl_s)


def get_analysis(
    runner: Annotated[LocalAnalysisRunner | None, Depends(analysis_runner)],
) -> LocalAnalysisRunner:
    if runner is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
    return runner


Analysis = Annotated[LocalAnalysisRunner, Depends(get_analysis)]


def _mine(runner: LocalAnalysisRunner, user_id: str, job_id: str) -> AnalysisJob:
    job = runner.get(user_id, job_id)
    if job is None:  # missing and not-yours look the same (IDOR)
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
    return job


def _body(job: AnalysisJob) -> dict[str, Any]:
    return {"jobId": job.id, "status": job.status}


@router.post("/v1/analysis", status_code=status.HTTP_201_CREATED)
def create_analysis(user: CurrentUser, runner: Analysis) -> dict[str, Any]:
    """A job for one clip. Upload its proxy (low resolution, metadata stripped) to `upload`."""
    job = runner.create(user.id)
    return {**_body(job), "upload": {"method": "PUT", "url": f"/dev/transfers/{job.id}"}}


@router.put("/dev/transfers/{job_id}", include_in_schema=False)
async def upload_proxy(
    job_id: str, request: Request, user: CurrentUser, runner: Analysis, settings: Config
) -> dict[str, Any]:
    """Dev stand-in for a signed upload URL: streamed to disk under `max_transfer_bytes`."""
    job = _mine(runner, user.id, job_id)
    if job.status != "awaiting_upload":
        raise HTTPException(status.HTTP_409_CONFLICT, "already uploaded")
    path, size = runner.proxy_path(job), 0
    with path.open("wb") as f:
        async for chunk in request.stream():
            size += len(chunk)
            if size > settings.max_transfer_bytes:
                break
            f.write(chunk)
    if size > settings.max_transfer_bytes or size == 0:
        path.unlink(missing_ok=True)
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE if size else 400, "bad upload")
    return _body(runner.start(job))


@router.get("/v1/analysis/{job_id}")
def get_analysis_state(job_id: str, user: CurrentUser, runner: Analysis) -> dict[str, Any]:
    return _body(_mine(runner, user.id, job_id))


@router.get("/v1/analysis/{job_id}/profile")
def get_profile(job_id: str, user: CurrentUser, runner: Analysis) -> FileResponse:
    """The profile as a zip; keep it on the phone, then DELETE the job."""
    path = runner.result(_mine(runner, user.id, job_id))
    if path is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "not ready")
    return FileResponse(path, media_type="application/zip", headers={"Cache-Control": "no-store"})


@router.delete("/v1/analysis/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_analysis(job_id: str, user: CurrentUser, runner: Analysis) -> None:
    """The phone has the profile (or gave up): everything about the job goes now."""
    runner.delete(_mine(runner, user.id, job_id).id)
