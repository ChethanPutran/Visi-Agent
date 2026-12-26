"""Drawn clips with known motion, so that what the engine finds can be compared with the truth."""
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np

WIDTH, HEIGHT, RADIUS = 640, 360, 9
GRAVITY = 900.0  # pixels a second a second
RED, GREEN, BLUE = (0, 0, 255), (0, 200, 0), (255, 60, 0)


def court() -> np.ndarray:
    """A plain floor with a little detail, so that the camera can be seen not to move."""
    frame = np.full((HEIGHT, WIDTH, 3), 90, np.uint8)
    for x in range(20, WIDTH, 80):
        cv2.rectangle(frame, (x, 20), (x + 25, 45), (140, 140, 140), -1)
    return frame


def write(path: Path, seconds: float, fps: float, draw: Callable[[np.ndarray, float], Optional[np.ndarray]]) -> str:
    video = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (WIDTH, HEIGHT))
    for number in range(int(seconds * fps)):
        frame = court()
        changed = draw(frame, number / fps)
        video.write(frame if changed is None else changed)
    video.release()
    return str(path)


def bouncing(land_x: float, land_y: float = 300, at: float = 0.62, speed: float = 260) -> Callable[[float], tuple]:
    """A ball whose bottom touches the floor at (land_x, land_y) at time `at`, then rises again more slowly."""
    into = np.sqrt(2 * GRAVITY * 120.0)  # the speed it lands with

    def where(t: float) -> tuple:
        since = t - at
        speed_then = into if since < 0 else 0.8 * into
        height = speed_then * abs(since) - 0.5 * GRAVITY * since ** 2
        return land_x + speed * since, land_y - RADIUS - height

    return where


def ball(path: Path, land_x: float, fps: float = 30, shadow: bool = False, **motion: float) -> str:
    where = bouncing(land_x, **motion)
    land_floor = int(motion.get("land_y", 300))

    def draw(frame: np.ndarray, t: float) -> None:
        x, y = where(t)
        if shadow:  # under the ball and moving away from it as it rises, as a lamp to one side casts
            cv2.ellipse(frame, (round(x + 0.25 * (land_floor - RADIUS - y)), land_floor), (11, 4), 0, 0, 360,
                        (43, 43, 43), -1)
        cv2.circle(frame, (round(x * 16), round(y * 16)), RADIUS * 16, (30, 230, 240), -1, cv2.LINE_AA, 4)

    return write(path, 1.2, fps, draw)


def parts(path: Path, order: list, fps: float = 15) -> str:
    """Squares of the given colours, put down one a second, left to right."""
    def draw(frame: np.ndarray, t: float) -> None:
        for number, colour in enumerate(order):
            if t >= 0.5 + number:
                x = 180 + 100 * number
                cv2.rectangle(frame, (x, 180), (x + 40, 220), colour, -1)

    return write(path, 4.5, fps, draw)
