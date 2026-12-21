from __future__ import annotations

from functools import cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """API settings. Every value is overridable via COPYCUT_API_* env vars; secrets come from
    Secret Manager at deploy time, never from this file or the repo."""

    model_config = SettingsConfigDict(env_prefix="COPYCUT_API_", env_file=".env", extra="ignore")

    env: str = "dev"
    # Dev-only auth: accepts "Bearer dev:<user_id>". MUST be false outside local dev; startup
    # refuses to run with it enabled when env != "dev".
    dev_auth: bool = False
    # Firebase Authentication (ADR 0005): the Firebase/GCP project whose ID tokens and App Check
    # tokens are accepted. Unset = only dev tokens pass (fail closed).
    firebase_project_id: str | None = None
    # App Check (Play Integrity) on every call. Only for local testing against a real Firebase
    # project from a non-store build may it be turned off, and never outside env == "dev".
    require_app_check: bool = True
    # Reject revoked sign-ins (signed out everywhere, password changed, account deleted). Needs
    # the server's Google credentials; only a local dev run without them may turn it off.
    check_revoked: bool = True
    # Signed URL lifetime for media upload/download (CLAUDE.md §10: ≤ 15 min).
    signed_url_ttl_s: int = 900
    # --- Local editor preview (development only; ignored unless env == "dev") ---
    # Folder holding the media that project asset uris point at. Unset = previews are off.
    dev_media_dir: Path | None = None
    # Where preview renders are written (git-ignored build output).
    dev_preview_dir: Path = Path("build/preview")
    # Final local exports; production uses object storage behind the job runner.
    dev_export_dir: Path = Path("build/export")
    # Path to engine/renderer, relative to where the API is started.
    dev_renderer_dir: Path = Path("engine/renderer")
    # Preview size as a fraction of the project's output size (low-res on purpose).
    preview_scale: float = 0.5
    # How many previous versions of a project are kept for undo.
    undo_depth: int = 50
    # Max request body for project JSON (bytes). Media never goes through the API.
    max_project_bytes: int = 2 * 1024 * 1024
    # --- Jobs that keep nothing (ADR 0005) ---
    # Every job's files are deleted once it is this old, whatever its state (≤ 3600: policy).
    job_ttl_s: int = 3600
    # Development only: analysis job folders, and the cap of the dev upload route that stands in
    # for signed upload URLs (a low-res proxy is a few MB).
    dev_analysis_dir: Path = Path("build/analysis")
    max_transfer_bytes: int = 200 * 1024 * 1024
    # Published templates users can fill (top-level *.json; relative to where the API starts).
    templates_dir: Path = Path("templates")
    # Optional dev catalog: rights-cleared, immutable <template SHA-256>.m4a files.
    dev_soundtracks_dir: Path | None = None


@cache
def get_settings() -> Settings:
    s = Settings()
    if s.dev_auth and s.env != "dev":
        raise RuntimeError("dev_auth may only be enabled when env == 'dev'")
    if not s.check_revoked and s.env != "dev":
        raise RuntimeError("check_revoked may only be disabled when env == 'dev'")
    if not s.require_app_check and s.env != "dev":
        raise RuntimeError("require_app_check may only be disabled when env == 'dev'")
    if s.job_ttl_s > 3600:
        raise RuntimeError("job_ttl_s must be <= 3600 (ADR 0005: the server keeps nothing)")
    if s.signed_url_ttl_s > 900:
        raise RuntimeError("signed_url_ttl_s must be <= 900 (privacy policy)")
    return s
