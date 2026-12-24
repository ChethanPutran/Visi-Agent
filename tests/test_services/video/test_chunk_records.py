"""Chunks are saved in the catalogue, made during processing and added to older videos.

The chunker is replaced by a stand-in; tests/tests_processing/test_chunker.py covers the real one.
"""
import asyncio
import sqlite3
from pathlib import Path

import pytest

from src.services.video_ingestion.app.handlers.video_service import VideoService
from src.services.video_processing.app.processors.chunker import CHUNKER_VERSION
from src.shared.contracts.chunks import Chunk, Track
from src.shared.storage.providers.queue.local_queue import LocalQueue
from src.shared.storage.repository.catalogue import Catalogue
from tests.test_services.video.test_saved_jobs import Pipeline, settle
from tests.test_services.video.test_video_records import VIDEO_A, VIDEO_B, open_repo, video

CHUNKS = [Chunk(track=Track.SPEECH, position=0, start=0, end=6.5, fingerprint="ab"),
          Chunk(track=Track.PICTURE, position=0, start=0, end=4, fingerprint="cd"),
          Chunk(track=Track.PICTURE, position=1, start=4, end=6.5, fingerprint="ef")]


class Chunker:
    def __init__(self, chunks: list[Chunk] = CHUNKS, error: str | None = None):
        self.chunks, self.error, self.paths = chunks, error, []

    def __call__(self, path: str) -> list[Chunk]:
        self.paths.append(path)
        if self.error:
            raise RuntimeError(self.error)
        return self.chunks


async def server(folder: Path, chunker: Chunker, *videos: str) -> VideoService:
    repo = open_repo(folder)
    for day, video_id in enumerate(videos, start=1):
        await repo.save_video_metadata(video(video_id, day=day))
    return VideoService(repo, LocalQueue(), None, Pipeline(), chunker)


def test_chunks_are_saved_replaced_and_removed_with_the_video(tmp_path: Path) -> None:
    async def run() -> None:
        repo = open_repo(tmp_path)
        await repo.save_video_metadata(video())
        repo.catalogue.save_chunks(VIDEO_A, CHUNKS, CHUNKER_VERSION)
        assert open_repo(tmp_path).catalogue.get_chunks(VIDEO_A) == CHUNKS
        repo.catalogue.save_chunks(VIDEO_A, CHUNKS[:1], CHUNKER_VERSION)
        assert repo.catalogue.get_chunks(VIDEO_A) == CHUNKS[:1]
        await repo.delete_video_data(VIDEO_A)
        assert repo.catalogue.get_chunks(VIDEO_A) == []
        assert not repo.catalogue.has_chunks(VIDEO_A, CHUNKER_VERSION)

    asyncio.run(run())


def test_chunks_of_a_deleted_video_are_refused(tmp_path: Path) -> None:
    catalogue = Catalogue(tmp_path / "catalogue.db")
    with pytest.raises(LookupError):
        catalogue.save_chunks(VIDEO_A, CHUNKS, CHUNKER_VERSION)
    assert catalogue.get_chunks(VIDEO_A) == []
    assert not catalogue.has_chunks(VIDEO_A, CHUNKER_VERSION)


def test_processing_makes_chunks(tmp_path: Path) -> None:
    async def run() -> tuple:
        service = await server(tmp_path, chunker := Chunker())
        await service.start()
        await service.repository.save_video_metadata(video())
        await service.add_video_to_queue(VIDEO_A)
        await settle(service, lambda: not service.repository.catalogue.has_job(VIDEO_A))
        await service.end()
        return chunker.paths, service.repository.catalogue.get_chunks(VIDEO_A)

    assert asyncio.run(run()) == ([video().storage_path], CHUNKS)


def test_older_videos_get_chunks_once(tmp_path: Path) -> None:
    async def run() -> tuple:
        first = Chunker()
        service = await server(tmp_path, first, VIDEO_A, VIDEO_B)
        await service.start()
        await settle(service, lambda: service.repository.catalogue.has_chunks(VIDEO_A, CHUNKER_VERSION))
        await service.end()
        second = Chunker()
        service = await server(tmp_path, second)
        await service.start()
        await asyncio.sleep(0.5)
        await service.end()
        return len(first.paths), len(second.paths)

    assert asyncio.run(run()) == (2, 0)


def test_a_video_with_no_chunks_is_not_split_again(tmp_path: Path) -> None:
    async def run() -> int:
        service = await server(tmp_path, chunker := Chunker(chunks=[]), VIDEO_A)
        await service.ensure_chunks(VIDEO_A)
        await service.ensure_chunks(VIDEO_A)
        return len(chunker.paths)

    assert asyncio.run(run()) == 1


def test_chunking_failure_does_not_fail_processing_and_is_tried_again(tmp_path: Path) -> None:
    async def run() -> tuple:
        service = await server(tmp_path, chunker := Chunker(error="bad file"), VIDEO_A)
        await service.start()
        await service.add_video_to_queue(VIDEO_A)
        await settle(service, lambda: not service.repository.catalogue.has_job(VIDEO_A))
        await service.end()
        status = await service.get_video_status(VIDEO_A)
        before = len(chunker.paths)
        await service.ensure_chunks(VIDEO_A)
        return status.status, len(chunker.paths) - before

    assert asyncio.run(run()) == ("processed", 1)


def test_version_two_database_is_upgraded(tmp_path: Path) -> None:
    Catalogue(tmp_path / "catalogue.db").save_metadata(video())
    db = sqlite3.connect(tmp_path / "catalogue.db")
    db.executescript("DROP TABLE chunks; DROP TABLE chunk_sets; PRAGMA user_version = 2;")
    db.close()

    catalogue = Catalogue(tmp_path / "catalogue.db")
    catalogue.save_chunks(VIDEO_A, CHUNKS, CHUNKER_VERSION)
    assert catalogue.get_chunks(VIDEO_A) == CHUNKS


def test_version_three_chunks_are_dropped_to_be_made_again(tmp_path: Path) -> None:
    """Version 3 allowed only two tracks. Chunks can always be made again from the video."""
    Catalogue(tmp_path / "catalogue.db").save_metadata(video())
    db = sqlite3.connect(tmp_path / "catalogue.db")
    db.executescript("""
        DROP TABLE chunks;
        CREATE TABLE chunks (video_id TEXT, track TEXT CHECK (track IN ('speech', 'picture')), position INTEGER,
                             start REAL, "end" REAL, fingerprint TEXT) STRICT;
        INSERT INTO chunk_sets VALUES ('x', 1);
        PRAGMA user_version = 3;""")
    db.close()

    catalogue = Catalogue(tmp_path / "catalogue.db")
    assert not catalogue.has_chunks("x", 1)
    catalogue.save_chunks(VIDEO_A, [Chunk(track=Track.SOUND, position=0, start=0, end=5, fingerprint="ab")], 2)
    assert catalogue.get_chunks(VIDEO_A)[0].track == Track.SOUND
