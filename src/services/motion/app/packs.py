"""Domain packs: what to track, what to mark, the moments that matter and the rules (D07)."""
import importlib.util
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import detectors, events, motion, rules  # noqa: F401  (they register the built-in plugins)
from .plugins import DETECTORS, EVENTS, MOTIONS, RULES
from src.shared.logging.logger import get_logger

logger = get_logger(__name__)

BUILT_IN = Path(__file__).resolve().parents[1] / "packs"


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    settings: Dict[str, Any] = Field(default_factory=dict)


class Target(Part):
    detector: str
    within: str = ""  # a marked zone: the target is looked for only there


class Marking(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    kind: Literal["point", "line", "zone"]  # one, two and two points
    ask: str  # what the user is told to click

    @property
    def points(self) -> int:
        return 1 if self.kind == "point" else 2


class Moment(Part):
    kind: str
    target: str


class Rule(Part):
    kind: str
    at: str = ""  # the event it judges, for rules about one
    says: Dict[str, str] = Field(default_factory=dict)  # outcome: how this activity words it


class Pack(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    title: str
    version: int
    description: str
    experimental: bool = True  # until checked against clips a referee or coach has labelled
    min_fps: float = 0
    motion: Optional[str] = None
    horizon: float = 0.5  # seconds predicted ahead
    targets: List[Target]
    markings: List[Marking] = Field(default_factory=list)
    events: List[Moment]
    rules: List[Rule]

    @model_validator(mode="after")
    def everything_named_exists(self) -> "Pack":
        for target in self.targets:
            DETECTORS.check(target.detector)
            if target.within and not any(m.name == target.within and m.kind == "zone" for m in self.markings):
                raise ValueError(f"Target '{target.name}' is looked for within '{target.within}', which is not a zone")
        if self.motion:
            MOTIONS.check(self.motion)
        targets = {t.name for t in self.targets}
        for event in self.events:
            EVENTS.check(event.kind)
            if event.target not in targets:
                raise ValueError(f"Event '{event.name}' watches '{event.target}', which is not a target")
        names = {e.name for e in self.events}
        for rule in self.rules:
            RULES.check(rule.kind)
            used = [rule.at, *rule.settings.get("order", []), rule.settings.get("from"), rule.settings.get("to")]
            if missing := [n for n in used if n and n not in names]:
                raise ValueError(f"Rule '{rule.name}' uses events that are not defined: {', '.join(missing)}")
        return self


def load(extra: Optional[Path] = None) -> Dict[str, Pack]:
    """The built-in packs and the owner's own. Python files beside the owner's packs add plugins, and are run:
    put only your own code there. A pack that cannot be read is left out and logged.
    """
    if extra and extra.is_dir():
        for module in sorted(extra.glob("*.py")):
            try:
                spec = importlib.util.spec_from_file_location(f"motion_plugin_{module.stem}", module)
                spec.loader.exec_module(importlib.util.module_from_spec(spec))
            except Exception as e:
                logger.error(f"Could not load the plugin {module.name}: {e}")
    found: Dict[str, Pack] = {}
    for folder in (BUILT_IN, extra):
        for file in sorted(folder.glob("*.yaml")) if folder and folder.is_dir() else []:
            try:
                pack = Pack.model_validate(yaml.safe_load(file.read_text(encoding="utf-8")))
                found[pack.name] = pack
            except Exception as e:
                logger.error(f"Could not load the pack {file.name}: {e}")
    return found
