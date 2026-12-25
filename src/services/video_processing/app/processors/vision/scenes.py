"""Picks the frames worth describing: the first one after each change of scene."""
from typing import List, NamedTuple

import cv2
import numpy as np

SAMPLE_SECONDS = 1.0
CHANGE = 6.0  # mean difference (of 255) between small grey copies that counts as a new scene
MAX_SCENES = 24  # three requests to the model at most
MAX_WIDTH = 1024  # large enough to read a sign, small enough to send


class Scene(NamedTuple):
    start: float
    end: float
    jpeg: bytes


def scenes(video_path: str, limit: int = MAX_SCENES) -> List[Scene]:
    """Scenes in time order. If there are more than `limit`, the longest are kept."""
    capture = cv2.VideoCapture(video_path)
    fps = capture.get(cv2.CAP_PROP_FPS)
    if not capture.isOpened() or fps <= 0:
        capture.release()
        raise ValueError(f"Could not read frames from {video_path}")

    found: List[list] = []  # [start, end, jpeg]
    reference = None
    number, due = 0, 0.0
    while capture.grab():  # decoding in order is faster and more exact than seeking
        time = number / fps
        number += 1
        if time < due:
            continue
        due += SAMPLE_SECONDS
        read, frame = capture.retrieve()
        if not read:
            continue
        small = cv2.cvtColor(cv2.resize(frame, (64, 36)), cv2.COLOR_BGR2GRAY).astype(np.float32)
        if reference is None or np.abs(small - reference).mean() > CHANGE:
            reference = small
            height, width = frame.shape[:2]
            if width > MAX_WIDTH:
                frame = cv2.resize(frame, (MAX_WIDTH, height * MAX_WIDTH // width))
            found.append([time, time, cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()])
        found[-1][1] = time + SAMPLE_SECONDS
    capture.release()

    longest = sorted(found, key=lambda scene: scene[0] - scene[1])[:limit]
    return [Scene(*scene) for scene in sorted(longest, key=lambda scene: scene[0])]
