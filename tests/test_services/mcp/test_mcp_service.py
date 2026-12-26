"""A processed video is loaded once into a session; one that is not processed is refused."""
import asyncio

import pytest

from src.services.llm_service.app import llm_service
from src.services.llm_service.app.gate import OutboundGate
from tests.test_services.llm.test_multi_video import BREAD, SECRET, Repo, repo, sent  # noqa: F401  (fixtures)


def test_loading_a_video(repo: Repo, sent: list, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    async def transcript(video_id: str, format: str = "json") -> dict | None:
        if video_id != BREAD:
            return None
        return {"text": "Knead the dough.", "segments": [{"start": 0, "end": 4, "text": "Knead the dough."}]}

    monkeypatch.setattr(repo, "get_transcript", transcript)
    llm = llm_service.LLMService(repo, mock=False, gate=OutboundGate(repo.catalogue, 9))

    async def run() -> tuple:
        return await llm.load_video(BREAD), await llm.load_video(BREAD), await llm.load_video(SECRET)

    first, again, unprocessed = asyncio.run(run())

    assert first["success"] and again["success"] and "already loaded" in again["message"]
    assert not unprocessed["success"] and "not fully processed" in unprocessed["error"]
    assert list(llm.sessions) == [BREAD] and sent == []
