"""Asynchronous local final-render jobs for the export API.

ADR 0005: the server keeps nothing. A finished MP4 is deleted when the phone confirms the
download (`DELETE /v1/projects/{id}/export` → `forget`), and in any case `ttl_s` (≤ 1 hour) after
it was published (`sweep`, run on every call)."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

log = logging.getLogger("copycut.api.export")

EXPORT_TIMEOUT_S = 3600


@dataclass(frozen=True, slots=True)
class ExportState:
    version: int
    status: str  # "rendering" | "ready" | "failed"


class ExportRunner(Protocol):
    def request(self, project_id: str, version: int, doc: dict[str, Any]) -> ExportState: ...
    def state(self, project_id: str) -> ExportState | None: ...
    def video(self, project_id: str) -> Path | None: ...
    def forget(self, project_ids: list[str]) -> None: ...


class LocalExportRunner:
    """One-worker development queue for delivery-quality renders."""

    def __init__(
        self,
        renderer_dir: Path,
        media_dir: Path,
        out_dir: Path,
        ttl_s: int = 3600,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._ttl = ttl_s
        self._clock = clock
        self._ready_at: dict[str, float] = {}
        self._renderer_dir = renderer_dir
        self._media_dir = media_dir
        self._out_dir = out_dir
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="export")
        self._states: dict[str, ExportState] = {}

    def _video_path(self, project_id: str) -> Path:
        return self._out_dir / f"{project_id}.mp4"

    def sweep(self) -> None:
        """Forget every export published more than `ttl_s` ago (its MP4 goes with it)."""
        cutoff = self._clock() - self._ttl
        with self._lock:
            old = [p for p, t in self._ready_at.items() if t < cutoff]
        self.forget(old)

    def request(self, project_id: str, version: int, doc: dict[str, Any]) -> ExportState:
        self.sweep()
        with self._lock:
            state = self._states.get(project_id)
            if (
                state is not None
                and state.version == version
                and state.status in {"rendering", "ready"}
            ):
                return state
            state = ExportState(version, "rendering")
            self._states[project_id] = state
        self._pool.submit(self._render, project_id, version, doc)
        return state

    def state(self, project_id: str) -> ExportState | None:
        self.sweep()
        with self._lock:
            return self._states.get(project_id)

    def video(self, project_id: str) -> Path | None:
        self.sweep()
        with self._lock:
            state = self._states.get(project_id)
            if state is None or state.status != "ready":
                return None
        path = self._video_path(project_id)
        return path if path.is_file() else None

    def forget(self, project_ids: list[str]) -> None:
        with self._lock:
            for project_id in project_ids:
                self._states.pop(project_id, None)
                self._ready_at.pop(project_id, None)
        for project_id in project_ids:
            self._video_path(project_id).unlink(missing_ok=True)

    def _is_current(self, project_id: str, version: int) -> bool:
        return self._states.get(project_id) == ExportState(version, "rendering")

    def _render(self, project_id: str, version: int, doc: dict[str, Any]) -> None:
        with self._lock:
            # Forgotten (data deleted) or superseded while queued: never render it.
            if not self._is_current(project_id, version):
                return
        project = self._out_dir / f"{project_id}.json"
        tmp = self._out_dir / f"{project_id}.tmp.mp4"
        cmd = [
            sys.executable,
            "-m",
            "copycut_media.final_render",
            "--project",
            str(project),
            "--media",
            str(self._media_dir),
            "--out",
            str(tmp),
            "--renderer",
            str(self._renderer_dir),
        ]
        ok = False
        try:
            self._out_dir.mkdir(parents=True, exist_ok=True)
            project.write_text(json.dumps(doc), encoding="utf-8")
            subprocess.run(cmd, check=True, timeout=EXPORT_TIMEOUT_S, capture_output=True)
            ok = True
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
            pass
        finally:
            project.unlink(missing_ok=True)
        with self._lock:
            # Publish only if nobody deleted the data mid-render, else the MP4 would outlive it.
            if self._is_current(project_id, version):
                if ok:
                    try:
                        tmp.replace(self._video_path(project_id))
                        self._ready_at[project_id] = self._clock()
                    except OSError:
                        ok = False
                self._states[project_id] = ExportState(version, "ready" if ok else "failed")
        tmp.unlink(missing_ok=True)
        log.info("export.done project_id=%s version=%d ok=%s", project_id, version, ok)
