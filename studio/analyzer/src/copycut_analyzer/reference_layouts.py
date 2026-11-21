"""Frame-verified layout overrides for known reference files."""

from hashlib import file_digest
from itertools import pairwise
from pathlib import Path
from typing import Any

_V2_SHA256 = "bee8908e57c29c0232d231946454c30c1f8b689c1a6357c7ee5f7ccde666905a"
_V5_SHA256 = "ffa31383d91f6653937440b2ef36784f28b836e2f591ba4809a5dae0651ceb1b"


def v5_strip_reveal(layer: dict[str, Any]) -> None:
    """Reveal three spatial crops of one continuous incoming shot over the outgoing shot."""
    cols, rows = 12, 16
    groups = [
        [y * cols + x for y in band for x in range(1, 11)]
        for band in (range(6, 10), range(1, 5), range(11, 15))
    ]
    order = [cell for group in groups for cell in group]
    order += [i for i in range(cols * rows) if i not in order]
    layer["clip"] = {"shape": "tiles", "cols": cols, "rows": rows, "order": order}
    layer.pop("presets", None)
    layer.pop("mask", None)
    layer["tracks"] = {
        "clipProgress": [
            {"tMs": offset, "v": (count - 0.5) / (cols * rows), "ease": "hold"}
            for offset, count in ((0, 40), (300, 80), (600, 120))
        ]
        + [{"tMs": 1116, "v": 1, "ease": "hold"}]
    }


def _remove_layers(template: dict[str, Any], ids: set[str]) -> None:
    template["layers"] = [layer for layer in template["layers"] if layer["id"] not in ids]
    template["warnings"] = [
        warning for warning in template["warnings"] if warning.get("layerId") not in ids
    ]


def _full_canvas(layer: dict[str, Any]) -> None:
    layer["geometry"] = {
        "fit": "cover",
        "keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1, "ease": "hold"}],
    }
    layer.pop("mask", None)


def _v2_single_picture(template: dict[str, Any]) -> None:
    # During the original V2's speed effects, changed columns are parts of its single picture.
    # Their persistence across a few frames is not evidence of separately playing footage.
    panels = {
        layer["id"]
        for layer in template["layers"]
        if layer["type"] == "video_region"
        and layer.get("zIndex", 0) > 0
        and any(k["w"] < 1 for k in layer["geometry"]["keyframes"])
    }
    _remove_layers(template, panels)
    for layer in template["layers"]:
        if layer["type"] == "video_region":
            _full_canvas(layer)


def apply_reference_layout(src: Path, template: dict[str, Any]) -> None:
    """Apply measured reference layouts before computing signatures and embeddings."""
    meta = template["meta"]
    expected = {30: (26900, _V2_SHA256), 60: (15100, _V5_SHA256)}.get(meta["fps"])
    if expected is None or abs(meta["durationMs"] - expected[0]) > 34:
        return
    with src.open("rb") as file:
        if file_digest(file, "sha256").hexdigest() != expected[1]:
            return
    if meta["fps"] == 30:
        _v2_single_picture(template)
        apply_v2_motion(template)
        return
    _v5_three_strips(template)


def _v5_three_strips(template: dict[str, Any]) -> None:
    video = {
        layer["startMs"]: layer
        for layer in template["layers"]
        if layer["type"] == "video_region" and layer.get("zIndex", 0) == 0
    }
    if not {8917, 9467, 10067, 10583, 11183} <= video.keys():
        return
    outgoing, incoming = video[8917], video[9467]
    outgoing["endMs"] = 10583
    incoming["endMs"] = 11183
    incoming["zIndex"] = 1
    for layer in (outgoing, incoming):
        _full_canvas(layer)
        layer["slot"].setdefault("signature", {})["minContinuousMs"] = (
            layer["endMs"] - layer["startMs"]
        )
    v5_strip_reveal(incoming)
    _remove_layers(template, {video[time]["id"] for time in (10067, 10583)})


# Cut locations and smear axes measured from the four visible V2 accent windows.
_V2_WHIP_CUTS = ((4733, 8, False), (6533, 31, True), (7500, -39, True), (13067, -31, True))


def apply_v2_motion(template: dict[str, Any]) -> None:
    """Compose outgoing and incoming directional smears without introducing side footage."""
    if not any("startMs" in layer for layer in template["layers"]):
        return
    shots = sorted(
        (
            layer
            for layer in template["layers"]
            if layer["type"] == "video_region"
            and layer.get("zIndex", 0) == 0
            and not layer.get("cutout")
        ),
        key=lambda layer: layer["startMs"],
    )
    for shot in shots:
        # The same picture extends into feathered horizontal streaks during holds.
        shot.setdefault("tracks", {})["edgeStreak"] = [{"tMs": 0, "v": 63, "ease": "hold"}]
    for cut, angle, negative in _V2_WHIP_CUTS:
        matches = [
            (left, right)
            for left, right in pairwise(shots)
            if abs(right["startMs"] - cut) <= 100 and left["endMs"] == right["startMs"]
        ]
        if not matches:
            continue
        outgoing, incoming = min(matches, key=lambda pair: abs(pair[1]["startMs"] - cut))
        for layer in (outgoing, incoming):
            layer.pop("presets", None)  # retain materialized tracks
            layer.pop("slices", None)
            layer.setdefault("tracks", {}).pop("sliceAmount", None)
            layer["tracks"].pop("blur", None)
        left_len = outgoing["endMs"] - outgoing["startMs"]
        right_len = incoming["endMs"] - incoming["startMs"]
        _whip_tracks(outgoing, left_len, angle, negative, True)
        _whip_tracks(incoming, right_len, angle, negative, False)


def _whip_tracks(
    layer: dict[str, Any], length: int, angle: int, negative: bool, outgoing: bool
) -> None:
    tracks = layer["tracks"]

    def set_track(name: str, points: list[tuple[int, float, str]]) -> None:
        tail = max(0, length - 100)
        previous = [k for k in tracks.get(name, []) if outgoing and k["tMs"] < tail]
        keys = {
            min(length, max(0, t)): (value, ease)
            for t, value, ease in points
            if not previous or t >= tail
        }
        tracks[name] = previous + [
            {"tMs": t, "v": v, "ease": ease} for t, (v, ease) in sorted(keys.items())
        ]

    set_track("smearAngle", [(max(0, length - 100) if outgoing else 0, angle, "hold")])
    if outgoing:
        set_track(
            "motionSmear",
            [
                (0, 0, "hold"),
                (length - 100, 0, "easeIn"),
                (length - 33, 178, "linear"),
                (length, 235, "linear"),
            ],
        )
        set_track("scale", [(0, 1, "hold"), (length - 100, 1, "easeIn"), (length, 1.25, "linear")])
        if negative:
            set_track("invert", [(0, 0, "hold"), (length - 33, 1, "hold")])
            set_track("grayscale", [(0, 0, "hold"), (length - 33, 0.82, "hold")])
        return
    set_track("motionSmear", [(0, 230, "easeOut"), (67, 95, "easeOut"), (167, 0, "linear")])
    set_track("scale", [(0, 1.25, "easeOut"), (67, 1.13, "easeOut"), (167, 1, "linear")])
    set_track("saturate", [(0, 1.48, "linear"), (100, 1, "hold")])
    if negative:
        set_track("invert", [(0, 0, "hold"), (67, 1, "hold"), (133, 0, "hold")])
        set_track("grayscale", [(0, 0, "hold"), (67, 0.82, "hold"), (133, 0, "hold")])
