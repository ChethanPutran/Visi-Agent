"""Enrolment and matching. Matching runs only on videos whose frames are never sent anywhere."""
import base64
from typing import Any, Dict, List

import cv2
import numpy as np

from src.services.face_matching.app import matcher
from src.services.face_matching.app.store import FaceStore
from src.services.video_processing.app.processors.chunker import frame_at
from src.shared.contracts.video_metadata import VideoMetadata, VideoPolicy

FRAME_WIDTH = 1280


class NotPossible(Exception):
    """The request cannot be carried out. The message says why."""


def _read(data: bytes) -> np.ndarray:
    picture = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if data else None
    if picture is None:
        raise NotPossible("A file is not a picture that can be read.")
    return picture


class FaceService:
    def __init__(self, store: FaceStore):
        self.store = store

    def people(self, passphrase: str) -> List[Dict[str, Any]]:
        return [{"id": p["id"], "name": p["name"], "images": len(p["embeddings"]), "consented_at": p["consented_at"]}
                for p in self.store.people(passphrase)]

    def enrol(self, passphrase: str, name: str, images: List[bytes]) -> Dict[str, Any]:
        self.store.people(passphrase)  # a wrong passphrase is refused before anything is read
        embeddings = []
        for number, data in enumerate(images, 1):
            found = matcher.faces_in(_read(data))
            if len(found) != 1:
                raise NotPossible(f"Picture {number} has {len(found)} faces. Use pictures of the one person.")
            if found[0]["size"] < matcher.SMALLEST_FACE:
                raise NotPossible(f"The face in picture {number} is too small.")
            embeddings.append([round(float(value), 6) for value in found[0]["embedding"]])
        person = self.store.add(passphrase, name, embeddings)
        return {"id": person["id"], "name": name, "images": len(embeddings), "consented_at": person["consented_at"]}

    def match(self, passphrase: str, metadata: VideoMetadata) -> List[Dict[str, Any]]:
        """Each face seen in the video, compared with the enrolled ones. Nothing about it is saved but an audit line."""
        people = self.store.people(passphrase)
        if metadata.policy == VideoPolicy.FULL:
            raise NotPossible("This video is set to Full, which sends its frames, faces included, to a model. "
                              "Set it to Private or Text only to search it for enrolled people.")
        if not people:
            raise NotPossible("Nobody is enrolled yet.")
        times = matcher.sample_times(metadata.duration or 120.0)  # times past the end are skipped
        groups = matcher.tracks(matcher.sightings(
            times, lambda at: _read(frame_at(metadata.storage_path, at, FRAME_WIDTH))))

        results = []
        for group in groups:
            picture = cv2.imencode(".jpg", group["best"]["crop"])[1].tobytes()
            results.append({**matcher.compare(group["best"], people), "at": group["best"]["at"],
                            "times": sorted(group["times"]),
                            "face": "data:image/jpeg;base64," + base64.b64encode(picture).decode("ascii")})
        self.store.record("searched", video=metadata.id,
                          likely=[r["profile_id"] for r in results if "profile_id" in r])
        return results

    def confirm(self, passphrase: str, video_id: str, profile_id: str, correct: bool) -> None:
        """What the person checking said about a likely match."""
        self.store.people(passphrase)
        self.store.record("confirmed" if correct else "rejected", video=video_id, profile=profile_id)
