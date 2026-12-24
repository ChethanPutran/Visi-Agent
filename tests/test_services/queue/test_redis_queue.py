"""The Redis queue, against a throwaway Redis server started on a spare port.

Skipped if redis-server is not installed. A Redis that is already running is never touched.
"""
import asyncio
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Iterator

import pytest

from src.services.video_ingestion.app.handlers.video_service import VideoService
from src.shared.storage.providers.queue.redis_queue import RedisQueue
from tests.test_services.video.test_saved_jobs import Pipeline, settle
from tests.test_services.video.test_video_records import VIDEO_A, open_repo, video

REDIS_SERVER = shutil.which("redis-server")


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture(scope="module")
def port(tmp_path_factory: pytest.TempPathFactory) -> Iterator[int]:
    if REDIS_SERVER is None:
        pytest.skip("redis-server is not installed")
    number = free_port()
    folder: Path = tmp_path_factory.mktemp("redis")
    server = subprocess.Popen(
        [REDIS_SERVER, "--port", str(number), "--bind", "127.0.0.1", "--save", "", "--appendonly", "no",
         "--dir", str(folder)], stdout=subprocess.DEVNULL)
    try:
        for _ in range(100):
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", number)) == 0:
                    break
            time.sleep(0.1)
        yield number
    finally:
        server.terminate()
        server.wait(timeout=10)


def queue(port: int, name: str) -> RedisQueue:
    return RedisQueue(name, host="127.0.0.1", port=port)


def test_items_come_out_in_the_order_they_went_in(port: int) -> None:
    async def run() -> tuple:
        q = queue(port, "order")
        await q.push({"video_id": "a"})
        await q.push({"video_id": "b"})
        return await q.get_size(), await q.pop(), await q.pop(), await q.get_size()

    assert asyncio.run(run()) == (2, {"video_id": "a"}, {"video_id": "b"}, 0)


def test_empty_queue_returns_nothing_without_hanging(port: int) -> None:
    async def run() -> object:
        return await asyncio.wait_for(queue(port, "empty").pop(), timeout=5)

    assert asyncio.run(run()) is None


def test_waiting_for_an_item_does_not_block_the_server(port: int) -> None:
    async def run() -> int:
        q = queue(port, "idle")
        waiting = asyncio.create_task(q.pop())
        ticks = 0
        while not waiting.done():
            await asyncio.sleep(0.05)
            ticks += 1
        return ticks

    assert asyncio.run(run()) > 5


def test_health_and_clear(port: int) -> None:
    async def run() -> tuple:
        q = queue(port, "clear")
        await q.push({"video_id": "a"})
        return (await q.health_check())["healthy"], await q.clear(), await q.get_size()

    assert asyncio.run(run()) == (True, True, 0)


def test_unreachable_server_is_reported_as_unhealthy() -> None:
    async def run() -> dict:
        return await RedisQueue("none", host="127.0.0.1", port=free_port()).health_check()

    assert asyncio.run(run())["healthy"] is False


def test_a_video_is_processed_through_redis(port: int, tmp_path: Path) -> None:
    async def run() -> tuple:
        repo = open_repo(tmp_path)
        await repo.save_video_metadata(video())
        pipeline = Pipeline()
        service = VideoService(repo, queue(port, "jobs"), None, pipeline)
        await service.start()
        await service.add_video_to_queue(VIDEO_A)
        await settle(service, lambda: not repo.catalogue.has_job(VIDEO_A))
        await service.end()
        return len(pipeline.runs), (await service.get_video_status(VIDEO_A)).status

    assert asyncio.run(run()) == (1, "processed")
