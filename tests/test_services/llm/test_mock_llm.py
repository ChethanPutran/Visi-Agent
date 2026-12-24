"""With LLM_MOCK on, summaries and answers come from the transcript and Gemini is never set up."""
import asyncio
from types import SimpleNamespace

import pytest

from src.services.llm_service.app import llm_service
from src.services.llm_service.app.agent.core.mock_agent import MockVideoAgent
from src.shared.config.settings import Settings

TRANSCRIPT = {"text": "Welcome to the talk. Today we look at solar panels. " * 40}


class Store:
    def similarity_search(self, query: str, k: int = 5) -> list:
        return [SimpleNamespace(page_content="solar panels", metadata={"type": "speech", "start": 1, "end": 4})]


class RealAgent:
    def __init__(self, model: object):
        raise AssertionError("the real model was set up")


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> llm_service.LLMService:
    monkeypatch.setattr(llm_service, "VideoAnalyticsAgent", RealAgent)
    monkeypatch.setattr(llm_service.LLMService, "_instance", None)
    return llm_service.LLMService(None, mock=True)


def test_mock_is_off_unless_asked_for() -> None:
    assert Settings.model_fields["LLM_MOCK"].default is False


def test_summary_is_made_from_the_transcript(service: llm_service.LLMService) -> None:
    summary = asyncio.run(service.generate_summary("v", TRANSCRIPT))
    assert "Mock summary" in summary
    assert "solar panels" in summary
    assert len(summary) < 800


def test_answer_quotes_the_matching_excerpts(service: llm_service.LLMService) -> None:
    async def run() -> dict:
        agent = await service._get_agent("v")
        agent.load_video(Store())
        return await agent.chat("what is it about?", [])

    answer = asyncio.run(run())["answer"]
    assert "Mock answer" in answer
    assert "[speech 1s-4s] solar panels" in answer


def test_question_without_a_video_is_answered_too(service: llm_service.LLMService) -> None:
    assert "Mock answer" in asyncio.run(service.chat("hello", []))["answer"]


def test_real_agent_is_used_when_mock_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_service, "VideoAnalyticsAgent", RealAgent)
    monkeypatch.setattr(llm_service.LLMService, "_instance", None)
    service = llm_service.LLMService(None, mock=False)
    with pytest.raises(AssertionError, match="real model"):
        asyncio.run(service._get_agent("v"))


def test_mock_has_the_methods_the_service_calls() -> None:
    for name in ("load_video", "generate_summary", "query_video", "chat"):
        assert callable(getattr(MockVideoAgent, name))
