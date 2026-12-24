"""Only thumbnails are public. Transcripts, chat and videos must not be readable by URL."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.services.api_gateway.app import main

PRIVATE_FILES = [
    "transcripts/a.json",
    "summaries/a.txt",
    "chat/a/history.json",
    "videos/a.mp4",
    "metadata/a.json",
    "status/a.json",
    "frames/a.json",
]


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    for name in [*PRIVATE_FILES, "thumbnails/a.jpg"]:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("content")
    monkeypatch.setattr(main.settings, "STORAGE_PATH", str(tmp_path))
    # Not used as a context manager, so no worker or model is started
    return TestClient(main.create_app(), base_url="http://localhost")


def test_thumbnails_are_served(client: TestClient) -> None:
    assert client.get("/static/thumbnails/a.jpg").status_code == 200


@pytest.mark.parametrize("name", PRIVATE_FILES)
@pytest.mark.parametrize("prefix", ["/static/", "/static/thumbnails/../", "/static/thumbnails/%2e%2e/"])
def test_other_files_are_not_served(client: TestClient, prefix: str, name: str) -> None:
    assert client.get(prefix + name).status_code == 404
