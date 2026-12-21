"""Jobs that keep nothing (ADR 0005). Jobs share one lifecycle:

- analysis: the phone uploads a small proxy of one clip; the server builds its profile (ADR 0004)
  and the phone downloads it, then confirms with DELETE.
- match: the phone uploads a bundle of its clips' profiles (never the videos) for a template;
  the server fills the template (`copycut_footage.match_job`) and the result becomes the user's
  project (project JSON is what the server keeps); the job's files go at that moment.

Every job's files are deleted on DELETE, on "delete my data", and in any case once the job is
older than `job_ttl_s` (≤ 1 hour), whatever its state. Nothing about the clips outlives that.

Development runner: one worker, files under `dev_analysis_dir`, the upload through a dev-only
transfer route (production: short-lived signed GCS URLs and a queue, not wired yet).
Logs carry ids only.
"""

from __future__ import annotations

import json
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

JOB_TIMEOUT_S = 1800
UPLOAD = "upload"
RESULTS = {
    "analysis": "profile.zip",
    "match": "project.json",
    "render": "video.mp4",
    "preview_render": "preview.mp4",
}
COMMANDS = {
    "analysis": [sys.executable, "-m", "copycut_footage.analyse"],
    "match": [sys.executable, "-m", "copycut_footage.match_job"],
    "render": [sys.executable, "-m", "copycut_media.render_job"],
    "preview_render": [sys.executable, "-m", "copycut_media.render_job"],
}


@dataclass(frozen=True, slots=True)
class Job:
    id: str
    owner_id: str
    created: float  # wall clock, seconds
    status: str  # "awaiting_upload" | "running" | "ready" | "failed"
    kind: str = "analysis"
    template: Path | None = None  # match: template file; render or preview: renderer folder
    project_version: int | None = None
    soundtrack: Path | None = None
    template_revision: str | None = None


class LocalJobRunner:
    def __init__(
        self,
        work_dir: Path,
        ttl_s: int,
        commands: dict[str, list[str]] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._dir = work_dir
        self._ttl = ttl_s
        self._cmds = commands or COMMANDS
        self._clock = clock
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="analysis")
        self._jobs: dict[str, Job] = {}

    def _folder(self, job_id: str) -> Path:
        return self._dir / job_id

    def create(
        self,
        owner_id: str,
        kind: str = "analysis",
        template: Path | None = None,
        project: dict[str, Any] | None = None,
        *,
        project_version: int | None = None,
        soundtrack: Path | None = None,
        template_revision: str | None = None,
    ) -> Job:
        """A job awaiting its upload. `render` jobs snapshot the project they render."""
        self.sweep()
        job = Job(
            uuid.uuid4().hex, owner_id, self._clock(), "awaiting_upload",
            kind, template, project_version, soundtrack, template_revision,
        )  # fmt: skip
        self._folder(job.id).mkdir(parents=True)
        if project is not None:
            (self._folder(job.id) / "project.json").write_text(json.dumps(project), "utf-8")
        with self._lock:
            self._jobs[job.id] = job
        return job

    def get(self, owner_id: str, job_id: str) -> Job | None:
        """The job if it exists and is this owner's (missing and not-yours look the same)."""
        self.sweep()
        with self._lock:
            job = self._jobs.get(job_id)
        return job if job is not None and job.owner_id == owner_id else None

    def upload_path(self, job: Job) -> Path:
        return self._folder(job.id) / UPLOAD

    def start(self, job: Job) -> Job:
        """The upload is in place: run the job (once)."""
        with self._lock:
            current = self._jobs.get(job.id)
            if current is None or current.status != "awaiting_upload":
                return current or job
            current = replace(current, status="running")
            self._jobs[job.id] = current
        self._pool.submit(self._run, current)
        return current

    def result(self, job: Job) -> Path | None:
        """The job's result file (profile zip, or project JSON), once ready."""
        if job.status != "ready":
            return None
        path = self._folder(job.id) / RESULTS[job.kind]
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

    def _run(self, job: Job) -> None:
        folder = self._folder(job.id)
        upload = folder / UPLOAD
        tmp = folder / ("result.tmp.mp4" if job.kind == "preview_render" else "result.tmp")
        ok = False
        try:
            if job.kind == "analysis":
                args = ["--video", str(upload), "--out", str(folder / "profile")]
            elif job.kind == "match":
                args = ["--template", str(job.template), "--bundle", str(upload), "--out", str(tmp)]
                if job.template_revision is not None:
                    args.extend(["--template-revision", job.template_revision])
            else:  # render: the pieces of footage the phone uploaded
                args = ["--project", str(folder / "project.json"), "--bundle", str(upload),
                        "--out", str(tmp), "--renderer", str(job.template)]  # fmt: skip
                if job.soundtrack is not None:
                    args.extend(["--soundtrack", str(job.soundtrack)])
                if job.kind == "preview_render":
                    args.append("--preview")
            subprocess.run(
                [*self._cmds[job.kind], *args],
                check=True, timeout=JOB_TIMEOUT_S, capture_output=True,
            )  # fmt: skip
            if job.kind == "analysis":
                with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
                    for f in sorted((folder / "profile").rglob("*")):
                        if f.is_file():
                            z.write(f, f.relative_to(folder / "profile"))
            ok = tmp.is_file()
        except Exception:
            log.warning("job.error kind=%s job_id=%s", job.kind, job.id)  # ids only
        finally:
            upload.unlink(missing_ok=True)  # the clip / profiles / pieces are not needed any more
            (folder / "project.json").unlink(missing_ok=True)
            shutil.rmtree(folder / "profile", ignore_errors=True)
        with self._lock:
            current = self._jobs.get(job.id)
            if current is None:  # deleted while running: publish nothing
                shutil.rmtree(folder, ignore_errors=True)
                return
            if ok:
                tmp.replace(folder / RESULTS[job.kind])
            self._jobs[job.id] = replace(current, status="ready" if ok else "failed")
        log.info("job.done kind=%s job_id=%s ok=%s", job.kind, job.id, ok)


