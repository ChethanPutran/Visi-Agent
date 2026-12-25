"""Finds faces on this computer, with the YuNet detector. Nothing is sent anywhere."""
from typing import List, Tuple

import cv2
import numpy as np

from src.shared.model_cache import load_offline_first, model_folder

DETECTOR = ("opencv/face_detection_yunet", "face_detection_yunet_2023mar.onnx")  # MIT licence
# A detector of this kind misses faces that fill a large picture, so smaller copies are searched too
LONG_SIDES = (1920, 640, 320)
MARGIN = 0.25  # added on each side of a face when it is covered, for hair and chin

Box = Tuple[int, int, int, int]  # x, y, width, height in pixels


def model_path(repository: str, name: str) -> str:
    from huggingface_hub import hf_hub_download

    return load_offline_first(lambda local: hf_hub_download(
        repository, name, cache_dir=model_folder("huggingface"), local_files_only=local))


def detect(picture: np.ndarray, confidence: float = 0.6) -> List[np.ndarray]:
    """One row for each face found, in the picture's own pixels: box, five points and score.

    A face can be listed once for each size searched.
    """
    detector = cv2.FaceDetectorYN.create(model_path(*DETECTOR), "", (320, 320), confidence)
    found: List[np.ndarray] = []
    for long_side in LONG_SIDES:
        scale = min(long_side / max(picture.shape[:2]), 1.0)
        copy = cv2.resize(picture, None, fx=scale, fy=scale) if scale < 1 else picture
        detector.setInputSize((copy.shape[1], copy.shape[0]))
        _, rows = detector.detect(copy)
        for row in rows if rows is not None else []:
            row = row.copy()
            row[:14] /= scale
            found.append(row)
    return found


def cover(picture: np.ndarray, boxes: List[Box]) -> np.ndarray:
    """A copy with these boxes, and a margin around them, painted black."""
    covered = picture.copy()
    for x, y, width, height in boxes:
        left, top = max(int(x - width * MARGIN), 0), max(int(y - height * MARGIN), 0)
        right, bottom = int(x + width * (1 + MARGIN)), int(y + height * (1 + MARGIN))
        covered[top:max(bottom, 0), left:max(right, 0)] = 0
    return covered


def face_boxes(picture: np.ndarray) -> List[Box]:
    return [tuple(int(round(value)) for value in row[:4]) for row in detect(picture)]
