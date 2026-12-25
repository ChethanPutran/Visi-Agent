"""An upload is measured, and a file that is not a video is refused and not kept."""
import asyncio
import subprocess
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services.api_gateway.app.dependencies.services import get_video_service
from src.services.api_gateway.app.routes.video_routes import router
from src.services.video_ingestion.app.handlers.video_service import VideoService
from src.services.video_processing.app.processors.video_pipeline import VideoPipeline
from src.shared.config.settings import settings
from src.shared.storage.providers.queue.local_queue import LocalQueue
from tests.test_services.video.test_video_records import open_repo, video


def clip(folder: Path, name: str = "clip.mkv") -> Path:
    path = folder / name
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=10",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def server(folder: Path) -> VideoService:
    """The real upload path, without the parts of the pipeline that load models."""
    pipeline = VideoPipeline.__new__(VideoPipeline)
    return VideoService(open_repo(folder), LocalQueue(), None, pipeline, lambda path: [])


def client(service: VideoService) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_video_service] = lambda: service
    return TestClient(app)


def stored(folder: Path) -> list:
    return list((folder / "videos").glob("*"))


def test_an_upload_records_the_real_length_size_and_picture(tmp_path: Path) -> None:
    path = clip(tmp_path)
    service = server(tmp_path / "data")

    response = client(service).post("/upload", files={"file": ("clip.mkv", path.read_bytes(), "video/x-matroska")})

    assert response.status_code == 200, response.text
    saved = response.json()["metadata"]
    assert (saved["duration"], saved["width"], saved["height"], saved["fps"]) == (3.0, 320, 240, 10.0)
    assert (saved["file_size"], saved["format"]) == (path.stat().st_size, "mkv")


def test_a_file_that_is_not_a_video_is_refused_and_not_kept(tmp_path: Path) -> None:
    service = server(tmp_path)
    api = client(service)
    picture = tmp_path / "picture.png"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc", "-frames:v", "1", str(picture)], check=True)

    for content in (b"just some words\n" * 50, picture.read_bytes()):
        response = api.post("/upload", files={"file": ("notes.mp4", content, "video/mp4")})
        assert response.status_code == 400, response.text
    wrong_type = api.post("/upload", files={"file": ("notes.txt", b"words", "text/plain")})

    assert (wrong_type.status_code, wrong_type.json()["detail"]) == (400, "File must be a video")
    assert stored(tmp_path) == []
    assert service.repository.catalogue.list_metadata() == []


def test_one_bad_file_does_not_stop_a_batch(tmp_path: Path) -> None:
    good = clip(tmp_path, "good.mp4").read_bytes()
    service = server(tmp_path / "data")

    response = client(service).post("/upload/batch", files=[
        ("files", ("bad.mp4", b"words", "video/mp4")), ("files", ("good.mp4", good, "video/mp4"))])

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["successful_uploads"], body["failed_uploads"]) == (1, 1)
    assert [v.filename for v in service.repository.catalogue.list_metadata()] == ["good.mp4"]


def test_a_video_saved_before_files_were_measured_is_measured_at_start(tmp_path: Path) -> None:
    path = clip(tmp_path)
    service = server(tmp_path / "data")
    old = video("00000000-0000-0000-0000-000000000001", storage_path=str(path), file_size=0, duration=120.0)
    service.repository.catalogue.save_metadata(old)

    asyncio.run(service._chunk_older_videos())

    saved = service.repository.catalogue.get_metadata(old.id)
    assert (saved.duration, saved.width, saved.file_size) == (3.0, 320, path.stat().st_size)


def test_a_file_over_the_limit_is_refused_and_not_kept(tmp_path: Path, monkeypatch) -> None:
    service = server(tmp_path)
    api = client(service)
    monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 0)

    with open(clip(tmp_path), "rb") as file:
        refused = api.post("/upload", files={"file": ("clip.mkv", file, "video/x-matroska")})

    assert refused.status_code == 413 and "MAX_UPLOAD_MB" in refused.json()["detail"]
    assert service.repository.catalogue.list_metadata() == []
    assert not list(tmp_path.rglob("videos/*"))
