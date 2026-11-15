# infra/ — Terraform for GCP

Skeleton: `main.tf` provisions nothing yet. `README.md` lists what to add as services come
online.

## Constraints every resource must respect (root CLAUDE.md §3, §10)

- `services/api` is the only public entry point (rate limited, App Check).
- Analyzer, footage, renderer and exporter workers run in sandboxed containers with **no
  outbound internet** and CPU/memory/time limits — they parse untrusted media with FFmpeg.
- One least-privilege service account per service.
- Private buckets only, per-user path isolation, encryption at rest, signed URLs ≤ 15 min.
- User media and derived data auto-delete after the retention window (default 7 days after
  export). The templates bucket is separate from the user media bucket.
- Secrets in Secret Manager only. State files and `.terraform/` are git-ignored.
