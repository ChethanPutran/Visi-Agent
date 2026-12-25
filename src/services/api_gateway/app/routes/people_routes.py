"""The face database. There are no accounts, so only this computer and the passphrase get in."""
import asyncio
import ipaddress
from typing import Any, Callable, Dict, List
from urllib.parse import unquote

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, UploadFile
from pydantic import BaseModel

from src.services.api_gateway.app.dependencies.services import get_face_service, get_video_service
from src.services.face_matching.app.matcher import ModelsMissing
from src.services.face_matching.app.service import FaceService, NotPossible
from src.services.face_matching.app.store import UnknownPerson, WrongPassphrase
from src.services.video_ingestion.app.handlers.video_service import VideoService
from src.shared.logging.logger import get_logger

logger = get_logger(__name__)
MOST_IMAGES = 10
LARGEST_IMAGE = 10 * 1024 * 1024


def this_computer(request: Request) -> None:
    try:
        local = ipaddress.ip_address(request.client.host).is_loopback
    except (AttributeError, ValueError):
        local = False
    if not local:
        raise HTTPException(status_code=403, detail="Face matching can only be used on the computer that runs it.")


router = APIRouter(dependencies=[Depends(this_computer)])


class SearchRequest(BaseModel):
    video_id: str


class ConfirmRequest(BaseModel):
    video_id: str
    profile_id: str
    correct: bool


def passphrase(x_face_passphrase: str = Header(..., max_length=600)) -> str:
    return unquote(x_face_passphrase)  # headers hold plain characters only, so the page encodes it


async def run(work: Callable[..., Any], *args: Any) -> Any:
    """In a thread, with its refusals as HTTP errors. Names and passphrases are kept out of the log."""
    try:
        return await asyncio.to_thread(work, *args)
    except WrongPassphrase as e:
        raise HTTPException(status_code=401, detail=str(e))
    except UnknownPerson as e:
        raise HTTPException(status_code=404, detail=str(e))
    except (NotPossible, ModelsMissing) as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        logger.error(f"Face matching failed: {type(e).__name__}")
        raise HTTPException(status_code=500, detail=f"Face matching failed ({type(e).__name__})")


@router.get("")
async def list_people(secret: str = Depends(passphrase),
                      faces: FaceService = Depends(get_face_service)) -> List[Dict[str, Any]]:
    return await run(faces.people, secret)


@router.post("")
async def enrol(name: str = Form(..., min_length=1, max_length=100), consent: bool = Form(...),
                images: List[UploadFile] = File(...), secret: str = Depends(passphrase),
                faces: FaceService = Depends(get_face_service)) -> Dict[str, Any]:
    """Enrol a person who has agreed to it, from a few pictures of their face. The pictures are not kept."""
    if not consent:
        raise HTTPException(status_code=409, detail="Enrol only a person who has consented.")
    if len(images) > MOST_IMAGES:
        raise HTTPException(status_code=413, detail=f"Use at most {MOST_IMAGES} pictures.")
    data = [await image.read(LARGEST_IMAGE + 1) for image in images]
    if any(len(picture) > LARGEST_IMAGE for picture in data):
        raise HTTPException(status_code=413, detail="A picture is larger than 10 MB.")
    return await run(faces.enrol, secret, name.strip(), data)


@router.delete("/{profile_id}")
async def remove(profile_id: str, secret: str = Depends(passphrase),
                 faces: FaceService = Depends(get_face_service)) -> Dict[str, str]:
    await run(faces.store.remove, secret, profile_id)
    return {"deleted": profile_id}


@router.post("/search")
async def search_video(request: SearchRequest, secret: str = Depends(passphrase),
                       faces: FaceService = Depends(get_face_service),
                       videos: VideoService = Depends(get_video_service)) -> List[Dict[str, Any]]:
    """The faces in one video, each compared with the enrolled people. Runs on this computer only."""
    metadata = await videos.repository.get_video_metadata(request.video_id)
    if metadata is None:
        raise HTTPException(status_code=404, detail="There is no such video. Refresh the library.")
    return await run(faces.match, secret, metadata)


@router.post("/confirm")
async def confirm(request: ConfirmRequest, secret: str = Depends(passphrase),
                  faces: FaceService = Depends(get_face_service)) -> Dict[str, bool]:
    await run(faces.confirm, secret, request.video_id, request.profile_id, request.correct)
    return {"recorded": True}
