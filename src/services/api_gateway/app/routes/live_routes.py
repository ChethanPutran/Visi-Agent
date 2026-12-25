"""Live video from the camera of the computer in front of the user."""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from src.services.api_gateway.app.dependencies.services import get_live_service
from src.services.live.app.service import LiveService, NoSession, TooLong
from src.shared.contracts.video_metadata import VideoPolicy
from src.shared.logging.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()
LARGEST_PIECE = 25 * 1024 * 1024


class Policy(BaseModel):
    policy: VideoPolicy = VideoPolicy.PRIVATE


class Question(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)


class Stop(BaseModel):
    keep: bool = False


def gone(e: NoSession) -> HTTPException:
    return HTTPException(status_code=404, detail=str(e))


@router.post("")
async def start(request: Policy, live: LiveService = Depends(get_live_service)) -> Dict[str, str]:
    return {"session_id": live.start(request.policy)}


@router.put("/{session_id}/policy")
async def set_policy(session_id: str, request: Policy, live: LiveService = Depends(get_live_service)) -> Dict[str, str]:
    try:
        live.set_policy(session_id, request.policy)
    except NoSession as e:
        raise gone(e)
    return {"policy": request.policy.value}


@router.post("/{session_id}/piece")
async def add_piece(session_id: str, number: int = Form(..., ge=0), start: float = Form(..., ge=0, le=86400),
                    seconds: float = Form(..., gt=0, le=60), piece: UploadFile = File(...),
                    live: LiveService = Depends(get_live_service)) -> Dict[str, Any]:
    data = await piece.read(LARGEST_PIECE + 1)
    if len(data) > LARGEST_PIECE:
        raise HTTPException(status_code=413, detail="The piece of video is too large.")
    try:
        return await live.add(session_id, number, start, seconds, data)
    except NoSession as e:
        raise gone(e)
    except TooLong as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.get("/{session_id}")
async def status(session_id: str, live: LiveService = Depends(get_live_service)) -> Dict[str, Any]:
    try:
        return live.status(session_id)
    except NoSession as e:
        raise gone(e)


@router.post("/{session_id}/ask")
async def ask(session_id: str, request: Question, live: LiveService = Depends(get_live_service)) -> Dict[str, Any]:
    try:
        return await live.ask(session_id, request.question)
    except NoSession as e:
        raise gone(e)
    except Exception as e:
        # The kind only: a provider's message can quote what was sent
        logger.error(f"Could not answer about the live video: {type(e).__name__}")
        raise HTTPException(status_code=502, detail=f"The question could not be answered ({type(e).__name__})")


@router.post("/{session_id}/stop")
async def stop(session_id: str, request: Stop, live: LiveService = Depends(get_live_service)) -> Dict[str, Optional[str]]:
    try:
        return {"video_id": await live.stop(session_id, request.keep)}
    except NoSession as e:
        raise gone(e)
    except Exception as e:
        logger.error(f"Could not keep the live recording: {type(e).__name__}")
        raise HTTPException(status_code=500, detail="The recording could not be saved. Try stopping again.")
