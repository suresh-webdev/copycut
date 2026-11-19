# ADR 0005 — Media stays on the phone, accounts, and processing that keeps nothing

**Status:** accepted · 2026-11-18 (direction chosen by the product owner: server processing that
keeps nothing; Firebase Authentication)

## Context
Root CLAUDE.md §10 planned private cloud buckets for user media with a 7-day retention after
export. The product owner does not want to pay for, or hold, users' videos in the cloud, but
needs to know who a user is (identification now, paid plans later). Videos are chosen from the
phone's own storage and should be analysed once and reused for any template (ADR 0004).

## Decision

### 1. The phone is the only place user media and its analysis are kept
- Users pick videos from their phone's storage; the app keeps a reference (and, if the system
  revokes access, asks again). No cloud sync, no media in our buckets.
- Each chosen clip's **profile** (ADR 0004: shots, quality, motion, embeddings, descriptions,
  colour sums) is stored **in the app's private storage on the phone**, keyed by the clip's
  content hash, and reused by every template.
- Profiles and app-made files (cut-out mattes, previews, exports) are deleted **when the user
  deletes them, or after 2 months unused** (`[profile] retention_days = 60`; "used" = matched,
  edited or exported). Deleting a video in the app deletes everything derived from it.

### 2. The server processes and keeps nothing
Heavy work stays on the server (the models and the renderer do not run on phones today), but
nothing outlives the job:
- **Analysis**: the phone uploads a small proxy of a clip (CLAUDE.md §5.2: low resolution,
  EXIF/GPS stripped); a sandboxed worker builds the profile and returns it; proxy and profile are
  deleted from the server when the job ends (target: minutes; hard cap 1 hour, enforced by our
  own sweep run every few minutes — Cloud Storage lifecycle rules work in whole days, so the
  bucket's 1-day delete rule is only a backstop if the sweep ever stops).
- **Cut-outs and final render**: the phone uploads only the chosen intervals in original quality
  (§5.2 step 8); the worker returns the alpha files / MP4 / export package; all copies are
  deleted when the phone confirms the download (hard cap 1 hour).
- The server keeps only: the account, the project JSON (no media; it names assets by id, not by
  file name) and billing state later. Signed URLs ≤ 15 min, sandboxed workers without internet
  (§10) unchanged.
- Cost: compute while a job runs and short-lived transfer storage; no per-user storage that grows.

### 3. Accounts: Firebase Authentication
- Email + password with email verification and password reset handled by Firebase (we never
  store passwords), and Google sign-in. Free tier covers early growth.
- The API verifies the Firebase ID token on every call (replacing the dev-only auth in
  `services/api/auth.py`, fail closed as today) plus App Check / Play Integrity. The user id
  is Firebase's `uid`; every resource is owned by it (IDOR tests stay).
- "Delete my account" deletes the account, its projects and any in-flight job files; media
  and profiles on the phone are deleted by the app at the same time.
- Dependency: `firebase-admin` in `services/api` only (approved in `guardrails.toml`).

## Privacy (replaces the retention part of root CLAUDE.md §10)
- User media never rests on our servers: transient copies only, deleted after the job (≤ 1 h).
- Derived data (profiles) lives on the user's device; on the server only for the job.
- Account data: email (and Google profile id if used). India DPDP Act 2023: consent notice,
  purpose (identification, later billing), account deletion, grievance contact — unchanged
  obligations, now with far less data held.
- Logs: ids only, as today.

## Consequences
- No storage bill that grows with users; privacy improves (no media at rest in the cloud).
- The phone must hold profiles (KBs–a few MB per clip) and the user's videos must still exist
  when they render; a missing or changed video (content hash differs) is re-analysed or the
  slot is flagged.
- Work: API endpoints for transient analysis/render jobs that return results and delete inputs;
  Firebase token verification; Android: sign-in screens, picker access, on-device profile
  store with 2-month cleanup, manual delete; root CLAUDE.md §10 updated to match.

## Checkpoints
- No user media or profile on the server 1 hour after any job (test the sweep with a job that never
  confirms its download; the 1-day bucket rule is the backstop).
- API rejects calls without a valid Firebase ID token (tests with a fake signer); IDOR tests pass.
- Android: a profile unused for 60 days is deleted; "delete video" removes its profile and files.
