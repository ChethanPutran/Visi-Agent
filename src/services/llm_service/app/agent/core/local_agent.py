"""Answers without a model, by quoting the transcript. Search over the transcript is local.

Used when nothing may be sent for a video, when the daily limit is used up, and in mock mode.
"""
from typing import List, Optional

from src.shared.storage.base import VectorStore

from ..tools import VideoSearchTool

SUMMARY_CHARACTERS = 600


class LocalAgent:
    """Has the same methods as VideoAnalyticsAgent. `note` tells the user why the answer is only quotes."""

    def __init__(self, note: str) -> None:
        self.note = note
        self.video_metadata = {"status": "idle"}
        self.search_tool_instance: Optional[VideoSearchTool] = None

    def load_video(self, vector_store: VectorStore) -> None:
        self.search_tool_instance = VideoSearchTool(vector_store)

    async def generate_summary(self, video_id: str, transcript: dict, frames_data: Optional[List[dict]] = None) -> str:
        text = transcript.get("text", "").strip()
        start = text[:SUMMARY_CHARACTERS] + ("..." if len(text) > SUMMARY_CHARACTERS else "")
        return f"**{self.note}** The transcript begins:\n\n{start or 'No speech.'}"

    async def chat(self, question: str, chat_history: List[dict], record: str = "", cite: bool = False) -> dict:
        # Quotes already carry their times, so `cite` changes nothing here
        found = self.search_tool_instance.excerpts(question) if self.search_tool_instance else []
        return {"answer": f"{self.note}\n\n{record}" if record else self._answer(question), "sources": found}

    async def query_video(self, question: str) -> dict:
        return {"answer": self._answer(question)}

    def _answer(self, question: str) -> str:
        if not self.search_tool_instance:
            return f"{self.note} No video is selected."
        return f"{self.note} Closest parts of the transcript, which may not answer the question:\n\n{self.search_tool_instance.search(question)}"
