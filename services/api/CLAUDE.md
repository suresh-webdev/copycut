# services/api — the only public entry point (FastAPI)

Auth, projects, jobs, signed URLs. No heavy work inline: analysis, matching, render and export
are queued jobs (queue not wired yet).

## Files

| Path | Role |
|---|---|
| `src/copycut_api/main.py` | App, body-size middleware, project/operation/undo routes, preview routes, final export job/state/download routes, `DELETE /v1/me/data` (projects and job files), `DELETE /v1/me` (that, plus the Firebase account), plus dev-only editor routes. |
| `src/copycut_api/preview.py` | `PreviewRunner` interface and `LocalPreviewRunner` (development only): one background worker renders the newest requested version of each project at low resolution. Requests return at once; clients poll. Speed: the renderer is bundled once per media set, footage is read from low-res all-intra proxies (`<preview dir>/proxies`), and after an edit only the frames of changed layers are rendered and spliced in (`changed_frames`; anything outside the layers renders everything). |
| `src/copycut_api/export.py` | `ExportRunner` and the development one-worker final-render queue. It calls `copycut_media.final_render`; clients poll and download only when ready. A job forgotten by "delete my data" (queued or mid-render) never publishes its MP4. |
| `src/copycut_api/dev_editor.html` | The local guided editor: ratio-aware preview (the template's fixed ratio), controls for every §5.3 operation (per clip; colour look, section and add-clip under "Whole video"), per-clip warnings and final MP4 download. Plain HTML + JS; it only calls public authenticated endpoints. |
| `src/copycut_api/auth.py` | `CurrentUser` dependency (ADR 0005). Firebase Authentication: the ID token (`Bearer`) is verified by `firebase-admin` (signature, expiry, revocation; any error fails closed); accepted sign-ins are email + password with a VERIFIED email (unverified → 403 `email_not_verified`) and Google; App Check (`X-Firebase-AppCheck`, Play Integrity) on every call (`require_app_check`, only switchable off in dev). `get_verifier` is a dependency, so tests use a fake (no network). Without `COPYCUT_API_FIREBASE_PROJECT_ID` only dev tokens (`Bearer dev:<user_id>`, `dev_auth` in env=dev) pass. |
| `src/copycut_api/store.py` | `ProjectStore` protocol + in-memory implementation (Postgres later behind the same interface). `update` pushes the previous document onto the undo history; `undo` pops it. |
| `src/copycut_api/config.py` | `Settings` from `COPYCUT_API_*` env vars; refuses dev auth outside `env=dev` and signed URL TTL above 900 s. |
| `tests/test_api.py` | Includes ownership (IDOR) tests. |
| `tests/test_auth.py` | Sign-in rules with a fake verifier: Google and verified email in, unverified email 403, other providers / forged / dev tokens 401, App Check required, no Firebase configured = nothing in, account deletion. |

Run locally: `make api` (port 8000, dev auth on).
Editor: `make recreate` once (creates the sample project and media in `build/recreate/`), then
`make editor` and open http://127.0.0.1:8000/dev/editor. The first preview takes about 30 s
(proxies + bundle + full render); a text edit re-renders only that text's frames.

## Rules

- Every route except `/healthz` depends on `CurrentUser`.
- Every resource lookup goes through `_owned()`: missing and not-yours both return 404.
- Every project body goes through `check_project` from `copycut_schema` before it is stored, and
  is stored as 1.1 (`copycut_schema.migrate`: edits as presets and blocks, ADR 0003).
- Logs carry ids only — no media, filenames, text content or PII.
- Media never passes through the API; clients use short-lived signed URLs (≤ 15 min).
- Editor operations (§5.3) are implemented once, in `copycut_schema.operations`
  (`apply_operation`): pure, re-validated, never mutating. The API only applies them, stores
  the result and keeps history for undo. Add new operations there, not in the API.
- Preview and the `/dev/*` routes answer 404 unless `env == "dev"` and
  `COPYCUT_API_DEV_MEDIA_DIR` is set. Production previews go through the job queue (not wired).
- "Delete my data" must delete everything; media/derived-data deletion jobs are still TODO.
