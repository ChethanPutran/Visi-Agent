"""With LLM_MOCK on, summaries and answers come from the transcript and Gemini is never set up."""
import asyncio
from types import SimpleNamespace

import pytest

from src.services.llm_service.app import llm_service
from src.services.llm_service.app.agent.core.local_agent import LocalAgent
from src.shared.config.settings import Settings

TRANSCRIPT = {"text": "Welcome to the talk. Today we look at solar panels. " * 40}


class Store:
    def similarity_search(self, query: str, k: int = 5) -> list:
        return [SimpleNamespace(page_content="solar panels", metadata={"lines": [[0, 1, 4, "solar panels"]]})]


class RealAgent:
    def __init__(self, model: object):
        raise AssertionError("the real model was set up")


class Open:
    """A gate that allows the video."""

    handler, daily_limit = None, 50

    def allows(self, video_id: str) -> bool:
        return True

    def remaining(self) -> int:
        return 50


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> llm_service.LLMService:
    monkeypatch.setattr(llm_service, "VideoAnalyticsAgent", RealAgent)
    monkeypatch.setattr(llm_service.LLMService, "_instance", None)
    return llm_service.LLMService(None, mock=True, gate=Open())


def test_mock_is_off_unless_asked_for() -> None:
    assert Settings.model_fields["LLM_MOCK"].default is False


def test_summary_is_made_from_the_transcript(service: llm_service.LLMService) -> None:
    summary = asyncio.run(service.generate_summary("v", TRANSCRIPT))
    assert "Mock summary" in summary
    assert "solar panels" in summary
    assert len(summary) < 800


def test_answer_quotes_the_matching_excerpts() -> None:
    async def run() -> dict:
        agent = LocalAgent("Mock answer (Gemini was not called).")
        agent.load_video(Store())
        return await agent.chat("what is it about?", [])

    answer = asyncio.run(run())["answer"]
    assert "Mock answer" in answer
    assert "[transcript 1s-4s] solar panels" in answer


def test_real_agent_is_used_when_mock_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_service, "VideoAnalyticsAgent", lambda model, callbacks: RealAgent(model))
    monkeypatch.setattr(llm_service.LLMService, "_instance", None)
    service = llm_service.LLMService(None, mock=False, gate=Open())
    with pytest.raises(AssertionError, match="real model"):
        asyncio.run(service._get_agent("v"))


def test_local_agent_has_the_methods_the_service_calls() -> None:
    for name in ("load_video", "generate_summary", "query_video", "chat"):
        assert callable(getattr(LocalAgent, name))
