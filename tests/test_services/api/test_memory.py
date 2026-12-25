"""A place in one video is found again in another, with faces covered, and is forgotten with its video."""
import asyncio
import subprocess
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services.api_gateway.app.dependencies.services import get_memory_service
from src.services.api_gateway.app.routes import memory_routes
from src.services.entity_memory.app import service as memory
from src.services.video_processing.app.processors.vision import faces
from src.shared.contracts.video_metadata import VideoMetadata
from src.shared.storage.providers.blobs.local_storage import LocalStorageProvider
from src.shared.storage.providers.cache.local_cache import LocalCache
from src.shared.storage.repository.catalogue import Catalogue
from src.shared.storage.repository.video_repository import VideoRepository
from tests.test_services.video.test_delete_video import FakeVectorStore

HERE, SAME, ELSEWHERE, BLANK = (f"{n}{n}{n}{n}{n}{n}{n}{n}-0000-4000-8000-000000000000" for n in "abcd")


def clip(path: Path, source: str) -> str:
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, "-t", "3", "-r", "2",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return str(path)


def colours(pictures: list) -> np.ndarray:
    """Stands in for the picture model: how much of each colour there is."""
    found = np.array([p.reshape(-1, 3).mean(axis=0) - 100 for p in pictures])
    return found / np.linalg.norm(found, axis=1, keepdims=True)


@pytest.fixture
def places(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple:
    repo = VideoRepository(LocalStorageProvider(str(tmp_path / "data")), FakeVectorStore(), LocalCache(str(tmp_path)),
                           Catalogue(tmp_path / "catalogue.db"))
    seen: list = []
    monkeypatch.setattr(memory, "embed", lambda pictures: (seen.extend(pictures), colours(pictures))[1])
    # The real detector is a downloaded model: this one reports a face in the top left corner
    monkeypatch.setattr(faces, "face_boxes", lambda picture: [(20, 20, 40, 40)])
    sources = {HERE: "smptebars=size=320x240", SAME: "smptebars=size=320x240",
               ELSEWHERE: "rgbtestsrc=size=320x240", BLANK: "color=black:size=320x240"}
    for number, (video_id, source) in enumerate(sources.items()):
        repo.catalogue.save_metadata(VideoMetadata(
            id=video_id, filename=f"{number}.mp4", original_filename=f"{number}.mp4", file_size=1,
            content_type="video/mp4", format="mp4", upload_time=datetime.now(),
            storage_path=clip(tmp_path / f"{number}.mp4", source)))
    api = FastAPI()
    api.include_router(memory_routes.router, prefix="/memory")
    service = memory.EntityMemory(repo)
    api.dependency_overrides[get_memory_service] = lambda: service
    return TestClient(api), repo, seen


def look(api: TestClient, video_id: str = HERE):
    return api.post("/memory/seen", json={"video_id": video_id, "at": 1})


def test_a_repeated_place_is_matched_and_faces_are_covered_first(places: tuple) -> None:
    api, repo, seen = places

    body = look(api).json()

    assert body["verdict"] == "likely match"
    assert [m["video_id"] for m in body["matches"]][0] == SAME and BLANK not in str(body["matches"])
    assert all(picture[30:50, 30:50].max() < 20 for picture in seen)
    compared = len(seen)
    look(api)
    assert len(seen) == compared + 1  # the other videos are not looked through again


def test_a_name_is_used_for_later_matches_and_can_be_removed(places: tuple) -> None:
    api, repo, _ = places
    api.post("/memory/label", json={"video_id": SAME, "at": 1, "label": "  Front   room "})

    assert look(api).json()["label"] == "Front room"
    assert look(api, ELSEWHERE).json()["label"] is None
    api.post("/memory/label", json={"video_id": HERE, "at": 1, "label": ""})
    assert look(api).json()["label"] is None


def test_deleting_a_video_removes_what_was_remembered(places: tuple) -> None:
    api, repo, _ = places
    api.post("/memory/label", json={"video_id": SAME, "at": 1, "label": "Front room"})
    look(api)

    asyncio.run(repo.delete_video_data(SAME))

    assert asyncio.run(repo.get_entities(SAME)) == {}
    body = look(api).json()
    assert body["label"] is None and SAME not in str(body["matches"])


def test_a_plain_picture_is_not_compared(places: tuple) -> None:
    api, _, _ = places

    refused = look(api, BLANK)

    assert refused.status_code == 409 and "plain" in refused.json()["detail"]


def test_nothing_is_compared_when_faces_cannot_be_checked_for(places: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    api, _, seen = places

    def missing(picture: np.ndarray) -> list:
        raise OSError

    monkeypatch.setattr(faces, "face_boxes", missing)

    assert look(api).status_code == 409 and seen == []


def test_the_api_serves_the_memory() -> None:
    from src.services.api_gateway.app.main import app

    assert "/api/v1/memory/seen" in app.openapi()["paths"]
