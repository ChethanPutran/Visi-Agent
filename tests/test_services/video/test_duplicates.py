"""A video that is uploaded again is recognised, as the same file or as a re-encoded copy.

The chunker and the thumbnail step are stand-ins; nothing calls Whisper or Gemini.
"""
import asyncio
from io import BytesIO
from pathlib import Path

from fastapi import UploadFile

from src.services.video_ingestion.app.handlers.video_service import VideoService
from src.services.video_processing.app.processors.chunker import looks_like_copy
from src.shared.contracts.chunks import Chunk, Track
from src.shared.storage.providers.queue.local_queue import LocalQueue
from tests.test_services.video.test_saved_jobs import Pipeline
from tests.test_services.video.test_video_records import open_repo, video


def chunk(track: Track, position: int, start: float, end: float, fingerprint: str) -> Chunk:
    return Chunk(track=track, position=position, start=start, end=end, fingerprint=fingerprint)


SPEECH = [chunk(Track.SPEECH, 0, 0, 10, "f" * 32), chunk(Track.SPEECH, 1, 10, 20, "0" * 32)]
PICTURE = [chunk(Track.PICTURE, 0, 0, 20, "a" * 48)]
ORIGINAL = SPEECH + PICTURE
# Slightly different bits and times, as after re-encoding
REENCODED = [c.model_copy(update={"end": c.end + 0.2, "fingerprint": c.fingerprint[:-1] + "7"}) for c in ORIGINAL]
OTHER = [c.model_copy(update={"fingerprint": "5" * len(c.fingerprint)}) for c in ORIGINAL]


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


def test_one_cut_in_a_different_place_is_still_a_copy() -> None:
    """A real re-encode moved one speech cut to another pause, so two speech chunks no longer lined up."""
    def speech(*cuts: float) -> list[Chunk]:
        return [chunk(Track.SPEECH, i, a, b, f"{int(a):x}".zfill(2) * 16) for i, (a, b) in enumerate(zip(cuts, cuts[1:]))]

    picture = [chunk(Track.PICTURE, 0, 0, 96, "a" * 48)]
    assert looks_like_copy(speech(0, 26, 44, 68, 96) + picture, speech(0, 26, 31, 68, 96) + picture)


def test_what_counts_as_a_copy() -> None:
    assert looks_like_copy(REENCODED, ORIGINAL)
    assert not looks_like_copy(OTHER, ORIGINAL)
    assert not looks_like_copy([], [])
    assert not looks_like_copy(PICTURE, ORIGINAL)  # sound was removed
    assert not looks_like_copy(SPEECH + OTHER[2:], ORIGINAL)  # same words, different pictures
    assert not looks_like_copy(OTHER[:2] + PICTURE, ORIGINAL)  # same pictures, different sound
    longer = ORIGINAL + [chunk(Track.SPEECH, 2, 20, 30, "3" * 32), chunk(Track.PICTURE, 1, 20, 30, "3" * 48)]
    assert not looks_like_copy(ORIGINAL, longer)  # a cut-down version is not a copy
    assert not looks_like_copy(longer, ORIGINAL)
