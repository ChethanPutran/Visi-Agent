"""Finds one object again by its fine details: printing, pattern, logo, shape of edges (SIFT).

A match needs many details that sit the same way relative to each other. It works for distinctive
things, not for plain ones, and cannot tell two identical products apart.
"""
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

# Matching details that agree on one placement. Set from drawn labels, not from real footage: the label
# turned and resized scored 37 or more, and pictures without it 13 or less
LIKELY_POINTS = 25
UNSURE_POINTS = 15
FEWEST_DETAILS = 15  # fewer in the box and there is nothing to go on
RATIO = 0.75  # a detail counts only if it is clearly closer to one place than to any other

Features = Tuple[tuple, Optional[np.ndarray]]


def features(picture: np.ndarray) -> Features:
    return cv2.SIFT_create().detectAndCompute(cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY), None)


def locate(wanted: Features, size: Tuple[int, int], picture: np.ndarray) -> Tuple[int, Optional[Dict[str, float]]]:
    """How many details of the object are in the picture, and the box around it as fractions of the picture.

    `size` is the width and height of the boxed object the details came from.
    """
    points, described = features(picture)
    if described is None or len(points) < 2:
        return 0, None
    pairs = cv2.BFMatcher(cv2.NORM_L2).knnMatch(wanted[1], described, k=2)
    good = [first for first, second in pairs if first.distance < RATIO * second.distance]
    good = list({m.trainIdx: m for m in sorted(good, key=lambda m: -m.distance)}.values())  # one use of each
    if len(good) < 4:
        return 0, None
    source = np.float32([wanted[0][m.queryIdx].pt for m in good])
    target = np.float32([points[m.trainIdx].pt for m in good])
    placement, agree = cv2.findHomography(source, target, cv2.RANSAC, 4.0)
    if placement is None:
        return 0, None
    width, height = size
    corners = np.float32([[0, 0], [width, 0], [width, height], [0, height]]).reshape(-1, 1, 2)
    placed = cv2.perspectiveTransform(corners, placement)
    # A chance agreement often folds the box over or shrinks it to nothing
    if not cv2.isContourConvex(placed.astype(np.int32)) or cv2.contourArea(placed) < 0.04 * width * height:
        return 0, None
    high, wide = picture.shape[:2]
    left, top = np.clip(placed.reshape(-1, 2).min(axis=0), 0, [wide, high])
    right, bottom = np.clip(placed.reshape(-1, 2).max(axis=0), 0, [wide, high])
    box = {"x": float(left / wide), "y": float(top / high),
           "width": float((right - left) / wide), "height": float((bottom - top) / high)}
    return int(agree.sum()), box
