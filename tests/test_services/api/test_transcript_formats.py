"""The transcript can be read as words, as subtitles or as JSON."""
import asyncio
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services.api_gateway.app.dependencies.services import get_video_service
from src.services.api_gateway.app.routes.video_routes import router
from src.services.video_ingestion.app.handlers.video_service import VideoService
from src.shared.storage.providers.queue.local_queue import LocalQueue
from tests.test_services.video.test_video_records import VIDEO_A, open_repo, video

SRT = "1\n00:00:00,000 --> 00:00:02,500\nhello\n\n2\n01:01:01,000 --> 01:01:02,000\nbye\n\n"


@pytest.mark.parametrize("format, expected", [("text", "hello bye"), ("srt", SRT), ("json", '"hello bye"')])
def test_each_format_of_the_transcript(tmp_path: Path, format: str, expected: str) -> None:
    repo = open_repo(tmp_path)

    async def save() -> None:
        await repo.save_video_metadata(video())
        await repo.save_transcript(VIDEO_A, {"text": "hello bye", "segments": [
            {"start": 0, "end": 2.5, "text": " hello"}, {"start": 3661, "end": 3662, "text": "bye"}]})

    asyncio.run(save())
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_video_service] = lambda: VideoService(repo, LocalQueue(), None, None)

    reply = TestClient(app).get(f"/{VIDEO_A}/transcript?format={format}")

    assert (reply.status_code, reply.text) == (200, expected)
