# services/api — the only public entry point (FastAPI)

Auth, projects, jobs, signed URLs. No heavy work inline: analysis, matching, render and export
are queued jobs (queue not wired yet).

## Files

| Path | Role |
|---|---|
| `src/aurashot_api/main.py` | App, body-size middleware, routes: `GET /healthz`, `POST/GET /v1/projects`, `GET /v1/projects/{id}`, `POST /v1/projects/{id}/operations`, `POST /v1/projects/{id}/undo`, `POST/GET /v1/projects/{id}/preview`, `GET /v1/projects/{id}/preview/video`, `DELETE /v1/me/data`, plus dev-only `/dev/editor` and `/dev/sample-project`. |
| `src/aurashot_api/preview.py` | `PreviewRunner` interface and `LocalPreviewRunner` (development only): one background worker renders the newest requested version of each project at low resolution by calling the Remotion renderer. Requests return at once; clients poll. |
| `src/aurashot_api/dev_editor.html` | The local guided editor: preview video beside text and clip controls. Plain HTML + JS, no build step. It only calls the public operations/undo/preview endpoints. |
| `src/aurashot_api/auth.py` | `CurrentUser` dependency. Dev tokens (`Bearer dev:<user_id>`) only when `dev_auth` is on; everything else is rejected until real ID-token + App Check verification exists. Fail closed. |
| `src/aurashot_api/store.py` | `ProjectStore` protocol + in-memory implementation (Postgres later behind the same interface). `update` pushes the previous document onto the undo history; `undo` pops it. |
| `src/aurashot_api/config.py` | `Settings` from `AURASHOT_API_*` env vars; refuses dev auth outside `env=dev` and signed URL TTL above 900 s. |
| `tests/test_api.py` | Includes ownership (IDOR) tests. |

Run locally: `make api` (port 8000, dev auth on).
Editor: `make recreate` once (creates the sample project and media in `build/recreate/`), then
`make editor` and open http://127.0.0.1:8000/dev/editor. A preview takes about 25 s.

## Rules

- Every route except `/healthz` depends on `CurrentUser`.
- Every resource lookup goes through `_owned()`: missing and not-yours both return 404.
- Every project body goes through `check_project` from `aurashot_schema` before it is stored.
- Logs carry ids only — no media, filenames, text content or PII.
- Media never passes through the API; clients use short-lived signed URLs (≤ 15 min).
- Editor operations (§5.3) are implemented once, in `aurashot_schema.operations`
  (`apply_operation`): pure, re-validated, never mutating. The API only applies them, stores
  the result and keeps history for undo. Add new operations there, not in the API.
- Preview and the `/dev/*` routes answer 404 unless `env == "dev"` and
  `AURASHOT_API_DEV_MEDIA_DIR` is set. Production previews go through the job queue (not wired).
- "Delete my data" must delete everything; media/derived-data deletion jobs are still TODO.
