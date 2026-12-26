"""Frame-measured V9 title, simultaneous city tiles, and full-picture replacements."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from same_clip import apply as apply_same_clip
from travel_v10 import video

from copycut_schema import validate_project

FPS = 24


def at(frame: int) -> int:
    return (frame * 1000 + FPS // 2) // FPS


def shot(
    name: str,
    start: int,
    end: int,
    subject: str,
    mood: str,
    role: str,
    z: int = 0,
    cell: int | None = None,
) -> dict[str, Any]:
    box = (0.0, 0.0, 1.0, 1.0) if cell is None else (cell % 3 / 3, cell // 3 / 3, 1 / 3, 1 / 3)
    result = video(name, start, end, "wide", subject, mood, role, box)
    result.update(startMs=at(start), endMs=at(end), zIndex=z)
    result["slot"]["signature"]["minContinuousMs"] = at(end) - at(start)
    return result


def grid(
    layer: dict[str, Any], events: tuple[tuple[int, tuple[int, ...]], ...], closing: bool = False
) -> dict[str, Any]:
    order = [cell for _, cells in events for cell in cells]
    order.extend(i for i in range(9) if i not in order)
    keys = []
    count = 0
    for frame, cells in events:
        count += len(cells)
        value = 1 if count == 9 else (count - 0.5) / 9
        keys.append({"tMs": at(frame) - layer["startMs"], "v": value, "ease": "hold"})
    if keys[0]["tMs"] != 0:
        keys.insert(0, {"tMs": 0, "v": 1, "ease": "hold"})
    layer.update(
        clip={"shape": "tiles", "cols": 3, "rows": 3, "order": order}, tracks={"clipProgress": keys}
    )
    return layer


def template() -> dict[str, Any]:
    train = grid(
        shot("train_opener", 8, 64, "person", "muted", "opener"),
        ((8, (0, 3, 6)), (16, (1, 4, 7)), (24, (2, 5, 8))),
    )
    crossing = grid(
        shot("street_crossing", 83, 141, "scenery", "cool", "establishing", 4),
        tuple((83 + i * 2, (cell,)) for i, cell in enumerate((8, 7, 6, 3, 4, 5, 2, 1, 0))),
    )
    kitchen = grid(
        shot("kitchen", 150, 214, "person", "warm", "action", 7),
        ((150, (0, 1, 2)), (159, (3, 4, 5)), (168, (6, 7, 8))),
    )
    night = grid(
        shot("city_at_night", 198, 231, "scenery", "dark", "closer", 8),
        ((198, (2,)), (201, (1, 5)), (205, (0, 4, 8)), (209, (3, 7)), (213, (6,))),
    )
    layers = [train, crossing, kitchen, night]

    first = (
        (0, 63, 98),
        (1, 57, 96),
        (2, 63, 94),
        (3, 57, 88),
        (4, 44, 90),
        (5, 57, 92),
        (6, 63, 86),
        (7, 57, 84),
        (8, 63, 82),
    )
    for cell, start, stop in first:
        # Corner frames, shop details, and night street lights are independent source slots.
        subject = "person" if cell in (3, 4) else "scenery"
        tile = shot(f"city_tile_{cell + 1}", start, stop, subject, "warm", "detail", 3, cell)
        if cell == 4:
            # the centre tile shows for one frame, gives way to the opener for one, then stays
            tile["tracks"] = {
                "opacity": [
                    {"tMs": at(f) - at(start), "v": v, "ease": "hold"}
                    for f, v in ((44, 1), (45, 0), (46, 1))
                ]
            }
        layers.append(tile)

    # Before the centre tile settles it cuts through five held pictures, two frames each
    # (the change inside the tile per frame: 106, 108, 110, 112, 114, then the tile at 116).
    for i, start in enumerate((106, 108, 110, 112, 114)):
        still = shot(f"market_flick_{i + 1}", start, start + 2, "scenery", "warm", "detail", 6, 4)
        span = still["endMs"] - still["startMs"]
        still["timeMap"] = [{"tMs": 0, "v": 0}, {"tMs": span, "v": 0}]
        layers.append(still)

    second = (
        (4, 116),
        (3, 125),
        (0, 127),
        (1, 129),
        (2, 131),
        (5, 133),
        (8, 135),
        (7, 137),
        (6, 139),
    )
    for cell, start in second:
        layers.append(
            shot(
                f"market_tile_{cell + 1}",
                start,
                149 + 9 * (cell // 3),
                "scenery",
                "warm",
                "detail",
                6,
                cell,
            )
        )

    flashes = [(cell, stop) for cell, _, stop in first]
    flashes += [(cell, 149 + 9 * (cell // 3)) for cell in range(9)]
    for cell, f in flashes:
        row, col = divmod(cell, 3)
        layers.append({
            "id": f"flash_{f}_{cell}", "type": "shape", "zIndex": 10,
            "startMs": at(f), "endMs": at(f + 1),
            "geometry": {"keyframes": [
                {"tMs": 0, "x": col / 3, "y": row / 3, "w": 1 / 3, "h": 1 / 3}
            ]},
            "fill": {"kind": "solid", "color": "#FFFFFF"},
        })  # fmt: skip

    # The closing view is held while its visible area steps down. Reuse adjacent footage
    # continuously by putting both growth and removal on the same video layer.
    close_track = night["tracks"]["clipProgress"]
    # Decreasing progress retains the first cells from the reveal order.
    night["endMs"] = at(239)
    night["slot"]["signature"]["minContinuousMs"] = at(239) - at(198)
    close_track.append({"tMs": at(231) - at(198), "v": 0.49, "ease": "hold"})
    close_track.append({"tMs": at(234) - at(198), "v": 0.10, "ease": "hold"})

    # The title (measured 2026-12-25 on the reference's ink boxes): a heavy, tightly set word
    # with three small italic serif words above it. All four blink in: on at frame 27, off at
    # 28, on at 29, off at 30, on from 31.
    blink = [{"tMs": at(f) - at(27), "v": v, "ease": "hold"}
             for f, v in ((27, 1), (28, 0), (29, 1), (30, 0), (31, 1))]  # fmt: skip
    small = {"fontFamily": "Times New Roman", "sizeRel": 0.0337, "weight": 700, "italic": True,
             "letterSpacing": -0.1, "color": "#FFFFFF", "align": "center"}  # fmt: skip
    words = [("title", "JAPAN", 0.502, 0.5194,
              {"fontFamily": "Arial Black", "sizeRel": 0.1043, "weight": 900, "scaleY": 1.2,
               "letterSpacing": -0.108, "color": "#C60000", "align": "center"}),
             ("title_the", "THE", 0.3927, 0.4549, small),
             ("title_art", "ART", 0.5, 0.4549, small),
             ("title_of", "OF", 0.6234, 0.4549, small)]  # fmt: skip
    for name, word, x, y, style in words:
        layers.append({
            "id": name, "type": "text", "startMs": at(27), "endMs": at(49), "zIndex": 5,
            "text": word, "editable": True, "position": {"x": x, "y": y},
            "style": dict(style), "tracks": {"opacity": [dict(k) for k in blink]},
        })  # fmt: skip
    layers.append(
        {
            "id": "grid_lines",
            "type": "shape",
            "startMs": at(8),
            "endMs": at(239),
            "zIndex": 9,
            "fill": {"kind": "grid", "color": "#2B2824", "cols": 3, "rows": 3, "width": 0.001},
        }
    )
    return {
        "schemaVersion": "1.1", "id": "travel_v9", "kind": "template",
        "meta": {"title": "City grid", "durationMs": at(241), "fps": FPS,
                 "width": 1440, "height": 1080, "styleFamily": "collage-montage"},
        "background": {"type": "solid", "color": "#000000"},
        "provenance": {"createdBy": "hand"},
        "assets": [], "layers": layers,
        "warnings": [
            {"code": "UNSUPPORTED_EFFECT", "layerId": "city_at_night",
             "message": "Closing tile order and the light intensity of flashes are approximate."},
        ],
        "music": {"assetId": None, "beatsMs": []},
    }  # fmt: skip


if __name__ == "__main__":
    doc = template()
    apply_same_clip(doc, "travel_v9")
    validate_project(doc)
    output = Path(__file__).parents[1] / "travel_v9.json"
    output.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
