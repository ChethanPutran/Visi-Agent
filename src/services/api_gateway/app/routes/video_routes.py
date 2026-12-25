from fastapi import APIRouter, UploadFile, File, Form, BackgroundTasks, HTTPException, Depends, Query
from pydantic import BaseModel
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse, PlainTextResponse
from typing import List, Optional
import uuid
import logging

from src.services.api_gateway.app.schemas.video_schemas import VideoListResponse, VideoStatus
from src.services.video_ingestion.app.contracts.schemas import VideoUploadResponse, BatchUploadResponse
from src.services.video_processing.app.contracts.schemas import ProcessingStage, ProcessingStageInfo, VideoProcessingStatus
from src.services.video_processing.app.contracts.schemas import VideoDetails
from src.shared.contracts.video_metadata import VideoMetadata, VideoPolicy
from src.shared.logging.logger import get_logger
from src.services.video_ingestion.app.handlers.video_service import SameVideo, UploadTooLarge, VideoBusy, VideoService
from src.services.video_processing.app.processors.media import NotAVideo
from src.services.api_gateway.app.dependencies.services import get_video_service


logger = get_logger(__name__)
router = APIRouter()


@router.post("/upload", response_model=VideoUploadResponse)
async def upload_video(
    prcess_immediately: bool = Form(False),
    file: UploadFile = File(...),
    enable_vision_analysis: bool = Form(True),
    policy: VideoPolicy = Form(VideoPolicy.PRIVATE),
    video_service: VideoService = Depends(get_video_service)
):
    """
    Upload a video file for processing

    - file: Video file to upload (mp4, mov, avi, etc.)
    - process_immediately: Whether to start processing immediately
    - enable_vision_analysis: Whether to enable GPT-4 Vision analysis
    """
    try:
        logger.log(logging.DEBUG,
                   f"Request to endpoint video: {file.filename}")
        # Validate file
        if not file.content_type or (not file.content_type .startswith("video/")):
            raise HTTPException(
                status_code=400,
                detail="File must be a video"
            )
        logger.log(logging.DEBUG, f"Uploading video: {file.filename}")

        # Upload and get the meta data of the video
        upload = await video_service.upload_video(file=file, policy=policy)
        metadata, similar = upload.metadata, upload.similar

        logger.log(
            logging.DEBUG, f"Video uploaded successfully: {metadata.id} - {metadata.filename}")
        logger.log(logging.DEBUG, f"Scheduling processing for video: {metadata.id} - {metadata.filename}") if prcess_immediately else logger.log(
            logging.DEBUG, f"Processing not scheduled for video: {metadata.id} - {metadata.filename}")
        if prcess_immediately:
            # Schedule processing
            await video_service.queue_upload(upload, enable_vision_analysis)

        # Return response
        return VideoUploadResponse(
            success=True,
            video_id=metadata.id,
            metadata=metadata,
            message=f"Already uploaded as {metadata.filename}" if upload.duplicate else "Video uploaded successfully",
            duplicate=upload.duplicate,
            similar_video_id=similar.id if similar else None,
            similar_filename=similar.filename if similar else None,
            upload_url=metadata.storage_path,
            upload_time=metadata.upload_time,
        )

    except HTTPException:
        raise
    except NotAVideo as e:
        raise HTTPException(status_code=400, detail=str(e))
    except UploadTooLarge as e:
        raise HTTPException(status_code=413, detail=str(e))
    except Exception as e:
        logger.error(f"Error uploading video: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{video_id}/replace", response_model=VideoMetadata)
async def replace_video(
    video_id: str,
    file: UploadFile = File(...),
    enable_vision_analysis: bool = Form(True),
    video_service: VideoService = Depends(get_video_service)
):
    """Replace a video with an edited version and process what changed"""
    if not (file.content_type or "").startswith("video/"):
        raise HTTPException(status_code=400, detail="File must be a video")
    try:
        metadata = await video_service.replace_video(video_id, file)
    except UploadTooLarge as e:
        raise HTTPException(status_code=413, detail=str(e))
    except (VideoBusy, SameVideo) as e:
        raise HTTPException(status_code=409, detail=str(e))
    except (RuntimeError, ValueError) as e:
        logger.warning(f"Could not replace video {video_id}: {e}")
        raise HTTPException(status_code=400, detail="Could not read that file as a video")
    if metadata is None:
        raise HTTPException(status_code=404, detail="Video not found")
    await video_service.add_video_to_queue(video_id, enable_vision_analysis)
    return metadata


@router.get("/{video_id}/changes")
async def get_changes(video_id: str, video_service: VideoService = Depends(get_video_service)):
    """What differs from the version this video replaced"""
    found = await video_service.repository.get_changes(video_id)
    if found is None:
        raise HTTPException(status_code=404, detail="There is no processed earlier version to compare with")
    return found


