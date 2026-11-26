"""Reconstruction check (CLAUDE.md §5.1 step 9, §7): template JSON → the reference video again.

The reference is first split into what the template expects as input (reference_plates.py):
a clean plate with the title and the cut-out subjects removed, and an alpha video holding only
the cut-out subjects. Every normal slot is filled from the clean plate (same time range, same
rectangle), every cut-out layer from the alpha video, the project is rendered and the render is
compared with the ORIGINAL reference. So the title, the cut-outs, the cuts, the layout and the
masks all have to come from template layers — nothing rides along inside the footage.

Diagnostic only: pixel similarity does not prove structure (§7). It cannot reach 100%: the
scramble characters are random by design, removed pixels are estimates, and everything is
re-encoded.

Run:  make recreate            (or: python -m copycut_eval.reconstruction --help)
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import shutil
import statistics
import subprocess
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

from copycut_eval import reference_plates as plates

REPO = Path(__file__).resolve().parents[3]
RENDERER = REPO / "engine/renderer"
# names inside the render's public dir
REF_NAME, CLEAN_NAME, CUTOUTS_NAME = "reference.mp4", "clean.mp4", "cutouts.webm"
VIDEO_ASSET, AUDIO_ASSET, CUTOUT_ASSET = "ref_video", "ref_audio", "ref_cutouts"

_SSIM_LINE = re.compile(r"n:(\d+) .*All:([0-9.]+)")


@dataclass(frozen=True, slots=True)
class RefInfo:
    width: int
    height: int
    fps: float
    duration_ms: int
    has_audio: bool


@dataclass(frozen=True, slots=True)
class SsimSummary:
    frames: int
    mean: float
    median: float
    p05: float  # 5th percentile: 95% of frames score at least this
    minimum: float
    worst_frames: list[int]  # 0-based indices of the ten lowest-scoring frames


def _clamp01(v: float) -> float:
    return min(1.0, max(0.0, v))


def _held_span(keys: list[dict[str, Any]], frm: int, to: int) -> list[dict[str, Any]]:
    """Held keys over [frm, to) of the layer, re-based to start at `frm`."""
    active = [k for k in keys if k["tMs"] <= frm][-1:] or keys[:1]
    inside = [k for k in keys if frm < k["tMs"] < to]
    return [{**k, "tMs": max(0, k["tMs"] - frm)} for k in active + inside]


def split_held_boxes(layers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A footage box that jumps between held keyframes (v14's inset that becomes full frame at
    288) has no single crop on the plate: one crop stretched the inset to full frame. Each held
    box is replayed as its own layer with its own crop. A held mask (v26's opening band, then
    two stepped shrinks) is split with it: each part keeps the mask keys inside its span. Rebuild
    only; left alone when anything else animates on the layer, or when a cut-out continuing it
    reaches past the first box (the first part keeps the slot id, so the link still holds)."""
    reach: dict[str, int] = {}  # slot id -> latest end of a cut-out that continues it
    for la in layers:
        if la.get("cutout", {}).get("continues"):
            slot = la["cutout"]["continues"]
            reach[slot] = max(reach.get(slot, 0), la["endMs"])
    out: list[dict[str, Any]] = []
    for la in layers:
        keys = la["geometry"]["keyframes"] if la["type"] == "video_region" else []
        simple = not any(la.get(k) for k in ("cutout", "clip", "tracks", "presets"))
        mask = la.get("mask", {}).get("keyframes", [])
        held = len(keys) > 1 and all(k.get("ease") == "hold" for k in keys[:-1] + mask[:-1])
        bounds = [la["startMs"] + k["tMs"] for k in keys] + [la["endMs"]] if keys else []
        if not (held and simple) or reach.get(la["slot"]["slotId"], 0) > bounds[1]:
            out.append(la)
            continue
        for i, key in enumerate(keys):
            if bounds[i] >= bounds[i + 1]:
                continue
            part = copy.deepcopy(la)
            part.update(id=f"{la['id']}__{i}", startMs=bounds[i], endMs=bounds[i + 1])
            part["geometry"] = {**la["geometry"], "keyframes": [{**key, "tMs": 0}]}
            if mask:
                part["mask"] = {
                    **la["mask"],
                    "keyframes": _held_span(mask, key["tMs"], bounds[i + 1] - la["startMs"]),
                }
            signature = {
                **la["slot"].get("signature", {}),
                "minContinuousMs": bounds[i + 1] - bounds[i],
            }
            part["slot"] = {
                **la["slot"],
                "slotId": la["slot"]["slotId"] if i == 0 else f"{la['slot']['slotId']}__{i}",
                "signature": signature,
            }
            out.append(part)
    return out


