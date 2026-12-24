"""Queued and interrupted processing survives a restart.

Everything runs in a temporary folder. Whisper, ffmpeg and Gemini are replaced by stand-ins.
"""
import asyncio
import sqlite3
from pathlib import Path

import pytest

from src.services.video_ingestion.app.handlers.video_service import VideoService
from src.services.video_processing.app.contracts.schemas import ProcessingStage
from src.services.video_processing.app.processors.video_pipeline import VideoPipeline
from src.shared.storage.providers.queue.local_queue import LocalQueue
from src.shared.storage.repository.catalogue import Catalogue
from tests.test_services.video.test_video_records import VIDEO_A, open_repo, video

TRANSCRIPT = {"text": "hello", "segments": []}


class Pipeline:
    """Stand-in that saves results as the real one does, and can hang or fail after a chosen step."""

    def __init__(self, stop_after: str | None = None, error: str | None = None):
        self.stop_after, self.error = stop_after, error
        self.runs: list[dict] = []

    async def process(self, video_id: str, callback, enable_vision_analysis: bool, transcript=None, summary=None,
                      on_transcript=None, on_summary=None, **_: object) -> dict:
        self.runs.append({"transcript": transcript, "summary": summary, "vision": enable_vision_analysis})
        await callback(ProcessingStage.TRANSCRIPTION, 0.3, "Transcribing")
        for step, saved, save, value in (("transcript", transcript, on_transcript, TRANSCRIPT),
                                         ("summary", summary, on_summary, "A greeting")):
            if saved is None:
                await save(value)
            if self.stop_after == step:
                await asyncio.Event().wait()  # never finishes, so only a shutdown ends it
        if self.error:
            raise RuntimeError(self.error)
        return {"success": True, "transcript": TRANSCRIPT, "summary": "A greeting"}


async def server(folder: Path, pipeline: Pipeline) -> VideoService:
    """What a newly started server does with the files in the folder."""
    repo = open_repo(folder)
    await repo.prepare()
    return VideoService(repo, LocalQueue(), None, pipeline)


async def settle(service: VideoService, condition) -> None:
    for _ in range(100):
        if condition():
            return
        await asyncio.sleep(0.1)
    raise AssertionError("timed out")


async def queue_video(folder: Path, vision: bool = True) -> None:
    """Queue a video on a server that stops before any worker runs."""
    service = await server(folder, Pipeline())
    await service.repository.save_video_metadata(video())
    await service.add_video_to_queue(VIDEO_A, enable_vision_analysis=vision)


async def run_until_stopped(folder: Path, pipeline: Pipeline) -> VideoService:
    """Start a server, wait for the job to begin, then shut the server down during it."""
    service = await server(folder, pipeline)
    await service.start()
    await settle(service, lambda: pipeline.runs)
    await asyncio.sleep(1)
    await service.end()
    return service


async def run_to_the_end(folder: Path, pipeline: Pipeline) -> VideoService:
    service = await server(folder, pipeline)
    await service.start()
    await asyncio.sleep(0)
    await settle(service, lambda: not service.repository.catalogue.has_job(VIDEO_A))
    await service.end()
    return service


def test_queued_video_is_processed_after_a_restart(tmp_path: Path) -> None:
    async def run() -> tuple:
        await queue_video(tmp_path, vision=False)
        pipeline = Pipeline()
        service = await run_to_the_end(tmp_path, pipeline)
        return pipeline.runs, await service.get_video_status(VIDEO_A)

    runs, status = asyncio.run(run())
    assert runs == [{"transcript": None, "summary": None, "vision": False}]
    assert status.status == "processed"


@pytest.mark.parametrize(("stop_after", "summary"), [("transcript", None), ("summary", "A greeting")])
def test_retry_reuses_what_was_already_saved(tmp_path: Path, stop_after: str, summary: str | None) -> None:
    async def run() -> tuple:
        await queue_video(tmp_path)
        stopped = await run_until_stopped(tmp_path, Pipeline(stop_after=stop_after))
        interrupted = await stopped.get_video_status(VIDEO_A)
        pipeline = Pipeline()
        service = await run_to_the_end(tmp_path, pipeline)
        return interrupted, pipeline.runs, await service.get_video_status(VIDEO_A)

    interrupted, runs, final = asyncio.run(run())
    assert interrupted.status == "processing"  # a shutdown must not look like success
    assert runs == [{"transcript": TRANSCRIPT, "summary": summary, "vision": True}]
    assert final.status == "processed"


