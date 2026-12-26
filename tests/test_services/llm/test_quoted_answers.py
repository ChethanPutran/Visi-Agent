"""An answer that only quotes the transcript says the quotes may not answer the question (ISS-0037)."""
import asyncio

from src.services.llm_service.app.agent.core.local_agent import LocalAgent


class Found:
    def excerpts(self, question: str) -> list:
        return []

    def search(self, question: str) -> str:
        return "[transcript 0.0s-4.0s] The bakery opens at six."


def test_quotes_are_not_presented_as_the_answer() -> None:
    agent = LocalAgent("Mock answer (no model was called).")
    agent.search_tool_instance = Found()
    answer = asyncio.run(agent.chat("Who won the match?", []))["answer"]
    assert "may not answer the question" in answer and "bakery" in answer
