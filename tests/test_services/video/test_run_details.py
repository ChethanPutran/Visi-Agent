"""Each processing run records its model calls, and its details are read without calling a model."""
import asyncio
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.language_models import FakeListChatModel

from src.services.api_gateway.app.dependencies.services import get_video_service
from src.services.api_gateway.app.routes.video_routes import router
from src.services.llm_service.app.gate import OutboundGate
from src.services.video_ingestion.app.handlers.video_service import VideoService
from src.shared.contracts.video_metadata import VideoPolicy
from src.shared.storage.providers.queue.local_queue import LocalQueue
from tests.test_services.video.test_video_records import VIDEO_A, open_repo, video


class Pipeline:
    """Makes one call that is allowed and one that the daily limit refuses."""

    def __init__(self, gate: OutboundGate) -> None:
        self.gate = gate

    async def process(self, video_id: str, **_: object) -> dict:
        model = FakeListChatModel(responses=["ok"], callbacks=[self.gate.handler])
        for what in ("video frames", "transcript"):
            try:
                with self.gate.sending(video_id, what):
                    await model.ainvoke("hello")
            except Exception:
                pass
        return {"success": True, "transcript": {"text": "hello", "segments": [{"start": 0, "end": 2, "text": "hello"}]}}


def test_a_run_keeps_its_model_calls_and_shows_its_details(tmp_path: Path) -> None:
    async def run() -> VideoService:
        repo = open_repo(tmp_path)
        await repo.save_video_metadata(video().model_copy(update={"policy": VideoPolicy.TEXT}))
        gate = OutboundGate(repo.catalogue, 1)
        service = VideoService(repo, LocalQueue(), type("Llm", (), {"gate": gate, "forget": lambda *a: None})(),
                               Pipeline(gate))
        await service.start()
        await service.add_video_to_queue(VIDEO_A)
        for _ in range(100):
            if (await service.get_video_status(VIDEO_A)).status in ("processed", "failed"):
                break
            await asyncio.sleep(0.1)
        await service.end()
        return service

    service = asyncio.run(run())
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_video_service] = lambda: service
    client = TestClient(app)

    details = client.get(f"/{VIDEO_A}/details").json()
    sent, refused = details["status"]["calls"]
    assert (sent["what"], sent["error"]) == ("video frames", None) and sent["seconds"] is not None
    assert refused["what"] == "transcript" and refused["error"].startswith("Not sent") and refused["seconds"] is None
    assert details["transcript"] == [{"start": 0, "end": 2, "text": "hello"}]
    assert details["summary"] is None  # looking does not make one
    assert client.get(f"/{VIDEO_A}/status").json()["calls"] == details["status"]["calls"]
    assert client.get("/00000000-0000-0000-0000-000000000000/details").status_code == 404


@pytest.mark.parametrize("fails", [True, False])
def test_the_gate_records_how_a_call_ended(tmp_path: Path, fails: bool) -> None:
    repo = open_repo(tmp_path)
    asyncio.run(repo.save_video_metadata(video().model_copy(update={"policy": VideoPolicy.TEXT})))
    gate, calls = OutboundGate(repo.catalogue, 5), []

    class Broken(FakeListChatModel):
        def _call(self, *args: object, **kwargs: object) -> str:
            raise TimeoutError("it quoted the transcript")

    model = (Broken if fails else FakeListChatModel)(responses=["ok"], callbacks=[gate.handler])
    with gate.recording(calls), gate.sending(VIDEO_A, "transcript"):
        try:
            model.invoke("hello")
        except TimeoutError:
            pass
    assert [c.error for c in calls] == (["TimeoutError"] if fails else [None])  # the message is not kept
