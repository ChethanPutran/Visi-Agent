"""What happens to a video's search index and summary once a run has saved its results."""
import asyncio
from pathlib import Path
from typing import Any

from src.services.video_ingestion.app.handlers.video_service import VideoService
from src.shared.contracts.video_metadata import VideoPolicy
from src.shared.storage.providers.queue.local_queue import LocalQueue
from tests.test_services.video.test_video_records import VIDEO_A, open_repo, video


class Llm:
    def __init__(self) -> None:
        self.forgotten: list = []
        self.summarised: list = []

    def forget(self, video_id: str) -> None:
        self.forgotten.append(video_id)

    async def generate_summary(self, video_id: str, transcript: dict, frames_data: Any = None) -> str:
        self.summarised.append([frame["description"] for frame in frames_data or []])
        return "a summary"


def test_a_new_transcript_alone_rebuilds_the_index(tmp_path: Path) -> None:
    llm = Llm()

    async def run() -> None:
        repo = open_repo(tmp_path)
        await repo.save_video_metadata(video())
        service = VideoService(repo, LocalQueue(), llm, None)
        await service._save_processing_results(VIDEO_A, {"transcript": {"text": "new words", "segments": []}})

    asyncio.run(run())
    assert llm.forgotten == [VIDEO_A]


def test_a_later_summary_uses_frame_descriptions_only_while_full(tmp_path: Path) -> None:
    llm = Llm()

    async def run(policy: VideoPolicy) -> None:
        repo = open_repo(tmp_path / policy.value)
        await repo.save_video_metadata(video().model_copy(update={"policy": policy}))
        await repo.save_transcript(VIDEO_A, {"text": "hello", "segments": []})
        await repo.save_frames(VIDEO_A, [{"start": 0, "end": 3, "description": "a red door"}])
        await VideoService(repo, LocalQueue(), llm, None).get_video_summary(VIDEO_A)

    asyncio.run(run(VideoPolicy.TEXT))
    asyncio.run(run(VideoPolicy.FULL))
    assert llm.summarised == [[], ["a red door"]]
