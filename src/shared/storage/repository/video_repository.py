from pathlib import Path

import asyncio
import hashlib
import json
import uuid
from typing import List, Optional, BinaryIO, Dict, Any
from io import BytesIO
from os import path
from fastapi import UploadFile
from langchain_community.vectorstores import FAISS
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from src.services.video_processing.app.contracts.schemas import VideoProcessingStatus, ProcessingStage
from src.services.api_gateway.app.schemas.video_schemas import VideoStatus
from src.shared.config.settings import settings
from src.shared.storage.base.base_cache import CacheProvider
from src.shared.storage.base.base_vector_store import VectorStore, VectorStoreProvider
from src.services.video_processing.app.processors import versions
from src.shared.contracts.chunks import Chunk
from src.shared.contracts.video_metadata import VideoMetadata, VideoPolicy
from src.shared.storage.base.base_storage import StorageProvider
from src.shared.storage.repository.catalogue import Catalogue
from src.shared.logging.logger import get_logger

logger = get_logger(__name__)

# The first run and two retries. A video that keeps stopping the server must not be retried for ever
MAX_JOB_ATTEMPTS = 3
INDEX_VERSION = 4  # raise when what is indexed changes, so that older indexes are built again
NEIGHBOURS = 1  # transcript lines sent on each side of a match
LIBRARY_CHAT = "_library"  # the chat about all videos is kept under this name; video IDs never look like it


class NothingSaid(ValueError):
    """A transcript with no speech, and nothing shown or heard to search instead."""


