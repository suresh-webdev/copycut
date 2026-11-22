"""Group sampled footage by editorial role before matching the timeline."""

import re
from collections import Counter
from collections.abc import Iterable

from .describe import Description
from .fit import Labels, subjects_of

_ROLE_WORDS = {
    "place": (
        "mountain mountains hill hills coastline coast beach island horizon landscape forest "
        "jungle cave valley waterfall skyline temple tower building bridge village"
    ),
    "action": "swimming snorkeling diving dancing running surfing hiking cooking",
    "detail": "food fruit flowers flower craft fish coral lantern sculpture",
    "transit": (
        "dashboard windshield elevator escalator ticket airport parking hallway corridor "
        "steering vending"
    ),
    "texture": "water ripples waves sand underwater surface",
}
_ROLE_TOKENS = {role: frozenset(words.split()) for role, words in _ROLE_WORDS.items()}


def footage_bin(frame: Description, labels: Labels) -> str | None:
    words = set(
        re.findall(r"[a-z]+", " ".join([frame.caption, *(b.label for b in frame.boxes)]).lower())
    )
    # A destination sign can provide context. A ticket machine or elevator usually cannot.
    if words & _ROLE_TOKENS["transit"]:
        return "transit"
    if words & _ROLE_TOKENS["action"]:
        return "action"
    people = subjects_of(frame, "person", labels, labels.scenery_max_person)
    if people:
        return "people"
    for role in ("place", "detail", "texture"):
        if words & _ROLE_TOKENS[role]:
            return role
    return None


def window_bin(samples: Iterable[str | None]) -> str | None:
    counts = Counter(sample for sample in samples if sample is not None)
    return counts.most_common(1)[0][0] if counts else None


def preferred_bins(
    subject: str | None, size: str | None, role: str | None, panel: bool, pace: str
) -> frozenset[str]:
    if subject in ("person", "people") and (
        size in ("close", "extreme_close") or (size == "medium" and role in ("opener", "closer"))
    ):
        return frozenset({"people", "action"})
    if role in ("opener", "closer") or subject == "scenery" or size in ("wide", "extreme_wide"):
        return frozenset({"place", "action"} if pace == "flash" else {"place"})
    if subject in ("food", "object", "animal") or size == "detail":
        return frozenset({"detail", "action"})
    if subject in ("person", "people"):
        return frozenset({"people", "action", "place"} if panel else {"people", "action"})
    return frozenset({"place", "action", "detail"})
