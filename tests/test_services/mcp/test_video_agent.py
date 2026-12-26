"""The agent answers a question with the matching lines of the transcript, using a stand-in model."""
import asyncio
from types import SimpleNamespace

from src.services.llm_service.app.agent.core.video_agent import VideoAnalyticsAgent
from src.services.llm_service.app.agent.tools.video_search import VideoSearchTool


def test_the_matching_lines_go_with_the_question() -> None:
    line = SimpleNamespace(metadata={"lines": [[0, 2.0, 6.0, "Bake it for an hour."]]})
    store = SimpleNamespace(similarity_search=lambda query, k: [line])
    received: list = []

    async def reply(request: dict) -> dict:
        received.extend(request["messages"])
        return {"messages": [SimpleNamespace(text="An hour.")]}

    agent = VideoAnalyticsAgent.__new__(VideoAnalyticsAgent)
    agent.agent_executor = SimpleNamespace(ainvoke=reply)
    agent.search_tool_instance = VideoSearchTool(store)

    result = asyncio.run(agent.chat("How long?", [{"role": "user", "content": "How long?"}]))

    assert result["answer"] == "An hour." and result["sources"][0]["start"] == 2.0
    assert "Bake it for an hour." in received[-1]["content"] and "How long?" in received[-1]["content"]
