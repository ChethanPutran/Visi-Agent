"""Frames are taken from each transcript segment at the asked spacing."""
import subprocess
from pathlib import Path

from src.services.video_processing.app.processors.vision.frame_analyzer import VideoProcessor


def test_frames_of_each_segment(tmp_path: Path) -> None:
    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=4:size=64x64:rate=5",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    segments = [{"start": 0, "end": 2, "text": "one"}, {"start": 2, "end": 4, "text": "two"}]

    taken = VideoProcessor(None).get_frames_for_segments(str(clip), segments, sample_rate=1.0)

    assert [part["text"] for part in taken] == ["one", "two"]
    assert [[f["timestamp"] for f in part["frame_batch"]] for part in taken] == [[0.0, 1.0], [2.0, 3.0]]
    assert all(f["base64"] for part in taken for f in part["frame_batch"])
