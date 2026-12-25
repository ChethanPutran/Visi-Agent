"""The policy is chosen at upload, can be changed, and decides whether a summary can be made."""
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services.api_gateway.app.dependencies.services import get_video_service
from src.services.api_gateway.app.routes.video_routes import router
from tests.test_services.video.test_duplicates import server


class Llm:
    """Stands in for LLMService: a summary only when the video is not private."""

    def __init__(self, catalogue) -> None:
        self.catalogue, self.calls = catalogue, 0

    def forget(self, video_id: str) -> None:
        pass

    async def generate_summary(self, video_id: str, transcript: dict, frames_data: list | None = None) -> str | None:
        if self.catalogue.get_metadata(video_id).policy == "private":
            return None
        self.calls += 1
        return "A summary"


def test_policy_and_summary(tmp_path: Path) -> None:
    service = server(tmp_path)
    service.mcp_manager = llm = Llm(service.repository.catalogue)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_video_service] = lambda: service
    client = TestClient(app)

    def upload(content: bytes, **data: str) -> dict:
        response = client.post("/upload", files={"file": ("t.mp4", content, "video/mp4")}, data=data)
        assert response.status_code == 200, response.text
        return response.json()

    assert upload(b"one")["metadata"]["policy"] == "private"
    video_id = upload(b"two", policy="text")["video_id"]
    assert client.get(f"/{video_id}/metadata").json()["policy"] == "text"
    assert client.put(f"/{video_id}/policy", json={"policy": "private"}).status_code == 200

    (tmp_path / "transcripts").mkdir(exist_ok=True)
    (tmp_path / "transcripts" / f"{video_id}.json").write_text('{"text": "hello", "segments": []}')
    refused = client.get(f"/{video_id}/summary")
    assert refused.status_code == 404 and "private" in refused.json()["detail"]

    client.put(f"/{video_id}/policy", json={"policy": "text"})
    assert client.get(f"/{video_id}/summary").json()["summary"] == "A summary"
    assert client.get(f"/{video_id}/summary").json()["summary"] == "A summary"
    assert llm.calls == 1  # made once, then read from disk

    assert client.put(f"/{video_id}/policy", json={"policy": "anything"}).status_code == 422
    unknown = "00000000-0000-0000-0000-000000000000"
    assert client.put(f"/{unknown}/policy", json={"policy": "text"}).status_code == 404


def test_a_missing_summary_says_when_the_daily_limit_is_why(tmp_path: Path) -> None:
    service = server(tmp_path)

    class UsedUp(Llm):
        gate = type("Gate", (), {"remaining": lambda self: 0})()

        async def generate_summary(self, video_id: str, transcript: dict, frames_data: list | None = None) -> None:
            return None

    service.mcp_manager = UsedUp(service.repository.catalogue)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_video_service] = lambda: service
    client = TestClient(app)
    video_id = client.post("/upload", files={"file": ("t.mp4", b"one", "video/mp4")},
                           data={"policy": "text"}).json()["video_id"]
    refused = client.get(f"/{video_id}/summary")
    assert refused.status_code == 404 and "daily limit" in refused.json()["detail"]
