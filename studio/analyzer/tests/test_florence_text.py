from copycut_analyzer import florence_text as ft

BOX = (300, 450, 1080, 600)  # 150 px tall in a 1078 px frame: big overlay text


def test_one_word_read_in_consecutive_samples_is_one_text_with_its_best_reading() -> None:
    samples = [
        (0, [("ACADENT", BOX)]),
        (12, [("ACCIDENT", (305, 452, 1078, 602))]),
        (24, []),  # gone
    ]
    [seen] = ft.link(samples, 4, 1078, 0.08)
    assert (seen.words, seen.first, seen.last, seen.count) == ("ACCIDENT", 0, 12, 2)


def test_scene_text_and_misreadings_are_dropped() -> None:
    small = (100, 900, 260, 930)  # a sign: small, read once, elsewhere next time
    samples = [
        (0, [("CALIFORNIA", small), ("禮类籺籍", BOX)]),
        (12, [("CALIFORNIA", (600, 700, 760, 730)), ("O", (892, 300, 905, 340))]),
        (24, [("O", (892, 300, 905, 340))]),
    ]
    assert ft.link(samples, 4, 1078, 0.08) == []


def test_a_big_word_on_screen_for_one_sample_is_kept() -> None:
    [seen] = ft.link([(0, [("HEAVEN", BOX)]), (12, [])], 4, 1078, 0.08)
    assert seen.words == "HEAVEN"


def test_text_invented_on_a_dark_frame_is_dropped() -> None:
    # Himachal: "WWW.BLOGSPOT.COM" in a box as tall as the frame, read on dark frames
    tall = (100, 0, 300, 1280)
    samples = [(0, [("WWW.BLOGSPOT.COM", tall)]), (12, [("WWW.BLOGSPOT.COM", tall)])]
    assert ft.link(samples, 4, 1280, 0.08) == []


def test_wide_repeated_word_can_be_a_display_title() -> None:
    tall = (20, 20, 980, 470)
    samples = [(1, [("JAPAN", tall)]), (7, [("JAPAN", tall)])]
    assert ft.link(samples[:1], 4, 1000, 0.08, 1000) == []
    [seen] = ft.link(samples, 4, 1000, 0.08, 1000)
    assert seen.words == "JAPAN" and seen.count == 2
    assert ft.link(samples, 4, 1000, 0.08, 1600) == []  # too narrow for a display title


def test_small_steady_vending_machine_labels_stay_in_the_footage() -> None:
    button = (850, 470, 905, 493)
    readings = [(0, [("COLD", button)]), (12, [("COLD", button)]), (24, [("COLD", button)])]
    assert ft.link(readings, 4, 718, 0.08) == []
