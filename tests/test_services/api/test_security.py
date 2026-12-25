"""Other web pages cannot use the API, and no ID can name a file outside storage."""
import asyncio
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.services.api_gateway.app import main
from src.shared.config.settings import Settings
from src.shared.storage.providers.blobs.local_storage import LocalStorageProvider
from tests.test_services.api.test_second_look import app  # noqa: F401  (fixture)
from tests.test_services.llm.test_multi_video import BREAD, repo  # noqa: F401  (fixtures)


@pytest.mark.parametrize("origin, status", [("http://evil.example", 403), ("null", 403), (None, 200),
                                            ("http://localhost:5000", 200), ("http://localhost", 200)])
def test_only_the_apps_own_pages_may_call_it(monkeypatch: pytest.MonkeyPatch, origin: str, status: int) -> None:
    monkeypatch.setattr(main.settings, "CORS_ORIGINS", ["*"])
    api = TestClient(main.create_app(), base_url="http://localhost")

    reply = api.get("/openapi.json", headers={"origin": origin} if origin else {})

    assert reply.status_code == status


def test_the_defaults_let_nobody_else_in() -> None:
    fields = Settings.model_fields

    assert fields["CORS_ORIGINS"].default == [] and "*" not in fields["ALLOWED_HOSTS"].default


@pytest.mark.parametrize("path", ["../outside.json", "chat/../../outside.json", "/etc/hostname"])
def test_storage_refuses_a_path_that_leads_out(tmp_path: Path, path: str) -> None:
    storage = LocalStorageProvider(str(tmp_path / "data"))

    with pytest.raises(ValueError):
        asyncio.run(storage.save_file(BytesIO(b"x"), path))
    assert not (tmp_path / "outside.json").exists()


@pytest.mark.parametrize("video_id", ["../../x", "no-such-video"])
def test_a_chat_is_only_kept_for_a_video_in_the_library(app: tuple, video_id: str) -> None:  # noqa: F811
    api, _, repo, calls = app

    reply = api.post("/ask", json={"video_id": video_id, "question": "hi"})

    assert reply.status_code == 404 and repo.saved == {} and calls == []


def test_an_answer_from_what_was_shown_is_held_back_once_the_video_is_not_full(app: tuple) -> None:  # noqa: F811
    _, service, _, _ = app
    seen = [{"video_id": BREAD, "start": 0, "end": 5, "text": "(seen) a price list"}]
    chat = [{"role": "user", "content": "what is the price"}, service._reply("It is 3.20.", seen)]

    assert service._for_model(BREAD, chat) == []  # the video is not Full
