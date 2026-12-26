"""Built-in moments that rules look at."""
from typing import Any, Dict, List

import numpy as np

from .plugins import EVENTS, Event, Markings, Sample

SIDE = 4  # sightings on each side of a bounce that are used to place it


@EVENTS.add("bounce")
def bounces(track: List[Sample], settings: Dict[str, Any], markings: Markings) -> List[Event]:
    """Where a thing going down starts going up. The moment usually falls between two frames, so it is where the
    path coming in meets the path going out, at the bottom of the thing.
    """
    seen = [(number, s) for number, s in enumerate(track) if s.seen]
    ys = [s.seen.y for _, s in seen]
    least = settings.get("least_rise", 1.0)  # in radii, on both sides, so that jitter is not a bounce
    found: List[Event] = []
    for i in range(2, len(seen) - 2):
        number, lowest = seen[i]
        before, after = ys[max(i - SIDE, 0):i], ys[i + 1:i + 1 + SIDE]
        radius = lowest.seen.radius
        if ys[i] < max(before) or ys[i] <= max(after) or ys[i] - min(before) < least * radius \
                or ys[i] - min(after) < least * radius:
            continue
        coming, going = seen[max(i - SIDE, 0):i + 1], seen[i:i + 1 + SIDE]
        gap = any(b[0] - a[0] > 1 for a, b in zip(seen[i - 2:i + 3], seen[i - 1:i + 3]))
        time, x, y = lowest.time, lowest.seen.x, lowest.seen.y
        # The lowest frame belongs to one side or the other, so fit each side without it
        falling, rising = coming[:-1], going[1:]
        if len(falling) >= 2 and len(rising) >= 2:
            fit = [np.polyfit([s.time for _, s in side], [s.seen.y for _, s in side], 1) for side in (falling, rising)]
            (a, b), (c, d) = fit
            if abs(a - c) > 1e-6:
                met = (d - b) / (a - c)
                if seen[i - 1][1].time <= met <= seen[i + 1][1].time:
                    nearby = seen[max(i - 2, 0):i + 3]
                    time = float(met)
                    x = float(np.interp(met, [s.time for _, s in nearby], [s.seen.x for _, s in nearby]))
                    y = float(max(ys[i], min(a * met + b, ys[i] + radius)))
        found.append(Event("", time, x, y + radius, radius,
                           "The ball was lost just before or after it came down" if gap else ""))
    return found


@EVENTS.add("arrives")
def arrives(track: List[Sample], settings: Dict[str, Any], markings: Markings) -> List[Event]:
    """The first time a thing comes to rest inside a marked zone, held for `hold_seconds`."""
    (x1, y1), (x2, y2) = markings[settings["zone"]]
    hold, still = settings.get("hold_seconds", 0.5), settings.get("still", 0.5)  # still: movement in radii
    since: List[Sample] = []
    for sample in track:
        seen = sample.seen
        inside = seen and min(x1, x2) <= seen.x <= max(x1, x2) and min(y1, y2) <= seen.y <= max(y1, y2)
        if not inside:
            since = []
            continue
        if since and np.hypot(seen.x - since[0].seen.x, seen.y - since[0].seen.y) > still * seen.radius:
            since = []
        since.append(sample)
        if sample.time - since[0].time >= hold:
            first = since[0]
            return [Event("", first.time, first.seen.x, first.seen.y, first.seen.radius)]
    return []
