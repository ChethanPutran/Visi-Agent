import hashlib
import json
from typing import Dict, Any, Optional, List
from dataclasses import dataclass
from datetime import datetime
from src.services.llm_service.app.agent.core.video_agent import VideoAnalyticsAgent
from src.services.llm_service.app.agent.core.local_agent import LocalAgent
from src.services.llm_service.app.gate import OutboundGate
from src.shared.config.settings import LLMModels, settings
from src.shared.storage.repository import VideoRepository, ChatRepository
from src.shared.contracts.video_metadata import VideoMetadata
from src.shared.logging.logger import get_logger

logger = get_logger(__name__)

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
