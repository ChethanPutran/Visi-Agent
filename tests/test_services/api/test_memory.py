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


def labelled(seed: int, angle: float, scale: float, at: tuple) -> np.ndarray:
    """A drawn label, placed turned and resized on a plain table."""
    random = np.random.default_rng(seed)
    label = np.full((240, 320, 3), 235, np.uint8)
    for _ in range(40):
        colour = tuple(int(v) for v in random.integers(0, 220, 3))
        centre = (int(random.integers(10, 310)), int(random.integers(10, 230)))
        cv2.circle(label, centre, int(random.integers(4, 22)), colour, int(random.choice([-1, 2, 3])))
    place = cv2.getRotationMatrix2D((160, 120), angle, scale)
    place[:, 2] += np.array(at) - (160, 120)
    return cv2.warpAffine(label, place, (640, 480), borderValue=(90, 120, 150))


def still(path: Path, picture: np.ndarray) -> str:
    image = path.with_suffix(".png")
    cv2.imwrite(str(image), picture)
    subprocess.run(["ffmpeg", "-v", "error", "-loop", "1", "-i", str(image), "-t", "3", "-r", "2",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return str(path)


def test_a_boxed_object_is_found_again_turned_and_smaller(places: tuple, tmp_path: Path) -> None:
    api, repo, _ = places
    for video_id, picture in ((HERE, labelled(1, 0, 1.0, (320, 240))), (SAME, labelled(1, 25, 0.7, (420, 200))),
                              (ELSEWHERE, labelled(2, 0, 1.0, (320, 240)))):
        metadata = repo.catalogue.get_metadata(video_id)
        repo.catalogue.save_metadata(metadata.model_copy(update={"storage_path": still(tmp_path / f"{video_id}.mp4",
                                                                                     picture)}))
    box = {"x": 0.25, "y": 0.25, "width": 0.5, "height": 0.5}

    body = api.post("/memory/object", json={"video_id": HERE, "at": 1, "box": box}).json()

    assert body["verdict"] == "likely match" and [m["video_id"] for m in body["matches"]] == [SAME]
    found = body["matches"][0]["box"]
    assert found["x"] + found["width"] / 2 == pytest.approx(420 / 640, abs=0.03)
    assert found["y"] + found["height"] / 2 == pytest.approx(200 / 480, abs=0.03)


def test_a_box_with_too_little_detail_is_refused(places: tuple) -> None:
    api, _, _ = places
    box = {"x": 0.3, "y": 0.3, "width": 0.3, "height": 0.3}

    refused = api.post("/memory/object", json={"video_id": BLANK, "at": 1, "box": box})

    assert refused.status_code == 409 and "detail" in refused.json()["detail"]


def test_the_api_serves_the_memory() -> None:
    from src.services.api_gateway.app.main import app

    assert "/api/v1/memory/seen" in app.openapi()["paths"]