@router.get("/{video_id}/details", response_model=VideoDetails)
async def get_video_details(video_id: str, video_service: VideoService = Depends(get_video_service)):
    """Everything saved about a video and its latest processing run"""
    details = await video_service.get_video_details(video_id)
    if not details:
        raise HTTPException(status_code=404, detail="Video not found")
    return details


@router.get("/{video_id}/frame", response_class=Response)
async def get_video_frame(
    video_id: str,
    at: float = Query(..., ge=0, allow_inf_nan=False, description="Time in seconds"),
    width: int = Query(480, ge=64, le=1920, description="The widest the picture may be"),
    video_service: VideoService = Depends(get_video_service)
):
    """The picture at a time in the video, to show what an answer relies on"""
    picture = await video_service.get_frame(video_id, at, width)
    if picture is None:
        raise HTTPException(status_code=404, detail="There is no picture of this video at that time")
    return Response(picture, media_type="image/jpeg")


@router.get("/{video_id}/file", response_class=FileResponse)
async def get_video_file(video_id: str, video_service: VideoService = Depends(get_video_service)):
    """The video itself, to play from the time behind an answer. Parts of it can be asked for, so it can be seeked"""
    path = await video_service.get_video_file(video_id)
    if path is None:
        raise HTTPException(status_code=404, detail="There is no file for this video")
    return FileResponse(path)