class VideoRepository:
    def __init__(self, storage: StorageProvider, vector_store: VectorStoreProvider, cache: CacheProvider,
                 catalogue: Catalogue):
        self.storage = storage
        self.vector_store = vector_store
        self.cache = cache
        self.catalogue = catalogue

    async def prepare(self) -> None:
        """Bring the catalogue up to date. Call once at startup, before any processing begins.

        Assumes one server process: any job still marked as running was interrupted.
        """
        await self._import_old_records()
        await self._hash_older_videos()
        requeued, abandoned = self.catalogue.recover_jobs(MAX_JOB_ATTEMPTS)
        for video_id in requeued:
            logger.info(f"Processing of video {video_id} was interrupted; queued again")

        queued = set(self.catalogue.queued_jobs())
        for status in self.catalogue.list_unfinished():
            if status.video_id in queued:
                status.status = VideoStatus.UPLOADED
                status.current_stage = ProcessingStage.QUEUED
                status.progress = 0.0
                status.message = "Queued again after a restart"
                status.error = None
            else:
                status.status = VideoStatus.FAILED
                status.current_stage = ProcessingStage.FAILED
                status.message = "Processing was interrupted"
                status.error = (
                    f"Processing was interrupted {MAX_JOB_ATTEMPTS} times. Retry it to try again."
                    if status.video_id in abandoned else "The server stopped before processing finished")
            self.catalogue.set_status(status.video_id, status)

    async def _import_old_records(self) -> None:
        """Copy records from the JSON files used before the catalogue. The files are not changed."""
        for file in await self.storage.list_files("metadata/"):
            video_id = path.splitext(file["name"])[0]
            try:
                metadata = VideoMetadata.model_validate_json(await self._read_text(file["path"]) or "")
                if not self._is_video_id(video_id) or metadata.id != video_id:
                    raise ValueError("the file name is not the video's ID")
            except ValueError as e:
                logger.error(f"Could not import {file['path']}: {e}")
                continue
            if self.catalogue.add_if_missing(metadata, await self._read_old_status(video_id)):
                logger.info(f"Imported video {video_id} into the catalogue")

    async def _read_old_status(self, video_id: str) -> Optional[VideoProcessingStatus]:
        data = await self._read_text(f"status/{video_id}.json")
        if not data:
            return None
        try:
            return VideoProcessingStatus.model_validate_json(data)
        except ValueError as e:
            logger.error(f"Ignoring the unreadable status of video {video_id}: {e}")
            return None

    async def save_video_metadata(self, metadata: VideoMetadata) -> None:
        """Save video metadata"""
        self.catalogue.save_metadata(metadata)

    async def save_raw_video(self, video_id: str, file_stream: BinaryIO):
        """Handles the actual file persistence"""
        path = f"videos/{video_id}.mp4"
        return await self.storage.save_file(file_stream, path)

    async def get_video_status(self, video_id: str) -> Optional[VideoProcessingStatus]:
        """Get processing status of a video"""
        return self.catalogue.get_status(video_id)

    async def set_video_status(self, video_id: str, status: VideoProcessingStatus) -> None:
        """Set processing status of a video. Raises LookupError if the video does not exist."""
        self.catalogue.set_status(video_id, status)

    async def _read_text(self, file_path: str) -> Optional[str]:
        if not await self.storage.file_exists(file_path):
            return None
        file_obj = await self.storage.get_file(file_path)
        if not file_obj:
            return None
        try:
            return file_obj.read().decode('utf-8')
        finally:
            file_obj.close()

    async def set_video_results(self, video_id: str, results: Dict[str, Any]):
        """Set processing results and increment global count atomically"""
        await self.cache.set(
            key=f"video:{video_id}:results",
            value=json.dumps(results),
            ttl=86400  # Extend to 24 hours so users don't lose results immediately
        )
        # This is now thread-safe!
        await self.cache.increment(f"video:results:count")

    async def get_processed_count(self) -> int:
        """Get processed count of a video"""
        data = await self.cache.get(f"video:results:count")
        if data:
            count = json.loads(data)
            return count
        return 0

    async def set_processed_count(self, count: int):
        """Set processed count of a video"""
        await self.cache.set(
            key=f"video:results:count",
            value=json.dumps(count)
        )
        return 0

    async def remove_video_status(self, video_id: str) -> None:
        """Remove processing status of a video"""
        self.catalogue.set_status(video_id, None)

    # Video-specific operations

    async def hash_video(self, video_path: str) -> str:
        """SHA-256 of a stored video file."""
        def digest() -> str:
            with open(video_path, "rb") as file:
                return hashlib.file_digest(file, "sha256").hexdigest()

        return await asyncio.to_thread(digest)

    async def _hash_older_videos(self) -> None:
        """Record hashes for videos uploaded before duplicates were detected."""
        for metadata in self.catalogue.list_metadata():
            if metadata.content_hash or not path.isfile(metadata.storage_path):
                continue
            metadata.content_hash = await self.hash_video(metadata.storage_path)
            self.catalogue.save_metadata(metadata)

    async def save_video(self, file: UploadFile, video_id: str) -> str:
        """Save video file with standardized naming"""
        # Get file extension
        filename = file.filename or f"video_{video_id}"
        ext = '.' + filename.split('.')[-1] if '.' in filename else '.mp4'
        video_path = f"videos/{video_id}{ext}"

        # Pass the file object directly to the provider - it can handle streaming or in-memory as needed
        return await self.storage.save_file(file.file, video_path)

    async def get_video_metadata(self, video_id: str) -> Optional[VideoMetadata]:
        """Get video metadata"""
        return self.catalogue.get_metadata(video_id)

    async def save_transcript(self, video_id: str, transcript_data: Dict[str, Any]) -> str:
        """Save transcript data"""
        transcript_path = f"transcripts/{video_id}.json"
        content = BytesIO(json.dumps(
            transcript_data, indent=2).encode('utf-8'))
        return await self.storage.save_file(content, transcript_path)

    async def get_transcript(self, video_id: str, format: str = "json") -> Optional[Any]:
        """Get transcript for a video"""
        transcript_path = f"transcripts/{video_id}.{format}"

        if not await self.storage.file_exists(transcript_path):
            return None

        file_obj = await self.storage.get_file(transcript_path)
        if not file_obj:
            return None

        try:
            content = file_obj.read().decode('utf-8')
            if format == "json":
                return json.loads(content)
            return content
        except Exception as e:
            logger.error(f"Error loading transcript for {video_id}: {str(e)}")
            return None
        finally:
            if file_obj:
                file_obj.close()

    async def save_summary(self, video_id: str, summary: str) -> str:
        """Save video summary"""
        summary_path = f"summaries/{video_id}.txt"
        content = BytesIO(summary.encode('utf-8'))
        return await self.storage.save_file(content, summary_path)

    async def list_videos(self, page, limit, status) -> List[VideoMetadata]:
        """List all videos, newest first"""
        return self.catalogue.list_metadata()

    async def get_summary(self, video_id: str) -> Optional[str]:
        """Get summary for a video"""
        summary_path = f"summaries/{video_id}.txt"

        if not await self.storage.file_exists(summary_path):
            return None

        file_obj = await self.storage.get_file(summary_path)
        if not file_obj:
            return None

        try:
            return file_obj.read().decode('utf-8')
        except Exception as e:
            logger.error(f"Error loading summary for {video_id}: {str(e)}")
            return None
        finally:
            if file_obj:
                file_obj.close()

    async def save_frames(self, video_id: str, frames_data: Dict[str, Any]) -> str:
        """Save frames data"""
        frames_path = f"frames/{video_id}.json"
        content = BytesIO(json.dumps(frames_data, indent=2).encode('utf-8'))
        return await self.storage.save_file(content, frames_path)

    async def get_recreations(self, video_id: str) -> Dict[str, Any]:
        """What was rebuilt from frames of this video, kept so that asking again costs nothing."""
        saved = await self._read_text(f"recreations/{video_id}.json")
        return json.loads(saved) if saved else {}

    async def save_recreations(self, video_id: str, recreations: Dict[str, Any]) -> None:
        await self._write_json(f"recreations/{video_id}.json", recreations)

    async def get_entities(self, video_id: str) -> Dict[str, Any]:
        """What this video's scenes look like, and the names the user gave places in it."""
        saved = await self._read_text(f"entities/{video_id}.json")
        return json.loads(saved) if saved else {}

    async def save_entities(self, video_id: str, entities: Dict[str, Any]) -> None:
        await self._write_json(f"entities/{video_id}.json", entities)

    async def get_frames_data(self, video_id: str) -> Optional[Dict[str, Any]]:
        """Get frames data for a video"""
        frames_path = f"frames/{video_id}.json"

        if not await self.storage.file_exists(frames_path):
            return None

        file_obj = await self.storage.get_file(frames_path)
        if not file_obj:
            return None

        try:
            content = file_obj.read().decode('utf-8')
            return json.loads(content)
        except Exception as e:
            logger.error(f"Error loading frames data for {video_id}: {str(e)}")
            return None
        finally:
            if file_obj:
                file_obj.close()

    async def save_sounds(self, video_id: str, sounds: List[Dict[str, Any]]) -> None:
        """Save the sounds heard besides speech"""
        await self.storage.save_file(BytesIO(json.dumps(sounds, indent=2).encode("utf-8")), f"sounds/{video_id}.json")

    async def get_sounds(self, video_id: str) -> List[Dict[str, Any]]:
        if self.storage is None:
            return []
        text = await self._read_text(f"sounds/{video_id}.json")
        return json.loads(text) if text else []

    async def has_observations(self, video_id: str) -> bool:
        """Whether there is anything besides speech to search: sounds, or frames of a video that is still Full."""
        return bool(await self.get_sounds(video_id) or await self.shown_frames(video_id))

    async def get_pending_version(self, video_id: str) -> Optional[Dict[str, Any]]:
        """The version that was replaced, until the new one has been processed."""
        if self.storage is None:
            return None
        text = await self._read_text(f"versions/{video_id}/pending.json")
        return json.loads(text) if text else None

    async def finish_version(self, video_id: str) -> None:
        """Keep the replaced version under its number, once the new one has what it needs from it."""
        pending = await self.get_pending_version(video_id)
        if pending:
            await self._write_json(f"versions/{video_id}/{pending['version']}.json", pending)
            await self.storage.delete_file(f"versions/{video_id}/pending.json")

    async def get_previous_version(self, video_id: str) -> Optional[Dict[str, Any]]:
        """The last replaced version, once the one that replaced it has been processed."""
        if self.storage is None or await self.get_pending_version(video_id):
            return None
        numbers = [int(f["name"][:-5]) for f in await self.storage.list_files(f"versions/{video_id}")
                   if f["name"].endswith(".json") and f["name"][:-5].isdigit()]
        if not numbers:
            return None
        text = await self._read_text(f"versions/{video_id}/{max(numbers)}.json")
        return json.loads(text) if text else None

    async def get_changes(self, video_id: str) -> Optional[Dict[str, Any]]:
        """What differs from the version before. None if there is none to compare with."""
        previous = await self.get_previous_version(video_id)
        if not previous:
            return None
        metadata = self.catalogue.get_metadata(video_id)
        # Descriptions of frames may be used only while the video is Full
        full = metadata is not None and metadata.policy == VideoPolicy.FULL
        changes = versions.speech_changes(previous["transcript"], await self.get_transcript(video_id))
        changes += versions.picture_changes(
            [Chunk.model_validate(c) for c in previous["chunks"]], self.catalogue.get_chunks(video_id),
            (previous["frames"] or []) if full else [], (await self.get_frames_data(video_id) or []) if full else [])
        return {"since_version": previous["version"], "changes": sorted(changes, key=lambda c: c["start"])}

    async def _write_json(self, file_path: str, value: Any) -> None:
        await self.storage.save_file(BytesIO(json.dumps(value, indent=2).encode("utf-8")), file_path)

    async def replace_video(self, new: VideoMetadata, new_path: str, chunks: List[Chunk], chunker: int) -> None:
        """Make the file at `new_path` the video with this ID. What was found in the old file is set aside, not
        deleted, and nothing found in it stays current.
        """
        old = self.catalogue.get_metadata(new.id)
        folder = f"versions/{new.id}"
        pending = await self.get_pending_version(new.id)
        number = pending["version"] if pending else 1 + sum(
            f["name"][:-5].isdigit() for f in await self.storage.list_files(folder))
        # Replaced again before it was processed: the last processed version is still the one to reuse
        if not pending:
            await self._write_json(f"{folder}/pending.json", {
                "version": number, "metadata": old.model_dump(mode="json"),
                "transcript": await self.get_transcript(new.id), "frames": await self.get_frames_data(new.id),
                "sounds": await self.get_sounds(new.id) if await self.storage.file_exists(f"sounds/{new.id}.json")
                else None,
                "summary": await self.get_summary(new.id), "chat": await self._read_text(f"chat/{new.id}/history.json"),
                "chunks": [c.model_dump(mode="json") for c in self.catalogue.get_chunks(new.id)]})

        # Moved on disk: the storage interface has no move, and copying a large video takes long
        current = Path(old.storage_path)
        kept = current.parent.parent / folder
        kept.mkdir(parents=True, exist_ok=True)
        if current.is_file():
            current.replace(kept / f"{number}{'-unprocessed' if pending else ''}{current.suffix}")
        target = current.parent / f"{new.id}{Path(new_path).suffix}"
        Path(new_path).replace(target)
        new.storage_path = str(target)

        for file_path in [f"transcripts/{new.id}.{ext}" for ext in ("json", "txt", "srt")] + [
                f"summaries/{new.id}.txt", f"frames/{new.id}.json", f"sounds/{new.id}.json",
                f"recreations/{new.id}.json", f"entities/{new.id}.json",
                f"chat/{new.id}/history.json"]:
            if await self.storage.file_exists(file_path):
                await self.storage.delete_file(file_path)
        await self.vector_store.delete_all(new.id)
        for key in (f"video:{new.id}:results", f"chat:{new.id}:history"):
            await self.cache.delete(key)
        self.catalogue.forget_summary(new.id)
        self.catalogue.save_metadata(new)
        self.catalogue.save_chunks(new.id, chunks, chunker)

    @staticmethod
    def _is_video_id(video_id: str) -> bool:
        """True only for a complete ID in the form upload_video creates"""
        try:
            return str(uuid.UUID(video_id)) == video_id
        except ValueError:
            return False

    async def _forget_in_library_chat(self, video_id: str) -> None:
        """Take out the questions across videos whose answers used this one."""
        name = f"chat/{LIBRARY_CHAT}/history.json"
        if not await self.storage.file_exists(name):
            return
        with await self.storage.get_file(name) as file:
            history = json.loads(file.read())
        kept: list = []
        for question, reply in zip(history[::2], history[1::2]):
            if video_id not in reply.get("videos", []):
                kept += [question, reply]
        if len(kept) != len(history):
            await self.storage.save_file(BytesIO(json.dumps(kept).encode("utf-8")), name)
            await self.cache.delete(f"chat:{LIBRARY_CHAT}:history")

    async def delete_video_data(self, video_id: str) -> bool:
        """Delete all data belonging to exactly one video.

        Returns False if the video does not exist. Raises RuntimeError if some files
        could not be deleted; the record is then kept so the delete can be retried.
        """
        if not self._is_video_id(video_id):
            return False

        # The extension varies, so list these folders and compare the whole name
        paths = [
            file["path"]
            for folder in ("videos/", "thumbnails/")
            for file in await self.storage.list_files(folder)
            if path.splitext(file["name"])[0] == video_id
        ]
        fixed_paths = [f"transcripts/{video_id}.{ext}" for ext in ("json", "txt", "srt")] + [
            f"summaries/{video_id}.txt",
            f"frames/{video_id}.json",
            f"sounds/{video_id}.json",
            f"recreations/{video_id}.json",
            f"entities/{video_id}.json",
            f"motion/{video_id}.json",
            f"status/{video_id}.json",
            f"chat/{video_id}/history.json",
        ]
        paths += [p for p in fixed_paths if await self.storage.file_exists(p)]
        paths += [file["path"] for file in await self.storage.list_files(f"versions/{video_id}/")]

        # The old metadata file goes last: while it exists, the video would be imported again
        metadata_path = f"metadata/{video_id}{settings.STORAGE_VIDEO_METADATA_EXT}"
        has_metadata = await self.storage.file_exists(metadata_path)
        if not paths and not has_metadata and not self.catalogue.get_metadata(video_id):
            return False

        await self._forget_in_library_chat(video_id)
        await self.vector_store.delete_all(video_id)
        for key in (f"video:{video_id}:status", f"video:{video_id}:metadata",
                    f"video:{video_id}:results", f"chat:{video_id}:history"):
            await self.cache.delete(key)

        failed = [p for p in paths if not await self.storage.delete_file(p)]
        if not failed and has_metadata and not await self.storage.delete_file(metadata_path):
            failed.append(metadata_path)
        if failed:
            raise RuntimeError(f"Could not delete: {', '.join(failed)}")
        self.catalogue.delete(video_id)
        return True

    async def get_storage_info(self) -> Dict[str, Any]:
        """Get storage information and statistics"""
        files = await self.storage.list_files()
        total_size = 0

        # Categorize files
        videos = []
        transcripts = []
        summaries = []
        frames = []
        metadata = []
        cache = []

        for file_info in files:
            path = file_info.get('path', '')
            size = file_info.get('size', 0)
            total_size += size

            if path.startswith('videos/'):
                videos.append(file_info)
            elif path.startswith('transcripts/'):
                transcripts.append(file_info)
            elif path.startswith('summaries/'):
                summaries.append(file_info)
            elif path.startswith('frames/'):
                frames.append(file_info)
            elif path.startswith('metadata/'):
                metadata.append(file_info)
            elif path.startswith('cache/'):
                cache.append(file_info)

        return {
            'provider': type(self.storage).__name__,
            'total_files': len(files),
            'total_size_bytes': total_size,
            'total_size_mb': round(total_size / (1024 * 1024), 2),
            'by_type': {
                'videos': len(videos),
                'transcripts': len(transcripts),
                'summaries': len(summaries),
                'frames': len(frames),
                'metadata': len(metadata),
                'cache': len(cache)
            }
        }

    async def save_embeddings(self, video_id: str, embeddings: List[Dict[str, Any]]) -> bool:
        """Save vector embeddings for a video"""
        try:
            await self.vector_store.upsert_vectors(video_id, embeddings)
            return True
        except Exception as e:
            logger.error(f"Error saving embeddings for {video_id}: {str(e)}")
            return False


    async def clear_storage(self) -> bool:
        """Clear all files from storage - USE WITH CAUTION"""
        files = await self.storage.list_files()
        success = True
        for file_info in files:
            success = success and await self.storage.delete_file(file_info['path'])
        return success
    
    async def index_transcript(self, video_id: str, transcript: Dict[str, Any], window: int = 2) -> None:
        """Build the search index for a video from its transcript segments.

        Each entry is two neighbouring segments, because an answer is often split between them or only makes sense
        with its neighbour. `window` is only changed to compare other sizes in scripts/evaluate.py.
        """
        lines = [[number, segment["start"], segment["end"], segment["text"].strip()] for number, segment in enumerate(
            s for s in transcript.get("segments", []) if s.get("text", "").strip())]
        shown = await self.shown_frames(video_id)
        sounds = await self.get_sounds(video_id)
        if not lines and not shown and not sounds:
            raise NothingSaid(f"No speech found in the transcript of video {video_id}")
        documents = []
        for first in range(max(len(lines) - window + 1, 1) if lines else 0):
            pair = lines[first:first + window]
            documents.append(Document(
                page_content=" ".join(line[3] for line in pair),
                metadata={"type": "transcript", "index": INDEX_VERSION, "start": pair[0][1], "end": pair[-1][2],
                          "lines": pair,
                          # Sent with a match, though not searched: the line before may be the question it answers
                          "context": lines[max(first - NEIGHBOURS, 0):first + window + NEIGHBOURS]}))
        for number, entry in enumerate(shown):
            # Numbers far apart, so that a description is never joined to speech or to another scene
            line = [1_000_000 + 2 * number, entry["start"], entry["end"], f"(seen) {entry['description']}"]
            # Text on screen is also searched on its own: in a long description of a scene, a sign or a board is
            # drowned by colours and positions. Both entries stand for the same line, which is sent once
            for searched in filter(None, (entry["description"], entry.get("on_screen_text", "").strip())):
                documents.append(Document(
                    page_content=searched,
                    metadata={"type": "visual", "index": INDEX_VERSION, "start": line[1], "end": line[2],
                              "lines": [line]}))
        for number, entry in enumerate(sounds):
            names = ", ".join(entry["sounds"])
            line = [2_000_000 + 2 * number, entry["start"], entry["end"], f"(heard) {names}"]
            documents.append(Document(
                page_content=f"Sounds heard: {names}",
                metadata={"type": "sound", "index": INDEX_VERSION, "start": line[1], "end": line[2],
                          "lines": [line]}))
        if not await self.vector_store.create_vector_from_documents(documents, video_id):
            raise RuntimeError(f"Could not build the search index for video {video_id}")

    async def shown_frames(self, video_id: str) -> List[Dict[str, Any]]:
        """Frame descriptions to search beside the speech. Only while the video is set to Full, so that lowering
        the setting stops them being sent with later questions.
        """
        if self.storage is None or self.catalogue is None:
            return []
        metadata = self.catalogue.get_metadata(video_id)
        if metadata is None or metadata.policy != VideoPolicy.FULL:
            return []
        return [entry for entry in await self.get_frames_data(video_id) or [] if entry.get("description")]

    async def drop_index(self, video_id: str) -> None:
        """Remove the search index, so that it is built again from what may be used now."""
        await self.vector_store.delete_all(video_id)

    async def get_vector_store(self, video_id: str) -> VectorStore:
        """Get the standardized path for the vector store index file"""
        return await self.vector_store.get_vector_store(video_id)
    
    async def vector_store_exists(self, video_id: str) -> bool:
        """Whether there is a search index that can be used. One made by an older version has to be built again."""
        if not await self.vector_store.vector_store_exists(video_id):
            return False
        store = await self.vector_store.get_vector_store(video_id)
        found = await asyncio.to_thread(store.similarity_search, "video", k=1)
        return bool(found) and found[0].metadata.get("index") == INDEX_VERSION

    async def _get_or_create_vector_store(self, video_id: str):   
        # Check if vector store already exists
        if await self.vector_store.vector_store_exists(video_id):
            return True
        
        # Create new vector store
        # Load transcript and frames data
        transcript_segments = await self.get_transcript(video_id)
        frames_data = await self.get_frames_data(video_id)

        if transcript_segments is None or frames_data is None:
            logger.error(f"Cannot create vector store for {video_id}: Missing transcript or frames data")
            return False


        docs = []
        # Combine creation logic to avoid code duplication
        for seg in transcript_segments:
            docs.append(Document(
            page_content=f"Audio Transcript [{seg['start']:.1f}s]: {seg['text']}",
            metadata={"type": "transcript", "start": seg['start'], "end": seg['end']}
        ))
        for frame in frames_data:
            docs.append(Document(
                page_content=f"Visual Scene [{frame['timestamp']:.1f}s]: {frame['description']}",
                metadata={"type": "visual", "timestamp": frame['timestamp']}
            ))
        
        text_splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
        return FAISS.from_documents(text_splitter.split_documents(docs), self.embeddings)

