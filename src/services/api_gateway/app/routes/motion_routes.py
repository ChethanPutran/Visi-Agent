"""Activities judged from motion (R14, R15). Nothing is sent anywhere."""
from typing import Any, Awaitable, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, confloat, conlist

from src.services.api_gateway.app.dependencies.services import get_motion_service
from src.services.motion.app.engine import CannotAnalyse
from src.services.motion.app.service import MotionService, NoSuchVideo
from src.shared.logging.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()

Fraction = confloat(ge=0, le=1, allow_inf_nan=False)


class Analyse(BaseModel):
    pack: str = Field(..., max_length=100)
    markings: Dict[str, List[conlist(Fraction, min_length=2, max_length=2)]] = Field(
        default_factory=dict, description="Points clicked on the picture, as fractions of its width and height")
    start: float = Field(0, ge=0, allow_inf_nan=False)
    end: Optional[float] = Field(None, ge=0, allow_inf_nan=False)
    predict_at: Optional[float] = Field(None, ge=0, allow_inf_nan=False, description="Predict the path from here")


async def answer(work: Awaitable[Any]) -> Any:
    try:
        return await work
    except NoSuchVideo as e:
        raise HTTPException(status_code=404, detail=str(e))
    except CannotAnalyse as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        logger.error(f"Could not judge the video: {type(e).__name__}")
        raise HTTPException(status_code=500, detail=f"The video could not be judged ({type(e).__name__})")


@router.get("/packs")
async def activities(motion: MotionService = Depends(get_motion_service)) -> Dict[str, Any]:
    return {"packs": motion.activities()}


@router.post("/{video_id}")
async def analyse(video_id: str, request: Analyse,
                  motion: MotionService = Depends(get_motion_service)) -> Dict[str, Any]:
    return await answer(motion.analyse(video_id, **request.model_dump()))


@router.get("/{video_id}")
async def last_report(video_id: str, motion: MotionService = Depends(get_motion_service)) -> Dict[str, Any]:
    return {"report": await answer(motion.last_report(video_id))}
