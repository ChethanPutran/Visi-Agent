"""Runs a pack over a clip from a camera that does not move. Everything happens on this computer."""
from dataclasses import asdict
from typing import Any, Dict, List, Optional

import cv2
import numpy as np

from . import motion
from .packs import Pack
from .plugins import CANT_TELL, DETECTORS, EVENTS, RULES, Event, Markings, Sample, Verdict

MOST_SECONDS = 60  # a longer video is judged a part at a time
MOST_WIDTH = 960  # frames are made smaller, to keep memory and time low
STILL_FRAMES = 25  # sampled to make the picture without the moving things


class CannotAnalyse(Exception):
    pass


def analyse(path: str, pack: Pack, markings: Dict[str, List[List[float]]], start: float = 0,
            end: Optional[float] = None, predict_at: Optional[float] = None) -> Dict[str, Any]:
    """Judge one clip. `markings` give points as fractions of the picture, as the user clicked them."""
    for marking in pack.markings:
        if len(markings.get(marking.name, [])) != marking.points:
            raise CannotAnalyse(f"Mark {marking.ask.lower()} ({marking.points} point(s)).")
    video = cv2.VideoCapture(path)
    try:
        fps = video.get(cv2.CAP_PROP_FPS)
        if not video.isOpened() or not fps:
            raise CannotAnalyse("The video could not be read.")
        length = video.get(cv2.CAP_PROP_FRAME_COUNT) / fps
        end = length if end is None else min(end, length)
        if end - start <= 0:
            raise CannotAnalyse("There is nothing between those times.")
        if end - start > MOST_SECONDS + 0.5:
            raise CannotAnalyse(f"At most {MOST_SECONDS} seconds can be judged at a time. Choose a shorter part.")
        first, last = int(start * fps), int(np.ceil(end * fps))
        width, height = int(video.get(cv2.CAP_PROP_FRAME_WIDTH)), int(video.get(cv2.CAP_PROP_FRAME_HEIGHT))
        scale = min(1.0, MOST_WIDTH / width)
        size = (int(width * scale), int(height * scale))

        # Read twice rather than holding every frame: once for the still picture, once to find the targets
        wanted = set(np.linspace(first, last - 1, STILL_FRAMES).astype(int).tolist())
        samples = [frame for number, frame in _frames(video, first, last, size) if number in wanted]
        if not samples:
            raise CannotAnalyse("No picture could be read between those times.")
        background = np.median(np.stack(samples), axis=0).astype(np.uint8)
        finders = {t.name: DETECTORS[t.detector](t.settings, background) for t in pack.targets}
        tracks: Dict[str, List[Sample]] = {t.name: [] for t in pack.targets}
        zones = {t.name: _outside(markings[t.within], size) for t in pack.targets if t.within}
        blank = {t.name: background if t.detector == "moving" else np.zeros_like(background)
                 for t in pack.targets if t.within}
        for number, frame in _frames(video, first, last, size):
            for name, find in finders.items():
                seen = frame
                if name in zones:  # blank outside: black for a colour, the still picture for movement
                    seen = np.where(zones[name], blank[name], frame)
                tracks[name].append(Sample(number / fps, find(seen)))
    finally:
        video.release()

    pixels: Markings = {name: [(x * size[0], y * size[1]) for x, y in points] for name, points in markings.items()}
    found: Dict[str, List[Event]] = {}
    for moment in pack.events:
        happened = EVENTS[moment.kind](tracks[moment.target], moment.settings, pixels)
        found[moment.name] = [Event(moment.name, e.time, e.x, e.y, e.radius, e.doubt) for e in happened]

    refused = ""
    if fps < pack.min_fps - 0.5:
        refused = f"This activity needs at least {pack.min_fps:g} frames a second; the video has {fps:.0f}."
    elif _camera_moved(samples):
        refused = "The camera moved, so what was marked is no longer where it was."
    try:
        verdicts = [v for rule in pack.rules for v in RULES[rule.kind](rule, found, pixels)]
    except ValueError as e:
        raise CannotAnalyse(str(e))
    if refused:
        verdicts = [Verdict(rule.name, CANT_TELL, refused, says=rule.says.get(CANT_TELL, "")) for rule in pack.rules]

    def fraction(x: float, y: float) -> List[float]:
        return [round(x / size[0], 4), round(y / size[1], 4)]

    report: Dict[str, Any] = {
        "pack": pack.name, "version": pack.version, "experimental": pack.experimental, "fps": round(fps, 2),
        "start": start, "end": end, "size": list(size),
        "tracks": {name: [[round(s.time, 3), *fraction(s.seen.x, s.seen.y)] for s in track if s.seen]
                   for name, track in tracks.items()},
        "seen": {name: round(sum(s.seen is not None for s in track) / max(len(track), 1), 3)
                 for name, track in tracks.items()},
        "events": [{**asdict(e), "x": fraction(e.x, e.y)[0], "y": fraction(e.x, e.y)[1]}
                   for happened in found.values() for e in happened],
        "verdicts": [{**asdict(v), "at": fraction(*v.at) if v.at else None} for v in verdicts],
        "prediction": None,
    }
    if pack.motion:
        name = pack.targets[0].name
        breaks = [e.time for moment in pack.events if moment.target == name for e in found[moment.name]]
        path_ahead = motion.predicted(pack.motion, tracks[name], breaks, predict_at, pack.horizon, 1 / fps)
        report["prediction"] = {
            "model": pack.motion,
            "errors": motion.measured_errors(pack.motion, tracks[name], breaks),  # in pixels of `size`
            "from": path_ahead["from"] if path_ahead else None,
            "path": [[t, *fraction(x, y)] for t, x, y in path_ahead["points"]] if path_ahead else [],
        }
    return report


def _outside(corners: List[List[float]], size: tuple) -> np.ndarray:
    """The part of the picture outside a zone, given by two opposite corners as fractions."""
    (x1, x2), (y1, y2) = (sorted(int(point[axis] * size[axis]) for point in corners) for axis in (0, 1))
    mask = np.ones((size[1], size[0], 1), bool)
    mask[y1:y2 + 1, x1:x2 + 1] = False
    return mask


def _frames(video: Any, first: int, last: int, size: tuple):
    video.set(cv2.CAP_PROP_POS_FRAMES, first)
    for number in range(first, last):
        read, frame = video.read()
        if not read:
            return
        yield number, cv2.resize(frame, size, interpolation=cv2.INTER_AREA)


def _camera_moved(samples: List[np.ndarray]) -> bool:
    """Whether most of the picture's corners are elsewhere in the middle or at the end. The median is used, so that
    the things being watched do not count.
    """
    grey = [cv2.cvtColor(samples[i], cv2.COLOR_BGR2GRAY) for i in (0, len(samples) // 2, -1)]
    corners = cv2.goodFeaturesToTrack(grey[0], maxCorners=200, qualityLevel=0.05, minDistance=10)
    if corners is None or len(corners) < 8:
        return False  # a plain picture has nothing to compare
    for later in grey[1:]:
        moved, found, _ = cv2.calcOpticalFlowPyrLK(grey[0], later, corners, None, winSize=(31, 31), maxLevel=3)
        kept = found.ravel() == 1
        if kept.mean() < 0.5 or np.median(np.linalg.norm((moved - corners)[kept], axis=2)) > 0.01 * grey[0].shape[1]:
            return True
    return False
