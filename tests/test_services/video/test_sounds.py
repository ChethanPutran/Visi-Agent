"""Sounds other than speech are named, saved with the video, searched beside the speech and deleted with it."""
import asyncio
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.shared.contracts.video_metadata import VideoPolicy
from src.services.llm_service.app.agent.tools.video_search import VideoSearchTool
from src.services.video_processing.app.processors.audio import sounds
from src.services.video_processing.app.processors.video_pipeline import VideoPipeline
from src.shared.config.settings import settings
from src.shared.storage.providers.vector.faiss_provider import FaissVectorProvider
from tests.test_services.llm.test_multi_video import Words
from tests.test_services.video.test_duplicates import server, upload


def clip(path: Path, seconds: int, sound: bool = True) -> Path:
    audio = ["-f", "lavfi", "-i", f"sine=duration={seconds}"] if sound else []
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc=duration={seconds}:size=64x64:rate=2",
                    *audio, "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def test_speech_is_left_out_and_like_stretches_are_joined(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    windows = iter([{"Music": 0.9, "Speech": 0.8, "Applause": 0.1}, {"Music": 0.5}, {"Speech": 0.9}, {"Siren": 0.4}])
    monkeypatch.setattr(sounds, "_classify", lambda window: next(windows))

    assert sounds.heard(str(clip(tmp_path / "a.mp4", 34))) == [
        {"start": 0, "end": 20, "sounds": ["Music"]}, {"start": 30, "end": 34, "sounds": ["Siren"]}]


def test_a_video_without_sound_is_not_listened_to(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sounds, "heard", lambda path: pytest.fail("nothing to hear"))
    assert asyncio.run(VideoPipeline(None).listen(str(clip(tmp_path / "a.mp4", 1, sound=False)))) == []


def test_processing_names_the_sounds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "SOUND_ENABLED", True)
    music = [{"start": 0, "end": 1, "sounds": ["Music"]}]
    monkeypatch.setattr(sounds, "heard", lambda path: music)

    result = asyncio.run(VideoPipeline(None).process(
        str(clip(tmp_path / "a.mp4", 1)), "id", enable_vision_analysis=False, transcript={"segments": []}))

    assert result["sounds"] == music


def test_sounds_are_saved_searched_and_deleted(tmp_path: Path) -> None:
    service = server(tmp_path)
    repo = service.repository
    repo.vector_store = FaissVectorProvider(Words(), str(tmp_path / "vectors"))
    speech = [{"start": n * 5, "end": n * 5 + 5, "text": f"we talk about the music number {n}"} for n in range(8)]

    async def run() -> tuple:
        video_id = (await service.upload_video(upload("a.mp4", b"content"))).metadata.id
        await repo.save_sounds(video_id, [{"start": 40, "end": 50, "sounds": ["Applause"]}])
        await repo.index_transcript(video_id, {"segments": speech})
        found = VideoSearchTool(await repo.get_vector_store(video_id)).excerpts("is there music")
        await repo.delete_video_data(video_id)
        return found, await repo.get_sounds(video_id)

    found, after = asyncio.run(run())
    assert [e["text"] for e in found if "(heard)" in e["text"]] == ["(heard) Applause"]
    assert after == []


def test_a_video_with_only_sounds_can_be_searched(tmp_path: Path) -> None:
    service = server(tmp_path)
    repo = service.repository
    repo.vector_store = FaissVectorProvider(Words(), str(tmp_path / "vectors"))

    async def run() -> list:
        video_id = (await service.upload_video(upload("a.mp4", b"content"))).metadata.id
        await repo.save_sounds(video_id, [{"start": 0, "end": 10, "sounds": ["Siren"]}])
        assert await repo.has_observations(video_id)
        await repo.index_transcript(video_id, {"segments": []})
        return VideoSearchTool(await repo.get_vector_store(video_id)).excerpts("what is heard")

    assert [(e["start"], e["end"], e["text"]) for e in asyncio.run(run())] == [(0, 10, "(heard) Siren")]


def test_what_was_shown_is_not_crowded_out_by_speech() -> None:
    from types import SimpleNamespace

    class Ranked:
        """Speech matches better than the one frame description."""

        def similarity_search(self, query: str, k: int) -> list:
            speech = [SimpleNamespace(metadata={"type": "transcript", "lines": [[n, n, n + 1, "menus"]]})
                      for n in (0, 10, 20, 30)]
            seen = SimpleNamespace(metadata={"type": "visual", "lines": [[1000, 67, 71, "(seen) Menus: Sam"]]})
            return speech + [seen]

    found = VideoSearchTool(Ranked()).excerpts("who is in charge of the menus")

    assert [e["text"] for e in found] == ["menus", "menus", "menus", "(seen) Menus: Sam"]


def test_text_on_screen_is_searched_on_its_own_and_sent_once(tmp_path: Path) -> None:
    service = server(tmp_path)
    repo = service.repository
    repo.vector_store = FaissVectorProvider(Words(), str(tmp_path / "vectors"))
    board = {"start": 67, "end": 71, "description": "A white sign with a grey border on a beige background",
             "on_screen_text": "Menus Sam"}

    async def run() -> tuple:
        video_id = (await service.upload_video(upload("a.mp4", b"content"))).metadata.id
        repo.catalogue.set_policy(video_id, VideoPolicy.FULL)
        await repo.save_frames(video_id, [board])
        await repo.index_transcript(video_id, {"segments": []})
        store = await repo.get_vector_store(video_id)
        return store.similarity_search("anything", k=10), VideoSearchTool(store).excerpts("menus")

    indexed, found = asyncio.run(run())

    assert sorted(d.page_content for d in indexed) == ["A white sign with a grey border on a beige background",
                                                       "Menus Sam"]
    assert [e["text"] for e in found] == ["(seen) A white sign with a grey border on a beige background"]
