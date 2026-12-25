import asyncio
import hashlib
import json
from typing import Dict, Any, Optional, List, Tuple
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from src.services.llm_service.app.agent.core.video_agent import VideoAnalyticsAgent
from src.services.llm_service.app.agent.core.local_agent import LocalAgent
from src.services.llm_service.app.agent.tools.video_search import search_across
from src.services.llm_service.app.gate import OutboundGate
from src.shared.config.settings import LLMModels, settings
from src.shared.storage.repository import VideoRepository, ChatRepository
from src.shared.contracts.video_metadata import VideoMetadata
from src.shared.logging.logger import get_logger

logger = get_logger(__name__)

class UnknownVideo(Exception):
    """A question named a video that is not in the library."""


class NothingToSearch(Exception):
    """None of the chosen videos has a transcript to search."""


@dataclass
class VideoSession:
    """Represents a video loaded in MCP"""
    video_id: str
    agent: VideoAnalyticsAgent
    metadata: VideoMetadata
    loaded_at: datetime
    query_count: int = 0
    last_query_time: Optional[datetime] = None


class LLMService:
    """Manages MCP video sessions with persistence"""
    _instance: Optional["LLMService"] = None

    def __init__(self, video_repo: VideoRepository, model: LLMModels = LLMModels.GEMINI,
                 mock: bool = settings.LLM_MOCK, gate: Optional[OutboundGate] = None):
        if self._initialized:
            return

        self._model = model
        self._mock = mock
        self.video_repo = video_repo
        self.gate = gate or OutboundGate(video_repo.catalogue, settings.GEMINI_DAILY_LIMIT)
        self.sessions: Dict[str, VideoSession] = {}
        self.agent_pool: Dict[str, VideoAnalyticsAgent] = {}
        self._initialized = True
        if mock:
            logger.warning("LLM_MOCK is on: summaries and answers quote the transcript, Gemini is not called")
        else:
            logger.info(f"Using model: {model}")
        
    def __new__(cls, video_repo: VideoRepository, model: LLMModels = LLMModels.GEMINI,
                mock: bool = settings.LLM_MOCK, gate: Optional[OutboundGate] = None):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance


    @property
    def model(self) -> LLMModels:
        return self._model
    
    def _new_agent(self) -> VideoAnalyticsAgent:
        return VideoAnalyticsAgent(self.model, callbacks=[self.gate.handler])

    def _why_local(self, video_id: str) -> Optional[str]:
        """The note to show if this video must be answered without the model, or None if it may be used."""
        if not self.gate.allows(video_id):
            return "This video is private, so nothing was sent to Gemini."
        if self._mock:
            return "Mock answer (Gemini was not called)."
        if self.gate.remaining() == 0:
            return f"Daily limit of {self.gate.daily_limit} Gemini calls reached, so nothing was sent."
        return None

    async def _answer_locally(self, video_id: str, question: str, note: str) -> Dict[str, Any]:
        transcript = await self.video_repo.get_transcript(video_id)
        if not transcript:
            return {"success": False, "error": f"Video {video_id} has not been processed yet"}
        try:
            if not await self.video_repo.vector_store_exists(video_id):
                await self.video_repo.index_transcript(video_id, transcript)
            agent = LocalAgent(note)
            agent.load_video(await self.video_repo.get_vector_store(video_id))
            return await agent.chat(question, [])
        except Exception as e:
            logger.error(f"Could not search video {video_id}: {e}")
            return {"success": False, "error": str(e)}

    async def _get_agent(self,video_id):
        # Create or reuse agent
        agent = self.agent_pool.get(video_id)
        if not agent:
            agent = self._new_agent()
            self.agent_pool[video_id] = agent
        return agent


    async def load_video(self, video_id: str, auto_load: bool = True) -> Dict[str, Any]:
        """Load a video into MCP session"""
        try:
            # Check if already loaded
            if video_id in self.sessions:
                return {
                    "success": True,
                    "message": f"Video {video_id} already loaded",
                    "session": self.sessions[video_id].__dict__
                }
            
            # Get video data from storage
            transcript = await self.video_repo.get_transcript(video_id)
            metadata = await self.video_repo.get_video_metadata(video_id)

            if not transcript or metadata is None:
                return {
                    "success": False,
                    "error": "Video not fully processed or data not found"
                }

            # Parse data
            if isinstance(transcript, str):
                transcript = json.loads(transcript)

          
            agent = await self._get_agent(video_id)


            # Create session
            session = VideoSession(
                video_id=video_id,
                agent=agent,
                metadata=metadata,
                loaded_at=datetime.now()
            )

            # Update agent state
            if not await self.video_repo.vector_store_exists(video_id):
                await self.video_repo.index_transcript(video_id, transcript)
            store = await self.video_repo.get_vector_store(video_id)
            
            agent.load_video(store)

            # Convert VideoMetadata to dict and store in agent for easy access
            agent.video_metadata = vars(session.metadata)

            # Store session
            self.sessions[video_id] = session

            logger.info(f"Loaded video {video_id} into MCP session")

            return {
                "success": True,
                "message": f"Video {video_id} loaded successfully",
                "session_id": video_id,
                "metadata": session.metadata
            }
            
        except Exception as e:
            logger.error(f"Failed to load video {video_id}: {str(e)}")
            return {
                "success": False,
                "error": str(e)
            }
    
    async def query_video(self, video_id: str, question: str) -> Dict[str, Any]:
        """Query a video session"""
        
        if video_id not in self.sessions:
            # Try auto-load
            load_result = await self.load_video(video_id)
            if not load_result["success"]:
                return {
                    "success": False,
                    "error": f"Video {video_id} not loaded: {load_result.get('error', 'Unknown error')}"
                }
        
        session = self.sessions[video_id]
        
        try:
            # Execute query
            response = await session.agent.query_video(question)
            
            # Update session stats
            session.query_count += 1
            session.last_query_time = datetime.now()
            
            return response
            
        except Exception as e:
            logger.error(f"Query failed for video {video_id}: {str(e)}")
            return {
                "success": False,
                "error": str(e),
                "video_id": video_id
            }

    async def chat(self,question:str, chat_history: List[Dict[str, Any]], video_id: Optional[str] = None) -> Dict[str, Any]:
        """Answer about a video: with the model if the gate allows it, otherwise by quoting the transcript."""
        if not video_id:
            return {"success": False, "error": "Select a video to ask about"}

        note = self._why_local(video_id)
        if note:
            return await self._answer_locally(video_id, question, note)

        if video_id not in self.sessions:
            load_result = await self.load_video(video_id)
            if not load_result["success"]:
                return {
                    "success": False,
                    "error": f"Video {video_id} not loaded: {load_result.get('error', 'Unknown error')}"
                }
        with self.gate.sending(video_id, "transcript excerpts, question and chat"):
            response = await self.sessions[video_id].agent.chat(question, chat_history)

        # The limit can run out part way through, since one question may take several calls
        if response.get("error") and (note := self._why_local(video_id)):
            return await self._answer_locally(video_id, question, note)
        return response

    async def chat_across(self, question: str, video_ids: List[str]) -> Dict[str, Any]:
        """Answer one question from several videos, in one model call, and name the videos used.

        Private videos are left out of what is sent. If nothing may be sent, the excerpts are quoted instead.
        """
        names, stores, unprocessed = await self._search_indexes(list(dict.fromkeys(video_ids)))
        if not stores:
            raise NothingToSearch("None of these videos has been processed yet. Process one and ask again.")

        allowed = [video_id for video_id in stores if self.gate.allows(video_id)]
        note = self._why_local_across(allowed)
        if not note:
            found = await asyncio.to_thread(search_across, {v: stores[v] for v in allowed}, question)
            used = list(dict.fromkeys(e["video_id"] for e in found))
            agent = self._new_agent()
            with self.gate.sending(used, "video names, transcript excerpts and question"):
                response = await agent.answer_from_excerpts(question, self._labelled(found, names))
            if not response.get("error"):
                private = [video_id for video_id in stores if video_id not in allowed]
                return self._across_result(response["answer"], found, names, private, unprocessed)
            # A video can be made private, or the limit run out, after the check above
            allowed = [video_id for video_id in allowed if self.gate.allows(video_id)]
            note = self._why_local_across(allowed)
            if not note:
                return {"success": False, "error": response["error"]}

        found = await asyncio.to_thread(search_across, stores, question)
        answer = f"{note} Closest parts of the transcripts:\n\n{self._labelled(found, names)}"
        return self._across_result(answer, found, names, [], unprocessed)

    async def _search_indexes(self, video_ids: List[str]) -> Tuple[Dict[str, str], Dict[str, Any], List[str]]:
        """Names of the videos, a search index for each processed one (built if missing), and the rest."""
        names: Dict[str, str] = {}
        stores: Dict[str, Any] = {}
        unprocessed: List[str] = []
        for video_id in video_ids:
            metadata = await self.video_repo.get_video_metadata(video_id)
            if metadata is None:
                raise UnknownVideo(f"There is no video {video_id}. Refresh the library and ask again.")
            # One line, so that a name cannot pass for another excerpt
            names[video_id] = " ".join(metadata.filename.split())
            transcript = await self.video_repo.get_transcript(video_id)
            if not transcript or not any(s.get("text", "").strip() for s in transcript.get("segments", [])):
                unprocessed.append(video_id)
                continue
            if not await self.video_repo.vector_store_exists(video_id):
                await self.video_repo.index_transcript(video_id, transcript)
            stores[video_id] = await self.video_repo.get_vector_store(video_id)

        repeated = {name for name, count in Counter(names.values()).items() if count > 1}
        for video_id, name in names.items():
            if name in repeated:
                names[video_id] = f"{name} ({video_id[:8]})"
        return names, stores, unprocessed

    def _why_local_across(self, allowed: List[str]) -> Optional[str]:
        if not allowed:
            return "All of these videos are private, so nothing was sent to Gemini."
        return self._why_local(allowed[0])

    @staticmethod
    def _labelled(found: List[Dict[str, Any]], names: Dict[str, str]) -> str:
        return "\n---\n".join(f"[{names[e['video_id']]}, {e['start']}s-{e['end']}s] {e['text']}" for e in found)

    @staticmethod
    def _across_result(answer: str, found: List[Dict[str, Any]], names: Dict[str, str],
                       private: List[str], unprocessed: List[str]) -> Dict[str, Any]:
        """The answer, followed by which videos it came from and which were left out."""
        used = list(dict.fromkeys(e["video_id"] for e in found))
        lines = [f"{title}: {', '.join(names[video_id] for video_id in videos)}" for title, videos in (
            ("Videos used", used), ("Left out because they are private", private),
            ("Not searched, not processed yet", unprocessed)) if videos]
        return {"success": True, "answer": "\n\n".join([answer, "\n".join(lines)]),
                "videos_used": [{"video_id": video_id, "name": names[video_id]} for video_id in used],
                "sources": [{"video_id": e["video_id"], "start": e["start"], "end": e["end"]} for e in found]}

    async def generate_summary(self, video_id: str, transcript: Dict[str, Any],
                               frames_data: Optional[List[Dict]] = None) -> Optional[str]:
        """Summarise a video. Returns None if the gate does not allow it now."""
        if not self.gate.allows(video_id):
            logger.info(f"Video {video_id} is private: no summary")
            return None
        if self._mock:
            return await LocalAgent("Mock summary (Gemini was not called).").generate_summary(video_id, transcript)

        catalogue = self.video_repo.catalogue
        described = [f["description"] for f in frames_data or [] if f.get("description")]
        key = hashlib.sha256(json.dumps([str(self.model), transcript.get("text", ""), described]).encode()).hexdigest()
        cached = catalogue.cached_summary(video_id, key)
        if cached:
            return cached
        if self.gate.remaining() == 0:
            logger.warning(f"Daily limit reached: no summary for {video_id} today")
            return None

        agent = await self._get_agent(video_id)
        what = "transcript and frame descriptions" if described else "transcript"
        with self.gate.sending(video_id, what):
            summary = await agent.generate_summary(video_id, transcript, frames_data)
        catalogue.cache_summary(video_id, key, summary)
        return summary
