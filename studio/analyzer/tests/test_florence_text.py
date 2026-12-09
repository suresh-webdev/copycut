import torch

from copycut_analyzer import florence_text as ft
from copycut_analyzer.motion import moves_with_footage

CFG = {"steady_reads": 3, "replace_inside": 0.8}
BOX = (300, 450, 1080, 600)  # 150 px tall in a 1078 px frame: big overlay text


def test_one_word_read_in_consecutive_samples_is_one_text_with_its_best_reading() -> None:
    samples = [
        (0, [("ACADENT", BOX)]),
        (12, [("ACCIDENT", (305, 452, 1078, 602))]),
        (24, []),  # gone
    ]
    [seen] = ft.link(samples, 4, 1078, 0.08, 0.15)
    assert (seen.words, seen.first, seen.last, seen.count) == ("ACCIDENT", 0, 12, 2)


def test_scene_text_and_misreadings_are_dropped() -> None:
    small = (100, 900, 260, 930)  # a sign: small, read once, elsewhere next time
    samples = [
        (0, [("CALIFORNIA", small), ("禮类籺籍", BOX)]),
        (12, [("CALIFORNIA", (600, 700, 760, 730)), ("O", (892, 300, 905, 340))]),
        (24, [("O", (892, 300, 905, 340))]),
    ]
    assert ft.link(samples, 4, 1078, 0.08, 0.15) == []


def test_a_big_word_on_screen_for_one_sample_is_kept() -> None:
    [seen] = ft.link([(0, [("HEAVEN", BOX)]), (12, [])], 4, 1078, 0.08, 0.15)
    assert seen.words == "HEAVEN"


def test_text_invented_on_a_dark_frame_is_dropped() -> None:
    # Himachal: "WWW.BLOGSPOT.COM" in a box as tall as the frame, read on dark frames
    tall = (100, 0, 300, 1280)
    samples = [(0, [("WWW.BLOGSPOT.COM", tall)]), (12, [("WWW.BLOGSPOT.COM", tall)])]
    assert ft.link(samples, 4, 1280, 0.08, 0.15) == []


def test_wide_repeated_word_can_be_a_display_title() -> None:
    tall = (20, 20, 980, 470)
    samples = [(1, [("JAPAN", tall)]), (7, [("JAPAN", tall)])]
    assert ft.link(samples[:1], 4, 1000, 0.08, 0.15, 1000) == []
    [seen] = ft.link(samples, 4, 1000, 0.08, 0.15, 1000)
    assert seen.words == "JAPAN" and seen.count == 2
    assert ft.link(samples, 4, 1000, 0.08, 0.15, 1600) == []  # too narrow for a display title


def test_small_steady_vending_machine_labels_stay_in_the_footage() -> None:
    button = (850, 470, 905, 493)
    readings = [(0, [("COLD", button)]), (12, [("COLD", button)]), (24, [("COLD", button)])]
    assert ft.link(readings, 4, 718, 0.08, 0.15) == []


def test_a_title_changing_font_every_few_frames_stays_one_text_with_its_usual_reading() -> None:
    # v16: the box grows and shrinks with each font; each reading overlaps the one before
    boxes = [(465, 321, 808, 404), (424, 298, 860, 410), (352, 307, 928, 411), (341, 292, 933, 408)]
    words = ["Konkan", "konkah", "KONKAN", "Konkan"]
    samples = [(6 * i, [(w, b)]) for i, (w, b) in enumerate(zip(words, boxes, strict=True))]
    [seen] = ft.link(samples, 4, 720, 0.08, 0.15)
    assert (seen.words, seen.first, seen.last, seen.count) == ("Konkan", 0, 18, 4)
    assert seen.box == (424, 307, 928, 410)  # each side's (upper) median


def test_many_letters_read_in_a_narrow_box_are_invented() -> None:
    narrow = (867, 444, 883, 599)  # test3: a 16 px sliver of a building
    samples = [(0, [("TELTELTELTIL", narrow)]), (6, [("TELTELTELTIL", narrow)])]
    assert ft.link(samples, 4, 720, 0.08, 0.15) == []