def build_recreation_project(
    template: dict[str, Any], ref: RefInfo, font_family: str | None = None
) -> dict[str, Any]:
    """Pure: template → project whose slots replay the (cleaned) reference.

    Each slot's source is ONE asset and ONE continuous interval (the slot's own time range),
    cropped to the rectangle the slot occupies — so the continuity rule holds. Normal slots read
    the clean plate; cut-out layers read the alpha cut-outs, which are declared as derived from
    the clean plate at offset 0 so linked cut-outs pass the continuity check.
    Output size is set to the reference size to compare pixel for pixel without scaling.
    """
    project = copy.deepcopy(template)
    project["layers"] = split_held_boxes(project["layers"])
    project["kind"] = "project"
    project["id"] = f"{template['id']}_recreate"
    project["meta"] = {**project["meta"], "width": ref.width, "height": ref.height}
    project["provenance"] = {**project["provenance"], "templateId": template["id"]}
    project["assets"] = [
        {
            "id": VIDEO_ASSET,
            "kind": "video",
            "durationMs": ref.duration_ms,
            "width": ref.width,
            "height": ref.height,
            "fps": ref.fps,
            "uri": CLEAN_NAME,
        }
    ]
    if any("cutout" in la for la in project["layers"]):
        project["assets"].append(
            {
                **project["assets"][0],
                "id": CUTOUT_ASSET,
                "uri": CUTOUTS_NAME,
                "alpha": True,
                "derivedFrom": {"assetId": VIDEO_ASSET, "offsetMs": 0},
            }
        )
    if ref.has_audio:
        project["assets"].append(
            {"id": AUDIO_ASSET, "kind": "audio", "durationMs": ref.duration_ms, "uri": REF_NAME}
        )
        project["music"] = {**(project.get("music") or {}), "assetId": AUDIO_ASSET}

    for layer in project["layers"]:
        if layer["type"] == "shape":
            continue
        if layer["type"] == "text":
            if font_family:
                layer["style"] = {**layer["style"], "fontFamily": font_family}
            continue
        box = layer["geometry"]["keyframes"][0]
        x, y = _clamp01(box["x"]), _clamp01(box["y"])
        layer["slot"]["source"] = {
            "assetId": CUTOUT_ASSET if "cutout" in layer else VIDEO_ASSET,
            "inMs": layer["startMs"],
            "outMs": layer["endMs"],
            "crop": {"x": x, "y": y, "w": min(box["w"], 1 - x), "h": min(box["h"], 1 - y)},
        }
    return project


# Footage edits that cannot be undone on the plate (zoom, blur, colour filters): the reference
# already shows them, so drawing them again would double them. They are left out of the
# rebuild, and counted, so the score never claims to have checked them. `invert` is undone on
# the plate instead (reference_plates.negative_undos) and stays checked.
BAKED = frozenset({"x", "y", "scale", "rotate", "anchorX", "anchorY", "blur", "brightness",
                   "contrast", "saturate", "hue", "sepia", "grayscale", "sliceAmount",
                   "radialSmear", "motionSmear", "smearAngle", "edgeStreak"})  # fmt: skip
LIGHT_BLENDS = frozenset({"screen", "add", "lighten"})  # light on top of the picture: baked
# motion smears are blur too: re-applied on the plate they blurred it twice (v24's whips
# scored 0.9875 with them vs 0.9879 without, for a key that measured them right)


def strip_baked_edits(project: dict[str, Any]) -> int:
    """Remove BAKED tracks (and the presets that write only those) from footage layers, and the
    light overlays (shape layers that ADD light: screen, add, lighten) the plate already shows;
    returns how many went. v12's light leaks were drawn twice and washed the picture out.
    A white silhouette keeps its brightness track: with only the invert, the reference's
    white figure was drawn black (v8, v13, v15, v18, v32). A clip's own `opacity` is baked too
    (not a cut-out's, which reads its own alpha video): every slot replays the reference, so a
    fade or dissolve is already in it; drawn again, v13's fade to black ran twice as fast."""
    from copycut_schema.presets import PresetError, preset_def

    lights = {la["id"] for la in project["layers"]
              if la["type"] == "shape" and la.get("blend") in LIGHT_BLENDS}  # fmt: skip
    project["layers"] = [la for la in project["layers"] if la["id"] not in lights]
    gone = len(lights)
    for la in project["layers"]:
        if la["type"] != "video_region":
            continue
        if la["geometry"].pop("sourceTurn", None):
            gone += 1  # the photographed plate is already oriented
        if la.pop("timeMap", None):
            gone += 1  # the reference plate already contains the retimed frames
        baked = BAKED if "cutout" in la else BAKED | {"opacity"}
        if plates.is_white_silhouette(la):  # brightness 0 + invert IS the silhouette: keep both
            baked = baked - {"brightness"}
        written: set[str] = set()  # properties some preset drives (the rest are hand tracks)
        uses = []
        for u in la.get("presets", []):
            try:
                writes = set(preset_def(project, u["name"]).get("writes", {}))
            except PresetError:
                writes = set()
            written |= writes
            if writes and writes <= baked:
                gone += 1
            else:
                uses.append(u)
        la.pop("presets", None)
        if uses:
            la["presets"] = uses
        tracks = la.pop("tracks", None) or {}
        gone += sum(1 for k in tracks if k in baked and k not in written)
        kept = {k: v for k, v in tracks.items() if k not in baked}
        if kept:
            la["tracks"] = kept
        if la.get("slices") and "sliceAmount" not in kept:
            la.pop("slices")
    return gone