@router.get("/{video_id}/status", response_model=VideoProcessingStatus)
async def get_video_status(
    video_id: str,
    video_service: VideoService = Depends(get_video_service)
):
    """
    Get the processing status of a video
    """
    logger.log(logging.DEBUG, f"Request to endpoint video/status: {video_id}")
    try:
        logger.log(logging.DEBUG, f"Getting status for video: {video_id}")
        status = await video_service.get_video_status(video_id)
        logger.log(
            logging.DEBUG, f"Status for video {video_id}: {status.current_stage if status else 'Not found'}")
        if not status:
            metadata = await video_service.get_video_metadata(video_id)
            logger.log(
                logging.DEBUG, f"Metadata for video {video_id}: {metadata.id if metadata else 'Not found'}")
            if not metadata:
                raise HTTPException(status_code=404, detail="Video not found")
            if metadata.process_end_time is None:
                return VideoProcessingStatus(
                    video_id=video_id,
                    current_stage=ProcessingStage.NOT_STARTED,
                    progress=0.0,
                    message="Video uploaded but not processed yet",
                    status=VideoStatus.UPLOADED,
                    error=None,
                    estimated_completion=None

                )

            return VideoProcessingStatus(
                video_id=video_id,
                current_stage=ProcessingStage.COMPLETED,
                progress=1.0,
                message="Video uploaded and processing completed",
                status=VideoStatus.PROCESSED,
                error=None,
                estimated_completion=metadata.process_end_time
            )
        return status

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting status for video {video_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{video_id}/metadata", response_model=VideoMetadata)
async def get_video_metadata(
    video_id: str,
    video_service: VideoService = Depends(get_video_service)
):
    """
    Get metadata for a specific video
    """
    logger.log(logging.DEBUG,
               f"Request to endpoint video/metadata: {video_id}")
    try:
        metadata = await video_service.get_video_metadata(video_id)

        if not metadata:
            raise HTTPException(status_code=404, detail="Video not found")

        return metadata

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting metadata for video {video_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/list", response_model=VideoListResponse)
async def list_videos(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    status: Optional[VideoStatus] = None,
    video_service: VideoService = Depends(get_video_service)
):
    """
    List all videos with pagination and filtering
    """
    logger.log(logging.DEBUG, f"Request to endpoint video/list")
    try:
        videos, total = await video_service.list_videos(
            page=page,
            limit=limit,
            status=status
        )

        return VideoListResponse(
            videos=videos,
            page=page,
            limit=limit,
            total=total,
            has_more=(page * limit) < total,
            filters=None
        )

    except Exception as e:
        logger.error(f"Error listing videos: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{video_id}/process")
async def process_video(
    video_id: str,
    enable_vision_analysis: bool = True,
    video_service: VideoService = Depends(get_video_service)
):
    """
    Manually trigger processing for a video
    """
    logger.log(logging.DEBUG, f"Request to endpoint video/process")

    # Get video metadata
    metadata = await video_service.get_video_metadata(video_id)
    logger.log(logging.DEBUG, f"Video metadata for processing: {metadata.id}") if metadata else logger.log(
        logging.DEBUG, f"No metadata found for video: {video_id}")

    if not metadata:
        raise HTTPException(status_code=404, detail="Video not found")

    # Shedule processing
    await video_service.add_video_to_queue(video_id, enable_vision_analysis=enable_vision_analysis)

    return JSONResponse(content={
        "success": True,
        "message": f"Video {video_id} queued for processing",
        "video_id": video_id
    })

    # except Exception as e:
    #     logger.error(
    #         f"Error triggering processing for video {video_id}: {str(e)}")
    #     raise HTTPException(status_code=500, detail=str(e))



@router.get("/{video_id}/transcript")
async def get_video_transcript(
    video_id: str,
    format: str = "json",  # json, text, srt
    video_service: VideoService = Depends(get_video_service)
):
    """
    Get the transcript for a video
    """
    logger.log(
        logging.DEBUG, f"Request to endpoint video/transcript: {video_id}")
    try:
        transcript = await video_service.get_video_transcript(video_id, format)

        transcript_text = transcript if isinstance(transcript, str) else transcript.get(
            "text", "") if isinstance(transcript, dict) else ""
        if not transcript_text:
            raise HTTPException(status_code=404, detail="Transcript not found")

        if format == "text":
            return PlainTextResponse(transcript_text)
        elif format == "srt":
            return StreamingResponse(
                iter([transcript_text.encode("utf-8")]),
                media_type="text/plain",
                headers={
                    "Content-Disposition": f"attachment; filename={video_id}.srt"}
            )
        else:  # json
            return JSONResponse(content=transcript_text)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Error getting transcript for video {video_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{video_id}/summary")
async def get_video_summary(
    video_id: str,
    video_service: VideoService = Depends(get_video_service)
):
    """
    Get the summary for a video
    """
    logger.log(logging.DEBUG, f"Request to endpoint video/summary: {video_id}")
    try:
        summary = await video_service.get_video_summary(video_id)

        if not summary:
            metadata = await video_service.get_video_metadata(video_id)
            private = metadata and metadata.policy == VideoPolicy.PRIVATE
            reason = "Summary not found"
            if private:
                reason = "This video is private, so it has no summary. Change its privacy setting to get one."
            elif video_service.calls_left() == 0:
                reason = ("The daily limit of model calls is used up, so there is no summary yet. Try again tomorrow, "
                          "or raise the limit in the Settings tab.")
            raise HTTPException(status_code=404, detail=reason)

        return {
            "video_id": video_id,
            "summary": summary
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting summary for video {video_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


class PolicyUpdate(BaseModel):
    policy: VideoPolicy


@router.put("/{video_id}/policy")
async def set_video_policy(
    video_id: str,
    update: PolicyUpdate,
    video_service: VideoService = Depends(get_video_service)
):
    """
    Choose what may be sent outside for a video
    """
    if not video_service.set_policy(video_id, update.policy):
        raise HTTPException(status_code=404, detail="Video not found")
    await video_service.policy_changed(video_id)
    return {"video_id": video_id, "policy": update.policy}


@router.delete("/{video_id}")
async def delete_video(
    video_id: str,
    video_service: VideoService = Depends(get_video_service)
):
    """
    Delete a video and all its processed data
    """
    logger.log(logging.DEBUG, f"Request to endpoint video/delete: {video_id}")
    try:
        success = await video_service.delete_video(video_id)

        if not success:
            raise HTTPException(status_code=404, detail="Video not found")

        return {
            "success": True,
            "message": f"Video {video_id} deleted successfully"
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting video {video_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))



@router.post("/upload/batch", response_model=BatchUploadResponse)
async def upload_videos_batch(
    files: List[UploadFile] = File(...),
    enable_vision_analysis: bool = Form(True),
    video_service: VideoService = Depends(get_video_service)
):
    """
    Upload multiple videos in batch. A file that is not a video is reported and the others are kept.
    """
    results = []
    logger.log(logging.DEBUG, f"Uploading videos... Batch size: {len(files)}")
    for file in files:
        try:
            if not (file.content_type or "").startswith("video/"):
                raise NotAVideo("File must be a video")
            upload = await video_service.upload_video(file)
            await video_service.queue_upload(upload, enable_vision_analysis)
            results.append({"video_id": upload.metadata.id, "filename": file.filename, "success": True})
        except Exception as e:
            logger.error(f"Error in batch upload of {file.filename}: {e}")
            results.append({"filename": file.filename, "success": False, "error": str(e)})

    successful_count = len([r for r in results if r['success']])
    failed_count = len(results) - successful_count

    return BatchUploadResponse(
        success=successful_count > 0,
        message=f"Batch upload completed: {successful_count} successful, {failed_count} failed",
        total_videos=len(files),
        batch_id=str(uuid.uuid4()),
        results=results,
        successful_uploads=successful_count,
        failed_uploads=failed_count
    )
