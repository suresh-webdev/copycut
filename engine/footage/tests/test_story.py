from typing import Any

from copycut_footage.story import reference_cuts


def layer(
    name: str, start: int, end: int, x: float = 0, w: float = 1, **extra: Any
) -> dict[str, Any]:
    return {
        "startMs": start,
        "endMs": end,
        "geometry": {"keyframes": [{"x": x, "y": 0, "w": w, "h": 1}]},
        "slot": {"slotId": name},
        **extra,
    }


def test_outgoing_shot_can_play_under_an_incoming_reveal() -> None:
    outgoing = layer("outgoing", 0, 1200)
    incoming = layer("incoming", 1000, 2700, zIndex=1, clip={"shape": "star"})
    fill = layer("fill", 900, 1000, zIndex=4, matte={"layerId": "title"})
    assert reference_cuts([outgoing, incoming], None) == {"incoming": ("outgoing", None)}
    assert reference_cuts([outgoing, fill, incoming], None)["incoming"] == ("outgoing", None)


def test_different_halves_do_not_create_a_story_edge() -> None:
    assert (
        reference_cuts([layer("left", 0, 600, 0, 0.5), layer("right", 600, 900, 0.5, 0.5)], None)
        == {}
    )


def test_section_view_uses_place_coverage_and_leaves_action_out() -> None:
    import torch

    from copycut_footage.story import section_views

    vista = layer("vista", 300, 800)
    vista["slot"]["signature"] = {"shotType": "wide", "subject": "scenery"}
    traveler = layer("traveler", 800, 1200)
    traveler["slot"]["signature"] = {"shotType": "medium", "subject": "person"}
    refs = {"vista_mid": torch.tensor([1.0, 0.0]), "traveler_mid": torch.tensor([0.0, 1.0])}
    result = section_views([vista, traveler], [0, 1600], refs)
    assert list(result) == [1]
    assert torch.equal(result[1], refs["vista_mid"])
