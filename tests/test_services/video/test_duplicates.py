"""A video that is uploaded again is recognised, as the same file or as a re-encoded copy.

The chunker and the thumbnail step are stand-ins; nothing calls Whisper or Gemini.
"""
import asyncio
from io import BytesIO
from pathlib import Path

import pytest
from fastapi import UploadFile

from src.services.video_ingestion.app.handlers.video_service import VideoService
from src.services.video_processing.app.processors.chunker import looks_like_copy
from src.shared.contracts.chunks import Chunk, Track
from src.shared.storage.providers.queue.local_queue import LocalQueue
from tests.test_services.video.test_saved_jobs import Pipeline
from tests.test_services.video.test_video_records import open_repo, video


def chunk(track: Track, position: int, start: float, end: float, fingerprint: str) -> Chunk:
    return Chunk(track=track, position=position, start=start, end=end, fingerprint=fingerprint)


SOUND = [chunk(Track.SOUND, i, i * 5, i * 5 + 5, f"{i:02x}" * 16) for i in range(20)]
PICTURE = [chunk(Track.PICTURE, i, i * 5, i * 5 + 5, f"{i:02x}" * 24) for i in range(20)]
ORIGINAL = SOUND + PICTURE


def changed(chunks: list[Chunk], count: int) -> list[Chunk]:
    """The same chunks with `count` of them replaced."""
    return [c.model_copy(update={"fingerprint": "5a" * (len(c.fingerprint) // 2)}) if i < count else c
            for i, c in enumerate(chunks)]


# Slightly different bits and times, as after re-encoding
REENCODED = [c.model_copy(update={"end": c.end + 0.2, "fingerprint": c.fingerprint[:-1] + "7"}) for c in ORIGINAL]
OTHER = changed(SOUND, 20) + changed(PICTURE, 20)


class Uploads(Pipeline):
    """Stand-in for the thumbnail and details step of an upload."""

    async def get_metadata(self, video_path: str, video_id: str, file: UploadFile):
        return video(video_id, storage_path=video_path, filename=file.filename, original_filename=file.filename)


def upload(name: str, content: bytes) -> UploadFile:
    return UploadFile(BytesIO(content), filename=name)


def server(folder: Path, chunks: dict[bytes, list[Chunk]] | None = None) -> VideoService:
    """A service whose chunker answers according to the content of the file."""
    return VideoService(open_repo(folder), LocalQueue(), None, Uploads(),
                        lambda path: (chunks or {}).get(Path(path).read_bytes(), []))


def stored_videos(folder: Path) -> int:
    return len(list((folder / "videos").iterdir()))


def test_the_same_file_is_not_stored_twice(tmp_path: Path) -> None:
    async def run() -> tuple:
        service = server(tmp_path)
        first = await service.upload_video(upload("talk.mp4", b"content"))
        again = await service.upload_video(upload("renamed.mp4", b"content"))
        return first, again, service.repository.catalogue.list_metadata()

    first, again, videos = asyncio.run(run())
    assert (first.duplicate, again.duplicate) == (False, True)
    assert again.metadata.id == first.metadata.id
    assert again.metadata.filename == "talk.mp4"
    assert len(videos) == 1
    assert stored_videos(tmp_path) == 1


def test_identical_files_uploaded_at_once_are_stored_once(tmp_path: Path) -> None:
    async def run() -> list:
        service = server(tmp_path)
        return await asyncio.gather(*(service.upload_video(upload("t.mp4", b"content")) for _ in range(3)))

    results = asyncio.run(run())
    assert len({r.metadata.id for r in results}) == 1
    assert stored_videos(tmp_path) == 1


def test_videos_uploaded_earlier_are_recognised_too(tmp_path: Path) -> None:
    async def run() -> tuple:
        old = tmp_path / "old.mp4"
        old.write_bytes(b"content")
        repo = open_repo(tmp_path)
        await repo.save_video_metadata(video(storage_path=str(old)))  # recorded without a hash
        await repo.prepare()
        return await server(tmp_path).upload_video(upload("t.mp4", b"content"))

    assert asyncio.run(run()).duplicate


def test_a_reencoded_copy_is_kept_and_reported(tmp_path: Path) -> None:
    async def run() -> tuple:
        service = server(tmp_path, {b"original": ORIGINAL, b"copy": REENCODED, b"other": OTHER})
        first = await service.upload_video(upload("talk.mp4", b"original"))
        other = await service.upload_video(upload("other.mp4", b"other"))
        copy = await service.upload_video(upload("small.mp4", b"copy"))
        return first, other, copy

    first, other, copy = asyncio.run(run())
    assert other.similar is None
    assert not copy.duplicate
    assert copy.similar.id == first.metadata.id
    assert stored_videos(tmp_path) == 3


def test_what_counts_as_a_copy() -> None:
    assert looks_like_copy(REENCODED, ORIGINAL)
    assert looks_like_copy(changed(SOUND, 1) + PICTURE, ORIGINAL)  # one window in twenty
    assert not looks_like_copy(OTHER, ORIGINAL)
    assert not looks_like_copy([], [])
    assert not looks_like_copy(PICTURE, ORIGINAL)  # sound was removed
    longer = ORIGINAL + [chunk(Track.SOUND, i, i * 5, i * 5 + 5, "3c" * 16) for i in range(20, 25)]
    assert not looks_like_copy(ORIGINAL, longer)  # a cut-down version is not a copy
    assert not looks_like_copy(longer, ORIGINAL)


@pytest.mark.parametrize("edited", [SOUND + changed(PICTURE, 3), changed(SOUND, 3) + PICTURE])
def test_a_15_percent_edit_of_either_track_is_not_a_copy(edited: list[Chunk]) -> None:
    assert not looks_like_copy(edited, ORIGINAL)
    assert not looks_like_copy(ORIGINAL, edited)


def test_speech_cuts_do_not_decide_it() -> None:
    """A re-encode can move a speech cut; the sound windows are at fixed times."""
    moved = [chunk(Track.SPEECH, 0, 0, 31, "a" * 32)]
    assert looks_like_copy(ORIGINAL + moved, ORIGINAL + [chunk(Track.SPEECH, 0, 0, 44, "b" * 32)])


def test_a_video_whose_file_is_gone_does_not_count(tmp_path: Path) -> None:
    async def run() -> tuple:
        service = server(tmp_path, {b"original": ORIGINAL, b"copy": REENCODED})
        first = await service.upload_video(upload("t.mp4", b"original"))
        Path(first.metadata.storage_path).unlink()
        again = await service.upload_video(upload("t.mp4", b"original"))
        Path(again.metadata.storage_path).unlink()
        copy = await service.upload_video(upload("c.mp4", b"copy"))
        return again, copy

    again, copy = asyncio.run(run())
    assert not again.duplicate
    assert copy.similar is None
