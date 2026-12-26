"""Motion models, and how far their predictions are from what then happened (R14). All in picture coordinates."""
from typing import Any, Callable, Dict, List, Optional, Sequence

import numpy as np

from .plugins import MOTIONS, Point, Sample

FITTED = 8  # the latest sightings a prediction is made from
NEEDED = 5  # fewer than this and no prediction is made
AHEAD = (0.1, 0.25, 0.5)  # seconds ahead at which the error is measured
Path = Callable[[float], Point]


def _fitted(times: Sequence[float], xs: Sequence[float], ys: Sequence[float], degree: int) -> Path:
    start = times[0]
    since = np.array(times) - start
    across, down = np.polyfit(since, xs, 1), np.polyfit(since, ys, degree)
    return lambda t: (float(np.polyval(across, t - start)), float(np.polyval(down, t - start)))


@MOTIONS.add("ballistic")
def ballistic(times: Sequence[float], xs: Sequence[float], ys: Sequence[float]) -> Path:
    """Steady across and accelerating down, as a thrown thing moves. Drag and spin are not modelled."""
    return _fitted(times, xs, ys, 2)


@MOTIONS.add("straight")
def straight(times: Sequence[float], xs: Sequence[float], ys: Sequence[float]) -> Path:
    return _fitted(times, xs, ys, 1)


def stretches(track: List[Sample], breaks: Sequence[float]) -> List[List[Sample]]:
    """Sightings with nothing between them: no gap, and no event such as a bounce, which changes the path."""
    found: List[List[Sample]] = [[]]
    waiting = sorted(breaks)
    for sample in track:
        if waiting and sample.time > waiting[0]:
            waiting = [t for t in waiting if t >= sample.time]
            found.append([])
        if sample.seen is None:
            found.append([])
        else:
            found[-1].append(sample)
    return [stretch for stretch in found if stretch]


def _path(model: str, sightings: List[Sample]) -> Path:
    return MOTIONS[model]([s.time for s in sightings], [s.seen.x for s in sightings], [s.seen.y for s in sightings])


def measured_errors(model: str, track: List[Sample], breaks: Sequence[float]) -> List[Dict[str, Any]]:
    """For each time ahead, the distance in pixels between where the target was expected and where it was seen."""
    errors: Dict[float, List[float]] = {ahead: [] for ahead in AHEAD}
    for stretch in stretches(track, breaks):
        for last in range(NEEDED, len(stretch) + 1):
            path = _path(model, stretch[max(last - FITTED, 0):last])
            now = stretch[last - 1].time
            for ahead in AHEAD:
                later = next((s for s in stretch[last:] if s.time >= now + ahead - 1e-6), None)
                if later:
                    x, y = path(later.time)
                    errors[ahead].append(float(np.hypot(x - later.seen.x, y - later.seen.y)))
    return [{"ahead": ahead, "count": len(found), "mean": float(np.mean(found)), "worst": float(max(found))}
            for ahead, found in errors.items() if found]


def predicted(model: str, track: List[Sample], breaks: Sequence[float], at: Optional[float], horizon: float,
              step: float) -> Optional[Dict[str, Any]]:
    """The path expected after `at` (or after the last sighting), from what was seen up to then."""
    past = [s for s in track if at is None or s.time <= at + 1e-6]
    found = stretches(past, [b for b in breaks if at is None or b <= at])
    if not found or len(found[-1]) < NEEDED:
        return None
    sightings = found[-1][-FITTED:]
    start = sightings[-1].time
    path = _path(model, sightings)
    return {"from": start, "points": [[round(float(start + t), 3), *path(start + t)]
                                      for t in np.arange(step, horizon + step / 2, step)]}
