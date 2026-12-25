"""An answer comes with the parts of the video it was given, and the picture at each can be fetched."""
import asyncio
import subprocess
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services.api_gateway.app.dependencies.services import get_query_service, get_video_service
from src.services.api_gateway.app.routes import query_routes, video_routes
from src.services.llm_service.app import llm_service
from src.services.llm_service.app.gate import OutboundGate
from src.services.query_services.app.handlers.query_service import QueryService
from tests.test_services.llm.test_multi_video import BREAD, Repo, repo, sent  # noqa: F401  (fixtures)
from tests.test_services.video.test_duplicates import server, upload


class NoChatFiles(Repo):
    async def get_chat_history(self, video_id: str) -> list:
        return []

    async def save_chat_history(self, video_id: str, messages: list) -> None:
        pass


def test_the_answer_says_which_parts_it_was_given(repo: Repo, monkeypatch) -> None:  # noqa: F811
    repo.__class__ = NoChatFiles
    monkeypatch.setattr(llm_service.LLMService, "_instance", None)
    llm = llm_service.LLMService(repo, mock=True, gate=OutboundGate(repo.catalogue, 5))
    service = QueryService(llm, repo)
    app = FastAPI()
    app.include_router(query_routes.router)
    app.dependency_overrides[get_query_service] = lambda: service

    body = TestClient(app).post("/ask", json={"video_id": BREAD, "question": "how long does the bread bake"}).json()

    assert body["sources"] and {source["video_id"] for source in body["sources"]} == {BREAD}
    assert all(source["end"] > source["start"] for source in body["sources"])
    assert body["timestamps"] == [source["start"] for source in body["sources"]]


def test_the_picture_at_a_time_is_served(tmp_path: Path) -> None:
    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=5",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    service = server(tmp_path / "store")
    video_id = asyncio.run(service.upload_video(upload("clip.mp4", clip.read_bytes()))).metadata.id
    app = FastAPI()
    app.include_router(video_routes.router)
    app.dependency_overrides[get_video_service] = lambda: service
    api = TestClient(app)

    shown = api.get(f"/{video_id}/frame", params={"at": 1})
    assert shown.status_code == 200 and shown.content.startswith(b"\xff\xd8")
    assert api.get(f"/{video_id}/frame", params={"at": 60}).status_code == 404
    assert api.get(f"/{video_id}/frame", params={"at": -1}).status_code == 422
    assert api.get("/unknown/frame", params={"at": 1}).status_code == 404

    whole, part = api.get(f"/{video_id}/file"), api.get(f"/{video_id}/file", headers={"Range": "bytes=4-7"})
    assert whole.content == clip.read_bytes() and whole.headers["content-type"] == "video/mp4"
    assert (part.status_code, part.content) == (206, clip.read_bytes()[4:8])
    assert api.get("/unknown/file").status_code == 404


def test_a_model_answer_carries_its_parts_too(repo: Repo, sent: list, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(llm_service.settings, "ROUTE_MESSAGES", False)
    llm = llm_service.LLMService(repo, mock=False, gate=OutboundGate(repo.catalogue, 5))

    result = asyncio.run(llm.chat("how long does the bread bake", [{"role": "user", "content": "x"}], BREAD))

    assert sent, "the model was not asked"
    assert result["sources"] and {source["video_id"] for source in result["sources"]} == {BREAD}
