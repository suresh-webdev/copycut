"""Cases for the phone's editor operations, worked by the Python the phone must agree with.

    .venv/bin/python apps/android/tools/operations_fixture.py

writes `app/src/test/resources/operations.json`: one small project (no media, made up here) and,
for each operation, the project `copycut_schema.operations.apply_operation` returns or the code
it refuses with. `OperationsTest.kt` runs the Kotlin on the same cases. Run it again after
changing an operation in `operations.py`.
"""

import json
from pathlib import Path
from typing import Any

from copycut_schema.operations import OperationError, apply_operation
from copycut_schema.validate import ProjectValidationError, validate_project

OUT = Path(__file__).parent.parent / "app/src/test/resources/operations.json"


def _clip(name: str, start: int, end: int, asset: str, in_ms: int, **more: Any) -> dict[str, Any]:
    box = {"keyframes": [{"tMs": 0, "x": 0, "y": 0, "w": 1, "h": 1}], "fit": "cover"}
    source = {"assetId": asset, "inMs": in_ms, "outMs": in_ms + end - start}
    slot = {"slotId": name, "source": source}
    layer = {"id": name, "type": "video_region", "startMs": start, "endMs": end, "zIndex": 0}
    return layer | {"geometry": box, "slot": slot, "effects": []} | more


def _text(name: str, color: str) -> dict[str, Any]:
    style = {"fontFamily": "Inter", "weight": 700, "sizeRel": 0.06, "color": color}
    layer = {"id": name, "type": "text", "startMs": 0, "endMs": 2000, "zIndex": 5, "text": "GOA"}
    return layer | {"position": {"x": 0.5, "y": 0.4}, "style": style}


def project() -> dict[str, Any]:
    video = {"kind": "video", "width": 3840, "height": 2160, "fps": 30}
    faded = {"presets": [{"name": "fade_in", "fromMs": 0, "toMs": 300}]}
    faded["tracks"] = {"opacity": [{"tMs": 0, "v": 0.0}, {"tMs": 300, "v": 1.0}]}
    moved = {"tracks": {"opacity": [{"tMs": 0, "v": 0.5}, {"tMs": 500, "v": 1.0}]}}
    return {
        "schemaVersion": "1.1", "id": "proj_fixture", "kind": "project",
        "meta": {"durationMs": 4000, "fps": 30, "width": 1080, "height": 1920},
        "background": {"type": "solid", "color": "#000000"},
        "music": {
            "assetId": None, "beatsMs": [0, 900, 2100, 3000],
            "sections": [{"name": "intro", "startMs": 0}, {"name": "main", "startMs": 1500}],
        },
        "assets": [
            {"id": "clip_1", "uri": "one", "durationMs": 10000, **video},
            {"id": "clip_2", "uri": "two", "durationMs": 1500, **video},
        ],
        "layers": [
            _clip("a", 0, 1000, "clip_1", 500),
            _clip("b", 1000, 2000, "clip_2", 200, **faded),
            _clip("c", 2000, 4000, "clip_1", 4000, **moved),
            _text("glow", "#FF0000"),
            _text("title", "#FFFFFF"),
        ],
        "provenance": {"createdBy": "hand"},
        "warnings": [{"code": "FOOTAGE_WEAK", "layerId": "a", "message": "soft"}],
    }  # fmt: skip


def _fade(layer: str, side: str, kind: str, ms: int = 300) -> dict[str, Any]:
    transition = {"type": kind, "durationMs": ms}
    return {"op": "set_transition", "layerId": layer, "side": side, "transition": transition}


