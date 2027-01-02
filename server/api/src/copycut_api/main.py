"""CopyCut public API — the ONLY public entry point (CLAUDE.md §3).

No heavy work inline: analysis/matching/render/export are enqueued as jobs (not wired yet).
Logs carry IDs only — never media, filenames, text content or PII (§10).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from copycut_schema import (
    OperationError,
    ProjectValidationError,
    apply_operation,
    check_project,
)
from copycut_schema.migrate import migrate

from . import jobs
from .auth import CurrentUser, Verifier, get_verifier
from .config import Settings, get_settings
from .export import ExportRunner, ExportState, LocalExportRunner
from .preview import LocalPreviewRunner, PreviewRunner, PreviewState
from .store import InMemoryProjectStore, ProjectStore, StoredProject

log = logging.getLogger("copycut.api")

app = FastAPI(title="CopyCut API", version="0.1.0", docs_url=None, redoc_url=None)
SOURCE = "https://github.com/suresh-webdev/copycut"
app.license_info = {"name": "All rights reserved", "url": f"{SOURCE}/blob/main/LICENSE"}
app.description = f"CopyCut by Suresh (@suresh-webdev) · [Source and licence]({SOURCE})"
app.include_router(jobs.router)
_store = InMemoryProjectStore()


def get_store() -> ProjectStore:
    return _store


Store = Annotated[ProjectStore, Depends(get_store)]
Config = Annotated[Settings, Depends(get_settings)]


@cache
def _runner_for(renderer: Path, media: Path, out: Path, scale: float) -> LocalPreviewRunner:
    return LocalPreviewRunner(renderer_dir=renderer, media_dir=media, out_dir=out, scale=scale)


def _local_runner(settings: Settings) -> LocalPreviewRunner | None:
    """One runner per configuration, and only in development with a media folder set."""
    if settings.env != "dev" or settings.dev_media_dir is None:
        return None
    return _runner_for(
        settings.dev_renderer_dir,
        settings.dev_media_dir,
        settings.dev_preview_dir,
        settings.preview_scale,
    )


def get_preview(settings: Config) -> PreviewRunner:
    """Preview renderer. Local runner in development; the job queue is not wired yet."""
    runner = _local_runner(settings)
    if runner is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
    return runner


Preview = Annotated[PreviewRunner, Depends(get_preview)]


@cache
def _export_runner_for(renderer: Path, media: Path, out: Path, ttl_s: int) -> LocalExportRunner:
    return LocalExportRunner(renderer_dir=renderer, media_dir=media, out_dir=out, ttl_s=ttl_s)


def get_export(settings: Config) -> ExportRunner:
    """Final renderer. Local queue in development; the production queue is not wired yet."""
    if settings.env != "dev" or settings.dev_media_dir is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
    return _export_runner_for(
        settings.dev_renderer_dir,
        settings.dev_media_dir,
        settings.dev_export_dir,
        settings.job_ttl_s,
    )


Export = Annotated[ExportRunner, Depends(get_export)]


@app.middleware("http")
async def limit_body(request: Request, call_next: Any) -> Any:
    settings = get_settings()
    length = request.headers.get("content-length")
    if length is None and request.method in {"POST", "PUT", "PATCH"}:
        # without a length the cap below could not be checked (a chunked body would pass it)
        return JSONResponse({"detail": "length required"}, status_code=411)
    if length is not None:
        if not length.isdigit():
            return JSONResponse({"detail": "bad content-length"}, status_code=400)
        transfer = settings.env == "dev" and request.url.path.startswith("/dev/transfers/")
        cap = settings.max_transfer_bytes if transfer else settings.max_project_bytes
        if int(length) > cap:
            return JSONResponse({"detail": "payload too large"}, status_code=413)
    return await call_next(request)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


def _owned(store: ProjectStore, project_id: str, user_id: str) -> StoredProject:
    sp = store.get(project_id)
    # Same 404 whether missing or owned by someone else: don't leak existence (IDOR).
    if sp is None or sp.owner_id != user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
    return sp


@app.post("/v1/projects", status_code=status.HTTP_201_CREATED)
def create_project(
    user: CurrentUser, store: Store, doc: Annotated[dict[str, Any], Body()]
) -> dict[str, Any]:
    # 1.0 input is still accepted: it becomes 1.1 (edits as presets, ADR 0003) before validation
    try:
        doc = migrate({**doc, "id": "pending"})
    except (KeyError, TypeError, ValueError) as e:  # not a project at all
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "not a project") from e
    issues = check_project(doc)
    if issues:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            [{"code": i.code, "path": i.path, "message": i.message} for i in issues],
        )
    sp = store.create(user.id, doc)
    log.info("project.created project_id=%s", sp.id)
    return {"id": sp.id, "version": sp.version, "project": sp.doc}


@app.get("/v1/projects")
def list_projects(user: CurrentUser, store: Store) -> dict[str, Any]:
    return {"items": [{"id": p.id, "version": p.version} for p in store.list_for(user.id)]}


@app.get("/v1/projects/{project_id}")
def get_project(project_id: str, user: CurrentUser, store: Store) -> dict[str, Any]:
    sp = _owned(store, project_id, user.id)
    return {"id": sp.id, "version": sp.version, "project": sp.doc}


@app.post("/v1/projects/{project_id}/operations")
def apply_project_operation(
    project_id: str, user: CurrentUser, store: Store, op: Annotated[dict[str, Any], Body()]
) -> dict[str, Any]:
    """Apply one editor operation (§5.3). Validated here, never trusted from the client."""
    sp = _owned(store, project_id, user.id)
    try:
        doc = apply_operation(sp.doc, op)
    except OperationError as e:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, [{"code": e.code, "message": str(e)}]
        ) from e
    except ProjectValidationError as e:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            [{"code": i.code, "path": i.path, "message": i.message} for i in e.issues],
        ) from e
    sp = store.update(sp.id, doc, keep=get_settings().undo_depth)
    log.info("project.operation project_id=%s op=%s version=%d", sp.id, op["op"], sp.version)
    return {"id": sp.id, "version": sp.version, "canUndo": True, "project": sp.doc}


@app.post("/v1/projects/{project_id}/undo")
def undo_project_operation(project_id: str, user: CurrentUser, store: Store) -> dict[str, Any]:
    sp = _owned(store, project_id, user.id)
    restored = store.undo(sp.id)
    if restored is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing to undo")
    log.info("project.undo project_id=%s version=%d", restored.id, restored.version)
    return {
        "id": restored.id,
        "version": restored.version,
        "canUndo": bool(restored.history),
        "project": restored.doc,
    }


def _preview_body(sp: StoredProject, state: PreviewState | None) -> dict[str, Any]:
    if state is None:
        return {"projectVersion": sp.version, "status": "none", "readyVersion": None}
    return {
        "projectVersion": sp.version,
        "status": state.status,
        "previewVersion": state.version,
        "readyVersion": state.ready_version,
    }


@app.post("/v1/projects/{project_id}/preview", status_code=status.HTTP_202_ACCEPTED)
def request_preview(
    project_id: str, user: CurrentUser, store: Store, preview: Preview
) -> dict[str, Any]:
    """Ask for a low-res render of the current version. Returns at once; poll the GET."""
    sp = _owned(store, project_id, user.id)
    return _preview_body(sp, preview.request(sp.id, sp.version, sp.doc))


@app.get("/v1/projects/{project_id}/preview")
def get_preview_state(
    project_id: str, user: CurrentUser, store: Store, preview: Preview
) -> dict[str, Any]:
    sp = _owned(store, project_id, user.id)
    return _preview_body(sp, preview.state(sp.id))


@app.get("/v1/projects/{project_id}/preview/video")
def get_preview_video(
    project_id: str, user: CurrentUser, store: Store, preview: Preview
) -> FileResponse:
    sp = _owned(store, project_id, user.id)
    video = preview.video(sp.id)
    if video is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
    return FileResponse(video, media_type="video/mp4", headers={"Cache-Control": "no-store"})


def _export_body(sp: StoredProject, state: ExportState | None) -> dict[str, Any]:
    return {
        "projectVersion": sp.version,
        "exportVersion": state.version if state is not None else None,
        "status": state.status if state is not None else "none",
    }


@app.post("/v1/projects/{project_id}/export", status_code=status.HTTP_202_ACCEPTED)
def request_export(
    project_id: str, user: CurrentUser, store: Store, export: Export
) -> dict[str, Any]:
    sp = _owned(store, project_id, user.id)
    return _export_body(sp, export.request(sp.id, sp.version, sp.doc))


@app.get("/v1/projects/{project_id}/export")
def get_export_state(
    project_id: str, user: CurrentUser, store: Store, export: Export
) -> dict[str, Any]:
    sp = _owned(store, project_id, user.id)
    return _export_body(sp, export.state(sp.id))


@app.delete("/v1/projects/{project_id}/export", status_code=status.HTTP_204_NO_CONTENT)
def delete_export(project_id: str, user: CurrentUser, store: Store, export: Export) -> None:
    """The phone has the MP4 (ADR 0005): the server's copy goes now (else after an hour)."""
    export.forget([_owned(store, project_id, user.id).id])


