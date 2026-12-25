"""Compares the faces in a video with the enrolled ones, on this computer only.

Nothing here calls a language model or goes online: the two models must already be saved.
"""
from typing import Any, Callable, Dict, List

import cv2
import numpy as np

from src.services.video_processing.app.processors.vision import faces
from src.shared.model_cache import model_folder

RECOGNISER = ("opencv/face_recognition_sface", "face_recognition_sface_2021dec.onnx")  # Apache 2.0
THRESHOLD = 0.363  # cosine similarity the model's authors give for "the same person": used to group a video's faces
# Naming someone needs more. Comparing with a whole database gives many chances of a false match: with 100 people
# enrolled, strangers were given a name 14% of the time at 0.363 and 1% at this (D06)
MATCH = 0.45
CLOSE = 0.05  # two profiles this close to each other cannot be told apart
SMALLEST_FACE = 60  # pixels on the shorter side; below this the answer is "can't tell"
FOUND = 0.8  # detector score for a face to be compared

LIKELY, NOT_CONFIDENT, CANNOT_TELL = "likely match", "no confident match", "can't tell"


class ModelsMissing(Exception):
    """The face models have not been downloaded."""


def saved(model: tuple) -> str:
    """The path of a model already on this computer. Never downloads."""
    from huggingface_hub import hf_hub_download

    try:
        return hf_hub_download(*model, cache_dir=model_folder("huggingface"), local_files_only=True)
    except OSError:
        raise ModelsMissing("The face models are not on this computer. Download them once with: "
                            ".venv/bin/python scripts/download_face_models.py") from None


def faces_in(picture: np.ndarray) -> List[Dict[str, Any]]:
    """Each face with its crop, its size in pixels and its embedding."""
    saved(faces.DETECTOR)  # so that detecting does not download either
    recogniser = cv2.FaceRecognizerSF.create(saved(RECOGNISER), "")
    found: List[Dict[str, Any]] = []
    rows = sorted(faces.detect(picture, FOUND), key=lambda row: -row[14])
    for row in rows:
        x, y, width, height = (int(round(value)) for value in row[:4])
        middle = (x + width / 2, y + height / 2)
        # The same face found at several sizes is listed once
        if any(abs(middle[0] - f["middle"][0]) < width / 2 and abs(middle[1] - f["middle"][1]) < height / 2
               for f in found):
            continue
        embedding = recogniser.feature(recogniser.alignCrop(picture, row)).flatten()
        found.append({"middle": middle, "size": min(width, height), "score": float(row[14]),
                      "crop": picture[max(y, 0):y + height, max(x, 0):x + width].copy(),
                      "embedding": embedding / np.linalg.norm(embedding)})
    return found


def tracks(sightings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One entry for each face seen in the video: its best view and every time it was seen."""
    groups: List[Dict[str, Any]] = []
    for sighting in sightings:
        scores = [float(np.dot(sighting["embedding"], group["best"]["embedding"])) for group in groups]
        if scores and max(scores) >= THRESHOLD:
            group = groups[int(np.argmax(scores))]
            group["times"].append(sighting["at"])
            if sighting["size"] * sighting["score"] > group["best"]["size"] * group["best"]["score"]:
                group["best"] = sighting
        else:
            groups.append({"best": sighting, "times": [sighting["at"]]})
    return groups


def compare(face: Dict[str, Any], people: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Likely match, no confident match or can't tell. A match is a suggestion for a person to check."""
    if face["size"] < SMALLEST_FACE:
        return {"result": CANNOT_TELL, "why": "The face is too small."}
    scores = sorted(((max(float(np.dot(face["embedding"], np.asarray(e))) for e in person["embeddings"]), person)
                     for person in people), key=lambda pair: -pair[0])
    if not scores or scores[0][0] < MATCH:
        return {"result": NOT_CONFIDENT}
    if len(scores) > 1 and scores[0][0] - scores[1][0] < CLOSE:
        return {"result": CANNOT_TELL, "why": "It is about as close to two enrolled people."}
    score, person = scores[0]
    return {"result": LIKELY, "profile_id": person["id"], "name": person["name"], "score": round(score, 2)}


def sample_times(duration: float, every: float = 2.0, most: int = 60) -> List[float]:
    count = min(max(int(duration / every), 1), most)
    return [round(duration * (number + 0.5) / count, 2) for number in range(count)]


def sightings(times: List[float], frame: Callable[[float], np.ndarray]) -> List[Dict[str, Any]]:
    """The faces at these times. `frame` gives the picture at a time, or raises RuntimeError if there is none."""
    found: List[Dict[str, Any]] = []
    for at in times:
        try:
            picture = frame(at)
        except RuntimeError:
            continue
        found += [{**face, "at": at} for face in faces_in(picture)]
    return found
