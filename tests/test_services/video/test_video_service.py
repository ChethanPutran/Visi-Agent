"""The pipeline turns a video's speech into a transcript, using a stand-in for Whisper."""
import asyncio
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.services.video_processing.app.processors.video_pipeline import VideoPipeline


def test_processing_a_video_without_a_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=64x64:rate=5",
                    "-f", "lavfi", "-i", "sine=duration=2", "-shortest", "-pix_fmt", "yuv420p", str(clip)], check=True)
    async def nothing_shown(*_: object) -> list:
        return []

    pipeline = VideoPipeline(SimpleNamespace(describe_frames=nothing_shown))
    heard = {"text": "hello", "segments": [{"start": 0, "end": 2, "text": "hello"}]}
    monkeypatch.setattr(pipeline.transcriber, "transcribe_audio", lambda path: heard, raising=False)

    async def summary(*_: object) -> str:
        return "A greeting."

    monkeypatch.setattr(pipeline, "generate_summary", summary)

    result = asyncio.run(pipeline.process(str(clip), "v"))

    assert result["success"] and result["transcript"] == heard and result["summary"] == "A greeting."
