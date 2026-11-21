import shutil
import subprocess
from pathlib import Path

import pytest

from copycut_eval.export_scan import compare_reference, events, scan


def test_scan_parser_keeps_a_freeze_through_end_of_file() -> None:
    log = """black_start:1 black_end:1.2 black_duration:0.2
lavfi.freezedetect.freeze_start: 2
lavfi.freezedetect.freeze_end: 2.8
lavfi.freezedetect.freeze_start: 4
"""
    assert events(log, 5) == [("black", 1, 1.2), ("freeze", 2, 2.8), ("freeze", 4, 5)]


def test_reference_comparison_counts_only_matching_event_types() -> None:
    black = {"kind": "black", "start_ms": 1000, "end_ms": 1200}
    freeze = {"kind": "freeze", "start_ms": 1000, "end_ms": 1200}
    compare_reference(
        {"findings": [black, freeze]},
        {
            "path": "reference.mp4",
            "findings": [{"kind": "black", "start_ms": 950, "end_ms": 1050}],
        },
    )
    assert black["reference_overlap_ms"] == 50
    assert freeze["reference_overlap_ms"] == 0


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg")
def test_scan_distinguishes_a_gap_from_an_empty_slot(tmp_path: Path) -> None:
    video = tmp_path / "control.mp4"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
            "color=red:s=64x64:r=10:d=1", "-f", "lavfi", "-i",
            "color=black:s=64x64:r=10:d=0.3", "-f", "lavfi", "-i",
            "testsrc2=s=64x64:r=10:d=1", "-filter_complex", "concat=n=3:v=1:a=0",
            "-c:v", "mpeg4", str(video),
        ],
        check=True,
        timeout=30,
    )  # fmt: skip
    project = {
        "layers": [
            {
                "id": "empty",
                "type": "video_region",
                "startMs": 0,
                "endMs": 1000,
                "slot": {"source": None},
            }
        ]
    }
    report = scan(video, project)
    assert "error" not in report
    assert report["audio"] is None
    assert [(item["kind"], item["status"]) for item in report["findings"]] == [
        ("freeze", "possible_placeholder"),
        ("black", "timeline_gap"),
    ]
    project["layers"][0]["slot"] = {"source": {"assetId": "hold"}}
    assert scan(video, project)["findings"][0]["status"] == "review"

    broken = tmp_path / "corrupt.mp4"
    broken.write_bytes(b"invalid video")
    assert "error" in scan(broken, project)
