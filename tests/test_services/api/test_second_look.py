"""Frames are sent for a second look only when a video is Full, and evidence is saved with the chat."""
import asyncio
import subprocess
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services.api_gateway.app.dependencies.services import get_query_service
from src.services.api_gateway.app.routes import query_routes
from src.services.llm_service.app import llm_service
from src.services.llm_service.app.gate import OutboundGate
from src.services.query_services.app.handlers.query_service import QueryService
from src.shared.contracts.video_metadata import VideoPolicy
from tests.test_services.llm.test_gate import Model
from tests.test_services.llm.test_multi_video import BREAD, Repo, repo  # noqa: F401  (fixtures)


class Chats(Repo):
    saved: dict

    async def get_chat_history(self, video_id: str) -> list:
        return list(self.saved.get(video_id, []))

    async def save_chat_history(self, video_id: str, history: list) -> None:
        self.saved[video_id] = history


@pytest.fixture
def app(repo: Repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple:  # noqa: F811
    """The query API over one real clip, with a stand-in for every model."""
    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=12:size=320x240:rate=2",
                    "-pix_fmt", "yuv420p", str(clip)], check=True)
    repo.catalogue.save_metadata(repo.catalogue.get_metadata(BREAD).model_copy(update={"storage_path": str(clip)}))
    repo.__class__ = Chats
    repo.saved = {}
    calls: list = []

    class Looking(Model):
        def _call(self, messages: list, *args: object, **kwargs: object) -> str:
            calls.append(messages[0].content)
            return "A test card."

    monkeypatch.setattr(llm_service, "vision_model_name", lambda: "google:stand-in")
    monkeypatch.setattr(llm_service, "chat_model",
                        lambda name, callbacks=None, **kwargs: Looking(responses=["x"], callbacks=callbacks))
    monkeypatch.setattr(llm_service.LLMService, "_instance", None)
    llm = llm_service.LLMService(repo, mock=False, gate=OutboundGate(repo.catalogue, 5))
    service = QueryService(llm, repo)
    api = FastAPI()
    api.include_router(query_routes.router)
    api.dependency_overrides[get_query_service] = lambda: service
    return TestClient(api), service, repo, calls


def look(api: TestClient):
    return api.post("/look", json={"question": "what is shown", "video_id": BREAD,
                                   "sources": [{"video_id": BREAD, "start": 0, "end": 10}]})


def test_frames_of_a_full_video_are_sent_and_the_answer_is_saved(app: tuple) -> None:
    api, service, repo, calls = app
    repo.catalogue.set_policy(BREAD, VideoPolicy.FULL)

    body = look(api).json()

    assert body["answer"] == "A test card."
    [content] = calls
    assert sum(part["type"] == "image_url" for part in content) == 8
    assert service.llm_service.gate.remaining() == 4
    history = api.get(f"/history/{BREAD}").json()["history"]
    assert [m["content"] for m in history] == ["what is shown", "A test card."]
    assert history[1]["sources"] == [{"video_id": BREAD, "start": 0, "end": 10}]
    assert history[1]["looked"]  # only such an answer is labelled as read from the frames again

    # No longer Full: what was read from the frames stays out of what a model is given
    repo.catalogue.set_policy(BREAD, VideoPolicy.TEXT)
    saved = repo.saved[BREAD]
    assert service._for_model(BREAD, saved) == [{"role": "system", "content": saved[0]["content"]}]


@pytest.mark.parametrize("policy", [VideoPolicy.TEXT, VideoPolicy.PRIVATE])
def test_nothing_is_sent_unless_the_video_is_full(app: tuple, policy: VideoPolicy) -> None:
    api, _, repo, calls = app
    repo.catalogue.set_policy(BREAD, policy)

    refused = look(api)

    assert refused.status_code == 409 and "Full" in refused.json()["detail"]
    assert calls == [] and repo.saved == {}


def test_history_goes_to_the_model_without_the_saved_times(app: tuple) -> None:
    _, service, repo, _ = app
    repo.saved[BREAD] = [{"role": "system", "content": "s"},
                         {"role": "assistant", "content": "a", "sources": [{"start": 1}]}]
    seen: list = []

    async def chat(question: str, chat_history: list, video_id: str, cite: bool = False) -> dict:
        seen.extend(chat_history)
        return {"answer": "b", "sources": [{"video_id": video_id, "start": 0, "end": 5, "text": "words"}]}

    service.llm_service.chat = chat
    asyncio.run(service.ask_question(BREAD, "q", True, 5))

    assert all(set(message) == {"role", "content"} for message in seen)
    assert repo.saved[BREAD][-1]["sources"] == [{"video_id": BREAD, "start": 0, "end": 5}]
