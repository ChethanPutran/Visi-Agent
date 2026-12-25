"""Live pieces are transcribed as they come, the delay stays bounded, and the privacy setting holds."""
import asyncio
import subprocess
import threading
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services.api_gateway.app.dependencies.services import get_live_service
from src.services.api_gateway.app.routes import live_routes
from src.services.live.app import service as live
from src.services.llm_service.app import llm_service
from src.shared.contracts.video_metadata import VideoPolicy
from tests.test_services.api.test_second_look import app  # noqa: F401  (fixture)
from tests.test_services.llm.test_gate import Model
from tests.test_services.llm.test_multi_video import repo  # noqa: F401  (fixtures)


@pytest.fixture(scope="module")
def recording(tmp_path_factory: pytest.TempPathFactory) -> bytes:
    """Two seconds as a browser records it."""
    path = tmp_path_factory.mktemp("piece") / "piece.webm"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=5", "-f", "lavfi",
                    "-i", "sine", "-t", "2", "-c:v", "libvpx", "-c:a", "libopus", str(path)], check=True)
    return path.read_bytes()


class Embeddings:
    def embed_documents(self, texts: list) -> list:
        return [[1.0, 0.0] if "bread" in text else [0.0, 1.0] for text in texts]

    def embed_query(self, text: str) -> list:
        return self.embed_documents([text])[0]


class Videos:
    uploaded: list = []

    async def upload_video(self, file, policy):
        Videos.uploaded.append((file.filename, policy, file.file.read(12)))
        return type("Upload", (), {"metadata": type("M", (), {"id": "video-1"})})

    async def queue_upload(self, upload, vision):
        return None


@pytest.fixture
def running(app: tuple, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple:  # noqa: F811
    _, query, _, calls = app
    heard = iter([f"line {n}" for n in range(1000)])

    def transcribe(path: str) -> list:
        return [{"start": 0.5, "end": 1.5, "text": next(heard)}]

    class Answering(Model):
        def _call(self, messages: list, *args: object, **kwargs: object) -> str:
            calls.append(messages[0].content)
            return "Someone said line 0."

    monkeypatch.setattr(llm_service, "answer_model_name", lambda: "google:stand-in")
    monkeypatch.setattr(llm_service, "chat_model",
                        lambda name, callbacks=None, **kwargs: Answering(responses=["x"], callbacks=callbacks))
    service = live.LiveService(tmp_path / "live", transcribe, Embeddings(), query.llm_service, Videos())
    api = FastAPI()
    api.include_router(live_routes.router, prefix="/live")
    api.dependency_overrides[get_live_service] = lambda: service
    with TestClient(api) as client:  # one event loop, so that the transcribing task lives between requests
        yield client, service, calls


def start(api: TestClient, policy: str = "private") -> str:
    return api.post("/live", json={"policy": policy}).json()["session_id"]


def send(api: TestClient, session: str, number: int, data: bytes, at: float = None):
    return api.post(f"/live/{session}/piece", data={"number": number, "start": number * 2 if at is None else at,
                                                    "seconds": 2}, files={"piece": ("p.webm", data, "video/webm")})


def settled(api: TestClient, session: str) -> dict:
    for _ in range(200):
        status = api.get(f"/live/{session}").json()
        if status["behind"] == 0:
            return status
        threading.Event().wait(0.02)
    raise AssertionError("the pieces were never transcribed")


def test_lines_are_timed_from_the_start_and_answered_privately(running: tuple, recording: bytes) -> None:
    api, _, calls = running
    session = start(api)
    send(api, session, 0, recording)
    settled(api, session)
    send(api, session, 1, recording)

    status = settled(api, session)
    answer = api.post(f"/live/{session}/ask", json={"question": "what is happening now"}).json()["answer"]

    assert [(s["start"], s["text"]) for s in status["said"]] == [(0.5, "line 0"), (2.5, "line 1")]
    assert "private" in answer and "[0:02] line 1" in answer and calls == []


def test_a_text_session_sends_lines_and_a_full_one_the_latest_picture(running: tuple, recording: bytes) -> None:
    api, service, calls = running
    session = start(api, "text")
    send(api, session, 0, recording)
    settled(api, session)

    assert api.post(f"/live/{session}/ask", json={"question": "what now"}).json()["answer"] == "Someone said line 0."
    assert "[0:00] line 0" in calls[-1]
    api.put(f"/live/{session}/policy", json={"policy": "full"})
    api.post(f"/live/{session}/ask", json={"question": "what is shown now"})
    assert any(part["type"] == "image_url" for part in calls[-1])
    assert service.llm.gate.remaining() == 3


def test_pieces_that_cannot_be_kept_up_with_become_gaps(running: tuple, recording: bytes) -> None:
    api, service, _ = running
    release = threading.Event()
    service.transcribe = lambda path: release.wait(5) and []
    session = start(api)

    for number in range(6):
        send(api, session, number, recording)
    waiting = len(service.session.waiting)
    release.set()
    status = settled(api, session)

    assert waiting <= live.MOST_WAITING
    assert [g["why"] for g in status["gaps"]] == ["skipped to keep up"] * 3


def test_time_the_camera_sent_nothing_is_shown(running: tuple, recording: bytes) -> None:
    api, _, _ = running
    session = start(api)
    send(api, session, 0, recording)
    send(api, session, 1, recording, at=30)

    assert settled(api, session)["gaps"] == [{"start": 2.0, "end": 30.0, "why": "nothing arrived from the camera"}]


@pytest.mark.parametrize("keep", [True, False])
def test_stopping_keeps_the_recording_only_if_asked(running: tuple, recording: bytes, keep: bool) -> None:
    api, service, _ = running
    Videos.uploaded = []
    session = start(api, "text")
    send(api, session, 0, recording)
    send(api, session, 1, recording)

    result = api.post(f"/live/{session}/stop", json={"keep": keep}).json()

    assert result == {"video_id": "video-1" if keep else None}
    assert [(name.endswith(".mp4"), policy, b"ftyp" in head) for name, policy, head in Videos.uploaded] == (
        [(True, VideoPolicy.TEXT, True)] if keep else [])
    assert not (service.folder / session).exists() and not service.llm.gate.allows(session)
    assert api.get(f"/live/{session}").status_code == 404


def test_the_time_asked_about() -> None:
    assert live.time_window("what was said in the last 5 minutes?") == 300
    assert live.time_window("past minute") == 60
    assert live.time_window("what is happening now") == live.NOW_SECONDS
    assert live.time_window("who ordered the bread") is None


def test_the_api_serves_live() -> None:
    from src.services.api_gateway.app.main import app as api

    assert "/api/v1/live/{session_id}/piece" in api.openapi()["paths"]