def parse_ssim_stats(text: str) -> SsimSummary:
    """Summarise an ffmpeg `ssim=stats_file=...` log (one line per frame, n is 1-based)."""
    scores = [(int(m[1]) - 1, float(m[2])) for m in _SSIM_LINE.finditer(text)]
    if not scores:
        raise ValueError("no SSIM lines found")
    values = sorted(v for _, v in scores)
    worst = sorted(scores, key=lambda s: s[1])[:10]
    return SsimSummary(
        frames=len(values),
        mean=round(statistics.fmean(values), 4),
        median=round(statistics.median(values), 4),
        p05=round(values[int(0.05 * (len(values) - 1))], 4),
        minimum=round(values[0], 4),
        worst_frames=sorted(i for i, _ in worst),
    )


def plate_ms(seconds: float, frames: int, fps: float) -> int:
    """The plate's length in ms, covering every frame it holds by the timeline's own rule (frame
    n starts at round-half-up(n * 1000 / fps)): v34's 344 frames end at 11467 ms while the
    stream says 11.466 s, and the last shot failed validation as running past its asset."""
    rate = round(fps) if abs(fps - round(fps)) < 0.01 else fps  # v34 reads 30.0017 for 30 fps
    by_frames = int(frames * 1000 / rate + 0.5) if frames and rate else 0
    return max(round(seconds * 1000), by_frames)


def probe_reference(path: Path) -> RefInfo:
    cmd = ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams"]
    out = subprocess.run([*cmd, str(path)], capture_output=True, check=True, timeout=30)
    data = json.loads(out.stdout)
    video = next(s for s in data["streams"] if s["codec_type"] == "video")
    return RefInfo(
        width=int(video["width"]),
        height=int(video["height"]),
        fps=float(Fraction(video["avg_frame_rate"])),
        duration_ms=plate_ms(
            float(video.get("duration") or data["format"]["duration"]),
            int(video.get("nb_frames") or 0),
            float(Fraction(video["avg_frame_rate"])),
        ),
        has_audio=any(s["codec_type"] == "audio" for s in data["streams"]),
    )


def _run(cmd: list[str], timeout: int = 600) -> None:
    subprocess.run(cmd, check=True, timeout=timeout)


def split_reference(
    template: dict[str, Any], reference: Path, ref: RefInfo, public: Path,
    matte: Path | None = None,
) -> None:  # fmt: skip
    """Write clean.mp4 (no title, no cut-out subjects) and cutouts.webm (subjects with alpha).

    With `matte` (the analyzer's SAM 2.1 matte video) the cut-outs' alpha comes from it instead
    of the difference key; the clean plate is the same either way."""
    work = public.parent / "plates"
    work.mkdir(parents=True, exist_ok=True)
    jobs = plates.plate_jobs(template, ref.width, ref.height, ref.fps)
    text = plates.text_cleanup(template, ref.fps)
    undos = plates.negative_undos(template, ref.width, ref.height, ref.fps)

    mask = work / "text_mask.png"
    if text is not None:
        _run(
            plates.still_args(str(reference), text.mask_frame, str(mask), plates.text_mask_filter())
        )
    stills: list[str] = []
    for job in jobs:
        png = work / f"plate_{job.plate_frame}.png"
        if not png.exists():
            _run(plates.still_args(str(reference), job.plate_frame, str(png)))
        stills += ["-i", str(png)]

    clean = public / CLEAN_NAME
    _run([
        "ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(reference), *stills,
        "-filter_complex", plates.clean_plate_graph(jobs, text, str(mask), undos), "-map", "[out]",
        "-an", "-c:v", "libx264", "-crf", "6", "-g", "15", "-pix_fmt", "yuv420p", str(clean),
    ])  # fmt: skip
    episodes = plates.cutout_episodes(template, ref.fps)
    graph = plates.cutouts_graph(episodes, plates.white_ranges(template, ref.fps))
    if matte is not None:
        graph = plates.matte_graph(episodes)
    _run([
        "ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(reference),
        "-i", str(clean if matte is None else matte), "-filter_complex", graph,
        "-map", "[out]", "-an", "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-crf", "12",
        "-b:v", "0", "-auto-alt-ref", "0", "-g", "15", str(public / CUTOUTS_NAME),
    ])  # fmt: skip