@app.get("/v1/projects/{project_id}/export/video")
def get_export_video(
    project_id: str, user: CurrentUser, store: Store, export: Export
) -> FileResponse:
    sp = _owned(store, project_id, user.id)
    video = export.video(sp.id)
    if video is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
    return FileResponse(
        video,
        media_type="video/mp4",
        filename="copycut.mp4",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/dev/editor", include_in_schema=False)
def dev_editor(settings: Config) -> HTMLResponse:
    """The local guided editor page. Development only; all its data calls are authenticated."""
    if _local_runner(settings) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
    page = resources.files("copycut_api").joinpath("dev_editor.html").read_text("utf-8")
    return HTMLResponse(page, headers={"Cache-Control": "no-store"})


@app.get("/dev/sample-project", include_in_schema=False)
def dev_sample_project(user: CurrentUser, settings: Config) -> dict[str, Any]:
    """The project written by `make recreate` next to the dev media folder, to start editing."""
    if _local_runner(settings) is None or settings.dev_media_dir is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
    props = settings.dev_media_dir.parent / "props.json"
    if not props.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "run `make recreate` first")
    project: dict[str, Any] = json.loads(props.read_text("utf-8"))["project"]
    return project


@app.delete("/v1/me/data", status_code=status.HTTP_202_ACCEPTED)
def delete_my_data(
    user: CurrentUser,
    store: Store,
    settings: Config,
    analysis: Annotated[jobs.LocalJobRunner | None, Depends(jobs.job_runner)],
) -> dict[str, Any]:
    """'Delete my data' (§10). Projects deleted here; media/derived-data deletion jobs TODO."""
    runner = _local_runner(settings)
    if runner is not None:
        runner.forget([p.id for p in store.list_for(user.id)])
    if settings.env == "dev" and settings.dev_media_dir is not None:
        get_export(settings).forget([p.id for p in store.list_for(user.id)])
    if analysis is not None:
        analysis.forget_owner(user.id)
    n = store.delete_all_for(user.id)
    log.info("audit.delete_user_data projects=%d", n)
    return {"deletedProjects": n, "mediaDeletion": "pending"}


