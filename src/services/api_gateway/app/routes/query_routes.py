import asyncio

from fastapi import APIRouter, File, HTTPException, Depends, UploadFile
from typing import Any, Dict, List

from src.services.query_services.app.contracts.query_schemas import (
    VideoQueryRequest,
    VideoQueryResponse,
    TemporalQueryRequest,
    ComparativeQueryRequest,
    SearchQueryRequest,
    MultiVideoQueryRequest,
    LookRequest,
    LookResponse,
    FindItemRequest,
    FindItemResponse,
    RecreateRequest,
    RecreateResponse,
    MultiVideoQueryResponse,
)
from src.services.llm_service.app.llm_service import CannotLook, NothingToSearch, UnknownVideo
from src.services.query_services.app.handlers import spoken
from src.services.query_services.app.handlers.query_service import QueryService
from src.services.api_gateway.app.dependencies.services import get_query_service
from src.shared.logging.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.get("/history")
async def get_library_history(query_service: QueryService = Depends(get_query_service)):
    """The questions asked across videos, and their answers."""
    return {"history": await query_service.get_library_history()}


@router.get("/history/{video_id}")
async def get_chat_history(
     video_id: str,
     query_service: QueryService = Depends(get_query_service)
    ):
    try:
        logger.info(f"Fetching chat history for video {video_id}")
        history = await query_service.get_chat_history(video_id)
        return {
            "video_id": video_id,
            "history": history
        }
    except UnknownVideo as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error(f"Error fetching chat history: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))     
    

@router.post("/look", response_model=LookResponse)
async def look_at_frames(
    request: LookRequest,
    query_service: QueryService = Depends(get_query_service)
):
    """Answer again from the original frames of the parts behind an answer. One model call."""
    try:
        return await query_service.look(request.question, [s.model_dump() for s in request.sources], request.video_id)
    except UnknownVideo as e:
        raise HTTPException(status_code=404, detail=str(e))
    except CannotLook as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        # The kind only: a provider's message can quote what was sent
        logger.error(f"Could not look at the frames: {type(e).__name__}")
        raise HTTPException(status_code=502, detail=f"The model could not look at the frames ({type(e).__name__})")


@router.post("/find-item/preview")
async def preview_item(
    request: FindItemRequest,
    query_service: QueryService = Depends(get_query_service)
) -> Dict[str, str]:
    """The picture that finding this item would send, to check first. Nothing is sent."""
    try:
        return await query_service.preview_item(request.video_id, request.at, request.box.model_dump())
    except UnknownVideo as e:
        raise HTTPException(status_code=404, detail=str(e))
    except CannotLook as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        logger.error(f"Could not prepare the picture of an item: {type(e).__name__}")
        raise HTTPException(status_code=500, detail=f"The picture could not be prepared ({type(e).__name__})")


@router.post("/find-item", response_model=FindItemResponse)
async def find_item(
    request: FindItemRequest,
    query_service: QueryService = Depends(get_query_service)
):
    """Describe the item boxed in a frame and link to searches for it. One model call."""
    try:
        return await query_service.find_item(request.video_id, request.at, request.box.model_dump())
    except UnknownVideo as e:
        raise HTTPException(status_code=404, detail=str(e))
    except CannotLook as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        # The kind only: a provider's message can quote what was sent
        logger.error(f"Could not describe an item: {type(e).__name__}")
        raise HTTPException(status_code=502, detail=f"The model could not describe the item ({type(e).__name__})")


@router.post("/recreate", response_model=RecreateResponse)
async def recreate_visual(
    request: RecreateRequest,
    query_service: QueryService = Depends(get_query_service)
):
    """Rebuild a table, diagram, code or equation from a frame of one part. One model call, then saved."""
    try:
        return await query_service.recreate(request.source.model_dump(), request.video_id)
    except UnknownVideo as e:
        raise HTTPException(status_code=404, detail=str(e))
    except CannotLook as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        # The kind only: a provider's message can quote what was sent
        logger.error(f"Could not recreate from a frame: {type(e).__name__}")
        raise HTTPException(status_code=502, detail=f"The model could not read the frame ({type(e).__name__})")


@router.post("/transcribe")
async def transcribe_question(audio: UploadFile = File(...)) -> Dict[str, str]:
    """The words of a spoken question, to check before asking it. Nothing is sent anywhere or saved."""
    recording = await audio.read(spoken.LARGEST + 1)
    if len(recording) > spoken.LARGEST:
        raise HTTPException(status_code=413, detail="The recording is too long. Ask a shorter question.")
    try:
        return {"text": await asyncio.to_thread(spoken.words, recording)}
    except spoken.NotHeard as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.error(f"Could not transcribe a spoken question: {type(e).__name__}")
        raise HTTPException(status_code=500, detail=f"Speech could not be turned into text ({type(e).__name__})")


@router.post("/ask", response_model=VideoQueryResponse)
async def ask_video_question(
    request: VideoQueryRequest,
    query_service: QueryService = Depends(get_query_service)
):
    """
    Ask a natural language question about a video

    Example questions:
    - "What are the main topics discussed in the video?"
    - "When does the car appear and what color is it?"
    - "What did the speaker say about climate change?"
    """
    try:
        logger.info(
            f"Processing question for video {request.video_id}: {request.question}")

        result = await query_service.ask_question(
            video_id=request.video_id,
            question=request.question,
            include_timestamps=request.include_timestamps,
            max_results=request.max_results,
            cite=request.cite_sources
        )
        query_type = request.query_type

       # Assuming 'result' contains the data you mentioned in the error
        return VideoQueryResponse(
            success=True,
            video_id=request.video_id,
            question=request.question or str(query_type),
            answer=result["answer"],
            
            timestamps=[source["start"] for source in result.get("sources", [])],
            confidence=result.get("confidence", 0.0),
            sources=result.get("sources", [])
        )

    except UnknownVideo as e:
        raise HTTPException(status_code=404, detail=str(e))
    except NothingToSearch as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        logger.error(f"Error processing question: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/temporal", response_model=VideoQueryResponse)
async def query_temporal_range(
    request: TemporalQueryRequest,
    query_service: QueryService = Depends(get_query_service)
):
    """
    Query what happens in a specific timeframe
    """
    try:
        result = await query_service.query_temporal_range(
            video_id=request.video_id,
            start_time=request.start_time,
            end_time=request.end_time,
            detail_level=request.detail_level
        )

        return VideoQueryResponse(
            success=True,
            video_id=request.video_id,
            question=f"What happens between {request.start_time}s and {request.end_time}s?",
            answer=result["answer"],
            timestamps=result.get("timestamps", [0.0]),
            confidence=result.get("confidence", 1.0),
            sources=result.get("sources", [])
        )

    except NotImplementedError as e:
        raise HTTPException(status_code=501, detail=str(e))
    except Exception as e:
        logger.error(f"Error in temporal query: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/compare", response_model=VideoQueryResponse)
async def compare_timeframes(
    request: ComparativeQueryRequest,
    query_service: QueryService = Depends(get_query_service)
):
    """
    Compare two different timeframes in a video
    """
    try:
        result = await query_service.compare_timeframes(
            video_id=request.video_id,
            timeframe1=request.timeframe1,
            timeframe2=request.timeframe2
        )

        return VideoQueryResponse(
            success=True,
            video_id=request.video_id,
            question=f"Compare timeframe {request.timeframe1} with {request.timeframe2}",
            answer=result["answer"],
            timestamps=result.get("timestamps", []),
            confidence=result.get("confidence", 0.0),
            sources=[]
        )

    except NotImplementedError as e:
        raise HTTPException(status_code=501, detail=str(e))
    except Exception as e:
        logger.error(f"Error in comparison query: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/search", response_model=List[Dict[str, Any]])
async def search_video_content(
    request: SearchQueryRequest,
    query_service: QueryService = Depends(get_query_service)
):
    """
    Search for specific content in a video
    """
    try:
        results = await query_service.search_content(
            video_id=request.video_id,
            query=request.query,
            search_type=request.search_type,
            limit=request.max_results,
            threshold=request.confidence_threshold
        )

        return results

    except NotImplementedError as e:
        raise HTTPException(status_code=501, detail=str(e))
    except Exception as e:
        logger.error(f"Error searching content: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{video_id}/suggestions")
async def get_query_suggestions(
    video_id: str,
    query_service: QueryService = Depends(get_query_service)
):
    """
    Get suggested questions for a video
    """
    try:
        suggestions = await query_service.get_query_suggestions(video_id)

        return {
            "video_id": video_id,
            "suggestions": suggestions
        }

    except NotImplementedError as e:
        raise HTTPException(status_code=501, detail=str(e))
    except Exception as e:
        logger.error(f"Error getting suggestions: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/multi-video", response_model=MultiVideoQueryResponse)
async def query_multiple_videos(
    request: MultiVideoQueryRequest,
    query_service: QueryService = Depends(get_query_service)
):
    """
    Ask a question across multiple videos
    """
    try:
        result = await query_service.query_multiple_videos(
            video_ids=request.video_ids,
            question=request.question,
            cite=request.cite_sources
        )
        return MultiVideoQueryResponse(question=request.question, **result)

    except UnknownVideo as e:
        raise HTTPException(status_code=404, detail=str(e))
    except NothingToSearch as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        logger.error(f"Error in multi-video query: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))
