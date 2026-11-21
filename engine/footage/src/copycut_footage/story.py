"""Reference cuts and footage scenes used by the timeline assignment."""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

import torch

from .candidates import Shot
from .config import MatchConfig
from .content import FrameEmbs, Vectors, nearest


def reference_cuts(
    regions: list[dict[str, Any]], refs: Vectors | None
) -> dict[str, tuple[str, float | None]]:
    """Pair incoming/outgoing regions at a boundary, preferring the same screen area.

    Simultaneous strips are different cuts. A reveal can overlap its outgoing picture.
    """
    outgoing = defaultdict(list)
    pictures = [layer for layer in regions if not layer.get("matte")]
    for layer in pictures:
        outgoing[layer["endMs"]].append(layer)
    result = {}
    for layer in pictures:
        start = layer["startMs"]
        old_layers = outgoing[start]
        opacity = layer.get("tracks", {}).get("opacity") or []
        reveals_picture = layer.get("clip") or (opacity and opacity[0]["v"] < 1)
        if not old_layers and reveals_picture:
            old_layers = [
                other
                for other in pictures
                if other["startMs"] < start < other["endMs"] <= layer["endMs"]
                and other.get("zIndex", 0) <= layer.get("zIndex", 0)
            ]
        if not old_layers:
            continue
        box = layer["geometry"]["keyframes"][0]

        def overlap(
            other: dict[str, Any], box: dict[str, Any] = box, z: int = layer.get("zIndex", 0)
        ) -> tuple[float, bool, int]:
            old = other["geometry"]["keyframes"][-1]
            x = min(box["x"] + box["w"], old["x"] + old["w"]) - max(box["x"], old["x"])
            y = min(box["y"] + box["h"], old["y"] + old["h"]) - max(box["y"], old["y"])
            return (max(0.0, x) * max(0.0, y), z == other.get("zIndex", 0), other["startMs"])

        candidate = max(old_layers, key=overlap)
        if overlap(candidate)[0] <= 1e-9:
            continue
        previous = candidate["slot"]["slotId"]
        current = layer["slot"]["slotId"]
        end = (refs or {}).get(f"{previous}_end")
        begin = (refs or {}).get(f"{current}_start")
        relation = float(end @ begin) if end is not None and begin is not None else None
        result[current] = previous, relation
    return result


def section_views(
    regions: list[dict[str, Any]], boundaries: list[int], refs: Vectors | None
) -> dict[int, torch.Tensor]:
    """Visual anchor for each section, using its wide shots of the place."""
    if not refs or len(boundaries) < 2:
        return {}
    groups: dict[int, list[torch.Tensor]] = defaultdict(list)
    for region in regions:
        slot = region["slot"]
        signature = slot.get("signature") or {}
        if signature.get("subject") != "scenery" or signature.get("shotType") not in (
            "wide",
            "extreme_wide",
        ):
            continue
        vector = refs.get(f"{slot['slotId']}_mid")
        if vector is not None and not region.get("matte"):
            groups[bisect_right(boundaries, region["startMs"])].append(vector)
    return {
        chapter: torch.nn.functional.normalize(torch.stack(vectors).mean(0), dim=0)
        for chapter, vectors in groups.items()
    }


@dataclass(frozen=True, slots=True)
class Scenes:
    times: dict[str, list[int]]
    ids: dict[str, list[int]]

    def at(self, asset: str, time: int) -> int | None:
        if asset not in self.ids:
            return None
        return self.ids[asset][max(0, bisect_right(self.times[asset], time) - 1)]


def cluster_scenes(
    shots: list[Shot], embeddings: dict[str, FrameEmbs], capture: dict[str, int], cfg: MatchConfig
) -> Scenes:
    """Build scene IDs in capture order from short, continuous blocks of nearby clips."""
    times: dict[str, list[int]] = defaultdict(list)
    ids: dict[str, list[int]] = defaultdict(list)
    recent: list[tuple[int, int, torch.Tensor]] = []
    next_id = 0
    for shot in sorted(shots, key=lambda s: (capture[s.asset_id], s.start_ms)):
        asset = shot.asset_id
        rank = capture[asset]
        vectors = embeddings.get(asset) or []
        for start in range(shot.start_ms, shot.end_ms, cfg.scene_chunk_ms):
            end = min(shot.end_ms, start + cfg.scene_chunk_ms)
            scene: int | None = None
            if vectors:
                inside = [v for t, v in vectors if start <= t < end]
                mean = (
                    torch.stack(inside).mean(0) if inside else nearest(vectors, (start + end) // 2)
                )
                vector = torch.nn.functional.normalize(mean, dim=0)
                recent = [row for row in recent if rank - row[0] <= cfg.scene_capture_gap]
                if recent:
                    sims = torch.stack([row[2] for row in recent]) @ vector
                    best = int(sims.argmax())
                    if float(sims[best]) >= cfg.scene_similarity:
                        scene = recent[best][1]
            elif times[asset] and start > shot.start_ms:
                scene = ids[asset][-1]
            if scene is None:
                scene, next_id = next_id, next_id + 1
            if vectors:
                recent.append((rank, scene, vector))
            times[asset].append(start)
            ids[asset].append(scene)
    return Scenes(dict(times), dict(ids))
