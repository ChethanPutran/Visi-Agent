"""The parts a domain pack names. Adding one is a function with a name; the engine does not change (D07).

- DETECTORS: (settings, background) -> a function from a frame to a `Detection` or None
- MOTIONS: (times, xs, ys) -> a function from a time to the expected (x, y)
- EVENTS: (track, settings, markings) -> a list of `Event`
- RULES: (rule, events by name, markings) -> a list of `Verdict`
"""
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

Point = Tuple[float, float]


@dataclass(frozen=True)
class Detection:
    """Where a target is in one frame, in pixels."""
    x: float
    y: float
    radius: float


@dataclass(frozen=True)
class Sample:
    """A target at one moment. `seen` is None where it was not found."""
    time: float
    seen: Optional[Detection]


@dataclass(frozen=True)
class Event:
    """A moment a rule looks at. `doubt` says why it cannot be relied on, if it cannot."""
    name: str
    time: float
    x: float
    y: float
    radius: float
    doubt: str = ""


FAULT, NO_FAULT, CANT_TELL = "fault", "no fault", "can't tell"


@dataclass(frozen=True)
class Verdict:
    rule: str
    outcome: str
    why: str
    time: Optional[float] = None
    at: Optional[Point] = None
    says: str = field(default="")


class Registry(Dict[str, Callable]):
    def __init__(self, kind: str) -> None:
        super().__init__()
        self.kind = kind

    def add(self, name: str) -> Callable:
        def keep(plugin: Callable) -> Callable:
            self[name] = plugin
            return plugin
        return keep

    def check(self, name: str) -> str:
        if name not in self:
            raise ValueError(f"Unknown {self.kind} '{name}'. Known: {', '.join(sorted(self))}")
        return name


DETECTORS, MOTIONS = Registry("detector"), Registry("motion model")
EVENTS, RULES = Registry("kind of event"), Registry("kind of rule")

Markings = Dict[str, List[Point]]  # marking name: its points, in pixels
