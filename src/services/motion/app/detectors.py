"""Built-in ways to find a target in a frame. Both assume a camera that does not move."""
from typing import Any, Callable, Dict, List, Optional

import cv2
import numpy as np

from .plugins import DETECTORS, Detection

Finder = Callable[[np.ndarray], Optional[Detection]]


def _blobs(mask: np.ndarray, settings: Dict[str, Any]) -> List[Detection]:
    """Blobs of a plausible size, largest first. Sizes are fractions of the picture's area."""
    area = mask.shape[0] * mask.shape[1]
    smallest, largest = settings.get("min_area", 0.00005) * area, settings.get("max_area", 0.05) * area
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    found = []
    for contour in sorted(contours, key=cv2.contourArea, reverse=True):
        size = cv2.contourArea(contour)
        if smallest <= size <= largest:
            x, y, width, height = cv2.boundingRect(contour)
            found.append(Detection(x + width / 2, y + height / 2, (width + height) / 4))
    return found


@DETECTORS.add("colour")
def by_colour(settings: Dict[str, Any], background: np.ndarray) -> Finder:
    """The largest patch of one colour, given as OpenCV HSV limits `low` and `high`. A low hue above the high one
    wraps around, as red does.
    """
    low, high = np.array(settings["low"], np.uint8), np.array(settings["high"], np.uint8)

    def find(frame: np.ndarray) -> Optional[Detection]:
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        if low[0] <= high[0]:
            mask = cv2.inRange(hsv, low, high)
        else:
            mask = cv2.inRange(hsv, low, np.array([179, high[1], high[2]], np.uint8)) | cv2.inRange(
                hsv, np.array([0, low[1], low[2]], np.uint8), high)
        found = _blobs(mask, settings)
        return found[0] if found else None

    return find


def _shadows(frame: np.ndarray, background: np.ndarray) -> np.ndarray:
    """Where the still picture is only darker: less light, the same colour. A black thing is much darker than a shadow,
    so it is kept.
    """
    now, before = frame.astype(np.float32) + 1, background.astype(np.float32) + 1
    light, was = now.sum(axis=2), before.sum(axis=2)
    colour = np.abs(now / light[..., None] - before / was[..., None]).max(axis=2)
    return (light > 0.4 * was) & (light < 0.95 * was) & (cv2.GaussianBlur(colour, (5, 5), 0) < 0.04)


@DETECTORS.add("moving")
def by_movement(settings: Dict[str, Any], background: np.ndarray) -> Finder:
    """What differs from the still picture, leaving out shadows. Two things of like size count as not found, rather
    than a guess.
    """
    still = cv2.cvtColor(background, cv2.COLOR_BGR2GRAY)

    def find(frame: np.ndarray) -> Optional[Detection]:
        difference = cv2.absdiff(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), still)
        _, mask = cv2.threshold(difference, settings.get("threshold", 30), 255, cv2.THRESH_BINARY)
        if settings.get("ignore_shadows", True):
            mask[_shadows(frame, background)] = 0
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        found = _blobs(mask, settings)
        if len(found) > 1 and found[1].radius > 0.7 * found[0].radius:
            return None
        return found[0] if found else None

    return find