def test_text_colour_is_what_differs_from_around_the_box_not_the_brightest() -> None:
    crop = torch.full((40, 100, 3), 0, dtype=torch.uint8)
    crop[...] = torch.tensor([190, 210, 235], dtype=torch.uint8)  # bright sky
    crop[10:30, 10:90] = torch.tensor([200, 30, 30], dtype=torch.uint8)  # red letters
    assert ft.ink_colour(crop, 0.2) == (200, 30, 30)


def test_a_textured_title_becomes_black_letters_with_small_holes_closed() -> None:
    crop = torch.full((40, 100, 3), 220, dtype=torch.uint8)
    crop[10:30, 10:90] = torch.tensor([200, 30, 30], dtype=torch.uint8)
    crop[18:21, 40:43] = torch.tensor([250, 220, 40], dtype=torch.uint8)  # a star on the letter
    mask = ft.ink_mask(crop, (200, 30, 30), 90, 5)
    assert mask.shape == (40, 100, 3)
    assert int(mask[19, 41, 0]) == 0 and int(mask[15, 50, 0]) == 0  # star filled, letter black
    assert int(mask[2, 2, 0]) == 255  # background white


def test_a_steady_reading_replaces_a_pixel_layer_only_when_it_reads_otherwise_or_is_brief() -> None:
    seen = ft.Seen("Konkan", (424, 307, 860, 410), 162, 312, 19)
    inks = {"type": "text", "text": "INKS", "startMs": 5400, "endMs": 8367}
    brief = {"type": "text", "text": "Konkan", "startMs": 10300, "endMs": 10433}
    whole = {"type": "text", "text": "KONKAN", "startMs": 5400, "endMs": 10400}
    assert ft._replaces(seen, [inks, brief], (5400, 10500), CFG)
    assert not ft._replaces(seen, [whole], (5400, 10500), CFG)
    assert not ft._replaces(ft.Seen("Konkan", seen.box, 162, 168, 2), [inks], (5400, 5600), CFG)
    # Himachal: a scrambled start read steadily must not replace the whole measured title
    title = {"type": "text", "text": "HIMACHAL", "startMs": 3967, "endMs": 13400}
    assert not ft._replaces(ft.Seen("BVIVC2AN", seen.box, 119, 138, 4), [title], (3967, 4600), CFG)
    # v2: a sign in the footage over the first half of the subtitle
    subtitle = {"type": "text", "text": "Malaysia", "startMs": 267, "endMs": 1467}
    sign = ft.Seen("MUST REPORT TO RECEPTIONIST", seen.box, 8, 28, 4)
    assert not ft._replaces(sign, [subtitle], (267, 933), CFG)


def test_a_title_keeps_its_place_when_a_narrow_font_follows_a_wide_one() -> None:
    wide, narrow = (341, 292, 933, 408), (497, 325, 778, 392)  # v16 frames 240 and 252
    samples = [(240, [("Konkan", wide)]), (252, [("Konkan", narrow)])]
    [seen] = ft.link(samples, 4, 720, 0.08, 0.15)
    assert (seen.first, seen.last, seen.count) == (240, 252, 2)


def test_letter_masks_compare_by_overlap() -> None:
    a = torch.full((10, 10, 3), 255, dtype=torch.uint8)
    b = a.clone()
    a[2:8, 2:8] = 0
    b[2:8, 4:8] = 0
    assert ft.mask_iou(a, b) == 24 / 36
    assert ft.mask_iou(a, torch.full((10, 10, 3), 255, dtype=torch.uint8)) == 0.0


def test_a_pixel_text_florence_reads_as_other_big_words_is_dropped() -> None:
    # v5 at 60 fps: "fic." over the kinetic words "I THINK" / "I DIED" (0.117-0.817 s)
    fic = {"type": "text", "text": "fic.", "startMs": 117, "endMs": 817,
           "position": {"x": 0.4557, "y": 0.5087}}  # fmt: skip
    words = (332, 450, 1127, 603)
    samples = [(12, [("I THINK", (169, 446, 1374, 619))]), (24, [("IDIEI", words)]),
               (36, [("IDIEL", words)]), (48, [("-", (859, 522, 868, 538))])]  # fmt: skip
    assert ft.contradicted(fic, samples, (1916, 1078), 60, 0.08, 2)
    assert not ft.contradicted(fic, samples[:1] + samples[3:], (1916, 1078), 60, 0.08, 2)
    read_too = [*samples, (40, [("fic.", words)])]
    assert not ft.contradicted(fic, read_too, (1916, 1078), 60, 0.08, 2)


