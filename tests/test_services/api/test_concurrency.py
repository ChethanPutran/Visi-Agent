"""Answers and recreations that are made at the same time are all kept."""
import asyncio
from types import SimpleNamespace

from src.services.query_services.app.handlers.query_service import QueryService


class Chats:
    def __init__(self) -> None:
        self.saved: list = []

    async def get_chat_history(self, video_id: str) -> list:
        await asyncio.sleep(0)
        return list(self.saved)

    async def save_chat_history(self, video_id: str, messages: list) -> None:
        await asyncio.sleep(0)
        self.saved = list(messages)


def test_questions_asked_together_are_both_kept() -> None:
    async def chat(question: str, **_: object) -> dict:
        await asyncio.sleep(0.01)
        return {"answer": f"about {question}"}

    async def known(video_id: str) -> object:
        return object()

    chats = Chats()
    service = QueryService(SimpleNamespace(chat=chat, video_repo=SimpleNamespace(get_video_metadata=known)), chats)

    async def run() -> None:
        await asyncio.gather(*(service.ask_question("v", q, False, 5) for q in ("one", "two")))

    asyncio.run(run())
    assert sorted(m["content"] for m in chats.saved if m["role"] == "assistant") == ["about one", "about two"]
    assert [m["role"] for m in chats.saved] == ["system", "user", "assistant", "user", "assistant"]
