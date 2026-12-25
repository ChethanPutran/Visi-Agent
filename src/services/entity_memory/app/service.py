"""Has this place been seen before? Compares the picture on screen with scenes of the other videos.

Everything happens on this computer. Faces are painted black before a picture is compared, so that
nobody can be followed from video to video; matching people is the People tab's job, with consent.
"""
import asyncio
from typing import Any, Dict, List, Optional

import cv2
import numpy as np

from src.services.entity_memory.app import objects
from src.services.entity_memory.app.embedder import embed
from src.services.video_processing.app.processors.chunker import frame_at
from src.services.video_processing.app.processors.vision import faces
from src.services.video_processing.app.processors.vision.scenes import scenes
from src.shared.logging.logger import get_logger
from src.shared.storage.repository.video_repository import VideoRepository

logger = get_logger(__name__)

# Cosine similarity. Set from the drawn test clips, not from real footage: the same view zoomed, shifted
# or darkened scored 0.89 to 1.0, and different places mostly under 0.7
LIKELY = 0.90
NOT_SURE = 0.75
PLAIN = 10.0  # a picture whose grey levels vary less than this has nothing to recognise
MOST_MATCHES = 3
MOST_SCENES = 24
LIKELY_MATCH, UNSURE, NOT_SEEN = "likely match", "not sure", "not seen"


class CannotRemember(Exception):
    """The picture cannot be compared. The message says why."""


class NoSuchVideo(Exception):
    """There is no video with this ID."""


def _verdict(score: float) -> str:
    return LIKELY_MATCH if score >= LIKELY else UNSURE if score >= NOT_SURE else NOT_SEEN


def without_faces(picture: np.ndarray) -> np.ndarray:
    try:
        found = faces.face_boxes(picture)
    except Exception as e:
        raise CannotRemember("Faces could not be checked for, so nothing was compared. The face detector is "
                             f"downloaded the first time it is used ({type(e).__name__}).") from e
    return faces.cover(picture, found)


def vectors(pictures: List[np.ndarray]) -> List[Optional[List[float]]]:
    """One vector for each picture, or None where there is nothing to recognise. Faces are covered first."""
    covered = [without_faces(picture) for picture in pictures]
    plain = [cv2.cvtColor(p, cv2.COLOR_BGR2GRAY).std() < PLAIN for p in covered]
    kept = [p for p, is_plain in zip(covered, plain) if not is_plain]
    try:
        embedded = iter(embed(kept) if kept else [])
    except OSError as e:
        raise CannotRemember("The picture model is not on this computer and could not be downloaded.") from e
    return [None if is_plain else [round(float(v), 5) for v in next(embedded)] for is_plain in plain]


def _decode(jpeg: bytes) -> np.ndarray:
    return cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)


def _scene_vectors(path: str) -> List[Dict[str, Any]]:
    try:
        found = scenes(path, MOST_SCENES)
    except ValueError:
        return []  # no picture
    described = vectors([_decode(scene.jpeg) for scene in found])
    return [{"at": round(scene.start, 1), "vector": vector} for scene, vector in zip(found, described) if vector]


def _search_scenes(path: str, wanted: objects.Features, size: tuple) -> Optional[Dict[str, Any]]:
    """The scene of one video that holds most details of the object, if any holds enough."""
    try:
        found = scenes(path, MOST_SCENES)
    except ValueError:
        return None  # no picture
    best = None
    for scene in found:
        points, box = objects.locate(wanted, size, without_faces(_decode(scene.jpeg)))
        if points >= objects.UNSURE_POINTS and (best is None or points > best["points"]):
            best = {"at": round(scene.start, 1), "points": points, "box": box}
    return best


def _similarity(first: List[float], second: List[float]) -> float:
    return float(np.dot(first, second))


