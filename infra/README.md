# infra/

Terraform for GCP. **Skeleton — nothing is provisioned yet.**

To add as services come online:
- Postgres (Cloud SQL, private IP only), job queue (Cloud Tasks or Redis + RQ).
- Cloud Run for `services/api` (only public entry point; rate limited; App Check).
- Worker pools for analyzer/footage/renderer/exporter in **network-isolated** sandboxes with
  CPU/memory/time limits (untrusted media, FFmpeg).
- One least-privilege service account per service; secrets in Secret Manager.
- Templates bucket (non-user content) separate from the user media bucket.