@app.delete("/v1/me", status_code=status.HTTP_202_ACCEPTED)
def delete_my_account(
    user: CurrentUser,
    store: Store,
    settings: Config,
    verifier: Annotated[Verifier | None, Depends(get_verifier)],
    analysis: Annotated[jobs.LocalJobRunner | None, Depends(jobs.job_runner)],
) -> dict[str, Any]:
    """'Delete my account' (ADR 0005): the user's data as `DELETE /v1/me/data`, then the Firebase
    account itself. Media and profiles live on the phone; the app deletes those."""
    result = delete_my_data(user, store, settings, analysis)
    if verifier is not None:
        verifier.delete_account(user.id)
    log.info("audit.delete_account")
    return {**result, "accountDeleted": verifier is not None}


# --- templates and matching (ADR 0005: the phone sends profiles, never videos) ------------------

_TEMPLATE_ID = re.compile(r"^[a-z0-9_]{1,64}$")


@app.get("/v1/templates")
def list_templates(user: CurrentUser, settings: Config) -> list[dict[str, Any]]:
    """The templates a user can fill (top-level `templates/*.json` that are valid templates)."""
    out = []
    for f in sorted(settings.templates_dir.glob("*.json")):
        try:
            doc = migrate(json.loads(f.read_text("utf-8")))
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if doc.get("kind") != "template" or check_project(doc):
            continue
        meta = doc["meta"]
        slots = sum(
            1 for la in doc["layers"] if la["type"] == "video_region" and "cutout" not in la
        )
        out.append({"id": f.stem, "durationMs": meta["durationMs"], "width": meta["width"],
                    "height": meta["height"], "slots": slots})  # fmt: skip
    return out


@app.post("/v1/match", status_code=status.HTTP_201_CREATED)
def create_match(
    user: CurrentUser, runner: jobs.Jobs, settings: Config, body: Annotated[dict[str, Any], Body()]
) -> dict[str, Any]:
    """Fill a template from the user's clips: upload a bundle of their profiles to `upload`."""
    template_id = str(body.get("templateId", ""))
    path = settings.templates_dir / f"{template_id}.json"
    if not _TEMPLATE_ID.match(template_id) or not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such template")
    revision, soundtrack = None, None
    if settings.env == "dev" and settings.dev_soundtracks_dir is not None:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        catalog = settings.dev_soundtracks_dir.resolve()
        candidate = catalog / f"{digest}.m4a"
        if candidate.is_file() and candidate.resolve().parent == catalog:
            revision, soundtrack = digest, candidate
    job = runner.create(user.id, "match", path, soundtrack=soundtrack, template_revision=revision)
    return {**jobs.body(job), "upload": {"method": "PUT", "url": f"/dev/transfers/{job.id}"}}


