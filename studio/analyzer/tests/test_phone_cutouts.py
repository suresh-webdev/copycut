import numpy as np

from copycut_analyzer import phone_cutouts as pc


def test_loop_gives_each_frame_the_prompted_frame_and_the_frames_before_it() -> None:
    calls: list[tuple[list[float], list[int], list[float]]] = []

    def out(t: float) -> list[np.ndarray]:
        return [np.full((2, 2), t), np.full(4, t), np.full((3, 2), t), np.ones(1)]

    def enc(pixels: np.ndarray) -> list[np.ndarray]:
        return [pixels, pixels, pixels]

    def first(f0: np.ndarray, f1: np.ndarray, f2: np.ndarray, box: np.ndarray) -> list[np.ndarray]:
        assert box.tolist() == [1, 2, 3, 4]
        return out(float(f0[0]))

    def track(f0: np.ndarray, f1: np.ndarray, f2: np.ndarray, memories: np.ndarray,
              slots: np.ndarray, pointers: np.ndarray) -> list[np.ndarray]:  # fmt: skip
        calls.append((memories[:, 0, 0].tolist(), slots.tolist(), pointers[:, 0].tolist()))
        return out(float(f0[0]))

    masks = pc.loop(enc, first, track, np.arange(20.0), np.array([1, 2, 3, 4]))

    assert masks[:, 0, 0].tolist() == list(range(20))
    # frame 1 has only the prompted frame to go by
    assert calls[0] == ([0], [pc.PROMPT_SLOT], [0])
    # frame 3: the prompted frame, then frames 1 and 2 with the nearer frame in the lower slot
    assert calls[2] == ([0, 1, 2], [pc.PROMPT_SLOT, 1, 0], [0, 2, 1])
    # frame 19: six frames of memory (13-18), fifteen of pointers (18 back to 4)
    assert calls[18][0] == [0, 13, 14, 15, 16, 17, 18]
    assert calls[18][1] == [pc.PROMPT_SLOT, 5, 4, 3, 2, 1, 0]
    assert calls[18][2] == [0, *range(18, 3, -1)]


def test_two_empty_mattes_agree() -> None:
    empty, full = np.zeros((2, 2), bool), np.ones((2, 2), bool)
    half = np.array([[True, True], [False, False]])
    assert pc.agreement(empty, empty) == 1.0
    assert pc.agreement(empty, full) == 0.0
    assert pc.agreement(half, full) == 0.5
