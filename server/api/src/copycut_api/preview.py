"""Low-res preview renders for the editor (CLAUDE.md §5.3: "Preview = low-res render").

The API never renders inline: a request only records "this project version wants a preview"
and returns. A single background worker renders the newest requested version of each project.

This module holds the LOCAL runner used in development: it calls the Remotion renderer as a
subprocess and reads media from a local folder. In production the same interface is backed by
the job queue and sandboxed render workers; nothing here is reachable unless `env == "dev"`
and `dev_media_dir` is set.

Speed (a text edit should preview in seconds, not re-render the whole Reel):
- the renderer is bundled once per media set instead of on every render;
- footage is read from low-res ALL-INTRA proxies (CLAUDE.md §6: proxies are for preview), so
  the many seeks a template makes are cheap;
- after an edit only the frames of the layers that changed are rendered and spliced into the
  previous preview (`changed_frames`); anything else changing renders the whole video.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

log = logging.getLogger("copycut.api.preview")

RENDER_TIMEOUT_S = 600
PROXY_HEIGHT = 640  # preview proxies: enough for a 0.5-scale preview of a 1920-tall Reel
_FULL = None  # changed_frames: the whole video must be rendered


def ms_to_frame(ms: int, fps: int) -> int:
    """Same rounding as the renderer's msToFrame (round half up) for integer fps."""
    return (2 * ms * fps + 1000) // 2000


def changed_frames(old: dict[str, Any], new: dict[str, Any]) -> tuple[int, int] | None:
    """Frames [start, end) whose pixels can differ between two versions, or None for "all".

    Every layer renders on its own inside its time range (the composition is a pure function
    of each layer), so only the ranges of layers that changed — before AND after the edit —
    need rendering again. Anything outside the layers (canvas, duration, music, background,
    assets) or a change in layer order (it breaks zIndex ties) means a full render.
    (0, 0) means nothing visible changed.
    """
    outside = ("layers", "warnings", "provenance")
    if {k: v for k, v in old.items() if k not in outside} != {
        k: v for k, v in new.items() if k not in outside
    }:
        return _FULL
    before = {la["id"]: la for la in old["layers"]}
    after = {la["id"]: la for la in new["layers"]}
    if [la["id"] for la in old["layers"] if la["id"] in after] != [
        la["id"] for la in new["layers"] if la["id"] in before
    ]:
        return _FULL
    fps = int(new["meta"]["fps"])
    spans = []
    for layer_id in before.keys() | after.keys():
        a, b = before.get(layer_id), after.get(layer_id)
        if a == b:
            continue
        for la in (a, b):
            if la is not None:
                start = ms_to_frame(la["startMs"], fps)
                spans.append((start, max(start + 1, ms_to_frame(la["endMs"], fps))))
    if not spans:
        return (0, 0)
    return (min(s for s, _ in spans), max(e for _, e in spans))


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
        self._shown: dict[str, dict[str, Any]] = {}  # the doc each ready preview shows
        self._bundled_for: frozenset[str] | None = None  # proxy set the bundle was built with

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
                self._shown.pop(pid, None)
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
        part = self._out_dir / f"{project_id}.part.mp4"
        final = self._video_path(project_id)
        with self._lock:
            shown = self._shown.get(project_id)
        span = changed_frames(shown, doc) if shown is not None and final.exists() else _FULL
        total = ms_to_frame(doc["meta"]["durationMs"], int(doc["meta"]["fps"]))
        props.write_text(json.dumps({"project": doc}), encoding="utf-8")
        try:
            bundle = self._ensure_bundle(doc)
            if span == (0, 0):
                pass  # nothing visible changed: the preview on disk is still right
            elif span is None or span == (0, total):
                self._remotion(bundle, props, tmp)
                tmp.replace(final)
            else:
                self._remotion(bundle, props, part, frames=span)
                _splice(final, part, span, total, tmp)
                tmp.replace(final)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
            tmp.unlink(missing_ok=True)
            return False
        finally:
            props.unlink(missing_ok=True)
            part.unlink(missing_ok=True)
        with self._lock:
            self._shown[project_id] = doc
        log.info("preview.render project_id=%s partial=%s", project_id, span is not None)
        return True

    def _remotion(
        self, bundle: Path, props: Path, out: Path, frames: tuple[int, int] | None = None
    ) -> None:
        cmd = [
            str(self._renderer_dir.resolve() / "node_modules/.bin/remotion"), "render",
            str(bundle.resolve()), "Project", str(out.resolve()), f"--props={props.resolve()}",
            f"--scale={self._scale}", "--crf=26", "--x264-preset=veryfast", "--log=error",
        ]  # fmt: skip
        if frames is not None:
            cmd.append(f"--frames={frames[0]}-{frames[1] - 1}")
        subprocess.run(
            cmd, cwd=self._renderer_dir, check=True, timeout=RENDER_TIMEOUT_S, capture_output=True
        )

    def _ensure_bundle(self, doc: dict[str, Any]) -> Path:
        """Proxies for every asset, and a renderer bundle that contains them."""
        proxies = self._out_dir / "proxies"
        uris = frozenset(a["uri"] for a in doc.get("assets", []) if a.get("uri"))
        for asset in doc.get("assets", []):
            if asset.get("uri"):
                _proxy(self._media_dir, proxies, asset)
        bundle = self._out_dir / "bundle"
        if self._bundled_for is None or not uris <= self._bundled_for or not bundle.exists():
            shutil.rmtree(bundle, ignore_errors=True)
            cmd = [
                str(self._renderer_dir.resolve() / "node_modules/.bin/remotion"), "bundle",
                "src/index.ts", f"--out-dir={bundle.resolve()}",
                f"--public-dir={proxies.resolve()}", "--log=error",
            ]  # fmt: skip
            subprocess.run(
                cmd, cwd=self._renderer_dir, check=True, timeout=RENDER_TIMEOUT_S,
                capture_output=True,
            )  # fmt: skip
            self._bundled_for = uris
        return bundle