@app.get("/v1/match/{job_id}")
def get_match(job_id: str, user: CurrentUser, runner: jobs.Jobs, store: Store) -> dict[str, Any]:
    """Poll; when the match is done it becomes the user's project and the job's files go."""
    job = jobs.mine(runner, user.id, job_id, "match")
    result = runner.result(job)
    if result is None:
        return jobs.body(job)
    doc = migrate(json.loads(result.read_text("utf-8")))
    report = result.with_name("fit.json")
    fit = json.loads(report.read_text("utf-8")) if report.is_file() else None
    runner.delete(job.id)
    if fit is not None and not fit["ok"]:
        # the footage does not fit the template: no project, so nothing can be rendered
        log.info("match.unsuitable job_id=%s", job.id)
        return {**jobs.body(job), "status": "unsuitable", "fit": fit}
    if check_project(doc):
        return {**jobs.body(job), "status": "failed"}
    sp = store.create(user.id, doc, soundtrack=job.soundtrack)
    log.info("match.done job_id=%s project_id=%s", job.id, sp.id)
    return {**jobs.body(job), "status": "done", "projectId": sp.id}


@app.delete("/v1/match/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_match(job_id: str, user: CurrentUser, runner: jobs.Jobs) -> None:
    runner.delete(jobs.mine(runner, user.id, job_id, "match").id)


# --- rendering from the phone's pieces (ADR 0005) -------------------------------------------------


@app.post("/v1/projects/{project_id}/render", status_code=status.HTTP_201_CREATED)
def create_render(
    project_id: str, user: CurrentUser, store: Store, runner: jobs.Jobs, settings: Config
) -> dict[str, Any]:
    """Render this version: upload one piece per used clip (the moments it uses) to `upload`."""
    sp = _owned(store, project_id, user.id)
    job = runner.create(
        user.id, "render", settings.dev_renderer_dir, sp.doc, soundtrack=sp.soundtrack
    )
    return {**jobs.body(job), "upload": {"method": "PUT", "url": f"/dev/transfers/{job.id}"}}


@app.get("/v1/render/{job_id}")
def get_render(job_id: str, user: CurrentUser, runner: jobs.Jobs) -> dict[str, Any]:
    return jobs.body(jobs.mine(runner, user.id, job_id, "render"))


@app.get("/v1/render/{job_id}/video")
def get_render_video(job_id: str, user: CurrentUser, runner: jobs.Jobs) -> FileResponse:
    """The MP4; save it on the phone, then DELETE the job (else it goes after an hour)."""
    video = runner.result(jobs.mine(runner, user.id, job_id, "render"))
    if video is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "not ready")
    return FileResponse(video, media_type="video/mp4", headers={"Cache-Control": "no-store"})


@app.delete("/v1/render/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_render(job_id: str, user: CurrentUser, runner: jobs.Jobs) -> None:
    runner.delete(jobs.mine(runner, user.id, job_id, "render").id)


@app.post(
    "/dev/projects/{project_id}/preview-render",
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
def create_preview_render(
    project_id: str,
    user: CurrentUser,
    store: Store,
    runner: jobs.Jobs,
    settings: Config,
    version: str | None = None,
) -> dict[str, Any]:
    """Explicit local job for the requested edit; never starts an upload itself."""
    if settings.env != "dev":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
    sp = _owned(store, project_id, user.id)
    if version is None or not re.fullmatch(r"[1-9][0-9]*", version):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "project version required")
    if version != str(sp.version):
        raise HTTPException(status.HTTP_409_CONFLICT, "project version changed")
    job = runner.create(
        user.id,
        "preview_render",
        settings.dev_renderer_dir,
        sp.doc,
        project_version=sp.version,
        soundtrack=sp.soundtrack,
    )
    return {**jobs.body(job), "upload": {"method": "PUT", "url": f"/dev/transfers/{job.id}"}}


@app.get("/dev/preview-render/{job_id}", include_in_schema=False)
def get_preview_render(job_id: str, user: CurrentUser, runner: jobs.Jobs) -> dict[str, Any]:
    return jobs.body(jobs.mine(runner, user.id, job_id, "preview_render"))


@app.get("/dev/preview-render/{job_id}/video", include_in_schema=False)
def get_preview_render_video(job_id: str, user: CurrentUser, runner: jobs.Jobs) -> FileResponse:
    video = runner.result(jobs.mine(runner, user.id, job_id, "preview_render"))
    if video is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "not ready")
    return FileResponse(video, media_type="video/mp4", headers={"Cache-Control": "no-store"})


@app.delete(
    "/dev/preview-render/{job_id}", status_code=status.HTTP_204_NO_CONTENT, include_in_schema=False
)
def delete_preview_render(job_id: str, user: CurrentUser, runner: jobs.Jobs) -> None:
    runner.delete(jobs.mine(runner, user.id, job_id, "preview_render").id)
