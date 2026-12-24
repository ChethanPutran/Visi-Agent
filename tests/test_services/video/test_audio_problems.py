"""A video without sound or speech can be processed, and a missing file is reported plainly.

Uses the real audio extraction on tiny generated videos. Whisper and Gemini are stand-ins.
"""
import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest

from src.services.video_processing.app.processors.video_pipeline import VideoPipeline
from tests.test_services.video.test_saved_jobs import unexpected
from tests.test_services.video.test_video_records import VIDEO_A

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")


def pipeline(transcribe=unexpected, summarise=None) -> VideoPipeline:
    """The real pipeline without loading any model."""
    made = VideoPipeline.__new__(VideoPipeline)

    async def never(*_: object) -> str:
        unexpected()

    async def no_frames(*_: object) -> None:
        return None

    made.transcriber = type("T", (), {"transcribe_audio": staticmethod(transcribe)})()
    made.video_processor = type("V", (), {"process_video": staticmethod(no_frames)})()
    made.generate_summary = summarise or never
    return made


def make(path: Path, *sound: str) -> str:
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=5:duration=2", *sound,
                    "-c:v", "libx264", "-shortest", str(path)], check=True)
    return str(path)


def test_video_without_sound_is_processed_without_whisper_or_gemini(tmp_path: Path) -> None:
    video = make(tmp_path / "mute.mp4")
    result = asyncio.run(pipeline().process(video, VIDEO_A))
    assert result["transcript"] == {"text": "", "segments": []}
    assert "no speech" in result["summary"]


def test_video_with_sound_but_no_speech_is_not_sent_to_gemini(tmp_path: Path) -> None:
    video = make(tmp_path / "tone.mp4", "-f", "lavfi", "-i", "sine=duration=2")
    result = asyncio.run(pipeline(lambda _: {"text": " ", "segments": []}).process(video, VIDEO_A))
    assert "no speech" in result["summary"]


def test_missing_file_says_what_to_do(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="upload it again"):
        asyncio.run(pipeline().process(str(tmp_path / "gone.mp4"), VIDEO_A))


def test_broken_file_gives_a_short_error(tmp_path: Path) -> None:
    (tmp_path / "bad.mp4").write_bytes(b"not a video")
    with pytest.raises(RuntimeError) as error:
        asyncio.run(pipeline().process(str(tmp_path / "bad.mp4"), VIDEO_A))
    assert "Could not read" in str(error.value)
    assert len(str(error.value)) < 300
