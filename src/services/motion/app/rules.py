"""Built-in kinds of rule. Each says fault, no fault or can't tell, and why. Code decides, not a model (D07)."""
from typing import Any, Dict, List

import numpy as np

from .plugins import CANT_TELL, FAULT, NO_FAULT, RULES, Event, Markings, Point, Verdict

Events = Dict[str, List[Event]]


def _verdict(rule: Any, outcome: str, why: str, event: Event | None = None) -> Verdict:
    return Verdict(rule.name, outcome, why, event.time if event else None, (event.x, event.y) if event else None,
                   rule.says.get(outcome, ""))


def _distance(point: Point, line: List[Point], toward: Point) -> float:
    """Pixels from a line, positive on the side of `toward`."""
    (x1, y1), (x2, y2) = line
    normal = np.array([y1 - y2, x2 - x1], float)
    length = np.linalg.norm(normal)
    if length == 0:
        raise ValueError("The two ends of the line are in the same place. Mark them again.")
    normal /= length
    side = float(np.dot(np.subtract(toward, line[0]), normal))
    if abs(side) < 1:
        raise ValueError("The point that shows the side is on the line. Mark it well to one side.")
    return float(np.dot(np.subtract(point, line[0]), normal)) * (1 if side > 0 else -1)


@RULES.add("position")
def position(rule: Any, events: Events, markings: Markings) -> List[Verdict]:
    """Which side of a marked line each event is on. Settings: `line`, and `inside`, a point on the good side.
    An event on the line is good; one just beyond it, by less than can be measured, is not called.
    """
    line, inside = markings[rule.settings["line"]], markings[rule.settings["inside"]][0]
    found = []
    for event in events[rule.at]:
        distance = _distance((event.x, event.y), line, inside)
        unsure = max(2.0, 0.25 * event.radius)
        if event.doubt:
            found.append(_verdict(rule, CANT_TELL, event.doubt, event))
        elif distance >= 0:
            found.append(_verdict(rule, NO_FAULT, f"{distance:.0f} pixels inside the line", event))
        elif distance < -(event.radius + unsure):
            found.append(_verdict(rule, FAULT, f"{-distance:.0f} pixels beyond the line", event))
        else:
            found.append(_verdict(rule, CANT_TELL, f"{-distance:.0f} pixels beyond the line, too close to call", event))
    return found


@RULES.add("threshold")
def threshold(rule: Any, events: Events, markings: Markings) -> List[Verdict]:
    """Whether each event is higher in the picture than a marked line, such as a height limit. Settings: `line`."""
    line = markings[rule.settings["line"]]
    above = (line[0][0], min(line[0][1], line[1][1]) - 1000)
    found = []
    for event in events[rule.at]:
        height = _distance((event.x, event.y), line, above)
        if event.doubt:
            found.append(_verdict(rule, CANT_TELL, event.doubt, event))
        elif abs(height) <= max(2.0, 0.25 * event.radius):
            found.append(_verdict(rule, CANT_TELL, "Level with the limit", event))
        else:
            where = f"{abs(height):.0f} pixels {'above' if height > 0 else 'below'} the limit"
            found.append(_verdict(rule, FAULT if height > 0 else NO_FAULT, where, event))
    return found


@RULES.add("sequence")
def sequence(rule: Any, events: Events, markings: Markings) -> List[Verdict]:
    """Whether events happened in the order given. Settings: `order`, a list of event names.

    A step that was not seen is a fault only if a later one was: otherwise the video may simply end first.
    """
    order = rule.settings["order"]
    first = {name: events[name][0] for name in order if events.get(name)}
    found, latest = [], None
    for number, name in enumerate(order):
        event = first.get(name)
        if event is None:
            later = any(other in first for other in order[number + 1:])
            found.append(Verdict(rule.name, FAULT if later else CANT_TELL,
                                 f"{name}: not seen, though a later step was" if later else f"{name}: not seen",
                                 says=rule.says.get(FAULT if later else CANT_TELL, "")))
        elif latest and event.time < latest.time:
            found.append(_verdict(rule, FAULT, f"{name}: done before the step it should follow", event))
        else:
            found.append(_verdict(rule, NO_FAULT, f"{name}: in order", event))
            latest = event
    return found


@RULES.add("duration")
def duration(rule: Any, events: Events, markings: Markings) -> List[Verdict]:
    """Whether the time from one event to another is within limits. Settings: `from`, `to`, `min_seconds`,
    `max_seconds`.
    """
    start, end = (events.get(rule.settings[key]) for key in ("from", "to"))
    if not start or not end or end[0].time < start[0].time:
        return [_verdict(rule, CANT_TELL, "The start and the end were not both seen")]
    taken = end[0].time - start[0].time
    short = taken < rule.settings.get("min_seconds", 0)
    long = taken > rule.settings.get("max_seconds", float("inf"))
    why = f"took {taken:.1f} seconds{', too short' if short else ', too long' if long else ''}"
    return [_verdict(rule, FAULT if short or long else NO_FAULT, why, end[0])]