OPS: list[list[dict[str, Any]]] = [
    [{"op": "edit_text", "layerId": "title", "text": "MANALI"}],
    [{"op": "edit_text", "layerId": "a", "text": "x"}],
    [{"op": "edit_text", "layerId": "title", "text": "x" * 501}],
    [{"op": "set_text_style", "layerId": "title", "style": {"sizeRel": 0.08, "color": "#00FF00"}}],
    [{"op": "set_text_style", "layerId": "title", "style": {"shadow": 1}}],
    [{"op": "set_crop", "layerId": "a", "crop": {"x": 0.1, "y": 0.2, "w": 0.5, "h": 0.5}}],
    [{"op": "set_crop", "layerId": "a", "crop": {"x": 0.6, "y": 0.2, "w": 0.5, "h": 0.5}}],
    [{"op": "set_crop", "layerId": "a", "crop": {"x": 0, "y": 0, "w": 0.5, "h": 0.5}},
     {"op": "set_crop", "layerId": "a", "crop": None}],
    [{"op": "swap_source", "layerId": "a", "assetId": "clip_2", "inMs": 200}],
    [{"op": "swap_source", "layerId": "a", "assetId": "clip_2", "inMs": 900}],
    [{"op": "swap_source", "layerId": "a", "assetId": "nope", "inMs": 0}],
    [{"op": "slide_interval", "layerId": "a", "deltaMs": 400}],
    [{"op": "slide_interval", "layerId": "a", "deltaMs": -600}],
    [{"op": "slide_interval", "layerId": "b", "deltaMs": 600}],
    [_fade("a", "in", "fade")],
    [_fade("a", "out", "fade", 200)],
    [_fade("a", "in", "fade", 400), _fade("a", "out", "dip_to_black", 400)],
    [_fade("a", "in", "fade", 600), _fade("a", "out", "fade", 600)],
    [_fade("a", "in", "fade", 5000)],
    [_fade("b", "in", "cut")],
    [_fade("b", "out", "fade")],
    [{"op": "remove_slot", "layerId": "a"}],
    [{"op": "reorder_slots", "layerIds": ["c", "a"]}],
    [{"op": "reorder_slots", "layerIds": ["b", "c"]}],
    [{"op": "reorder_slots", "layerIds": ["a"]}],
    [{"op": "add_clip", "assetId": "clip_1", "inMs": 100, "outMs": 1150}],
    [{"op": "add_clip", "assetId": "clip_1", "inMs": 100, "outMs": 110}],
    [{"op": "set_color_strength", "layerId": "a", "strength": 0.6}],
    [{"op": "set_color_strength", "layerId": "all", "strength": 0.4},
     {"op": "set_color_strength", "layerId": "b", "strength": 0}],
    [{"op": "set_color_strength", "layerId": "a", "strength": 1.5}],
    [{"op": "snap_to_beat", "layerId": "a"}],
    [{"op": "snap_to_beat", "layerId": "b"}],
    [_fade("a", "out", "fade", 200), {"op": "snap_to_beat", "layerId": "a"}],
    [{"op": "snap_to_beat", "layerId": "a"}, {"op": "snap_to_beat", "layerId": "a"}],
    [{"op": "snap_to_beat", "layerId": "c"}],
    [{"op": "use_template_section", "section": "intro"}],
    [{"op": "use_template_section", "section": "main"}],
    [_fade("b", "out", "fade", 300), {"op": "use_template_section", "section": "intro"}],
    [_fade("b", "out", "fade", 300), {"op": "use_template_section", "section": "main"}],
    [{"op": "use_template_section", "section": "nope"}],
    [{"op": "set_music", "assetId": None}],
    [{"op": "set_music"}],
    [{"op": "nothing"}],
]  # fmt: skip


def main() -> None:
    start = project()
    validate_project(start)
    cases = []
    for ops in OPS:
        case: dict[str, Any] = {"ops": ops}
        try:
            doc = start
            for op in ops:
                doc = apply_operation(doc, op)
            case["result"] = doc
        except OperationError as e:
            case["error"] = e.code
        except ProjectValidationError as e:
            case["error"] = "INVALID:" + ",".join(sorted({i.code for i in e.issues}))
        cases.append(case)
    OUT.write_text(json.dumps({"project": start, "cases": cases}, indent=1) + "\n")
    for case in cases:
        print(case["ops"][-1]["op"], case.get("error", "ok"))


if __name__ == "__main__":
    main()
