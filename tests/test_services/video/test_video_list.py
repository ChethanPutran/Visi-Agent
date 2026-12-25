"""The library is listed a page at a time, and can be narrowed to one status."""
import asyncio
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services.api_gateway.app.dependencies.services import get_video_service
from src.services.api_gateway.app.routes.video_routes import router
from src.services.video_processing.app.contracts.schemas import ProcessingStage, VideoProcessingStatus
from tests.test_services.video.test_duplicates import server
from tests.test_services.video.test_video_records import video

IDS = [f"00000000-0000-0000-0000-00000000000{n}" for n in range(1, 4)]


def test_pages_and_status(tmp_path: Path) -> None:
    service = server(tmp_path)
    catalogue = service.repository.catalogue
    for day, video_id in enumerate(IDS, start=1):
        catalogue.save_metadata(video(video_id, day=day))
    asyncio.run(service.set_video_status(IDS[0], VideoProcessingStatus(
        video_id=IDS[0], status="failed", current_stage=ProcessingStage.FAILED, progress=0.0, message="no")))
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_video_service] = lambda: service
    api = TestClient(app)

    def listed(query: str) -> tuple:
        body = api.get(f"/list?{query}").json()
        return [v["id"] for v in body["videos"]], body["total"], body["has_more"]

    assert listed("limit=2") == ([IDS[2], IDS[1]], 3, True)
    assert listed("limit=2&page=2") == ([IDS[0]], 3, False)
    assert listed("status=failed") == ([IDS[0]], 1, False)
    assert api.get("/list?limit=0").status_code == 422
