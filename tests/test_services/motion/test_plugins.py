"""A new activity is added with a pack and, where needed, its own plugin, without changing the engine."""
from pathlib import Path

from src.services.motion.app import engine, packs
from src.services.motion.app.plugins import RULES, Event, Verdict
from tests.test_services.motion.clips import BLUE, parts

PLUGIN = """
from src.services.motion.app.plugins import FAULT, NO_FAULT, RULES, Verdict

@RULES.add("never")
def never(rule, events, markings):
    return [Verdict(rule.name, FAULT if events[rule.at] else NO_FAULT, "must not happen")]
"""

PACK = """
name: no_blue
title: No blue parts
version: 3
description: A blue part must not enter the area.
targets: [{name: blue, detector: colour, settings: {low: [105, 120, 70], high: [130, 255, 255]}}]
markings: [{name: area, kind: zone, ask: "The area"}]
events: [{name: entry, kind: arrives, target: blue, settings: {zone: area}}]
rules: [{name: keep out, kind: never, at: entry}]
"""


def test_a_pack_and_plugin_of_the_owners_are_used(tmp_path: Path) -> None:
    (tmp_path / "never.py").write_text(PLUGIN)
    (tmp_path / "no_blue.yaml").write_text(PACK)
    (tmp_path / "broken.yaml").write_text(PACK.replace("name: no_blue", "name: broken").replace("kind: never", "kind: nope"))
    try:
        found = packs.load(tmp_path)

        assert {"line_call", "parts_in_order", "no_blue"} == set(found)  # the broken one is left out
        report = engine.analyse(parts(tmp_path / "parts.mp4", [BLUE]), found["no_blue"],
                                {"area": [[0.1, 0.1], [0.9, 0.9]]})
        assert [(v["rule"], v["outcome"]) for v in report["verdicts"]] == [("keep out", "fault")]
    finally:
        RULES.pop("never", None)


def event(name: str, time: float, y: float = 100) -> Event:
    return Event(name, time, 50, y, 5)


def test_the_height_and_time_rules() -> None:
    def rule(**settings: object) -> packs.Rule:
        return packs.Rule(name="r", kind="threshold", at="hit", settings=settings)

    marks = {"limit": [(0, 100), (200, 100)]}

    def outcomes(verdicts: list) -> list:
        return [v.outcome for v in verdicts]

    hits = {"hit": [event("hit", 1, y=60), event("hit", 2, y=101), event("hit", 3, y=140)]}
    assert outcomes(RULES["threshold"](rule(line="limit"), hits, marks)) == ["fault", "can't tell", "no fault"]

    steps = {"a": [event("a", 1)], "b": [event("b", 4)]}
    timed = rule(**{"from": "a", "to": "b", "max_seconds": 2})
    assert outcomes(RULES["duration"](timed, steps, {})) == ["fault"]
    assert outcomes(RULES["duration"](timed, {"a": steps["a"]}, {})) == ["can't tell"]
