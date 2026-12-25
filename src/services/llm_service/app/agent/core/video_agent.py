from typing import List, Optional

from langchain.agents import create_agent
from langchain_community.vectorstores import VectorStore
from langchain_core.output_parsers import StrOutputParser
from langchain.tools import tool 

from src.shared.storage.base import VectorStore
from src.shared.config.settings import settings, LLMModels
from src.shared.logging.logger import get_logger

from ..prompts import (
    agent_prompt,
    video_desc_extract_prompt_template,
    video_summary_prompt_template,
    chat_prompt,
    multi_video_prompt
)
from ..tools import VideoSearchTool

logger = get_logger(__name__)

class VideoAnalyticsAgent:
    search_tool_instance: VideoSearchTool
    def __init__(self, model: LLMModels = settings.LLM_MODEL, callbacks: Optional[list] = None):
        self._init_llm(model, callbacks)
        self.str_parser = StrOutputParser()
        
        # Chains (Simplified using LCEL)
        self.chains = {
            "frame": video_desc_extract_prompt_template | self.llm | self.str_parser,
            "summary": video_summary_prompt_template | self.llm | self.str_parser,
            "chat": chat_prompt | self.llm | self.str_parser,
            "multi_video": multi_video_prompt | self.llm | self.str_parser
        }
        self.video_metadata = {"status": "idle"}

    def _init_llm(self, model, callbacks: Optional[list] = None):
        if model == LLMModels.GEMINI:
            from langchain_google_genai import ChatGoogleGenerativeAI
            self.llm = ChatGoogleGenerativeAI(model=model, google_api_key=settings.GEMINI_API_KEY,
                                              callbacks=callbacks)
        else:
            raise ValueError(f"Unsupported model: {model}")

    def _get_tools(self):
        """Define tools dynamically to bind to the current search instance."""
        @tool
        def search_video(query: str):
            """Search transcript and visual logs for specific content."""
            return self.search_tool_instance.search(query)

        @tool
        def temporal_analysis(events: List[str]):
            """Find chronological order of events."""
            # Reuse the search logic instead of rewriting it
            results = [self.search_tool_instance.search(e, k=1) for e in events]
            return "\n".join(results)

        return [search_video, temporal_analysis]

    def load_video(self, vector_store: VectorStore):
        """Unified processing flow."""
        self.video_metadata["status"] = "processing"
        
        # Initialize the search tool
        self.search_tool_instance = VideoSearchTool(vector_store)
        
        # Re-initialize agent with bound tools
        self.agent_executor = create_agent(
            model=self.llm, 
            tools=self._get_tools(), 
            system_prompt=agent_prompt
        )

    async def generate_summary(self, video_id: str, transcript: dict, frames_data: Optional[List[dict]] = None) -> str:
        """Summarise a video from its transcript and frame descriptions."""
        descriptions = [f["description"] for f in frames_data or [] if f.get("description")]
        return await self.chains["summary"].ainvoke({
            "transcript_text": transcript.get("text", ""),
            "visual_context": "\n".join(descriptions) or "None available"
        })

    async def answer_from_excerpts(self, question: str, excerpts: str) -> dict:
        """Answer from labelled excerpts of several videos, in one model call."""
        try:
            return {"answer": await self.chains["multi_video"].ainvoke({"excerpts": excerpts, "question": question})}
        except Exception as e:
            logger.error(f"Multi-video answer failed: {e}")
            return {"error": str(e)}

    async def query_video(self, question: str):
        if not self.agent_executor:
            return {"error": "Video not loaded."}
    
        # Explicitly define the state dictionary
        input_data = {"input": question}
        
        try:
            # Use ainvoke with the expected dictionary structure
            res = await self.agent_executor.ainvoke(input_data) # type: ignore 
            answer = res.get("output") or res.get("agent_outcome")
            return {"answer": answer}
        except Exception as e:
            logger.error(f"Agent execution failed: {e}")
            return {"error": str(e)}
        
    async def chat(self, question: str, chat_history: List[dict]):
        """Chat interface that maintains context."""
        if not self.agent_executor:
            return {"error": "Video not loaded."}

        try:
            # chat_history ends with the current question. Send the matching excerpts with it,
            # because the model cannot be relied on to call the search tool by itself.
            earlier = [m for m in chat_history[:-1] if m["role"] != "system"]
            excerpts = self.search_tool_instance.search(question)
            current = {"role": "user", "content": f"Excerpts from the video:\n{excerpts}\n\nQuestion: {question}"}
            res = await self.agent_executor.ainvoke({"messages": earlier + [current]}) # type: ignore
            return {"answer": res["messages"][-1].text}
        except Exception as e:
            logger.error(f"Chat execution failed: {e}")
            return {"error": str(e)}
