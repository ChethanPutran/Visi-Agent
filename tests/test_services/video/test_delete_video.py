"""Deleting a video must remove that video completely and nothing else.

Everything runs in a temporary folder and no model is loaded or called.
"""
import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services.api_gateway.app.dependencies.services import get_video_service
from src.services.api_gateway.app.routes import video_routes
from src.services.video_ingestion.app.handlers.video_service import VideoService
from src.shared.storage.providers.blobs.local_storage import LocalStorageProvider
from src.shared.storage.providers.cache.local_cache import LocalCache
from src.shared.storage.repository.catalogue import Catalogue
from src.shared.storage.repository.video_repository import VideoRepository

VIDEO_A = "52bfd035-d5fb-4b79-b881-cda31d350049"
VIDEO_B = "52bfd035-0000-4000-8000-000000000000"  # shares its first part with A
UNKNOWN = "99999999-9999-4999-8999-999999999999"


class FakeVectorStore:
    def __init__(self):
        self.deleted = []

    async def delete_all(self, namespace=None):
        self.deleted.append(namespace)

    async def vector_store_exists(self, namespace=None):
        return False


def files_for(video_id):
    return {
        f"videos/{video_id}.mp4", f"thumbnails/{video_id}.jpg", f"metadata/{video_id}.json",
        f"transcripts/{video_id}.json", f"summaries/{video_id}.txt", f"frames/{video_id}.json",
        f"status/{video_id}.json", f"chat/{video_id}/history.json",
        f"recreations/{video_id}.json",
    }


OTHER_FILES = {"videos/test_video.mp4", "cache/cache_backup.json", "prompts/template.json"}


@pytest.fixture
def repo(tmp_path):
    data = tmp_path / "data"
    for name in files_for(VIDEO_A) | files_for(VIDEO_B) | OTHER_FILES:
        path = data / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    return VideoRepository(LocalStorageProvider(str(data)), FakeVectorStore(), LocalCache(str(tmp_path)),
                           Catalogue(tmp_path / "catalogue.db"))


@pytest.fixture
def client(repo):
    app = FastAPI()
    app.include_router(video_routes.router, prefix="/videos")
    app.dependency_overrides[get_video_service] = lambda: VideoService(repo, None, None, None)
    return TestClient(app)


def remaining(repo):
    base = repo.storage.base_path
    return {str(p.relative_to(base)) for p in base.rglob("*") if p.is_file()}


def test_deletes_only_the_requested_video(client, repo):
    assert client.delete(f"/videos/{VIDEO_A}").status_code == 200
    assert remaining(repo) == files_for(VIDEO_B) | OTHER_FILES
    assert repo.vector_store.deleted == [VIDEO_A]


@pytest.mark.parametrize("bad_id", ["5", "52bfd035", "mp4", "-", "test", "videos", VIDEO_A.upper(), VIDEO_A[:-1]])
def test_partial_id_deletes_nothing(client, repo, bad_id):
    before = remaining(repo)
    assert client.delete(f"/videos/{bad_id}").status_code == 404
    assert remaining(repo) == before
    assert repo.vector_store.deleted == []


@pytest.mark.parametrize("bad_id", ["", ".", "..", "../videos", "*"])
def test_path_like_id_deletes_nothing(repo, bad_id):
    # Called directly because HTTP clients rewrite paths such as ".."
    before = remaining(repo)
    assert asyncio.run(repo.delete_video_data(bad_id)) is False
    assert remaining(repo) == before


def test_unknown_id_is_not_found(client, repo):
    before = remaining(repo)
    assert client.delete(f"/videos/{UNKNOWN}").status_code == 404
    assert remaining(repo) == before


def test_cached_entries_are_removed(repo):
    keys = [f"video:{VIDEO_A}:{kind}" for kind in ("status", "metadata", "results")] + [f"chat:{VIDEO_A}:history"]

    async def run():
        for key in keys:
            await repo.cache.set(key, "x")
        await repo.delete_video_data(VIDEO_A)
        return [key for key in keys if await repo.cache.get(key) is not None]

    assert asyncio.run(run()) == []


def test_one_failed_file_is_reported_and_does_not_stop_the_rest(client, repo):
    real_delete = repo.storage.delete_file

    async def flaky_delete(path):
        return False if path.startswith("videos/") else await real_delete(path)

    repo.storage.delete_file = flaky_delete
    assert client.delete(f"/videos/{VIDEO_A}").status_code == 500
    # Metadata is kept so the video stays in the library and can be deleted again
    kept = {f"videos/{VIDEO_A}.mp4", f"metadata/{VIDEO_A}.json"}
    assert remaining(repo) == kept | files_for(VIDEO_B) | OTHER_FILES
