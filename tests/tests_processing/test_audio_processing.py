"""The transcriber gives back what its model heard, using a stand-in for Whisper."""
import pytest

from src.services.video_processing.app.processors.audio.transcriber import Transcriber


def test_transcribing_returns_the_models_result(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list = []

    class Model:
        def transcribe(self, path: str, fp16: bool) -> dict:
            asked.append(path)
            return {"text": "hello", "segments": []}

    transcriber = Transcriber()
    monkeypatch.setattr(transcriber, "get_model", Model, raising=False)

    assert transcriber.transcribe_audio("talk.wav") == {"text": "hello", "segments": []}
    assert asked == ["talk.wav"]
