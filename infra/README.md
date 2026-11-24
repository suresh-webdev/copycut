# infra/

Terraform for GCP. **Skeleton — nothing is provisioned yet.**

To add as services come online:
- Firestore in Native mode, the project's `(default)` database (the only free one), in the
  chosen region (fixed forever once created); job queue (Cloud Tasks). No Cloud SQL (ADR 0008 §1a).
- Cloud Run for `server/api` (only public entry point; rate limited; App Check).
- Worker pools for analyzer/footage/renderer/exporter in **network-isolated** sandboxes with
  CPU/memory/time limits (untrusted media, FFmpeg).
- One least-privilege service account per service; secrets in Secret Manager.
- Templates bucket (non-user content) separate from the user media bucket.
