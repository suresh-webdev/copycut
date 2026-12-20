"""Experimental, read-only quality measurements for solid silhouette mattes."""

from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class SilhouetteQuality:
    upper_gap_share: float
    fragment_share: float
    local_gap_share: float

    def flagged(
        self, *, upper_gap_limit: float, fragment_limit: float, local_gap_limit: float | None = None
    ) -> bool:
        """An explicit evaluation rule, not a renderer or matcher default."""
        return (
            self.upper_gap_share > upper_gap_limit
            or self.fragment_share > fragment_limit
            or (local_gap_limit is not None and self.local_gap_share > local_gap_limit)
        )


def _windows(line: bytes, radius: int, minimum: int) -> bytes:
    """Threshold the centered moving sum with implicit zero padding."""
    width = len(line)
    running = sum(line[:radius])
    out = bytearray(width)
    for i in range(width):
        if i + radius < width:
            running += line[i + radius]
        if i - radius - 1 >= 0:
            running -= line[i - radius - 1]
        out[i] = running >= minimum
    return bytes(out)


def _square(rows: list[bytes], radius: int, minimum: int) -> list[bytes]:
    horizontal = [_windows(row, radius, minimum) for row in rows]
    columns = [_windows(bytes(col), radius, minimum) for col in zip(*horizontal, strict=True)]
    return [bytes(row) for row in zip(*columns, strict=True)]


def _largest_component(rows: list[bytes]) -> int:
    # Padded border keeps 8-connected steps from wrapping into another row.
    stride = len(rows[0]) + 2
    data = bytearray(bytes(stride) + b"".join(b"\0" + row + b"\0" for row in rows) + bytes(stride))
    neighbors = (-stride - 1, -stride, -stride + 1, -1, 1, stride - 1, stride, stride + 1)
    largest = 0
    for seed in range(len(data)):
        if not data[seed]:
            continue
        data[seed] = 0
        todo = deque([seed])
        size = 0
        while todo:
            pos = todo.pop()
            size += 1
            for offset in neighbors:
                nxt = pos + offset
                if data[nxt]:
                    data[nxt] = 0
                    todo.append(nxt)
        largest = max(largest, size)
    return largest


def _local_gap(rows: list[bytes], closed: list[bytes]) -> float:
    """Find a dense patch with small breaks without penalizing wide open space."""
    height, width = len(rows), len(rows[0])
    side = max(4, round(height * 0.30))
    stride = max(1, side // 3)
    minimum = 0.55 * side * side
    maximum = 0.0
    for y in range(0, height, stride):
        for x in range(0, width, stride):
            patch = [row[x : x + side] for row in closed[y : y + side]]
            occupied = sum(map(sum, patch))
            if occupied < minimum:
                continue
            missing = sum(
                candidate and not original
                for patch_row, row in zip(patch, rows[y : y + side], strict=True)
                for candidate, original in zip(patch_row, row[x : x + side], strict=True)
            )
            maximum = max(maximum, missing / occupied)
    return maximum


def measure_silhouette(alpha: bytes, width: int, height: int) -> SilhouetteQuality:
    """Measure an aspect-preserving, normalized 8-bit alpha frame; never edit its pixels."""
    if width < 1 or height < 1 or width * height != len(alpha):
        raise ValueError("alpha dimensions do not match the frame")
    binary = [bytes(p >= 128 for p in alpha[i : i + width]) for i in range(0, len(alpha), width)]
    occupied = [i for i, row in enumerate(binary) if any(row)]
    if not occupied:
        raise ValueError("empty silhouette")
    trimmed = binary[occupied[0] : occupied[-1] + 1]
    columns = [i for i, col in enumerate(zip(*trimmed, strict=True)) if any(col)]
    rows = [row[columns[0] : columns[-1] + 1] for row in trimmed]
    area = sum(map(sum, rows))
    radius = max(1, round(len(rows) * 0.03))
    pad = bytes(radius + 2)
    padded = [pad + row + pad for row in rows]
    blank = bytes(len(padded[0]))
    padded = [blank] * len(pad) + padded + [blank] * len(pad)
    closed = _square(_square(padded, radius, 1), radius, 2 * radius + 1)
    aligned = [row[len(pad) : len(pad) + len(rows[0])] for row in closed[len(pad) : -len(pad)]]
    upper = round(0.4 * len(rows))
    missing = sum(
        filled and not original
        for after, before in zip(aligned[:upper], rows[:upper], strict=True)
        for filled, original in zip(after, before, strict=True)
    )
    return SilhouetteQuality(
        missing / area, (area - _largest_component(rows)) / area, _local_gap(rows, aligned)
    )