def test_interrupted_video_is_retried_only_twice(tmp_path: Path) -> None:
    async def run() -> tuple:
        await queue_video(tmp_path)
        for _ in range(3):
            pipeline = Pipeline(stop_after="transcript")
            await run_until_stopped(tmp_path, pipeline)
            assert len(pipeline.runs) == 1
        service = await server(tmp_path, Pipeline())
        return service.repository.catalogue.has_job(VIDEO_A), await service.get_video_status(VIDEO_A)

    has_job, status = asyncio.run(run())
    assert not has_job
    assert status.status == "failed"
    assert "3 times" in status.error


def test_queueing_by_hand_starts_again_without_old_results(tmp_path: Path) -> None:
    async def run() -> list:
        await queue_video(tmp_path)
        await run_to_the_end(tmp_path, Pipeline())
        service = await server(tmp_path, Pipeline())
        await service.add_video_to_queue(VIDEO_A)
        pipeline = Pipeline()
        await run_to_the_end(tmp_path, pipeline)
        return pipeline.runs

    assert asyncio.run(run()) == [{"transcript": None, "summary": None, "vision": True}]


def test_failure_is_not_retried(tmp_path: Path) -> None:
    async def run() -> tuple:
        await queue_video(tmp_path)
        await run_to_the_end(tmp_path, Pipeline(error="no audio"))
        pipeline = Pipeline()
        service = await server(tmp_path, pipeline)
        await service.start()
        await asyncio.sleep(1.5)
        await service.end()
        return pipeline.runs, await service.get_video_status(VIDEO_A)

    runs, status = asyncio.run(run())
    assert runs == []
    assert (status.status, status.error) == ("failed", "no audio")


def test_asking_twice_processes_once(tmp_path: Path) -> None:
    async def run() -> int:
        await queue_video(tmp_path)
        service = await server(tmp_path, pipeline := Pipeline())
        await service.add_video_to_queue(VIDEO_A)
        await service.start()
        await asyncio.sleep(3)
        await service.end()
        return len(pipeline.runs)

    assert asyncio.run(run()) == 1


def test_asking_again_while_running_changes_nothing(tmp_path: Path) -> None:
    async def run() -> tuple:
        await queue_video(tmp_path)
        pipeline = Pipeline(stop_after="transcript")
        service = await server(tmp_path, pipeline)
        await service.start()
        await settle(service, lambda: pipeline.runs)
        await asyncio.sleep(1)
        before = await service.get_video_status(VIDEO_A)
        await service.add_video_to_queue(VIDEO_A)
        after = await service.get_video_status(VIDEO_A)
        await service.end()
        return before, after

    before, after = asyncio.run(run())
    assert before == after


def test_deleting_a_video_removes_its_job(tmp_path: Path) -> None:
    async def run() -> bool:
        await queue_video(tmp_path)
        repo = open_repo(tmp_path)
        await repo.delete_video_data(VIDEO_A)
        return repo.catalogue.has_job(VIDEO_A)

    assert asyncio.run(run()) is False


def test_first_version_database_is_upgraded(tmp_path: Path) -> None:
    Catalogue(tmp_path / "catalogue.db").save_metadata(video())
    db = sqlite3.connect(tmp_path / "catalogue.db")
    db.execute("DROP TABLE jobs")
    db.execute("PRAGMA user_version = 1")
    db.close()

    catalogue = Catalogue(tmp_path / "catalogue.db")
    assert catalogue.add_job(VIDEO_A, vision=True)
    assert catalogue.get_metadata(VIDEO_A) == video()


def real_pipeline(transcribe, summarise) -> VideoPipeline:
    """The real pipeline without loading any model."""
    pipeline = VideoPipeline.__new__(VideoPipeline)

    async def extract_audio(_: str) -> str:
        return ""

    async def process_frames(*_: object) -> None:
        return None

    pipeline.extract_audio = extract_audio
    pipeline.transcriber = type("T", (), {"transcribe_audio": staticmethod(transcribe)})()
    pipeline.video_processor = type("V", (), {"process_video": staticmethod(process_frames)})()
    pipeline.generate_summary = summarise
    return pipeline


def unexpected(*_: object) -> None:
    raise AssertionError("saved work was done again")


def test_real_pipeline_passes_on_a_shutdown() -> None:
    async def hang(*_: object) -> str:
        await asyncio.Event().wait()

    async def run() -> None:
        task = asyncio.create_task(real_pipeline(lambda _: TRANSCRIPT, hang).process("v.mp4", VIDEO_A))
        await asyncio.sleep(0.5)
        task.cancel()
        await task

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(run())


def test_real_pipeline_does_not_repeat_saved_work() -> None:
    async def never(*_: object) -> str:
        unexpected()

    result = asyncio.run(real_pipeline(unexpected, never).process(
        "v.mp4", VIDEO_A, transcript=TRANSCRIPT, summary="Saved"))
    assert (result["transcript"], result["summary"]) == (TRANSCRIPT, "Saved")