def _proxy(media_dir: Path, proxies: Path, asset: dict[str, Any]) -> None:
    """Low-res all-intra copy of an asset at the same relative uri (made once per source)."""
    uri = Path(asset["uri"])
    if uri.is_absolute() or ".." in uri.parts:
        raise OSError("asset uri must stay inside the media folder")
    source, target = media_dir / uri, proxies / uri
    if target.exists() and target.stat().st_mtime >= source.stat().st_mtime:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    if asset.get("kind") == "audio":
        shutil.copyfile(source, target)
        return
    scale = f"scale=-2:'min({PROXY_HEIGHT},ih)'"
    if asset.get("alpha"):  # keep the alpha channel of matted cut-outs
        codec = ["-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-deadline", "realtime",
                 "-cpu-used", "8", "-b:v", "2M"]  # fmt: skip
        decoder = ["-c:v", "libvpx-vp9"]  # ffmpeg's native vp9 decoder drops alpha
    else:
        codec = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-pix_fmt", "yuv420p"]
        decoder = []
    temp = target.with_name(target.name + ".tmp" + target.suffix)
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", *decoder, "-i", str(source), "-an",
           "-vf", scale, "-g", "1", *codec, str(temp)]  # fmt: skip
    subprocess.run(cmd, check=True, timeout=RENDER_TIMEOUT_S, capture_output=True)
    temp.replace(target)


def _splice(full: Path, part: Path, span: tuple[int, int], total: int, out: Path) -> None:
    """`full` with frames [span) replaced by `part` (re-encoded once at preview quality)."""
    start, end = span
    pieces, labels = [], []
    if start > 0:
        pieces.append(f"[0:v]trim=end_frame={start},setpts=PTS-STARTPTS[a]")
        labels.append("[a]")
    pieces.append("[1:v]setpts=PTS-STARTPTS[b]")
    labels.append("[b]")
    if end < total:
        pieces.append(f"[0:v]trim=start_frame={end},setpts=PTS-STARTPTS[c]")
        labels.append("[c]")
    graph = ";".join(pieces) + f";{''.join(labels)}concat=n={len(labels)}:v=1:a=0[v]"
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(full), "-i", str(part),
           "-filter_complex", graph, "-map", "[v]", "-map", "0:a?", "-c:a", "copy",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p",
           str(out)]  # fmt: skip
    subprocess.run(cmd, check=True, timeout=RENDER_TIMEOUT_S, capture_output=True)
