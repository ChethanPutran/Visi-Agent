"""A spoken question becomes text on this machine, and a question about a moment sends one frame."""
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services.api_gateway.app.routes import query_routes
from src.services.query_services.app.handlers import spoken
from src.services.video_processing.app.processors.audio.transcriber import Transcriber
from src.shared.config.settings import settings
from src.shared.contracts.video_metadata import VideoPolicy
from tests.test_services.api.test_second_look import app  # noqa: F401  (fixture)
from tests.test_services.llm.test_multi_video import BREAD, repo  # noqa: F401  (fixtures)


@pytest.fixture
def heard(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple:
    """The API with a stand-in for Whisper: what it will hear, and the files it was given."""
    segments: list = []
    given: list = []

    def transcribe(self: Transcriber, path: str) -> dict:
        given.append((Path(path), Path(path).read_bytes()))
        return {"segments": segments}

    monkeypatch.setattr(Transcriber, "transcribe_audio", transcribe)
    monkeypatch.setattr(settings, "TEMP_DIR", str(tmp_path / "temp"))
    api = FastAPI()
    api.include_router(query_routes.router)
    return TestClient(api), segments, given


def speak(api: TestClient, recording: bytes = b"sound"):
    return api.post("/transcribe", files={"audio": ("question", recording, "audio/webm")})


def test_the_words_come_back_and_the_recording_is_not_kept(heard: tuple) -> None:
    api, segments, given = heard
    segments += [{"text": " Who is", "no_speech_prob": 0.1}, {"text": " that?", "no_speech_prob": 0.2},
                 {"text": " Thank you.", "no_speech_prob": 0.9}]  # written for noise

    assert speak(api).json() == {"text": "Who is that?"}
    [(path, content)] = given
    assert content == b"sound" and not path.exists()


def test_silence_says_so(heard: tuple) -> None:
    api, _, _ = heard

    reply = speak(api)

    assert reply.status_code == 422 and "No words were heard" in reply.json()["detail"]


def test_a_long_recording_is_refused(heard: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    api, _, given = heard
    monkeypatch.setattr(spoken, "LARGEST", 3)

    assert speak(api).status_code == 413 and given == []


def test_a_question_about_a_moment_sends_one_frame_and_the_speech_around_it(app: tuple) -> None:  # noqa: F811
    api, _, repo, calls = app
    repo.catalogue.set_policy(BREAD, VideoPolicy.FULL)

    reply = api.post("/look", json={"question": "who is that", "video_id": BREAD,
                                    "sources": [{"video_id": BREAD, "start": 4, "end": 4}]})

    assert reply.status_code == 200
    [content] = calls
    assert [part["type"] for part in content] == ["text", "text", "image_url"]
    assert "never from their face" in content[0]["text"] and "Said around this time" in content[0]["text"]
