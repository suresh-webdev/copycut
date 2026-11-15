# services/api — the only public entry point (FastAPI)

Auth, projects, jobs, signed URLs. No heavy work inline: analysis, matching, render and export
are queued jobs (queue not wired yet).

## Files

| Path | Role |
|---|---|
| `src/aurashot_api/main.py` | App, body-size middleware, routes: `GET /healthz`, `POST/GET /v1/projects`, `GET /v1/projects/{id}`, `DELETE /v1/me/data`. |
| `src/aurashot_api/auth.py` | `CurrentUser` dependency. Dev tokens (`Bearer dev:<user_id>`) only when `dev_auth` is on; everything else is rejected until real ID-token + App Check verification exists. Fail closed. |
| `src/aurashot_api/store.py` | `ProjectStore` protocol + in-memory implementation (Postgres later behind the same interface). |
| `src/aurashot_api/config.py` | `Settings` from `AURASHOT_API_*` env vars; refuses dev auth outside `env=dev` and signed URL TTL above 900 s. |
| `tests/test_api.py` | Includes ownership (IDOR) tests. |

Run locally: `make api` (port 8000, dev auth on).

## Rules

- Every route except `/healthz` depends on `CurrentUser`.
- Every resource lookup goes through `_owned()`: missing and not-yours both return 404.
- Every project body goes through `check_project` from `aurashot_schema` before it is stored.
- Logs carry ids only — no media, filenames, text content or PII.
- Media never passes through the API; clients use short-lived signed URLs (≤ 15 min).
- New editor operations (§5.3) must be validated server-side and be undoable
  (`StoredProject.history`).
- "Delete my data" must delete everything; media/derived-data deletion jobs are still TODO.
