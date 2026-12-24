"""Stands in for VideoAnalyticsAgent when LLM_MOCK is on, so the app can be used without calling Gemini.

It only quotes the transcript. Search over the transcript is local, so that part behaves as it really does.
"""
from typing import List, Optional

from src.shared.storage.base import VectorStore

from ..tools import VideoSearchTool

SUMMARY_CHARACTERS = 600


class MockVideoAgent:
    """Has the same methods as VideoAnalyticsAgent."""

    def __init__(self) -> None:
        self.video_metadata = {"status": "idle"}
        self.search_tool_instance: Optional[VideoSearchTool] = None

    def load_video(self, vector_store: VectorStore) -> None:
        self.search_tool_instance = VideoSearchTool(vector_store)

    async def generate_summary(self, video_id: str, transcript: dict, frames_data: Optional[List[dict]] = None) -> str:
        text = transcript.get("text", "").strip()
        start = text[:SUMMARY_CHARACTERS] + ("..." if len(text) > SUMMARY_CHARACTERS else "")
        return f"**Mock summary (Gemini was not called).** The transcript begins:\n\n{start or 'No speech.'}"

    async def chat(self, question: str, chat_history: List[dict]) -> dict:
        return {"answer": self._answer(question)}

    async def query_video(self, question: str) -> dict:
        return {"answer": self._answer(question)}

    def _answer(self, question: str) -> str:
        if not self.search_tool_instance:
            return "Mock answer (Gemini was not called). No video is selected."
        excerpts = self.search_tool_instance.search(question)
        return f"Mock answer (Gemini was not called). Closest parts of the transcript:\n\n{excerpts}"