def range_ssim(text: str, ranges: list[tuple[int, int]]) -> float | None:
    """Mean SSIM over frame ranges [start, end) of an ffmpeg ssim log (n is 1-based)."""
    picked = [
        float(m[2])
        for m in _SSIM_LINE.finditer(text)
        if any(s <= int(m[1]) - 1 < e for s, e in ranges)
    ]
    return round(statistics.fmean(picked), 4) if picked else None


def frame_timed(reference: Path, fps: int, work: Path) -> Path:
    """The reference with frame n at n / fps s. Keys keep a 29.97 fps reference's frame numbers
    at 30 (v6); read by time, the renderer showed the frame before (v6's cut at 128 drew 127, and
    from frame ~500 every frame was one late). A stream copy with its timestamps scaled by
    1000/1001 into a timebase of 1 / (100 fps), so every frame lands exactly (in the source's
    1/30000 they rounded unevenly and every 5th frame was off): no re-encode. Any other rate is
    returned as is. The soundtrack stays the original."""
    rate = probe_reference(reference).fps
    if abs(rate * 1001 / 1000 - fps) > 0.01:
        return reference
    work.mkdir(parents=True, exist_ok=True)
    out = work / "reference_frame_timed.mp4"
    _run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-itsscale", f"{1000 / 1001:.9f}", "-i",
          str(reference), "-map", "0:v:0", "-c", "copy", "-video_track_timescale",
          str(fps * 100), str(out)])  # fmt: skip
    return out


def recreate(
    template_path: Path, reference: Path, out_dir: Path, font: str | None,
    matte: Path | None = None,
) -> SsimSummary:  # fmt: skip
    from copycut_schema import validate_project  # local import: only the runner needs it
    from copycut_schema.presets import expand_presets

    public = out_dir / "public"
    public.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(reference, public / REF_NAME)  # still the soundtrack

    template = json.loads(template_path.read_text("utf-8"))
    reference = frame_timed(reference, template["meta"]["fps"], out_dir / "plates")
    ref = probe_reference(reference)
    split_reference(template, reference, ref, public, matte)
    project = build_recreation_project(template, ref, font)
    unchecked = strip_baked_edits(project)
    expand_presets(project)
    if unchecked:
        print(f"{unchecked} footage edits (zoom, blur, colour) already in the plate: not checked")
    validate_project(project)
    props = out_dir / "props.json"
    props.write_text(json.dumps({"project": project}), encoding="utf-8")

    video = out_dir / "recreated.mp4"
    render = [
        "npx", "remotion", "render", "src/index.ts", "Project", str(video.resolve()),
        f"--props={props.resolve()}", f"--public-dir={public.resolve()}", "--crf=12", "--log=error",
    ]  # fmt: skip
    subprocess.run(render, cwd=RENDERER, check=True, timeout=1800)

    stats = out_dir / "ssim.log"
    compare = [
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(video), "-i", str(reference),
        "-lavfi", f"[0:v][1:v]ssim=stats_file={stats}", "-f", "null", "-",
    ]  # fmt: skip
    subprocess.run(compare, check=True, timeout=600)
    summary = parse_ssim_stats(stats.read_text("utf-8"))
    episodes = plates.cutout_episodes(template, ref.fps)
    print(
        f"SSIM over the cut-out frames {episodes}: {range_ssim(stats.read_text('utf-8'), episodes)}"
    )
    (out_dir / "report.json").write_text(json.dumps(asdict(summary), indent=2), encoding="utf-8")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--template", type=Path, default=REPO / "templates/himachal_v1.json")
    ap.add_argument("--reference", type=Path, default=REPO / "templates/videos/template.mp4")
    ap.add_argument("--out", type=Path, default=REPO / "build/recreate")
    ap.add_argument("--font", default=None, help="override text font (e.g. one installed locally)")
    ap.add_argument(
        "--matte",
        type=Path,
        default=None,
        help="cut-out alpha from this matte video "
        "(the analyzer's cutout_mattes.mkv) instead of the difference key",
    )
    args = ap.parse_args()
    s = recreate(args.template, args.reference, args.out, args.font, args.matte)
    print(f"recreated video: {args.out / 'recreated.mp4'}")
    print(
        f"SSIM vs reference over {s.frames} frames: mean {s.mean}, median {s.median}, "
        f"95% of frames >= {s.p05}, worst {s.minimum} (frames {s.worst_frames})"
    )


if __name__ == "__main__":
    main()
