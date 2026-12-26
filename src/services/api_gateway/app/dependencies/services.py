from fastapi import Request
from src.services.live.app.service import LiveService
from src.services.entity_memory.app.service import EntityMemory
from src.services.face_matching.app.service import FaceService
from src.services.llm_service.app.llm_service import LLMService
from src.services.video_ingestion.app.handlers.video_service import VideoService
from src.services.query_services.app.handlers.query_service import QueryService
from src.services.query_services.app.handlers.evaluation_service import EvaluationService
from src.services.motion.app.service import MotionService

def get_video_service(request: Request) -> VideoService:
    return request.app.state.video_service

def get_query_service(request: Request) -> QueryService:
    return request.app.state.query_service

def get_llm_service(request: Request) -> LLMService:
    return request.app.state.llm_service

def get_face_service(request: Request) -> FaceService:
    return request.app.state.face_service

def get_memory_service(request: Request) -> EntityMemory:
    return request.app.state.memory_service

def get_live_service(request: Request) -> LiveService:
    return request.app.state.live_service

def get_evaluation_service(request: Request) -> EvaluationService:
    return request.app.state.evaluation_service

def get_motion_service(request: Request) -> MotionService:
    return request.app.state.motion_service
