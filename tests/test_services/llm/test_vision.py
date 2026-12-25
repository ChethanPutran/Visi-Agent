"""Frames are described only for videos set to Full, and the descriptions are searched only while they stay Full.

The video is made by ffmpeg, the model is a stand-in: nothing is sent anywhere.
"""
import asyncio
import json
import subprocess
from pathlib import Path

import pytest

from src.services.llm_service.app import llm_service
from src.services.llm_service.app.gate import NotAllowed, OutboundGate
from src.services.video_processing.app.processors.vision.scenes import scenes
from src.shared.config.settings import Settings
from src.shared.contracts.video_metadata import VideoPolicy
from src.shared.storage.providers.blobs.local_storage import LocalStorageProvider
from src.shared.storage.providers.vector.faiss_provider import FaissVectorProvider
from src.shared.storage.repository.catalogue import Catalogue
from src.shared.storage.repository.video_repository import VideoRepository
from tests.test_repo.test_evaluation import Words
from tests.test_services.llm.test_gate import Model
from tests.test_services.video.test_video_records import VIDEO_A, video

REPLY = json.dumps([{"frame": 1, "visual": "A green van", "on_screen_text": "NORTHWIND"},
                    {"frame": 2, "visual": "A price board", "on_screen_text": "Flat white 3.20"},
                    {"frame": 9, "visual": "not a frame that was sent"}])


@pytest.fixture(scope="module")
def clip(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Three seconds of red, then three of blue."""
    path = tmp_path_factory.mktemp("clip") / "clip.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=320x180:d=3", "-f", "lavfi", "-i",
                    "color=blue:s=320x180:d=3", "-filter_complex", "[0][1]concat=n=2:v=1", "-pix_fmt", "yuv420p",
                    str(path)], check=True)
    return str(path)


@pytest.fixture
def repo(tmp_path: Path) -> VideoRepository:
    catalogue = Catalogue(tmp_path / "catalogue.db")
    catalogue.save_metadata(video())
    return VideoRepository(LocalStorageProvider(str(tmp_path / "data")),
                           FaissVectorProvider(Words(), str(tmp_path / "vectors")), None, catalogue)


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list:
    calls: list = []

    class Seeing(Model):
        def _call(self, messages: list, *args: object, **kwargs: object) -> str:
            calls.append(messages[0].content)
            return REPLY

    monkeypatch.setattr(llm_service.settings, "VISION_MODEL", "airouter:google/some-model")
    monkeypatch.setattr(llm_service, "chat_model", lambda name, callbacks, **options: Seeing(responses=["x"], callbacks=callbacks))
    monkeypatch.setattr(llm_service.LLMService, "_instance", None)
    return calls


def service(repo: VideoRepository) -> llm_service.LLMService:
    return llm_service.LLMService(repo, mock=False, gate=OutboundGate(repo.catalogue, 10))


def test_one_frame_is_taken_for_each_scene(clip: str) -> None:
    found = scenes(clip)
    assert [(s.start, s.end) for s in found] == [(0.0, 3.0), (3.0, 6.0)]
    assert all(s.jpeg.startswith(b"\xff\xd8") for s in found)


@pytest.mark.parametrize("policy", [VideoPolicy.PRIVATE, VideoPolicy.TEXT])
def test_frames_are_not_sent_unless_the_video_is_full(
        repo: VideoRepository, sent: list, clip: str, policy: VideoPolicy) -> None:
    repo.catalogue.set_policy(VIDEO_A, policy)
    llm = service(repo)
    assert asyncio.run(llm.describe_frames(VIDEO_A, clip)) == [] and sent == []
    with llm.gate.sending(VIDEO_A, "video frames", full=True), pytest.raises(NotAllowed):
        llm.gate.record_call()


def test_descriptions_are_searched_only_while_the_video_is_full(
        repo: VideoRepository, sent: list, clip: str) -> None:
    repo.catalogue.set_policy(VIDEO_A, VideoPolicy.FULL)

    async def search() -> str:
        await repo.index_transcript(VIDEO_A, {"segments": [{"start": 0, "end": 3, "text": "good morning"}]})
        store = await repo.get_vector_store(VIDEO_A)
        return " ".join(m.page_content for m in store.similarity_search("how much is a flat white", k=10))

    async def run() -> None:
        described = await service(repo).describe_frames(VIDEO_A, clip)
        assert [(d["start"], d["description"]) for d in described] == [
            (0.0, "A green van On screen: NORTHWIND"), (3.0, "A price board On screen: Flat white 3.20")]
        assert sum(part.get("type") == "image_url" for part in sent[0]) == 2
        await repo.save_frames(VIDEO_A, described)
        assert "Flat white 3.20" in await search()
        assert await service(repo).describe_frames(VIDEO_A, clip) == described and len(sent) == 1  # not asked again

        repo.catalogue.set_policy(VIDEO_A, VideoPolicy.TEXT)
        await repo.drop_index(VIDEO_A)
        assert "Flat white" not in await search()

    asyncio.run(run())
    assert [entry[1] for entry in repo.catalogue.sent_log()] == ["video frames"]


def test_frames_are_not_read_unless_a_model_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VISION_MODEL", raising=False)
    assert Settings(_env_file=None).VISION_MODEL == ""
