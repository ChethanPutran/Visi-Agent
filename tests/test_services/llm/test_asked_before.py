"""Asking what was just asked is answered from the chat, without a search or a model (ISS-0069)."""
import asyncio

import pytest

from src.services.llm_service.app.llm_service import LLMService

HISTORY = [{"role": "system", "content": "rules"}, {"role": "user", "content": "When does it open?"},
           {"role": "assistant", "content": "At six."}]


@pytest.mark.parametrize("question", ["What did I just ask you?", "what did i ask earlier", "What was my last question?"])
def test_the_earlier_question_is_given(question: str) -> None:
    service = object.__new__(LLMService)  # nothing is loaded, so any search or model call would fail
    history = HISTORY + [{"role": "user", "content": question}]
    reply = asyncio.run(service.chat(question, history, "v"))
    assert reply == {"success": True, "answer": "You asked: “When does it open?”"}


def test_nothing_asked_yet() -> None:
    question = "What did I just ask?"
    reply = asyncio.run(object.__new__(LLMService).chat(question, [{"role": "user", "content": question}], "v"))
    assert "not asked anything else" in reply["answer"]


def test_a_question_about_the_video_is_not_taken() -> None:
    from src.services.llm_service.app import small_talk
    for question in ("What did the host ask?", "What was the last question in the quiz?", "What did I ask for in the video?"):
        assert small_talk.asked_before(question, HISTORY) is None