# --- routes -------------------------------------------------------------------------------------

router = APIRouter()
Config = Annotated[Settings, Depends(get_settings)]


@cache
def _local(work_dir: Path, ttl_s: int) -> LocalJobRunner:
    return LocalJobRunner(work_dir, ttl_s)


def job_runner(
    settings: Annotated[Settings, Depends(get_settings)],
) -> LocalJobRunner | None:
    """Development runner; production goes through the job queue (not wired): None there."""
    if settings.env != "dev":
        return None
    return _local(settings.dev_analysis_dir, settings.job_ttl_s)


def get_jobs(
    runner: Annotated[LocalJobRunner | None, Depends(job_runner)],
) -> LocalJobRunner:
    if runner is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
    return runner


Jobs = Annotated[LocalJobRunner, Depends(get_jobs)]


def mine(runner: LocalJobRunner, user_id: str, job_id: str, kind: str | None = None) -> Job:
    job = runner.get(user_id, job_id)
    if job is None or (kind is not None and job.kind != kind):  # missing / not yours: same 404
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
    return job


def body(job: Job) -> dict[str, Any]:
    result: dict[str, Any] = {"jobId": job.id, "status": job.status}
    if job.project_version is not None:
        result["projectVersion"] = job.project_version
    return result


@router.post("/v1/analysis", status_code=status.HTTP_201_CREATED)
def create_analysis(user: CurrentUser, runner: Jobs) -> dict[str, Any]:
    """A job for one clip. Upload its proxy (low resolution, metadata stripped) to `upload`."""
    job = runner.create(user.id)
    return {**body(job), "upload": {"method": "PUT", "url": f"/dev/transfers/{job.id}"}}


@router.put("/dev/transfers/{job_id}", include_in_schema=False)
async def upload_proxy(
    job_id: str, request: Request, user: CurrentUser, runner: Jobs, settings: Config
) -> dict[str, Any]:
    """Dev stand-in for a signed upload URL: streamed to disk under `max_transfer_bytes`."""
    job = mine(runner, user.id, job_id)
    if job.status != "awaiting_upload":
        raise HTTPException(status.HTTP_409_CONFLICT, "already uploaded")
    path, size = runner.upload_path(job), 0
    with path.open("wb") as f:
        async for chunk in request.stream():
            size += len(chunk)
            if size > settings.max_transfer_bytes:
                break
            f.write(chunk)
    if size > settings.max_transfer_bytes or size == 0:
        path.unlink(missing_ok=True)
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE if size else 400, "bad upload")
    return body(runner.start(job))


@router.get("/v1/analysis/{job_id}")
def get_analysis_state(job_id: str, user: CurrentUser, runner: Jobs) -> dict[str, Any]:
    return body(mine(runner, user.id, job_id, "analysis"))


@router.get("/v1/analysis/{job_id}/profile")
def get_profile(job_id: str, user: CurrentUser, runner: Jobs) -> FileResponse:
    """The profile as a zip; keep it on the phone, then DELETE the job."""
    path = runner.result(mine(runner, user.id, job_id, "analysis"))
    if path is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "not ready")
    return FileResponse(path, media_type="application/zip", headers={"Cache-Control": "no-store"})


@router.delete("/v1/analysis/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_analysis(job_id: str, user: CurrentUser, runner: Jobs) -> None:
    """The phone has the profile (or gave up): everything about the job goes now."""
    runner.delete(mine(runner, user.id, job_id, "analysis").id)
