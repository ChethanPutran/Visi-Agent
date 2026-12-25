"""Searching the transcript runs the embedding model, so it is kept off the event loop."""
import asyncio
import threading
from types import SimpleNamespace

from src.services.llm_service.app.agent.core.video_agent import VideoAnalyticsAgent


def test_a_question_searches_in_another_thread() -> None:
    searched: list = []

    def excerpts(*_: object, **__: object) -> list:
        searched.append(threading.current_thread())
        return []

    async def reply(_: dict) -> dict:
        return {"messages": [SimpleNamespace(text="yes")]}

    agent = VideoAnalyticsAgent.__new__(VideoAnalyticsAgent)
    agent.agent_executor = SimpleNamespace(ainvoke=reply)
    agent.search_tool_instance = SimpleNamespace(excerpts=excerpts, format=lambda found: "")

    result = asyncio.run(agent.chat("is it?", [{"role": "user", "content": "is it?"}], cite=True))

    assert result["answer"].startswith("yes")
    assert len(searched) == 2 and threading.main_thread() not in searched
