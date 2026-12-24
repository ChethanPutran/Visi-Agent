"""The upload endpoint says when a video is already in the library, and does not process it again."""
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services.api_gateway.app.dependencies.services import get_video_service
from src.services.api_gateway.app.routes.video_routes import router
from src.services.video_processing.app.contracts.schemas import ProcessingStage, VideoProcessingStatus
from tests.test_services.video.test_duplicates import server


def test_uploading_again_returns_the_existing_video(tmp_path: Path) -> None:
    service = server(tmp_path)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_video_service] = lambda: service
    client = TestClient(app)

    def send(process: bool) -> dict:
        response = client.post("/upload", files={"file": ("talk.mp4", b"content", "video/mp4")},
                               data={"prcess_immediately": str(process)})
        assert response.status_code == 200, response.text
        return response.json()

    first = send(False)
    catalogue = service.repository.catalogue
    catalogue.set_status(first["video_id"], VideoProcessingStatus(
        video_id=first["video_id"], status="processed", current_stage=ProcessingStage.COMPLETED,
        progress=1.0, message="done"))
    again = send(True)

    assert (first["duplicate"], again["duplicate"]) == (False, True)
    assert again["video_id"] == first["video_id"]
    assert again["message"] == "Already uploaded as talk.mp4"
    assert not catalogue.has_job(first["video_id"])  # processing it again would use Gemini
