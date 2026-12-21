# server/api — the only public entry point (FastAPI)

Auth, projects, jobs, signed URLs. No heavy work inline: analysis, matching, render and export
are queued jobs (queue not wired yet).

## Files

| Path | Role |
|---|---|
| `src/copycut_api/main.py` | App, body-size middleware, project/operation/undo routes, preview routes, final export job/state/download routes, `DELETE /v1/me/data` (projects and job files), `DELETE /v1/me` (that, plus the Firebase account), `GET /v1/templates` (top-level `templates_dir/*.json` that are valid templates), the match routes (ids checked against `^[a-z0-9_]{1,64}$`, no paths), plus dev-only editor routes. |
| `src/copycut_api/preview.py` | `PreviewRunner` interface and `LocalPreviewRunner` (development only): one background worker renders the newest requested version of each project at low resolution. Requests return at once; clients poll. Speed: the renderer is bundled once per media set, footage is read from low-res all-intra proxies (`<preview dir>/proxies`), and after an edit only the frames of changed layers are rendered and spliced in (`changed_frames`; anything outside the layers renders everything). |
| `src/copycut_api/export.py` | `ExportRunner` and the development one-worker final-render queue. It calls `copycut_media.final_render`; clients poll and download only when ready. A job forgotten by "delete my data" (queued or mid-render) never publishes its MP4. ADR 0005: a published MP4 is deleted when the phone confirms the download (`DELETE /v1/projects/{id}/export`) or `job_ttl_s` after publishing, whichever comes first. |
| `src/copycut_api/jobs.py` | **Jobs that keep nothing (ADR 0005)**, one lifecycle for three kinds (`LocalJobRunner`): *analysis* (`POST /v1/analysis` → upload one clip's proxy → `GET …/profile` zip → `DELETE`; `python -m copycut_footage.analyse`) and *match* (`POST /v1/match {templateId}` → upload a bundle of the clips' profiles, never videos → poll `GET /v1/match/{id}`: when done the result is validated and stored as the user's project, `projectId` returned, and the job's files are deleted at once; when the job's `fit.json` says the videos fit under `[outcome] start_share` (80%) of the shots, or leave one empty, the status is `unsuitable` with that `fit` (score, shots to film) and NO project is made, so nothing can be previewed or exported; `python -m copycut_footage.match_job`) and *render* (`POST /v1/projects/{id}/render` snapshots that version → upload one piece of footage per used clip → poll `GET /v1/render/{id}` → `GET …/video` → `DELETE`; `python -m copycut_media.render_job`). Any unexpected error ends a job as `failed` with its files cleaned up, never stuck `running`. Uploads go as soon as the job runs; every job folder goes on DELETE, on "delete my data", and after `job_ttl_s` (≤ 3600) whatever its state (`sweep`, also leftover folders). Subprocesses: no torch in the API. Owner only (404 otherwise, also for the wrong kind). Development runner only (`job_runner` is None outside dev → 404); production: signed GCS URLs + queue, not wired. |
| `src/copycut_api/dev_editor.html` | The local guided editor: ratio-aware preview (the template's fixed ratio), controls for every §5.3 operation (per clip; colour look, section and add-clip under "Whole video"), per-clip warnings and final MP4 download. Plain HTML + JS; it only calls public authenticated endpoints. |
| `src/copycut_api/auth.py` | `CurrentUser` dependency (ADR 0005). Firebase Authentication: the ID token (`Bearer`) is verified by `firebase-admin` (signature, expiry, revocation; any error fails closed); accepted sign-ins are email + password with a VERIFIED email (unverified → 403 `email_not_verified`) and Google; App Check (`X-Firebase-AppCheck`, Play Integrity) on every call (`require_app_check`, only switchable off in dev). Revoked sign-ins are rejected (`check_revoked`, needs the server's Google credentials; only switchable off in dev, e.g. a local run without `gcloud auth application-default login`); a missing credential fails closed (401), never a 500. `get_verifier` is a dependency, so tests use a fake (no network). Without `COPYCUT_API_FIREBASE_PROJECT_ID` only dev tokens (`Bearer dev:<user_id>`, `dev_auth` in env=dev) pass. |
| `src/copycut_api/store.py` | `ProjectStore` protocol + in-memory implementation (Firestore later behind the same interface, ADR 0008 §1a). `update` pushes the previous document onto the undo history; `undo` pops it. |
| `src/copycut_api/config.py` | `Settings` from `COPYCUT_API_*` env vars; refuses dev auth outside `env=dev` and signed URL TTL above 900 s. |
| `tests/test_api.py` | Includes ownership (IDOR) tests. |
| `tests/test_auth.py` | Sign-in rules with a fake verifier: Google and verified email in, unverified email 403, other providers / forged / dev tokens 401, App Check required, no Firebase configured = nothing in, account deletion. |

Run locally: `make api` (port 8000, dev auth on).
Editor: `make recreate` once (creates the sample project and media in `build/recreate/`), then
`make editor` and open http://127.0.0.1:8000/dev/editor. The first preview takes about 30 s
(proxies + bundle + full render); a text edit re-renders only that text's frames.

## Rules

- Every route except `/healthz` and the dev editor page (`/dev/editor`: static HTML, no data, 404
  outside dev) depends on `CurrentUser`; `tests/test_routes.py` checks every route of the app,
  so a new route without auth or without an owner check on `{project_id}` fails the tests.
- Every resource lookup goes through `_owned()`: missing and not-yours both return 404.
- Every project body goes through `check_project` from `copycut_schema` before it is stored, and
  is stored as 1.1 (`copycut_schema.migrate`: edits as presets and blocks, ADR 0003).
- Logs carry ids only — no media, filenames, text content or PII.
- Media never passes through the API; clients use short-lived signed URLs (≤ 15 min). Single dev exception: `PUT /dev/transfers/{job}` stands in for a signed upload URL (env=dev only, streamed to disk, capped by `max_transfer_bytes`). Every POST/PUT/PATCH must send `Content-Length` (411 otherwise), so the body caps cannot be bypassed with a chunked body.
- Editor operations (§5.3) are implemented once, in `copycut_schema.operations`
  (`apply_operation`): pure, re-validated, never mutating. The API only applies them, stores
  the result and keeps history for undo. Add new operations there, not in the API.
- Preview and the `/dev/*` routes answer 404 unless `env == "dev"` and
  `COPYCUT_API_DEV_MEDIA_DIR` is set. Production previews go through the job queue (not wired).
- "Delete my data" must delete everything: projects, preview/export files and analysis jobs here; media and profiles live on the phone (ADR 0005) and the app deletes them.

### Dev clip-bundle previews

`POST /dev/projects/{id}/preview-render?version=N` creates an owner-only
job pinned to that edit version, or rejects a stale version before upload.
It uses the existing local transfer path and preview worker. Poll
`GET /dev/preview-render/{jobId}` (which echoes `projectVersion`), fetch
`GET /dev/preview-render/{jobId}/video`, then delete the job. A client
must not present the result as current after a newer edit. Preview and
export jobs cannot be fetched through each other's routes. The shared
upload limit, immediate input cleanup, deletion, and TTL still apply.
There is no automatic upload, Android wiring, or production route change.
