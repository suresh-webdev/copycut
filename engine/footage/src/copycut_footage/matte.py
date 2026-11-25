"""A tracked subject matte (cutout.py): pure checks (does it look like the subject, how big is it
on screen) and writing it as an alpha video."""

from __future__ import annotations

import statistics
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import torch

from .describe import Box


@dataclass(frozen=True, slots=True)
class MatteRules:
    min_inside_share: float  # share of the mask inside the subject's (widened) box
    box_margin: float  # the box widened by this share of its size on each side
    min_box_fill: float  # mask area / box area, at least ...
    max_box_fill: float  # ... and at most
    stable_share: float  # share of frames whose area stays within 0.3x-3x of the prompt frame's
    max_border_share: float  # maximum fraction of one frame edge taken by the subject
    prompts: int  # subject boxes tried, largest first, before the cut-out is left out


def open_edges(subject_box: dict[str, float] | None, reach: float = 0.02) -> frozenset[str]:
    """Frame edges the reference's own subject runs off (a close selfie's body leaves the
    bottom): there a matte touching the edge is the subject, not ground or sky."""
    if subject_box is None:
        return frozenset()
    b = subject_box
    sides = {"top": b["y"] <= reach, "bottom": b["y"] + b["h"] >= 1 - reach,
             "left": b["x"] <= reach, "right": b["x"] + b["w"] >= 1 - reach}  # fmt: skip
    return frozenset(edge for edge, touches in sides.items() if touches)


def cut_off(box: Box, reach: float = 0.02) -> frozenset[str]:
    """Frame edges a subject box runs off."""
    sides = {"top": box.y0 <= reach, "bottom": box.y1 >= 1 - reach,
             "left": box.x0 <= reach, "right": box.x1 >= 1 - reach}  # fmt: skip
    return frozenset(edge for edge, touches in sides.items() if touches)


def matte_ok(
    masks: list[torch.Tensor], at: int, box: Box, rules: MatteRules,
    edges_open: frozenset[str] = frozenset(),
) -> bool:  # fmt: skip
    """Pure: does the tracked mask look like the subject? On the prompt frame it must sit mostly
    inside the subject's box and fill a sensible share of it, and its size must not jump around
    from frame to frame. A trip boat clip gave a mask of sea, hull and sky that became a white
    blob over the opening; a snorkel cut-out took waves with it. Edges in `edges_open` (see
    `open_edges`) may be covered: v26's selfie filled 79% of the bottom edge, as the original's
    subject does."""
    m = masks[at]
    h, w = m.shape
    area = float(m.sum())
    bw, bh = (box.x1 - box.x0) * w, (box.y1 - box.y0) * h
    if area == 0 or bw <= 0 or bh <= 0:
        return False
    x0, x1 = (
        max(0, int((box.x0 * w) - rules.box_margin * bw)),
        min(w, int(box.x1 * w + rules.box_margin * bw) + 1),
    )
    y0, y1 = (
        max(0, int((box.y0 * h) - rules.box_margin * bh)),
        min(h, int(box.y1 * h + rules.box_margin * bh) + 1),
    )
    inside = float(m[y0:y1, x0:x1].sum()) / area
    fill = area / (bw * bh)
    steady = sum(1 for k in masks if 0.3 * area <= float(k.sum()) <= 3 * area) / len(masks)
    border = max(
        (float(edge.float().mean()) for k in masks
         for name, edge in (("top", k[0, :]), ("bottom", k[-1, :]), ("left", k[:, 0]),
                            ("right", k[:, -1]))
         if name not in edges_open),
        default=0.0,
    )  # fmt: skip
    return (
        inside >= rules.min_inside_share
        and rules.min_box_fill <= fill <= rules.max_box_fill
        and steady >= rules.stable_share
        and border <= rules.max_border_share
    )


def matte_height(masks: list[torch.Tensor], height: Callable[[Box], float]) -> float:
    """Pure: the subject's median on-screen height over the cut-out's frames, from each mask's
    bounding box (an empty frame counts as 0). The stored descriptions are sparse (v26's trail
    sample was 1.7 s from the cut-out), the masks are the frames actually shown."""
    heights = []
    for m in masks:
        rows = torch.nonzero(m.any(dim=1)).flatten()
        cols = torch.nonzero(m.any(dim=0)).flatten()
        if len(rows) == 0:
            heights.append(0.0)
            continue
        h, w = m.shape
        box = Box("mask", int(cols[0]) / w, int(rows[0]) / h, (int(cols[-1]) + 1) / w,
                  (int(rows[-1]) + 1) / h)  # fmt: skip
        heights.append(height(box))
    return float(statistics.median(heights)) if heights else 0.0


TIMEOUT_S = 900  # one matte encode, as cutout.TIMEOUT_S


def write_alpha(
    src: Path, in_ms: int, out_ms: int, masks: list[torch.Tensor], fps: float, out: Path
) -> None:
    """The clip's own pixels over the interval with the matte (scaled up) as alpha → VP9 WebM,
    one frame per mask. The source is read two frames long and the output capped by frame count:
    v21's 33 ms flash from a 29.97 fps phone clip resampled to 30 came out with NO frame (a
    622-byte WebM the renderer could not open). Raises MatteError unless every frame is there."""
    mh, mw = masks[0].shape
    raw = b"".join(bytes((m.to(torch.uint8) * 255).flatten().tolist()) for m in masks)
    dur = f"{(out_ms - in_ms) / 1000 + 2 / fps:.3f}"
    graph = (
        f"[0:v]fps={fps},format=yuva420p[v];[1:v]format=gray[m0];"
        "[m0][v]scale2ref=flags=bilinear[m][v2];[v2][m]alphamerge,format=yuva420p[out]"
    )
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y",
           "-ss", f"{in_ms / 1000:.3f}", "-t", dur, "-i", str(src),
           "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{mw}x{mh}", "-r", str(fps), "-i", "-",
           "-filter_complex", graph, "-map", "[out]", "-an", "-frames:v", str(len(masks)),
           "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-crf", "12", "-b:v", "0",
           "-auto-alt-ref", "0", str(out)]  # fmt: skip
    subprocess.run(cmd, input=raw, check=True, timeout=TIMEOUT_S)
    count = subprocess.run(
        ["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
         "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(out)],
        capture_output=True, text=True, timeout=TIMEOUT_S,
    ).stdout.strip()  # fmt: skip
    if count != str(len(masks)):
        out.unlink(missing_ok=True)
        raise MatteError(f"matte has {count or 'no'} of {len(masks)} frames")


class MatteError(RuntimeError):
    """A matte file came out incomplete; the cut-out is left out rather than break the render."""
