"""AuraShot public API — the ONLY public entry point (CLAUDE.md §3).

No heavy work inline: analysis/matching/render/export are enqueued as jobs (not wired yet).
Logs carry IDs only — never media, filenames, text content or PII (§10).
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse

from aurashot_schema import check_project

from .auth import CurrentUser
from .config import get_settings
from .store import InMemoryProjectStore, ProjectStore, StoredProject

log = logging.getLogger("aurashot.api")

app = FastAPI(title="AuraShot API", version="0.1.0", docs_url=None, redoc_url=None)
_store = InMemoryProjectStore()


def get_store() -> ProjectStore:
    return _store


Store = Annotated[ProjectStore, Depends(get_store)]


@app.middleware("http")
async def limit_body(request: Request, call_next: Any) -> Any:
    length = request.headers.get("content-length")
    if length is not None:
        if not length.isdigit():
            return JSONResponse({"detail": "bad content-length"}, status_code=400)
        if int(length) > get_settings().max_project_bytes:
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
    doc = {**doc, "id": "pending"}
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


@app.delete("/v1/me/data", status_code=status.HTTP_202_ACCEPTED)
def delete_my_data(user: CurrentUser, store: Store) -> dict[str, Any]:
    """'Delete my data' (§10). Projects deleted here; media/derived-data deletion jobs TODO."""
    n = store.delete_all_for(user.id)
    log.info("audit.delete_user_data projects=%d", n)
    return {"deletedProjects": n, "mediaDeletion": "pending"}
