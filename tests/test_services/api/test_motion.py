"""A library video is judged, its report is kept, and it goes when the video is deleted."""
import asyncio
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services.api_gateway.app.dependencies.services import get_motion_service
from src.services.api_gateway.app.routes.motion_routes import router
from src.services.motion.app.service import MotionService
from tests.test_services.motion.clips import HEIGHT, WIDTH, ball
from tests.test_services.video.test_video_records import VIDEO_A, open_repo, video

MARKS = {"line": [[400 / WIDTH, 200 / HEIGHT], [400 / WIDTH, 350 / HEIGHT]], "inside": [[100 / WIDTH, 300 / HEIGHT]]}


def test_judging_a_video(tmp_path: Path) -> None:
    repo = open_repo(tmp_path / "data")
    clip = ball(tmp_path / "ball.mp4", 470)
    asyncio.run(repo.save_video_metadata(video().model_copy(update={"storage_path": clip})))
    app = FastAPI()
    app.include_router(router)
    service = MotionService(repo)
    app.dependency_overrides[get_motion_service] = lambda: service
    api = TestClient(app)

    packs = {p["name"]: p for p in api.get("/packs").json()["packs"]}
    assert packs["line_call"]["experimental"] and [m["points"] for m in packs["line_call"]["markings"]] == [2, 1]
    assert api.get(f"/{VIDEO_A}").json() == {"report": None}

    report = api.post(f"/{VIDEO_A}", json={"pack": "line_call", "markings": MARKS}).json()
    assert [v["says"] for v in report["verdicts"]] == ["Out"]
    assert api.get(f"/{VIDEO_A}").json()["report"] == report

    assert api.post(f"/{VIDEO_A}", json={"pack": "line_call"}).status_code == 409
    assert api.post(f"/{VIDEO_A}", json={"pack": "no_such", "markings": MARKS}).status_code == 409
    assert api.post(f"/{VIDEO_A}", json={"pack": "line_call", "markings": {"line": [[2, 0]]}}).status_code == 422
    assert api.post("/../../etc", json={"pack": "line_call"}).status_code in (404, 405)
    assert api.post("/no-such-video", json={"pack": "line_call", "markings": MARKS}).status_code == 404

    asyncio.run(repo.delete_video_data(VIDEO_A))
    assert not (tmp_path / "data" / "motion" / f"{VIDEO_A}.json").exists()
