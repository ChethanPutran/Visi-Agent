"""Video details and processing status live in the catalogue database.

Everything runs in a temporary folder and no model is loaded or called.
"""
import asyncio
import json
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from src.services.api_gateway.app.schemas.video_schemas import VideoStatus
from src.services.video_ingestion.app.handlers.video_service import VideoService
from src.services.video_processing.app.contracts.schemas import ProcessingStage, VideoProcessingStatus
from src.shared.contracts.video_metadata import VideoMetadata
from src.shared.storage.providers.blobs.local_storage import LocalStorageProvider
from src.shared.storage.providers.cache.local_cache import LocalCache
from src.shared.storage.providers.queue.local_queue import LocalQueue
from src.shared.storage.repository.catalogue import Catalogue
from src.shared.storage.repository.video_repository import VideoRepository

VIDEO_A = "52bfd035-d5fb-4b79-b881-cda31d350049"
VIDEO_B = "27ee85c0-25e2-4927-85b3-479a08d47871"


class FakeVectorStore:
    async def delete_all(self, namespace: str | None = None) -> None:
        pass


def open_repo(folder: Path) -> VideoRepository:
    """A repository as a newly started server would create it: same files, empty cache."""
    return VideoRepository(LocalStorageProvider(str(folder)), FakeVectorStore(), LocalCache(str(folder)),
                           Catalogue(folder / "catalogue.db"))


def video(video_id: str = VIDEO_A, day: int = 1, **changes: object) -> VideoMetadata:
    return VideoMetadata(**{
        "id": video_id, "filename": "talk.mp4", "original_filename": "talk.mp4", "file_size": 5,
        "content_type": "video/mp4", "format": "mp4", "upload_time": datetime(2026, 1, day),
        "storage_path": f"no-such-folder/{video_id}.mp4", **changes})


def progress(status: VideoStatus, stage: ProcessingStage, video_id: str = VIDEO_A) -> VideoProcessingStatus:
    return VideoProcessingStatus(video_id=video_id, status=status, current_stage=stage, progress=0.5,
                                 message="Working", estimated_completion=None, error=None)


def write_old_files(folder: Path, metadata: VideoMetadata, status: VideoProcessingStatus | None = None) -> None:
    for kind, model in (("metadata", metadata), ("status", status)):
        if model:
            (folder / kind).mkdir(parents=True, exist_ok=True)
            (folder / kind / f"{metadata.id}.json").write_text(model.model_dump_json())


def test_records_survive_a_restart(tmp_path: Path) -> None:
    done = progress(VideoStatus.PROCESSED, ProcessingStage.COMPLETED)

    async def run() -> tuple:
        repo = open_repo(tmp_path)
        await repo.save_video_metadata(video(filename="naïve \"quote'.mp4"))
        await repo.set_video_status(VIDEO_A, done)
        repo = open_repo(tmp_path)
        await repo.prepare()
        return await repo.get_video_metadata(VIDEO_A), await repo.get_video_status(VIDEO_A)

    metadata, status = asyncio.run(run())
    assert metadata == video(filename="naïve \"quote'.mp4")
    assert status == done


def test_saving_details_keeps_the_status(tmp_path: Path) -> None:
    async def run() -> VideoProcessingStatus | None:
        repo = open_repo(tmp_path)
        await repo.save_video_metadata(video())
        await repo.set_video_status(VIDEO_A, progress(VideoStatus.PROCESSING, ProcessingStage.QUEUED))
        await repo.save_video_metadata(video(status="processed"))
        return await repo.get_video_status(VIDEO_A)

    assert asyncio.run(run()) is not None


def test_library_lists_newest_first(tmp_path: Path) -> None:
    async def run() -> list[VideoMetadata]:
        repo = open_repo(tmp_path)
        await repo.save_video_metadata(video(VIDEO_A, day=1))
        await repo.save_video_metadata(video(VIDEO_B, day=2))
        return await repo.list_videos(1, 20, None)

    assert [v.id for v in asyncio.run(run())] == [VIDEO_B, VIDEO_A]


def test_unknown_video_has_no_record(tmp_path: Path) -> None:
    async def run() -> tuple:
        repo = open_repo(tmp_path)
        return await repo.get_video_metadata(VIDEO_A), await repo.get_video_status(VIDEO_A)

    assert asyncio.run(run()) == (None, None)


def test_status_of_a_deleted_video_is_refused(tmp_path: Path) -> None:
    """A video deleted while it is being processed must not come back."""
    async def run() -> None:
        repo = open_repo(tmp_path)
        await repo.save_video_metadata(video())
        assert await repo.delete_video_data(VIDEO_A)
        with pytest.raises(LookupError):
            await repo.set_video_status(VIDEO_A, progress(VideoStatus.PROCESSING, ProcessingStage.QUEUED))
        assert await repo.list_videos(1, 20, None) == []

    asyncio.run(run())


