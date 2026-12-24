"""Models load from the project's model folder, and go online only when a model is not there yet."""
import pytest

from src.shared import model_cache


def test_a_saved_model_is_loaded_without_going_online() -> None:
    calls = []
    assert model_cache.load_offline_first(lambda offline: calls.append(offline) or "model") == "model"
    assert calls == [True]


def test_a_missing_model_is_downloaded() -> None:
    def load(offline: bool) -> str:
        if offline:
            raise OSError("not in the cache")
        return "downloaded"

    assert model_cache.load_offline_first(load) == "downloaded"


def test_other_errors_are_not_hidden() -> None:
    def load(offline: bool) -> str:
        raise ValueError("broken model")

    with pytest.raises(ValueError):
        model_cache.load_offline_first(load)


def test_whisper_uses_the_model_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.services.video_processing.app.processors.audio import transcriber

    asked = {}
    monkeypatch.setattr(transcriber.whisper, "load_model", lambda name, **options: asked.update(options) or "model")
    monkeypatch.setattr(transcriber.Transcriber, "_model", None)
    assert transcriber.Transcriber().get_model() == "model"
    assert asked["download_root"].endswith("models/whisper")
