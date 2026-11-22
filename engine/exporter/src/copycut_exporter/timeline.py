"""Project JSON → OpenTimelineIO timeline and editor files (CLAUDE.md §5.6).

Layout of the timeline:
  V1..Vn   one clip per clip-exported slot (real cuts, exact in/out), tracks ordered by zIndex;
           overlapping slots of the same zIndex go to separate tracks.
  top      `overlays/overlay.mov`: transparent ProRes 4444 with the background matte, text,
           cut-outs and anything else an editor cannot rebuild. Beat and section markers sit on
           this clip because it spans the whole timeline (FCPXML only keeps markers on clips).
  A1       the soundtrack, if the project has one.

Media paths are relative to the package root (`media/…`); editors ask to relink on import.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

import opentimelineio as otio

from copycut_schema.stabilization import offset_at

from .timecode import exact_rate, ms_to_frame

OVERLAY_PATH = "overlays/overlay.mov"
_RT = otio.opentime.RationalTime
_TR = otio.opentime.TimeRange


def exports_as_clip(layer: dict[str, Any]) -> bool:
    """MUST match `exportsAsClip` in engine/renderer/src/lib/matte.ts: filled, not a cut-out,
    no effects but `color_correct`/`color_grade` (exported as the untouched original; looks
    are listed in text.txt), only cut/fade/dip transitions, and a box that never moves or
    resizes (one static transform per clip)."""
    if layer.get("type") != "video_region":
        return False
    first, *rest = layer["geometry"]["keyframes"]
    still = all(all(k[a] == first[a] for a in "xywh") for k in rest)
    return (
        (layer.get("slot") or {}).get("source") is not None
        and "cutout" not in layer
        and "timeMap" not in layer
        and all(e["type"] in ("color_correct", "color_grade") for e in layer.get("effects", []))
        and still
        and not layer["geometry"].get("sourceTurn")
        # ADR 0003 blocks animate or reshape the picture: the overlay carries them. An opacity
        # track alone (a fade or dip) is the overlay hole's opacity, so the clip still exports.
        and set(layer.get("tracks") or {}) <= {"opacity"}
        and not any(b in layer for b in ("clip", "slices", "matte", "blend"))
    )


@dataclass(frozen=True, slots=True)
class Framing:
    """Static FCPXML framing of one clip, in FCPXML units: position and trims are % of the
    frame HEIGHT (origin at the centre, y up), scale is relative to the clip conformed with
    `fit`. Crop trims are measured on the conformed (pre-transform) image."""

    scale: float
    x: float
    y: float
    left: float
    right: float
    top: float
    bottom: float


def framing(
    layer: dict[str, Any], asset: dict[str, Any], width: int, height: int, t_ms: int = 0
) -> Framing | None:
    """Reproduce the renderer's placement (`VideoRegion.tsx` + `placeCropped`): the source (or
    its `crop` sub-rectangle) fitted to the region box, clipped to the box. None when the asset
    has no size."""
    sw, sh = asset.get("width"), asset.get("height")
    if not sw or not sh:
        return None
    k0 = layer["geometry"]["keyframes"][0]
    bx, by, bw, bh = k0["x"] * width, k0["y"] * height, k0["w"] * width, k0["h"] * height
    source = layer["slot"]["source"]
    crop = source.get("crop") or {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0}
    cover = layer["geometry"].get("fit", "cover") == "cover"
    sx, sy = bw / (crop["w"] * sw), bh / (crop["h"] * sh)
    s = max(sx, sy) if cover else min(sx, sy)
    cx, cy = crop["x"] + crop["w"] / 2, crop["y"] + crop["h"] / 2
    if track := source.get("stabilize"):
        s *= track["zoom"]
        dx, dy = offset_at(track["keyframes"], t_ms)
        half_w, half_h = bw / (2 * sw * s), bh / (2 * sh * s)
        cx = max(half_w, min(1 - half_w, cx + dx))
        cy = max(half_h, min(1 - half_h, cy + dy))
    left = bx + bw / 2 - cx * sw * s
    top = by + bh / 2 - cy * sh * s
    right, bottom = left + sw * s, top + sh * s
    # What stays visible: the box, and for contain-fit also only the crop region.
    vis_l, vis_t, vis_r, vis_b = (
        max(bx, left),
        max(by, top),
        min(bx + bw, right),
        min(by + bh, bottom),
    )
    if not cover:
        vis_l = max(vis_l, left + crop["x"] * sw * s)
        vis_t = max(vis_t, top + crop["y"] * sh * s)
        vis_r = min(vis_r, left + (crop["x"] + crop["w"]) * sw * s)
        vis_b = min(vis_b, top + (crop["y"] + crop["h"]) * sh * s)
    k = s / min(width / sw, height / sh)  # relative to the editor's fit-conformed clip
    pct = 100 / height
    return Framing(
        scale=k,
        x=((left + right) / 2 - width / 2) * pct,
        y=-((top + bottom) / 2 - height / 2) * pct,
        left=(vis_l - left) / k * pct,
        right=(right - vis_r) / k * pct,
        top=(vis_t - top) / k * pct,
        bottom=(bottom - vis_b) / k * pct,
    )


def _lanes(layers: list[dict[str, Any]], fps: float) -> list[list[dict[str, Any]]]:
    """Pack layers into as few non-overlapping lanes as possible, lowest zIndex first."""
    lanes: list[list[dict[str, Any]]] = []
    for z in sorted({int(la.get("zIndex", 0)) for la in layers}):
        own: list[list[dict[str, Any]]] = []
        same_z = (la for la in layers if int(la.get("zIndex", 0)) == z)
        for layer in sorted(same_z, key=lambda la: (la["startMs"], la["endMs"])):
            start = ms_to_frame(layer["startMs"], fps)
            for lane in own:
                if ms_to_frame(lane[-1]["endMs"], fps) <= start:
                    lane.append(layer)
                    break
            else:
                own.append([layer])
        lanes += own
    return lanes


def _reference(target: str, duration_ms: int, fps: float) -> otio.schema.ExternalReference:
    rate = float(exact_rate(fps))
    available = _TR(_RT(0, rate), _RT(ms_to_frame(duration_ms, fps), rate))
    return otio.schema.ExternalReference(target_url=target, available_range=available)


def _video_track(
    name: str,
    lane: list[dict[str, Any]],
    assets: dict[str, dict[str, Any]],
    meta: dict[str, Any],
) -> otio.schema.Track:
    fps = float(meta["fps"])
    rate = float(exact_rate(fps))
    track = otio.schema.Track(name, kind=otio.schema.TrackKind.Video)
    cursor = 0
    for layer in lane:
        start = ms_to_frame(layer["startMs"], fps)
        length = max(1, ms_to_frame(layer["endMs"], fps) - start)  # same as the renderer
        if start > cursor:
            track.append(otio.schema.Gap(source_range=_TR(_RT(0, rate), _RT(start - cursor, rate))))
        source = layer["slot"]["source"]
        asset = assets[source["assetId"]]
        ref = _reference(f"media/{asset['uri']}", asset["durationMs"], asset.get("fps") or fps)
        # In-point in timeline frames, exactly as the renderer trims (`msToFrame(inMs, fps)`).
        source_range = _TR(_RT(ms_to_frame(source["inMs"], fps), rate), _RT(length, rate))
        clip = otio.schema.Clip(layer["slot"]["slotId"], media_reference=ref)
        clip.source_range = source_range
        clip.metadata["copycut"] = {"layerId": layer["id"]}
        placed = framing(layer, asset, int(meta["width"]), int(meta["height"]))
        if placed is not None:
            clip.metadata["copycut"]["framing"] = asdict(placed)
            if stabil := source.get("stabilize"):
                frames = {min(length - 1, ms_to_frame(k["tMs"], fps)) for k in stabil["keyframes"]}
                keyframes = []
                for frame in sorted(frames):
                    positioned = framing(
                        layer,
                        asset,
                        int(meta["width"]),
                        int(meta["height"]),
                        round(frame * 1000 / fps),
                    )
                    if positioned is not None:
                        keyframes.append({"frame": frame, **asdict(positioned)})
                clip.metadata["copycut"]["framingKeys"] = keyframes
                clip.metadata["copycut"]["sourceSize"] = [asset["width"], asset["height"]]
                clip.metadata["copycut"]["rate"] = fps
        track.append(clip)
        cursor = start + length
    return track


def _markers(project: dict[str, Any], fps: float) -> list[otio.schema.Marker]:
    rate = float(exact_rate(fps))
    music = project.get("music") or {}
    found = [
        (f"beat {i}", ms, otio.schema.MarkerColor.BLUE)
        for i, ms in enumerate(music.get("beatsMs", []), start=1)
    ]
    found += [
        (s["name"], s["startMs"], otio.schema.MarkerColor.YELLOW) for s in music.get("sections", [])
    ]
    return [
        otio.schema.Marker(name, _TR(_RT(ms_to_frame(ms, fps), rate), _RT(1, rate)), color)
        for name, ms, color in sorted(found, key=lambda m: m[1])
    ]


def build_timeline(project: dict[str, Any]) -> otio.schema.Timeline:
    """Pure: validated project → timeline. Every time goes through `ms_to_frame`."""
    meta = project["meta"]
    fps = float(meta["fps"])
    rate = float(exact_rate(fps))
    total = ms_to_frame(meta["durationMs"], fps)
    assets = {a["id"]: a for a in project.get("assets", [])}
    timeline = otio.schema.Timeline(project.get("id", "project"), global_start_time=_RT(0, rate))
    clips = [la for la in project["layers"] if exports_as_clip(la)]
    for i, lane in enumerate(_lanes(clips, fps), start=1):
        timeline.tracks.append(_video_track(f"V{i}", lane, assets, meta))

    overlay_track = otio.schema.Track("Overlay", kind=otio.schema.TrackKind.Video)
    overlay = otio.schema.Clip(
        "overlay", media_reference=_reference(OVERLAY_PATH, meta["durationMs"], fps)
    )
    overlay.source_range = _TR(_RT(0, rate), _RT(total, rate))
    overlay.markers.extend(_markers(project, fps))
    overlay_track.append(overlay)
    timeline.tracks.append(overlay_track)

    music_id = (project.get("music") or {}).get("assetId")
    if music_id and music_id in assets:
        music = assets[music_id]
        audio = otio.schema.Track("A1", kind=otio.schema.TrackKind.Audio)
        clip = otio.schema.Clip(
            "music", media_reference=_reference(f"media/{music['uri']}", music["durationMs"], fps)
        )
        # The song starts at music.offsetMs, exactly as the renderer trims it.
        offset = ms_to_frame((project.get("music") or {}).get("offsetMs", 0), fps)
        length = min(total, ms_to_frame(music["durationMs"], fps) - offset)
        clip.source_range = _TR(_RT(offset, rate), _RT(length, rate))
        audio.append(clip)
        timeline.tracks.append(audio)
    return timeline


def _fix_fcpxml(path: Path, timeline: otio.schema.Timeline, width: int, height: int) -> None:
    # The adapter guesses the frame size from a landscape preset name; a 9:16 Reel would import
    # as a 1920x1080 timeline. Set the size on every format explicitly.
    tree = ET.parse(path)  # noqa: S314 — our own output
    for fmt in tree.getroot().iter("format"):
        fmt.set("width", str(width))
        fmt.set("height", str(height))
        if not fmt.get("name"):
            fmt.attrib.pop("name", None)
    # The adapter drops transforms; add each clip's framing. Intrinsic adjustments come first in
    # a <clip>, in DTD order: crop, conform, transform.
    placed = _framed_clips(timeline)
    for clip in tree.getroot().iter("clip"):
        data = placed.get(clip.get("name", ""))
        if data is None:
            continue
        f = data["framing"]
        crop = ET.Element("adjust-crop", mode="trim")
        sides = ("left", "top", "right", "bottom")
        trim = ET.SubElement(crop, "trim-rect", {k: _num(max(0, f[k])) for k in sides})
        conform = ET.Element("adjust-conform", type="fit")
        transform = ET.Element(
            "adjust-transform",
            position=f"{_num(f['x'])} {_num(f['y'])}",
            scale=f"{_num(f['scale'])} {_num(f['scale'])}",
        )
        if keys := data.get("framingKeys"):
            start = Fraction(clip.get("start", "0s").removesuffix("s"))
            rate = exact_rate(data["rate"])
            for parent, name in [(transform, "position"), *((trim, side) for side in sides)]:
                parameter = ET.SubElement(parent, "param", name=name)
                animation = ET.SubElement(parameter, "keyframeAnimation")
                for key in keys:
                    value = (
                        f"{_num(key['x'])} {_num(key['y'])}"
                        if name == "position"
                        else _num(max(0, key[name]))
                    )
                    time = start + Fraction(key["frame"]) / rate
                    ET.SubElement(
                        animation, "keyframe", time=f"{time}s", value=value, interp="linear"
                    )
        for i, element in enumerate((crop, conform, transform)):
            clip.insert(i, element)
    ET.indent(tree)
    body = ET.tostring(tree.getroot(), encoding="unicode")
    path.write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n{body}\n', "utf-8")


def _framed_clips(timeline: otio.schema.Timeline) -> dict[str, Any]:
    return {
        clip.name: data
        for clip in timeline.find_clips()
        if (data := clip.metadata.get("copycut", {})) and "framing" in data
    }


def _fix_fcp7(path: Path, timeline: otio.schema.Timeline, width: int, height: int) -> None:
    # The adapter leaves the sequence format empty (a Resolve workaround); without a size the
    # sequence takes the editor's default (landscape) resolution.
    tree = ET.parse(path)  # noqa: S314 — our own output
    for fmt in tree.getroot().iterfind(".//sequence/media/video/format"):
        fmt.clear()
        chars = ET.SubElement(fmt, "samplecharacteristics")
        for tag, value in (
            ("width", str(width)),
            ("height", str(height)),
            ("pixelaspectratio", "square"),
            ("anamorphic", "FALSE"),
            ("fielddominance", "none"),
        ):
            ET.SubElement(chars, tag).text = value
    placed = _framed_clips(timeline)
    for clip in tree.getroot().iterfind(".//sequence/media/video/track/clipitem"):
        data = placed.get(clip.findtext("name", ""), {})
        if not (keys := data.get("framingKeys")):
            continue
        sw, sh = data["sourceSize"]
        fit = min(width / sw, height / sh)
        start = int(clip.findtext("in", "0"))
        for effect_id, name, category, parameters in (
            ("basic", "Basic Motion", "motion", ("scale", "center")),
            ("crop", "Crop", "motion", ("left", "right", "top", "bottom")),
        ):
            effect = ET.SubElement(ET.SubElement(clip, "filter"), "effect")
            for tag, value in (
                ("name", name),
                ("effectid", effect_id),
                ("effectcategory", category),
                ("effecttype", "motion"),
                ("mediatype", "video"),
            ):
                ET.SubElement(effect, tag).text = value
            for name in parameters:
                parameter = ET.SubElement(effect, "parameter")
                ET.SubElement(parameter, "parameterid").text = name
                ET.SubElement(parameter, "name").text = name.title()
                for frame in keys:
                    key = ET.SubElement(parameter, "keyframe")
                    ET.SubElement(key, "when").text = str(start + frame["frame"])
                    value_node = ET.SubElement(key, "value")
                    if name == "center":
                        ET.SubElement(value_node, "horiz").text = _num(
                            frame["x"] * height / width / 100
                        )
                        ET.SubElement(value_node, "vert").text = _num(-frame["y"] / 100)
                    elif name == "scale":
                        value_node.text = _num(frame["scale"] * fit * 100)
                    else:
                        scale = sh if name in ("top", "bottom") else sw
                        value_node.text = _num(max(0, frame[name]) * height / (fit * scale))
    ET.indent(tree)
    body = ET.tostring(tree.getroot(), encoding="unicode")
    path.write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n{body}\n', "utf-8")


def _num(value: float) -> str:
    return f"{value:.4f}".rstrip("0").rstrip(".") if value else "0"


def write_timelines(
    timeline: otio.schema.Timeline, out_dir: Path, width: int, height: int
) -> list[Path]:
    """FCPXML (Resolve, Final Cut), FCP7 XML (Premiere) and native .otio."""
    out_dir.mkdir(parents=True, exist_ok=True)
    fcpxml, fcp7, native = (
        out_dir / "timeline.fcpxml",
        out_dir / "timeline.xml",
        out_dir / "timeline.otio",
    )
    otio.adapters.write_to_file(timeline, str(fcpxml), adapter_name="fcpx_xml")
    _fix_fcpxml(fcpxml, timeline, width, height)
    otio.adapters.write_to_file(timeline, str(fcp7), adapter_name="fcp_xml")
    _fix_fcp7(fcp7, timeline, width, height)
    otio.adapters.write_to_file(timeline, str(native), adapter_name="otio_json")
    return [fcpxml, fcp7, native]