def test_old_files_are_imported_once_and_left_unchanged(tmp_path: Path) -> None:
    done = progress(VideoStatus.PROCESSED, ProcessingStage.COMPLETED)
    write_old_files(tmp_path, video(VIDEO_A), done)
    write_old_files(tmp_path, video(VIDEO_B, day=2))
    before = {p: p.read_bytes() for p in tmp_path.rglob("*.json")}

    async def run() -> None:
        repo = open_repo(tmp_path)
        await repo.prepare()
        assert [v.id for v in await repo.list_videos(1, 20, None)] == [VIDEO_B, VIDEO_A]
        assert await repo.get_video_status(VIDEO_A) == done
        assert await repo.get_video_status(VIDEO_B) is None

        # A later start must not replace newer details with the old file
        await repo.save_video_metadata(video(VIDEO_A, filename="renamed.mp4"))
        repo = open_repo(tmp_path)
        await repo.prepare()
        assert (await repo.get_video_metadata(VIDEO_A)).filename == "renamed.mp4"

    asyncio.run(run())
    assert {p: p.read_bytes() for p in tmp_path.rglob("*.json")} == before


def test_deleted_video_is_not_imported_again(tmp_path: Path) -> None:
    write_old_files(tmp_path, video())

    async def run() -> list[VideoMetadata]:
        repo = open_repo(tmp_path)
        await repo.prepare()
        assert await repo.delete_video_data(VIDEO_A)
        repo = open_repo(tmp_path)
        await repo.prepare()
        return await repo.list_videos(1, 20, None)

    assert asyncio.run(run()) == []


def test_unreadable_old_file_does_not_stop_the_others(tmp_path: Path) -> None:
    write_old_files(tmp_path, video(VIDEO_B))
    (tmp_path / "metadata" / f"{VIDEO_A}.json").write_text("{not json")
    (tmp_path / "metadata" / "copy.json").write_text(video(VIDEO_A).model_dump_json())

    async def run() -> list[VideoMetadata]:
        repo = open_repo(tmp_path)
        await repo.prepare()
        return await repo.list_videos(1, 20, None)

    assert [v.id for v in asyncio.run(run())] == [VIDEO_B]


@pytest.mark.parametrize(("status", "stage"), [
    (VideoStatus.UPLOADED, ProcessingStage.QUEUED),
    (VideoStatus.PROCESSING, ProcessingStage.INITIATING),
])
def test_unfinished_work_is_marked_interrupted_after_a_restart(
        tmp_path: Path, status: VideoStatus, stage: ProcessingStage) -> None:
    async def run() -> tuple:
        repo = open_repo(tmp_path)
        await repo.save_video_metadata(video())
        await repo.set_video_status(VIDEO_A, progress(status, stage))
        running = await repo.get_video_status(VIDEO_A)
        repo = open_repo(tmp_path)
        await repo.prepare()
        return running, await repo.get_video_status(VIDEO_A)

    running, after = asyncio.run(run())
    assert running.status == status
    assert (after.status, after.message) == (VideoStatus.FAILED, "Processing was interrupted")


def test_newer_database_is_refused(tmp_path: Path) -> None:
    with sqlite3.connect(tmp_path / "catalogue.db") as db:
        db.execute("PRAGMA user_version = 99")
    db.close()
    with pytest.raises(RuntimeError, match="newer version"):
        Catalogue(tmp_path / "catalogue.db")


def test_stored_details_are_readable_json(tmp_path: Path) -> None:
    Catalogue(tmp_path / "catalogue.db").save_metadata(video())
    db = sqlite3.connect(tmp_path / "catalogue.db")
    row = db.execute("SELECT metadata FROM videos WHERE id = ?", (VIDEO_A,)).fetchone()
    db.close()
    assert json.loads(row[0])["filename"] == "talk.mp4"


def test_damaged_status_file_does_not_hide_the_video(tmp_path: Path) -> None:
    write_old_files(tmp_path, video())
    (tmp_path / "status").mkdir()
    (tmp_path / "status" / f"{VIDEO_A}.json").write_text("{not json")

    async def run() -> tuple:
        repo = open_repo(tmp_path)
        await repo.prepare()
        return await repo.get_video_metadata(VIDEO_A), await repo.get_video_status(VIDEO_A)

    assert asyncio.run(run()) == (video(), None)


class FakePipeline:
    """Stands in for Whisper and Gemini."""

    def __init__(self, error: str | None = None):
        self.error = error

    async def process(self, video_id: str, callback, **_: object) -> dict:
        await callback(ProcessingStage.TRANSCRIPTION, 0.4, "Transcribing")
        if self.error:
            raise RuntimeError(self.error)
        return {"success": True, "transcript": {"text": "hello", "segments": []}, "summary": "A greeting"}


@pytest.mark.parametrize(("error", "expected"), [(None, "processed"), ("no audio", "failed")])
def test_processing_result_is_recorded(tmp_path: Path, error: str | None, expected: str) -> None:
    async def run() -> tuple:
        repo = open_repo(tmp_path)
        await repo.save_video_metadata(video())
        service = VideoService(repo, LocalQueue(), None, FakePipeline(error))
        await service.start()
        await service.add_video_to_queue(VIDEO_A)
        for _ in range(100):
            if (await service.get_video_status(VIDEO_A)).status in ("processed", "failed"):
                break
            await asyncio.sleep(0.1)
        await service.end()
        repo = open_repo(tmp_path)
        await repo.prepare()
        return await repo.get_video_status(VIDEO_A), await repo.get_video_metadata(VIDEO_A)

    status, metadata = asyncio.run(run())
    assert (status.status, status.error) == (expected, error)
    assert "Transcribing" in [event.message for event in status.stages]
    assert metadata.status == expected