class EntityMemory:
    def __init__(self, video_repo: VideoRepository):
        self.video_repo = video_repo
        self._lock = asyncio.Lock()  # one search or label at a time: both write what a video's pictures look like

    async def _frame(self, video_id: str, at: float) -> np.ndarray:
        metadata = await self.video_repo.get_video_metadata(video_id)
        if metadata is None:
            raise NoSuchVideo(f"There is no video {video_id}. Refresh the library and try again.")
        try:
            jpeg = await asyncio.to_thread(frame_at, metadata.storage_path, at, 1024)
        except RuntimeError:
            raise CannotRemember("There is no picture at that time.")
        return _decode(jpeg)

    async def _here(self, video_id: str, at: float) -> List[float]:
        [vector] = await asyncio.to_thread(vectors, [await self._frame(video_id, at)])
        if vector is None:
            raise CannotRemember("This picture is too plain to recognise.")
        return vector

    async def seen_before(self, video_id: str, at: float) -> Dict[str, Any]:
        """The closest scene of each other video, best first, and the user's name for this place if they gave one."""
        async with self._lock:
            here = await self._here(video_id, at)
            matches, labels = [], []
            for other in self.video_repo.catalogue.list_metadata():
                memory = await self.video_repo.get_entities(other.id)
                labels += memory.get("labels", [])
                if other.id == video_id:
                    continue
                if "scenes" not in memory:
                    try:
                        memory["scenes"] = await asyncio.to_thread(_scene_vectors, other.storage_path)
                    except CannotRemember:
                        raise
                    except Exception as e:
                        logger.warning(f"Could not read the scenes of video {other.id}: {type(e).__name__}")
                        continue
                    await self.video_repo.save_entities(other.id, memory)
                scored = [(_similarity(here, scene["vector"]), scene["at"]) for scene in memory["scenes"]]
                if scored and max(scored)[0] >= NOT_SURE:
                    score, when = max(scored)
                    matches.append({"video_id": other.id, "name": other.filename, "at": when,
                                    "score": round(score, 2), "verdict": _verdict(score)})
        matches = sorted(matches, key=lambda m: -m["score"])[:MOST_MATCHES]
        named = [(_similarity(here, entry["vector"]), entry["label"]) for entry in labels]
        label = max(named)[1] if named and max(named)[0] >= LIKELY else None
        return {"verdict": matches[0]["verdict"] if matches else NOT_SEEN, "label": label, "matches": matches}

    async def find_object(self, video_id: str, at: float, box: Dict[str, float]) -> Dict[str, Any]:
        """The other videos that show the boxed object, with where in the picture it is."""
        picture = await asyncio.to_thread(without_faces, await self._frame(video_id, at))
        height, width = picture.shape[:2]
        left, top = int(box["x"] * width), int(box["y"] * height)
        crop = picture[top:int((box["y"] + box["height"]) * height), left:int((box["x"] + box["width"]) * width)]
        wanted = await asyncio.to_thread(objects.features, crop) if crop.size else ((), None)
        if len(wanted[0]) < objects.FEWEST_DETAILS:
            raise CannotRemember("There is too little detail in the box to recognise it again. Plain things cannot "
                                 "be matched; printing, patterns and logos can.")
        matches = []
        async with self._lock:
            for other in self.video_repo.catalogue.list_metadata():
                if other.id == video_id:
                    continue
                try:
                    best = await asyncio.to_thread(_search_scenes, other.storage_path, wanted, crop.shape[1::-1])
                except CannotRemember:
                    raise
                except Exception as e:
                    logger.warning(f"Could not search video {other.id}: {type(e).__name__}")
                    continue
                if best:
                    verdict = LIKELY_MATCH if best["points"] >= objects.LIKELY_POINTS else UNSURE
                    matches.append({"video_id": other.id, "name": other.filename, "verdict": verdict, **best})
        matches = sorted(matches, key=lambda m: -m["points"])[:MOST_MATCHES]
        return {"verdict": matches[0]["verdict"] if matches else NOT_SEEN, "matches": matches}

    async def label(self, video_id: str, at: float, label: str) -> None:
        """Name the place on screen, or with an empty name, forget it. It is kept with this video."""
        async with self._lock:
            here = await self._here(video_id, at)
            for other in self.video_repo.catalogue.list_metadata():
                memory = await self.video_repo.get_entities(other.id)
                # A new name replaces the old one wherever the same place was named
                kept = [e for e in memory.get("labels", []) if _similarity(here, e["vector"]) < LIKELY]
                if other.id == video_id and label:
                    kept.append({"at": at, "vector": here, "label": label})
                if kept != memory.get("labels", []):
                    await self.video_repo.save_entities(other.id, {**memory, "labels": kept})
