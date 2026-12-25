import asyncio
import os
from collections import Counter
from contextlib import nullcontext
from dataclasses import dataclass
import uuid
from datetime import datetime
from typing import Callable, Dict, List, Optional, Any, Tuple
from fastapi import UploadFile
from src.services.llm_service.app.llm_service import LLMService
from src.shared.contracts.video_metadata import VideoMetadata, VideoPolicy
from src.shared.storage.repository.video_repository import VideoRepository
from src.shared.storage.factories import QueueService
from src.shared.contracts.video_metadata import VideoMetadata
from src.services.api_gateway.app.schemas.video_schemas import VideoStatus
from src.services.video_processing.app.contracts.schemas import (
    ProcessingStage, ProcessingStageInfo, SceneDescription, VideoDetails, VideoProcessingStatus)
from src.shared.config.settings import settings
from src.shared.logging.logger import get_logger
from src.services.video_processing.app.processors.video_pipeline import VideoPipeline
from src.services.video_processing.app.processors.media import NotAVideo, measure
from src.services.video_processing.app.processors.chunker import CHUNKER_VERSION, build_chunks, frame_at, looks_like_copy
from src.shared.contracts.chunks import Chunk

logger = get_logger(__name__)

@dataclass
class Upload:
    """What became of an uploaded file."""

    metadata: VideoMetadata  # the new video, or the existing one if the file was already there
    duplicate: bool = False
    similar: Optional[VideoMetadata] = None  # a video this one looks like a re-encoded copy of


class VideoBusy(Exception):
    """The video is being processed, so its file cannot be changed now."""


class SameVideo(Exception):
    """The new file is the one the video already has."""


class UploadTooLarge(Exception):
    """The file is larger than the limit. The message says what the limit is."""


def _check_size(file: UploadFile) -> None:
    if file.size is not None and file.size > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise UploadTooLarge(f"The file is larger than {settings.MAX_UPLOAD_MB} MB, the largest allowed. "
                             "Trim or shrink it, or raise MAX_UPLOAD_MB.")


def as_srt(segments: List[Dict[str, Any]]) -> str:
    """The transcript as subtitles."""
    def clock(seconds: float) -> str:
        hours, rest = divmod(round(seconds * 1000), 3_600_000)
        minutes, rest = divmod(rest, 60_000)
        return f"{hours:02d}:{minutes:02d}:{rest // 1000:02d},{rest % 1000:03d}"

    return "".join(f"{number}\n{clock(s['start'])} --> {clock(s['end'])}\n{s['text'].strip()}\n\n"
                   for number, s in enumerate(segments, 1))


