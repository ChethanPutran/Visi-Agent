import asyncio
import base64
from collections import defaultdict
from datetime import datetime
from typing import Dict, Any, List, Tuple

from src.shared.storage.repository.chat_repository import ChatRepository
from src.shared.logging.logger import get_logger
from src.services.llm_service.app.llm_service import LLMService, UnknownVideo
from src.services.llm_service.app import small_talk
from src.shared.storage.repository.video_repository import LIBRARY_CHAT

logger = get_logger(__name__)

EXCHANGES = 5  # how much of the chat across videos is sent with a question
NOT_BUILT = "This kind of query is not built yet (ISS-0014). Ask your question with /api/v1/query/ask."

class QueryService:
    """Service for handling query operations"""

    def __init__(self, llm_service: LLMService, repository: ChatRepository):
        # Initialize any required resources, e.g., database connections
        self.llm_service = llm_service
        self.repository = repository
        # One writer of a chat at a time, so that answers arriving together are all kept
        self._writing: Dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def initialize(self):
        """Initialize any resources if needed"""
        logger.info("Initializing QueryService")

    async def execute_query(self, query: str) -> dict:
        """Execute a query and return results"""
        # Placeholder implementation
        # In a real implementation, this would interact with a database or search engine
        return {"query": query, "results": []}

    async def health_check(self) -> Dict[str, Any]:
        """Service health check"""
        return {
            "healthy": True,
            "service": "query_service",
            "timestamp": datetime.now()
        }

    async def ask_question(self,
                           video_id: str,
                           question: str,
                           include_timestamps: bool,
                           max_results: int,
                           cite: bool = False
                           ):
        await self._require_video(video_id)
        history = await self.repository.get_chat_history(video_id)  

        if history:
            messages = history + [
                {"role": "user", "content": question}
            ]
        else:
            messages = [
                {"role": "system", "content": f"You are an assistant that answers questions in 1-2 sentences."},
                {"role": "user", "content": question}
            ]
            
        result = await self.llm_service.chat(
            question=question,
            chat_history=self._for_model(video_id, messages),
            video_id=video_id,
            cite=cite)
        
        if result.get("error"):
            # Surface the failure and keep it out of the chat history
            raise RuntimeError(result["error"])
        result["answer"] = result.get("answer") or "No answer found"

        if include_timestamps and "timestamps" not in result:
            result["timestamps"] = result.get("timestamps", [])
            
        result["confidence"] = result.get("confidence", 0.0)
        result["sources"] = result.get("sources", [])

        await self._save_exchange(video_id, question, self._reply(result["answer"], result["sources"]))

        return result
    
    async def _require_video(self, video_id: str) -> None:
        """A chat is kept under the video's ID, so nothing but the ID of a video in the library may name one."""
        if await self.llm_service.video_repo.get_video_metadata(video_id) is None:
            raise UnknownVideo("Video not found")

    @staticmethod
    def _reply(answer: str, sources: list, frames: bool = False) -> dict:
        """A saved answer, with the times behind it so that they can be shown again."""
        # An answer given what is shown on screen is marked, so that it is held back if the video stops being Full
        frames = frames or any("(seen)" in source.get("text", "") for source in sources)
        reply = {"role": "assistant", "content": answer,
                 "sources": [{key: source[key] for key in ("video_id", "start", "end")} for source in sources]}
        return {**reply, "frames": True} if frames else reply

    def _for_model(self, video_id: str, messages: list) -> list:
        """The chat as a model may see it: words only, and nothing read from frames unless the video is still Full."""
        kept: list = []
        for message in messages:
            if message.get("frames") and not self.llm_service.gate.allows_frames(video_id):
                kept.pop()  # its question
                continue
            kept.append({"role": message["role"], "content": message["content"]})
        return kept

    async def look(self, question: str, sources: list, video_id: str | None) -> dict:
        if video_id:
            await self._require_video(video_id)
        result = await self.llm_service.look(question, sources)
        if video_id:
            reply = self._reply(result["answer"], result["sources"], frames=True)
            # `frames` holds the answer back; `looked` says on the page that the frames were read again
            await self._save_exchange(video_id, question, {**reply, "looked": True})
        return result

    async def find_item(self, video_id: str, at: float, box: dict) -> dict:
        found = await self.llm_service.find_item(video_id, at, box)
        return {**found, "picture": self._data_url(found["picture"])}

    async def preview_item(self, video_id: str, at: float, box: dict) -> dict:
        return {"picture": self._data_url(await self.llm_service.item_crop(video_id, at, box))}

    @staticmethod
    def _data_url(jpeg: bytes) -> str:
        return f"data:image/jpeg;base64,{base64.b64encode(jpeg).decode('ascii')}"

    async def recreate(self, source: dict, video_id: str | None) -> dict:
        if video_id:
            await self._require_video(video_id)
        result = await self.llm_service.recreate(source["video_id"], source["start"], source["end"])
        if video_id:
            minutes, seconds = divmod(int(result["at"]), 60)
            reply = self._reply(result["content"], [source], frames=True)
            await self._save_exchange(video_id, f"Recreate what is shown at {minutes}:{seconds:02d}",
                                      {**reply, "recreated": result["at"]})
        return result

    async def _save_exchange(self, video_id: str, question: str, reply: dict) -> None:
        async with self._writing[video_id]:
            # Read again here: other answers may have been saved while this one was being made
            history = await self.repository.get_chat_history(video_id) or [
                {"role": "system", "content": "You are an assistant that answers questions in 1-2 sentences."}]
            history += [{"role": "user", "content": question}, reply]
            await self.repository.save_chat_history(video_id, history)

    async def get_chat_history(self,
                           video_id: str):
        await self._require_video(video_id)
        history = await self.repository.get_chat_history(video_id) 

        # Exclude the system prompt and return only user-assistant interactions
        history_except_first = history[1:] if history and len(history) > 1 else [] 
         
        return history_except_first

    async def query_temporal_range(self,
                                   video_id: str,
                                   start_time: float,
                                   end_time: float,
                                   detail_level: str
                                   ):
        raise NotImplementedError(NOT_BUILT)

    async def compare_timeframes(
        self,
        video_id: str,
        timeframe1: tuple,
        timeframe2: tuple
    ):
        raise NotImplementedError(NOT_BUILT)

    async def search_content(
        self,
        video_id: str,
        query: str,
        search_type: str,
        limit: int,
        threshold: float
    ):
        raise NotImplementedError(NOT_BUILT)

    async def get_query_suggestions(self, video_id: str):
        raise NotImplementedError(NOT_BUILT)

    async def query_multiple_videos(self, video_ids: List[str], question: str,
                                    cite: bool = False) -> Dict[str, Any]:
        """Answer across videos, with the earlier questions and answers that may still be sent."""
        saved = await self.get_library_history()
        asked = [{"role": "user", "content": m["content"]} for m in saved if m["role"] == "user"]
        quoted: Tuple[str, ...] = ()
        if answer := small_talk.asked_before(question, asked + [{"role": "user", "content": question}]):
            result = {"success": True, "answer": answer, "videos_used": [], "sources": []}
        else:
            history, quoted = self._library_for_model(video_ids, saved)
            result = await self.llm_service.chat_across(question, video_ids, cite=cite,
                                                        history=history, history_videos=quoted)
        if result.get("error"):
            raise RuntimeError(result["error"])
        sources = result.get("sources", [])
        from_model = result.get("from_model", False)
        # An answer may repeat what the history said, so it counts that history's videos as its own
        videos = dict.fromkeys([*(e["video_id"] for e in sources), *(quoted if from_model else ())])
        reply = {**self._reply(result["answer"], sources), "videos": list(videos),
                 "said": result.get("reply", result["answer"]), "from_model": from_model}
        async with self._writing[LIBRARY_CHAT]:
            await self.repository.save_chat_history(
                LIBRARY_CHAT, await self.get_library_history() + [{"role": "user", "content": question}, reply])
        return result

    def _library_for_model(self, video_ids: List[str], saved: list) -> Tuple[list, Tuple[str, ...]]:
        """The last few exchanges a model may see, and the videos they quote.

        Only what a model wrote, from videos that are among those asked about and may still be sent. Quoted
        transcripts are never included.
        """
        gate = self.llm_service.gate
        kept: list = []
        for question, reply in zip(saved[::2], saved[1::2]):
            videos = reply.get("videos", [])
            if (reply.get("from_model") and set(videos) <= set(video_ids) and all(map(gate.allows, videos))
                    and (not reply.get("frames") or all(map(gate.allows_frames, videos)))):
                kept.append((question, reply))
        kept = kept[-EXCHANGES:]
        messages = [{"role": m["role"], "content": m.get("said", m["content"])} for pair in kept for m in pair]
        return messages, tuple(dict.fromkeys(video for _, reply in kept for video in reply.get("videos", [])))

    async def get_library_history(self) -> list:
        return await self.repository.get_chat_history(LIBRARY_CHAT) or []
