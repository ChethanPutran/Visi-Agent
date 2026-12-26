"""A gap in a video's sound is kept as silence, so that times in the sound are times in the video."""
import asyncio
import subprocess
from pathlib import Path

from src.services.video_processing.app.processors import versions
from src.services.video_processing.app.processors.video_pipeline import VideoPipeline


def gapped(path: Path) -> str:
    """Six seconds of picture; the sound of the middle two is missing, not silent."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=duration=6:size=64x64:rate=5",
                    "-f", "lavfi", "-i", "sine=duration=6", "-af", "aselect='not(between(t,2,4))'",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)], check=True)
    return str(path)


def seconds(path: str) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                                check=True, capture_output=True, text=True).stdout)


def test_the_extracted_sound_is_as_long_as_the_video(tmp_path: Path) -> None:
    clip = gapped(tmp_path / "gaps.mp4")

    whole = asyncio.run(VideoPipeline(None).extract_audio(clip))
    part = versions.cut(clip, 0, 6, str(tmp_path))

    assert abs(seconds(whole) - 6) < 0.3 and abs(seconds(part) - 6) < 0.3
    Path(whole).unlink()
