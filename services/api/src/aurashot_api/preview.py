"""Low-res preview renders for the editor (CLAUDE.md §5.3: "Preview = low-res render").

The API never renders inline: a request only records "this project version wants a preview"
and returns. A single background worker renders the newest requested version of each project.

This module holds the LOCAL runner used in development: it calls the Remotion renderer as a
subprocess and reads media from a local folder. In production the same interface is backed by
the job queue and sandboxed render workers; nothing here is reachable unless `env == "dev"`
and `dev_media_dir` is set.
"""

from __future__ import annotations

import json
import logging
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

log = logging.getLogger("aurashot.api.preview")

RENDER_TIMEOUT_S = 600


@dataclass(frozen=True, slots=True)
class PreviewState:
    version: int  # project version this state is about
    status: str  # "rendering" | "ready" | "failed"
    ready_version: int | None  # newest version with a finished preview, if any


class PreviewRunner(Protocol):
    def request(self, project_id: str, version: int, doc: dict[str, Any]) -> PreviewState: ...
    def state(self, project_id: str) -> PreviewState | None: ...
    def video(self, project_id: str) -> Path | None: ...
    def forget(self, project_ids: list[str]) -> None: ...


class LocalPreviewRunner:
    """Renders previews on this machine. Development only."""

    def __init__(self, renderer_dir: Path, media_dir: Path, out_dir: Path, scale: float) -> None:
        self._renderer_dir = renderer_dir
        self._media_dir = media_dir
        self._out_dir = out_dir
        self._scale = scale
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="preview")
        self._wanted: dict[str, tuple[int, dict[str, Any]]] = {}  # newest requested version
        self._failed: dict[str, int] = {}
        self._ready: dict[str, int] = {}

    def _video_path(self, project_id: str) -> Path:
        return self._out_dir / f"{project_id}.mp4"

    def request(self, project_id: str, version: int, doc: dict[str, Any]) -> PreviewState:
        with self._lock:
            if self._ready.get(project_id) == version:
                return PreviewState(version, "ready", version)
            already_queued = project_id in self._wanted
            self._wanted[project_id] = (version, doc)
            self._failed.pop(project_id, None)
            ready = self._ready.get(project_id)
        if not already_queued:
            self._pool.submit(self._work, project_id)
        return PreviewState(version, "rendering", ready)

    def state(self, project_id: str) -> PreviewState | None:
        with self._lock:
            ready = self._ready.get(project_id)
            if project_id in self._wanted:
                return PreviewState(self._wanted[project_id][0], "rendering", ready)
            if project_id in self._failed:
                return PreviewState(self._failed[project_id], "failed", ready)
            return PreviewState(ready, "ready", ready) if ready is not None else None

    def video(self, project_id: str) -> Path | None:
        with self._lock:
            if project_id not in self._ready:
                return None
        path = self._video_path(project_id)
        return path if path.exists() else None

    def forget(self, project_ids: list[str]) -> None:
        """Drop previews (used by 'delete my data')."""
        with self._lock:
            for pid in project_ids:
                self._wanted.pop(pid, None)
                self._ready.pop(pid, None)
                self._failed.pop(pid, None)
        for pid in project_ids:
            self._video_path(pid).unlink(missing_ok=True)

    def _work(self, project_id: str) -> None:
        # Keep rendering until the newest requested version is the one on disk.
        while True:
            with self._lock:
                wanted = self._wanted.get(project_id)
            if wanted is None:
                return
            version, doc = wanted
            ok = self._render(project_id, doc)
            with self._lock:
                if self._wanted.get(project_id, (None,))[0] != version:
                    continue  # a newer edit arrived while rendering: go again
                del self._wanted[project_id]
                if ok:
                    self._ready[project_id] = version
                else:
                    self._failed[project_id] = version
            log.info("preview.done project_id=%s version=%d ok=%s", project_id, version, ok)
            return

    def _render(self, project_id: str, doc: dict[str, Any]) -> bool:
        self._out_dir.mkdir(parents=True, exist_ok=True)
        props = self._out_dir / f"{project_id}.props.json"
        tmp = self._out_dir / f"{project_id}.tmp.mp4"
        props.write_text(json.dumps({"project": doc}), encoding="utf-8")
        cmd = [
            "npx", "remotion", "render", "src/index.ts", "Project", str(tmp.resolve()),
            f"--props={props.resolve()}", f"--public-dir={self._media_dir.resolve()}",
            f"--scale={self._scale}", "--crf=26", "--log=error",
        ]  # fmt: skip
        try:
            subprocess.run(
                cmd, cwd=self._renderer_dir, check=True, timeout=RENDER_TIMEOUT_S,
                capture_output=True,
            )  # fmt: skip
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
            tmp.unlink(missing_ok=True)
            return False
        finally:
            props.unlink(missing_ok=True)
        tmp.replace(self._video_path(project_id))
        return True