class VideoService:
    def __init__(self, repository: VideoRepository, queue_provider: QueueService, mcp_service: LLMService,
                 pipeline: VideoPipeline, chunker: Callable[[str], List[Chunk]] = build_chunks):
        self.repository = repository
        self.video_queue = queue_provider
        self.mcp_manager = mcp_service
        self.pipeline = pipeline
        self.chunker = chunker
        self._backfill: Optional[asyncio.Task] = None
        self._uploading = asyncio.Lock()  # so two copies of one file cannot both be found new

        # Limit GPU tasks to avoid OOM - can be tuned based on GPU capacity and model size
        self.semaphore = None  # Initialized in lifespan with num_workers
    
    async def get_video_status(self, video_id: str) -> Optional[VideoProcessingStatus]:
        """Get processing status of a video"""

        logger.info(f"Getting status for video: {video_id}")
        status = await self.repository.get_video_status(video_id)

        if status:
            return status
        else:
            meta_data = await self.repository.get_video_metadata(video_id)

            if meta_data and meta_data.process_end_time is not None:
                return VideoProcessingStatus(
                    video_id=video_id,
                    status=VideoStatus.PROCESSED,
                    current_stage=ProcessingStage.COMPLETED,
                    progress=1,
                    estimated_completion=None,
                    message="Video is already processed",
                    error=None
                )
            return None

    async def set_video_status(self, video_id: str, status: VideoProcessingStatus):
        await self.repository.set_video_status(video_id, status)

    async def remove_video_status(self, video_id: str):
        await self.repository.remove_video_status(video_id)

    async def worker(self, worker_id: int):
        logger.info(f"Worker {worker_id} started")
        try:
            while True:
                try:
                    job = await self.video_queue.pop()
                except Exception as e:
                    logger.error(f"Queue error: {e}")
                    await asyncio.sleep(2)
                    continue

                if not job:
                    await asyncio.sleep(1)
                    continue

                try:
                    await self._run_job(worker_id, job['video_id'])
                except Exception as e:
                    logger.error(f"Worker {worker_id} error: {str(e)}")
                    await asyncio.sleep(1)
        # This is triggered by task.cancel() in the lifespan
        except asyncio.CancelledError:
            logger.info(
                f"Worker {worker_id} received shutdown signal. Cleaning up...")
        finally:
            # Perform any per-worker cleanup here
            logger.info(f"Worker {worker_id} has exited.")

    async def _run_job(self, worker_id: int, video_id: str) -> None:
        """Process one queued video and close its job.

        A shutdown cancels this part way through. The job then stays "running", and is
        queued again at the next start.
        """
        job = self.repository.catalogue.claim_job(video_id)
        if job is None:
            return  # already taken, or the video was deleted

        logger.info(f"Worker {worker_id} processing {video_id} (attempt {job.attempts})")
        try:
            metadata = await self.get_video_metadata(video_id)
            if not metadata:
                raise ValueError(f"Metadata not found for video {video_id}")
            async with self.semaphore:  # type: ignore
                await self.process_video(video_id, metadata.storage_path, enable_vision_analysis=job.vision,
                                         reuse_saved=job.attempts > 1)
        except Exception:
            # A failure is reported to the user, who can retry. Only interruptions are retried here
            self.repository.catalogue.finish_job(video_id)
            raise
        self.repository.catalogue.finish_job(video_id)

    async def start(self, num_workers: int = 1):
        """Queue the saved jobs, then start multiple worker loops"""
        self._backfill = asyncio.create_task(self._chunk_older_videos())
        for video_id in self.repository.catalogue.queued_jobs():
            await self.video_queue.push({"video_id": video_id})

        # Create the semaphore here, inside the active event loop
        if self.semaphore is None:
            self.semaphore = asyncio.Semaphore(2)
            logger.info(
                "GPU Semaphore initialized within the active event loop.")

        workers = []
        for i in range(1):
            workers.append(asyncio.create_task(self.worker(i)))

        self.workers = workers

    async def end(self):
        """Gracefully stop asyncio worker tasks"""
        if self._backfill:
            self._backfill.cancel()
            await asyncio.gather(self._backfill, return_exceptions=True)
            self._backfill = None
        if not self.workers:
            return

        logger.info(f"Stopping {len(self.workers)} workers...")
        for worker in self.workers:
            worker.cancel()

        try:
            # Wait for workers to acknowledge cancellation
            await asyncio.wait_for(
                asyncio.gather(*self.workers, return_exceptions=True),
                timeout=5.0
            )
        except asyncio.TimeoutError:
            logger.warning("Workers timed out during shutdown.")
        finally:
            self.workers = []

    async def ensure_chunks(self, video_id: str) -> None:
        """Split a video into chunks, unless the current chunker already has.

        A failure is logged and not raised: the transcript and summary do not depend on chunks.
        """
        catalogue = self.repository.catalogue
        metadata = await self.repository.get_video_metadata(video_id)
        if not metadata or catalogue.has_chunks(video_id, CHUNKER_VERSION):
            return
        try:
            chunks = await asyncio.to_thread(self.chunker, metadata.storage_path)
            catalogue.save_chunks(video_id, chunks, CHUNKER_VERSION)
            logger.info(f"Saved {len(chunks)} chunks for video {video_id}")
        except Exception:
            logger.exception(f"Could not split video {video_id} into chunks")

    async def _chunk_older_videos(self) -> None:
        """Give older videos their real length and size, and chunks if they have none, one at a time."""
        for metadata in self.repository.catalogue.list_metadata():
            await self._measure_older_video(metadata.id)
            await self.ensure_chunks(metadata.id)

    async def _measure_older_video(self, video_id: str) -> None:
        """Videos saved before files were measured hold a size of 0 and made-up details."""
        catalogue = self.repository.catalogue
        metadata = catalogue.get_metadata(video_id)
        if not metadata or metadata.file_size or not os.path.isfile(metadata.storage_path):
            return
        try:
            media = await asyncio.to_thread(measure, metadata.storage_path)
        except Exception as e:
            logger.warning(f"Could not measure video {video_id}: {e}")
            return
        metadata = catalogue.get_metadata(video_id)  # read again: it may have changed meanwhile
        if metadata:
            catalogue.save_metadata(metadata.model_copy(update=vars(media)))

    async def add_video_to_queue(self, video_id: str, enable_vision_analysis: bool = True):
        """Add video to processing queue. Does nothing if it is being processed now."""
        if not self.repository.catalogue.add_job(video_id, enable_vision_analysis):
            return
        status = VideoProcessingStatus(
            video_id=video_id,
            status=VideoStatus.UPLOADED,
            current_stage=ProcessingStage.QUEUED,
            progress=0.0,
            estimated_completion=None,
            message="Video queued for processing",
            error=None
        )
        self._record_event(status)
        await self.set_video_status(video_id, status)
        # The queue only wakes a worker; the job itself is in the catalogue
        await self.video_queue.push({"video_id": video_id})
        logger.debug(f"Added to Queue :: {video_id}")

    async def process_video(self, video_id: str, video_path: str,
                            enable_vision_analysis: bool = True,
                            auto_load_mcp: bool = False,
                            save_results: bool = True,
                            reuse_saved: bool = False
                            ) -> Dict[str, Any]:
        """Process a video through the pipeline"""

        # Fetch initial status from cache
        status_obj = await self.repository.get_video_status(video_id)
        
        if not status_obj:
            raise ValueError(f"Video {video_id} not found in processing queue")

        async def progress_callback(stage, progress, message):
            await self._update_status(
                video_id,
                status_obj,
                VideoStatus.PROCESSING,
                data={
                    "current_stage": stage,
                    "progress": progress,
                    "message": message
                }
            )
            await asyncio.sleep(0.5)

        # A retry continues from what the interrupted run saved, so Gemini is not asked twice
        saved_transcript = await self.repository.get_transcript(video_id) if reuse_saved else None
        saved_summary = await self.repository.get_summary(video_id) if reuse_saved else None

        async def save_transcript(transcript: Dict[str, Any]) -> None:
            await self._require_video(video_id)
            await self.repository.save_transcript(video_id, transcript)

        async def save_summary(summary: str) -> None:
            await self._require_video(video_id)
            await self.repository.save_summary(video_id, summary)

        try:
            # 1. Trigger the INITIATING stage
            await self._update_status(video_id, status_obj, VideoStatus.PROCESSING,
                                      data={"current_stage": ProcessingStage.INITIATING,
                                            "progress": 0.05,
                                            "message": "Initializing pipeline..."})

            # 2. Run pipeline (This will call progress_callback many times)
            gate = getattr(self.mcp_manager, "gate", None)
            if gate and status_obj.calls is None:
                status_obj.calls = []
            with gate.recording(status_obj.calls) if gate else nullcontext():
                result = await self.pipeline.process(
                    video_path=video_path,
                    video_id=video_id,
                    enable_vision_analysis=enable_vision_analysis,
                    callback=progress_callback,
                    transcript=saved_transcript,
                    summary=saved_summary,
                    on_transcript=save_transcript,
                    on_summary=save_summary,
                    **await self._previous_version(video_id)
                )

            # 3. Save Results
            if save_results and result.get("success"):
                # Update message before saving
                await self._update_status(video_id, status_obj, VideoStatus.PROCESSING,
                                          data={"current_stage": ProcessingStage.COMPLETED,
                                                "message": "Saving results..."})
                await self._save_processing_results(video_id, result)

            if result.get("success"):
                await self._update_status(video_id, status_obj, VideoStatus.PROCESSING,
                                          data={"current_stage": ProcessingStage.INDEXING,
                                                "message": "Splitting into chunks..."})
                await self.ensure_chunks(video_id)
                await self.repository.finish_version(video_id)

            # MCP Integration
            if auto_load_mcp and result.get("success"):
                mcp_result = await self.mcp_manager.load_video(video_id)
                result["mcp_loaded"] = mcp_result.get("success", False)
                if result["mcp_loaded"]:
                    logger.info(f"Auto-loaded video {video_id} to MCP")

            # 4. Final Success
            await self._update_status(video_id, status_obj, VideoStatus.PROCESSED)

            return result

        except Exception as e:
            logger.error(
                f"Pipeline Failed for {video_id}: {str(e)}", exc_info=True)
            # Ensure the DB/Cache reflects the failure
            await self._update_status(
                video_id,
                status_obj,
                VideoStatus.FAILED,
                data={"error": str(e), "current_stage": "failed"}
            )
            raise e

    async def _previous_version(self, video_id: str) -> Dict[str, Any]:
        """What the pipeline needs to reuse the replaced version, if this video has just been replaced."""
        previous = await self.repository.get_pending_version(video_id)
        if not previous:
            return {}
        return {"previous": previous, "chunks": self.repository.catalogue.get_chunks(video_id)}

    async def _require_video(self, video_id: str) -> None:
        """Stop a deleted video from getting new files."""
        if not await self.repository.get_video_metadata(video_id):
            raise LookupError(f"Video {video_id} does not exist; it may have been deleted")

    async def process_video_batch(self, video_ids: List[str], video_paths: List[str],
                                  enable_vision_analysis: bool = True) -> List[Dict[str, Any]]:
        """Process a batch of videos through the pipeline"""
        results = []
        for video_id, video_path in zip(video_ids, video_paths):
            res = await self.process_video(video_id, video_path, enable_vision_analysis)
            results.append(res)
        return results

    async def upload_video(self, file: UploadFile, policy: VideoPolicy = VideoPolicy.PRIVATE) -> Upload:
        """Store a video, unless this exact file is already in the library.

        A re-encoded copy is stored, and reported so that the user can decide which to keep.
        """
        _check_size(file)
        video_id = str(uuid.uuid4())

        try:
            async with self._uploading:
                video_path = await self.repository.save_video(file, video_id)
                content_hash = await self.repository.hash_video(video_path)
                # A record whose file is gone cannot stand in for the new upload
                existing = next((v for v in self.repository.catalogue.find_by_hash(content_hash)
                                 if os.path.isfile(v.storage_path)), None)
                if existing:
                    await self.repository.delete_video_data(video_id)  # only the file just saved
                    return Upload(existing, duplicate=True)

                try:
                    metadata = await self.pipeline.get_metadata(video_path, video_id, file)
                except NotAVideo:
                    await self.repository.delete_video_data(video_id)  # only the file just saved
                    raise
                metadata.content_hash = content_hash
                metadata.policy = policy
                await self.repository.save_video_metadata(metadata)

            await self.ensure_chunks(video_id)
            return Upload(metadata, similar=self._find_copy(video_id))

        except Exception as e:
            logger.error(f"Error uploading video: {str(e)}")
            raise

    async def replace_video(self, video_id: str, file: UploadFile) -> Optional[VideoMetadata]:
        """Put an edited file in place of a video's, keeping its ID. Returns None if there is no such video.

        Processing it afterwards redoes only what differs from the version before.
        """
        _check_size(file)
        async with self._uploading:
            old = await self.repository.get_video_metadata(video_id)
            if not old:
                return None
            status = await self.get_video_status(video_id)
            if status and (status.status == VideoStatus.PROCESSING or status.current_stage == ProcessingStage.QUEUED):
                raise VideoBusy("This video is being processed. Replace it when that has finished.")
            await self.ensure_chunks(video_id)  # of the old file, while it is still there

            upload_id = str(uuid.uuid4())
            path = await self.repository.save_video(file, upload_id)
            try:
                content_hash = await self.repository.hash_video(path)
                if content_hash == old.content_hash:
                    raise SameVideo("This is the file the video already has.")
                chunks = await asyncio.to_thread(self.chunker, path)  # fails here if it is not a video
                new = await self.pipeline.get_metadata(path, video_id, file)
                new.content_hash, new.policy, new.upload_time = content_hash, old.policy, old.upload_time
                await self.repository.replace_video(new, path, chunks, CHUNKER_VERSION)
            finally:
                if os.path.exists(path):
                    os.remove(path)
            await self.repository.remove_video_status(video_id)
            if self.mcp_manager:
                self.mcp_manager.forget(video_id)
            return new

    def _find_copy(self, video_id: str) -> Optional[VideoMetadata]:
        """The earliest other video that this one looks like a copy of."""
        catalogue = self.repository.catalogue
        chunks = catalogue.get_chunks(video_id)
        for other in reversed(catalogue.list_metadata()):
            if other.id != video_id and os.path.isfile(other.storage_path) and looks_like_copy(chunks, catalogue.get_chunks(other.id)):
                return other
        return None

    async def queue_upload(self, upload: Upload, enable_vision_analysis: bool) -> None:
        """Queue an uploaded video, unless it is one already processed: that would use Gemini again."""
        if upload.duplicate:
            status = await self.get_video_status(upload.metadata.id)
            if status and status.status == VideoStatus.PROCESSED:
                return
        await self.add_video_to_queue(upload.metadata.id, enable_vision_analysis=enable_vision_analysis)

    async def get_video_metadata(self, video_id: str) -> Optional[VideoMetadata]:
        """Get video metadata"""
        metadata = await self.repository.get_video_metadata(video_id)
        return metadata

    async def get_frame(self, video_id: str, seconds: float, width: int = 480) -> Optional[bytes]:
        """The picture at this time, or None if there is no such video, file or picture."""
        metadata = await self.repository.get_video_metadata(video_id)
        if not metadata or not os.path.isfile(metadata.storage_path):
            return None
        try:
            return await asyncio.to_thread(frame_at, metadata.storage_path, seconds, width)
        except RuntimeError as e:
            logger.warning(f"No frame of {video_id} at {seconds}s: {e}")
            return None

    async def get_video_file(self, video_id: str) -> Optional[str]:
        """Where the video's file is, or None if there is no such video or file."""
        metadata = await self.repository.get_video_metadata(video_id)
        return metadata.storage_path if metadata and os.path.isfile(metadata.storage_path) else None

    async def get_video_transcript(self, video_id: str, format: str = "json") -> Optional[Any]:
        """Get video transcript"""
        try:
            # Only the JSON is saved; the other formats are made from it
            transcript = await self.repository.get_transcript(video_id)
            if transcript and format == "srt":
                return as_srt(transcript.get("segments", []))
            return transcript
        except Exception as e:
            logger.error(f"Error getting transcript: {str(e)}")
            return None

    async def get_video_summary(self, video_id: str) -> Optional[str]:
        """The saved summary, or a new one if the video may be sent to the model and has none yet."""
        summary = await self.repository.get_summary(video_id)
        if summary or not self.mcp_manager or self.repository.catalogue.has_job(video_id):
            return summary
        transcript = await self.repository.get_transcript(video_id) or {}
        frames = await self.repository.shown_frames(video_id)
        if not transcript.get("text", "").strip() and not frames:
            return None
        summary = await self.mcp_manager.generate_summary(video_id, transcript, frames)
        if summary:
            await self.repository.save_summary(video_id, summary)
        return summary

    async def get_video_details(self, video_id: str) -> Optional[VideoDetails]:
        """What is saved about a video. Nothing is generated, so looking costs no model call."""
        metadata = await self.repository.get_video_metadata(video_id)
        if not metadata:
            return None
        transcript = await self.repository.get_transcript(video_id) or {}
        frames = await self.repository.get_frames_data(video_id) or []
        return VideoDetails(
            video_id=video_id, name=metadata.filename, policy=metadata.policy.value, file_size=metadata.file_size,
            duration=metadata.duration, width=metadata.width, height=metadata.height, fps=metadata.fps,
            uploaded_at=metadata.upload_time, status=await self.repository.get_video_status(video_id),
            transcript=[{key: s.get(key) for key in ("start", "end", "text")} for s in transcript.get("segments", [])],
            scenes=[SceneDescription(start=f.get("start", f.get("start_time", 0)),
                                     end=f.get("end", f.get("end_time", 0)), description=f["description"])
                    for f in frames if f.get("description")],
            sounds=await self.repository.get_sounds(video_id),
            changes=await self.repository.get_changes(video_id),
            summary=await self.repository.get_summary(video_id),
            chunks=dict(Counter(c.track.value for c in self.repository.catalogue.get_chunks(video_id))))

    def calls_left(self) -> Optional[int]:
        """Model calls left today, or None if there is no model to count them for."""
        gate = getattr(self.mcp_manager, "gate", None)
        return gate.remaining() if gate else None

    def set_policy(self, video_id: str, policy: VideoPolicy) -> bool:
        """Returns False if there is no such video."""
        return self.repository.catalogue.set_policy(video_id, policy)

    async def _reindex(self, video_id: str) -> None:
        """The search index is built again at the next question."""
        await self.repository.drop_index(video_id)
        if self.mcp_manager:
            self.mcp_manager.forget(video_id)

    async def policy_changed(self, video_id: str) -> None:
        """A change between Full and the rest changes what may be searched."""
        if await self.repository.get_frames_data(video_id):
            await self._reindex(video_id)

    async def list_videos(self, page: int = 1, limit: int = 20,
                          status: Optional[VideoStatus] = None) -> Tuple[List[VideoMetadata], int]:
        """One page of the library, newest first, and how many videos match."""
        videos = await self.repository.list_videos(page, limit, status)  # every video; paged here
        if status:
            matching = []
            for video in videos:
                current = await self.get_video_status(video.id)
                if (current.status if current else VideoStatus.UPLOADED) == status:
                    matching.append(video)
            videos = matching
        first = (page - 1) * limit
        return videos[first:first + limit], len(videos)

    async def delete_video(self, video_id: str) -> bool:
        """Delete a video and all its data. Returns False if it does not exist."""
        deleted = await self.repository.delete_video_data(video_id)
        if deleted:
            logger.info(f"Deleted video {video_id}")
        return deleted

    async def health_check(self) -> Dict[str, Any]:
        """Service health check"""
        return {
            "healthy": True,
            "service": "video_service",
            "queue_size": await self.video_queue.get_size(),
            "processed_count": await self.repository.get_processed_count(),
            "timestamp": datetime.now()
        }

    async def _update_status(self,
                             video_id: str,
                             status_obj: VideoProcessingStatus,
                             status: VideoStatus,
                             data: Optional[Dict] = None):

        logger.debug(f"Updating status for {video_id}: {status} | Data: {data}")
        if not status_obj:
            return

        status_obj.status = status
        status_obj.updated_at = datetime.now()

        if data:
            status_obj.current_stage = data.get(
                "current_stage", status_obj.current_stage)
            status_obj.progress = data.get("progress", status_obj.progress)
            status_obj.message = data.get("message", status_obj.message)
            status_obj.error = data.get("error", status_obj.error)
            status_obj.estimated_completion = data.get(
                "estimated_completion", status_obj.estimated_completion)

        if status == VideoStatus.PROCESSED or status == VideoStatus.FAILED:
            status_obj.progress = 1.0
            # If no message was passed in 'data', set a default
            if not data or "message" not in data:
                status_obj.message = "Processing completed" if status == VideoStatus.PROCESSED else "Processing failed"

            status_obj.estimated_completion = datetime.now()

            # Sync to permanent storage
            metadata = await self.repository.get_video_metadata(video_id)
            if metadata:
                metadata.process_start_time = status_obj.created_at
                metadata.process_end_time = datetime.now()
                metadata.status = status
                await self.repository.save_video_metadata(metadata)

        self._record_event(status_obj)

        # CRITICAL: Always push to cache so the frontend sees the update
        await self.repository.set_video_status(video_id, status_obj)

    def _record_event(self, status_obj: VideoProcessingStatus):
        """Append the current step to the processing history, skipping repeats"""
        last = status_obj.stages[-1] if status_obj.stages else None
        stage = ProcessingStage(status_obj.current_stage)
        if last and (last.stage, last.message) == (stage, status_obj.message):
            return
        status_obj.stages.append(ProcessingStageInfo(
            stage=stage,
            status=status_obj.status,
            start_time=datetime.now(),
            progress=status_obj.progress,
            message=status_obj.message,
            error=status_obj.error
        ))

    async def _save_processing_results(self, video_id: str, result: Dict[str, Any]):
        """Save processing results to storage"""

        logger.debug(f"Saving processing results for video {video_id}...")

        # Save transcript
        if "transcript" in result:
            await self.repository.save_transcript(video_id, result["transcript"])

        # Save summary
        if result.get("summary"):
            await self.repository.save_summary(video_id, result["summary"])

        # Save frames data
        if result.get("frames"):
            await self.repository.save_frames(video_id, result["frames"])

        # An empty list is saved too: it replaces what an earlier run heard
        if result.get("sounds") is not None:
            await self.repository.save_sounds(video_id, result["sounds"])

        if "transcript" in result or result.get("frames") or result.get("sounds") is not None:
            await self._reindex(video_id)

        # Cache results
        await self.repository.set_video_results(video_id, result)

        # Save embeddings
        if result.get("embeddings"):
            await self.repository.save_embeddings(video_id, result["embeddings"])

        logger.debug(
            f"Processing results for video {video_id} saved successfully")
