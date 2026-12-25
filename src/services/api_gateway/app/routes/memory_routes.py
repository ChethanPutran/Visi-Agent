"""Places seen in earlier videos. Nothing is sent anywhere."""
from typing import Any, Awaitable, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.services.api_gateway.app.dependencies.services import get_memory_service
from src.services.entity_memory.app.service import CannotRemember, EntityMemory, NoSuchVideo
from src.services.query_services.app.contracts.query_schemas import Box
from src.shared.logging.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


class Moment(BaseModel):
    video_id: str
    at: float = Field(..., ge=0, allow_inf_nan=False, description="Time of the frame in seconds")


class Boxed(Moment):
    box: Box


class Named(Moment):
    label: str = Field(..., max_length=100, description="Empty to forget the name")


async def answer(work: Awaitable[Any]) -> Any:
    try:
        return await work
    except NoSuchVideo as e:
        raise HTTPException(status_code=404, detail=str(e))
    except CannotRemember as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        logger.error(f"Could not compare places: {type(e).__name__}")
        raise HTTPException(status_code=500, detail=f"Could not compare the pictures ({type(e).__name__})")


@router.post("/seen")
async def seen_before(moment: Moment, memory: EntityMemory = Depends(get_memory_service)) -> Dict[str, Any]:
    """Whether the place on screen appears in another video, with the time of each match."""
    return await answer(memory.seen_before(moment.video_id, moment.at))


@router.post("/object")
async def find_object(boxed: Boxed, memory: EntityMemory = Depends(get_memory_service)) -> Dict[str, Any]:
    """Which other videos show the object in the box, matched by its details."""
    return await answer(memory.find_object(boxed.video_id, boxed.at, boxed.box.model_dump()))


@router.post("/label")
async def name_place(named: Named, memory: EntityMemory = Depends(get_memory_service)) -> Dict[str, str]:
    await answer(memory.label(named.video_id, named.at, " ".join(named.label.split())))
    return {"label": " ".join(named.label.split())}