def _panning(n: int, still_box: bool) -> torch.Tensor:
    """A textured picture panning 4 px a frame; a 20 x 60 text box at (40, 30) either holds
    still (a title) or pans with it (a sign)."""
    g = torch.Generator().manual_seed(0)
    world = torch.nn.functional.avg_pool2d(torch.rand(1, 1, 80, 200, generator=g) * 255, 3, 1, 1)
    text = torch.rand(20, 60, generator=g) * 255
    frames = []
    for i in range(n):
        f = world[0, 0, :, 4 * i : 4 * i + 120].clone()
        if still_box:
            f[30:50, 40:100] = text
        frames.append(f)
    return torch.stack(frames)


def test_a_sign_moves_with_the_picture_a_title_holds_still() -> None:
    hole = (40, 30, 60, 20)
    assert moves_with_footage(_panning(8, still_box=False), hole, 3.0, 0.8)
    assert not moves_with_footage(_panning(8, still_box=True), hole, 3.0, 0.8)


def test_an_animated_title_moving_more_than_the_picture_is_not_a_sign() -> None:
    hole = (40, 30, 60, 20)
    frames = _panning(8, still_box=False)
    g = torch.Generator().manual_seed(1)
    for f in frames:
        f[30:50, 40:100] = torch.rand(20, 60, generator=g) * 255  # a title flickering in place
    assert not moves_with_footage(frames, hole, 3.0, 0.8)


def test_over_a_still_picture_a_text_is_left_undecided() -> None:
    still = _panning(1, still_box=False).expand(8, -1, -1).clone()
    assert not moves_with_footage(still, (40, 30, 60, 20), 3.0, 0.8)


def test_a_zooming_title_is_judged_at_its_smallest_and_largest_box() -> None:
    # v6: "ALIVE" grows from 214 to 283 px in a 720 px frame (median 32%, past the 30% cap)
    boxes = [(425, 241, 837, 455), (425, 239, 846, 466), (391, 219, 876, 483), (374, 210, 905, 493)]
    [seen] = ft.link([(6 * i, [("ALIVE", b)]) for i, b in enumerate(boxes)], 4, 720, 0.08, 0.15)
    assert seen.heights == (214, 283)
    # v28: a small title read many times, its largest box 52 px in a 1280 px frame
    small = [(177, 659, 548, 711), (204, 656, 522, 700), (204, 656, 522, 700)]
    [seen] = ft.link(
        [(6 * i, [("Through My Lens", b)]) for i, b in enumerate(small)], 4, 1280, 0.08, 0.15
    )
    assert seen.words == "Through My Lens"


def test_a_line_growing_word_by_word_keeps_its_earlier_reading_before_it() -> None:
    my = {"type": "text", "text": "my", "startMs": 1000, "endMs": 1333}
    assert ft._grows_into(my, "my Eyes off", 1300)
    assert not ft._grows_into(my, "Eyes off", 1300)  # not its words
    assert not ft._grows_into({**my, "startMs": 1400}, "my Eyes off", 1300)  # began later


def test_a_brief_reading_off_the_middle_is_a_sign_unless_its_line_grows() -> None:
    cfg = {"steady_reads": 3, "brief_off_centre": 0.15}
    cola = ft.Seen("CocaCola", (980, 340, 1180, 400), 100, 104, 1)  # v14, 960 px wide x 2
    assert ft.brief_sign(cola, [cola], 1400, cfg)
    centred = ft.Seen("ACCIDENT", (257, 440, 1664, 609), 60, 96, 2)
    assert not ft.brief_sign(centred, [centred], 1916, cfg)
    steady = ft.Seen("RIVA", (1011, 0, 1131, 59), 482, 606, 12)
    assert not ft.brief_sign(steady, [steady], 1276, cfg)
    my = ft.Seen("my", (389, 381, 495, 425), 30, 36, 2)
    line = ft.Seen("my Eyes off", (383, 325, 860, 435), 42, 144, 18)
    assert not ft.brief_sign(my, [my, line], 1276, cfg)
