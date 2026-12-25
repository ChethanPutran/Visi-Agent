"""Small talk is answered without searching or calling a model; questions about videos are not mistaken for it."""
import asyncio

import pytest

from src.services.llm_service.app import llm_service, small_talk
from src.services.llm_service.app.gate import OutboundGate
from tests.test_services.llm.test_multi_video import BIKE, BREAD, Repo, repo, sent  # noqa: F401  (fixtures)


@pytest.mark.parametrize("message", ["Hi!", "hello there", "Thank you so much.", "What you can do for me",
                                     "what can you do?", "help"])
def test_small_talk_is_recognised(message: str) -> None:
    assert small_talk.reply_to(message)


@pytest.mark.parametrize("message", ["What can you do for the cafe?", "Who are you in the video?",
                                     "Hi, when does the bread bake?", "help me fix the bike chain", "bye the oven"])
def test_questions_are_left_alone(message: str) -> None:
    assert small_talk.reply_to(message) is None


@pytest.mark.parametrize("video_id", [BREAD, None])
def test_no_model_call_is_made(repo: Repo, sent: list, video_id: str) -> None:  # noqa: F811
    llm = llm_service.LLMService(repo, mock=False, gate=OutboundGate(repo.catalogue, 5))
    asked = llm.chat("hello", [], video_id) if video_id else llm.chat_across("hello", [BREAD, BIKE])
    result = asyncio.run(asked)
    assert result["answer"].startswith("Hello.") and not result.get("sources")
    assert sent == [] and llm.gate.remaining() == 5
