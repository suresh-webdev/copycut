"""Scan a rendered export and relate playback findings to its project timeline."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

BLACK = re.compile(r"black_start:(\S+) black_end:(\S+) black_duration:")
FREEZE = re.compile(r"lavfi\.freezedetect\.freeze_(start|end): (\S+)")
LOUDNESS = re.compile(r"^\s+I:\s+(-?[\d.]+) LUFS", re.MULTILINE)
TRUE_PEAK = re.compile(r"^\s+Peak:\s+(-?[\d.]+) dBFS", re.MULTILINE)


def _number(log: str, pattern: re.Pattern[str]) -> float | None:
    match = pattern.search(log)
    return float(match[1]) if match else None


def events(log: str, duration: float) -> list[tuple[str, float, float]]:
    found = [("black", float(start), float(end)) for start, end in BLACK.findall(log)]
    frozen = None
    for key, value in FREEZE.findall(log):
        if key == "start":
            frozen = float(value)
        elif frozen is not None:
            found.append(("freeze", frozen, float(value)))
            frozen = None
    if frozen is not None:
        found.append(("freeze", frozen, duration))
    return sorted(found, key=lambda event: event[1])


def _context(kind: str, start: int, end: int, project: dict[str, Any]) -> dict[str, Any]:
    regions = [layer for layer in project["layers"] if layer["type"] == "video_region"]
    active = [layer for layer in regions if layer["startMs"] < end and start < layer["endMs"]]
    empty = [
        layer["id"]
        for layer in active
        if not layer.get("cutout") and layer["slot"]["source"] is None
    ]
    status = "review"
    reason = "Inspect the rendered interval in context."
    if empty:
        status = "possible_placeholder"
        reason = "Interval overlaps an unfilled video slot."
    elif kind == "black" and not active:
        status = "timeline_gap"
        reason = "No video region is active. Review whether the gap is intentional."
    return {
        "status": status,
        "reason": reason,
        "active_layer_ids": [layer["id"] for layer in active],
        "empty_layer_ids": empty,
    }


def scan(path: Path, project: dict[str, Any]) -> dict[str, Any]:
    try:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
            capture_output=True, text=True, check=True, timeout=30,
        )  # fmt: skip
        info = json.loads(probe.stdout)
        video = next(
            (stream for stream in info["streams"] if stream["codec_type"] == "video"), None
        )
        audio = next(
            (stream for stream in info["streams"] if stream["codec_type"] == "audio"), None
        )
        if video is None:
            return {"path": str(path), "error": "No video stream"}
        duration = float(info["format"]["duration"])
        command = [
            "ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-xerror", "-i", str(path),
            "-map", "0:v:0", "-map", "0:a:0?", "-vf", "blackdetect=d=0.1,freezedetect=d=0.5",
        ]  # fmt: skip
        if audio:
            command.extend(["-af", "ebur128=peak=true"])
        run = subprocess.run(
            [*command, "-f", "null", "-"], capture_output=True, text=True, check=True, timeout=180
        )
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        return {"path": str(path), "error": str(getattr(error, "stderr", None) or error).strip()}

    findings = []
    for kind, start, end in events(run.stderr, duration):
        start_ms, end_ms = round(start * 1000), round(end * 1000)
        findings.append(
            {
                "kind": kind,
                "start_ms": start_ms,
                "end_ms": end_ms,
                **_context(kind, start_ms, end_ms, project),
            }
        )
    return {
        "path": str(path),
        "duration_ms": round(duration * 1000),
        "video": {
            key: video.get(key) for key in ("codec_name", "width", "height", "avg_frame_rate")
        },
        "audio": (
            {
                "codec_name": audio.get("codec_name"),
                "channels": audio.get("channels"),
                "integrated_lufs": _number(run.stderr, LOUDNESS),
                "true_peak_dbtp": _number(run.stderr, TRUE_PEAK),
            }
            if audio
            else None
        ),
        "findings": findings,
    }


def compare_reference(export: dict[str, Any], reference: dict[str, Any]) -> None:
    """Attach coverage by same-kind reference events on an unchanged timeline."""
    export["reference"] = {"path": reference["path"]}
    if "error" in reference:
        export["reference"]["error"] = reference["error"]
        return
    for finding in export.get("findings", []):
        start, end = finding["start_ms"], finding["end_ms"]
        overlaps = [
            (max(start, marker["start_ms"]), min(end, marker["end_ms"]))
            for marker in reference["findings"]
            if marker["kind"] == finding["kind"]
            and marker["start_ms"] < end
            and marker["end_ms"] > start
        ]
        covered = sum(stop - begin for begin, stop in overlaps)
        finding["reference_overlap_ms"] = min(covered, end - start)
