"""Replacing a video keeps its ID, redoes only what changed and keeps the version before."""
import asyncio
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from src.services.video_ingestion.app.handlers.video_service import SameVideo, VideoBusy
from src.services.video_processing.app.processors.video_pipeline import VideoPipeline
from src.shared.contracts.chunks import Track
from tests.test_services.video.test_duplicates import server, upload

RATE = 8000


def part(seed: int, seconds: int = 8) -> np.ndarray:
    """Sound unlike any other part, ending in a pause where the chunker can cut."""
    random = np.random.default_rng(seed)
    levels = np.repeat(random.uniform(2000, 12000, seconds * 4), RATE // 4)
    pitches = np.repeat(random.uniform(150, 2500, seconds * 4), RATE // 4)
    sound = levels * np.sin(2 * np.pi * np.cumsum(pitches) / RATE)
    return np.concatenate([sound, np.zeros(RATE)]).astype(np.int16)


def clip(folder: Path, name: str, *seeds: int) -> Path:
    sound = np.concatenate([part(seed) for seed in seeds])
    raw, path = folder / f"{name}.raw", folder / f"{name}.mp4"
    raw.write_bytes(sound.tobytes())
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", str(raw),
                    "-f", "lavfi", "-i", f"color=size=64x64:rate=2:duration={len(sound) / RATE}",
                    "-shortest", "-c:a", "aac", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


class Heard:
    """Stands in for Whisper: notes how much sound it was given, and says one line in the middle of it."""

    def __init__(self) -> None:
        self.seconds: list = []

    def transcribe_audio(self, path: str) -> dict:
        probed = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path],
                                capture_output=True, check=True)
        length = float(json.loads(probed.stdout)["format"]["duration"])
        self.seconds.append(length)
        return {"segments": [{"start": length / 2 - 1, "end": length / 2 + 1, "text": "new words"}]}


def test_only_the_changed_part_is_transcribed(tmp_path: Path) -> None:
    from src.services.video_processing.app.processors.chunker import build_chunks

    old_clip, new_clip = clip(tmp_path, "old", 1, 2, 3), clip(tmp_path, "new", 1, 9, 2, 3)
    service = server(tmp_path / "store")
    service.chunker = build_chunks
    repo = service.repository
    repo.vector_store = None
    pipeline = service.pipeline = VideoPipeline(None)
    heard = pipeline.transcriber = Heard()
    lines = [{"start": at, "end": at + 2, "text": f"part {number}"} for number, at in enumerate((3, 12, 21), 1)]

    async def run() -> tuple:
        from unittest.mock import AsyncMock
        repo.vector_store = AsyncMock()
        video_id = (await service.upload_video(upload("talk.mp4", old_clip.read_bytes()))).metadata.id
        await repo.save_transcript(video_id, {"text": "", "segments": lines})
        replaced = await service.replace_video(video_id, upload("talk2.mp4", new_clip.read_bytes()))
        assert await repo.get_transcript(video_id) is None  # nothing from the old file stays current

        result = await pipeline.process(replaced.storage_path, video_id, enable_vision_analysis=False,
                                        **await service._previous_version(video_id))
        await repo.save_transcript(video_id, result["transcript"])
        assert await repo.get_changes(video_id) is None  # nothing to compare until processing has finished
        await repo.finish_version(video_id)
        found = await repo.get_changes(video_id)
        assert found["since_version"] == 1
        assert [(c["type"], c["after"]) for c in found["changes"] if c["track"] == "speech"] == [("added", "new words")]
        with pytest.raises(SameVideo):
            await service.replace_video(video_id, upload("again.mp4", new_clip.read_bytes()))
        files = sorted(p.name for p in (tmp_path / "store" / "versions" / video_id).iterdir())
        await repo.delete_video_data(video_id)
        return video_id, replaced, result, files

    video_id, replaced, result, files = asyncio.run(run())

    assert (replaced.id, replaced.filename) == (video_id, "talk2.mp4")
    said = [(s["text"], round(s["start"])) for s in result["transcript"]["segments"]]
    # The three old lines, the later two moved by the nine seconds inserted, and the new one between them
    assert [text for text, _ in said] == ["part 1", "new words", "part 2", "part 3"]
    assert [start for _, start in said][2:] == [21, 30]
    assert len(heard.seconds) == 1 and heard.seconds[0] < 20  # of 36 seconds
    assert files == ["1.json", "1.mp4"]
    assert not list((tmp_path / "store" / "versions").rglob("*.*"))  # deleted with the video
    assert not list((tmp_path / "store" / "videos").iterdir())


def test_only_scenes_in_changed_parts_are_described(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from src.services.llm_service.app import llm_service

    scene = lambda at: SimpleNamespace(start=at, end=at + 5, jpeg=b"")
    monkeypatch.setattr(llm_service, "scenes", lambda path: [scene(0), scene(10), scene(20)])
    monkeypatch.setattr(llm_service, "chat_model", lambda *args, **kwargs: None)
    sent: list = []

    async def describe(model: object, video_id: str, batch: list) -> list:
        sent.extend(batch)
        return [{"start": s.start, "end": s.end, "description": "new"} for s in batch]

    async def nothing_saved(video_id: str) -> None:
        return None

    llm = object.__new__(llm_service.LLMService)
    llm.reads_frames = lambda video_id: True
    llm.video_repo = SimpleNamespace(get_frames_data=nothing_saved)
    llm.gate = SimpleNamespace(handler=None)
    llm._describe_batch = describe

    kept = [{"start": 0, "end": 5, "description": "old"}]
    found = asyncio.run(llm.describe_frames("id", "path", kept, [(8, 15)]))

    assert [s.start for s in sent] == [10]
    assert [(entry["start"], entry["description"]) for entry in found] == [(0, "old"), (10, "new")]


def test_a_video_being_processed_cannot_be_replaced(tmp_path: Path) -> None:
    service = server(tmp_path)

    async def run() -> None:
        video_id = (await service.upload_video(upload("a.mp4", b"one"))).metadata.id
        await service.add_video_to_queue(video_id)
        with pytest.raises(VideoBusy):
            await service.replace_video(video_id, upload("b.mp4", b"two"))
        assert await service.replace_video("00000000-0000-0000-0000-000000000000", upload("b.mp4", b"two")) is None

    asyncio.run(run())


def test_a_file_that_is_not_a_video_changes_nothing(tmp_path: Path) -> None:
    from src.services.video_processing.app.processors.chunker import build_chunks

    service = server(tmp_path / "store")
    service.chunker = build_chunks

    async def run() -> None:
        video_id = (await service.upload_video(upload("a.mp4", clip(tmp_path, "a", 1).read_bytes()))).metadata.id
        with pytest.raises(RuntimeError):
            await service.replace_video(video_id, upload("b.mp4", b"not a video"))
        assert service.repository.catalogue.get_metadata(video_id).filename == "a.mp4"
        assert [p.name for p in (tmp_path / "store" / "videos").iterdir()] == [f"{video_id}.mp4"]

    asyncio.run(run())
