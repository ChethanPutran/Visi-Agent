"""The engine against drawn clips whose truth is known (R14, R15)."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from src.services.motion.app import engine, packs
from tests.test_services.motion.clips import BLUE, GREEN, HEIGHT, RED, WIDTH, ball, parts, write

PACKS = packs.load()


def fractions(*points: tuple) -> list:
    return [[x / WIDTH, y / HEIGHT] for x, y in points]


# An upright line at x = 400. The in side is its left.
COURT = {"line": fractions((400, 200), (400, 350)), "inside": fractions((100, 300))}


@pytest.mark.parametrize("land_x, outcome", [(340, "no fault"), (396, "no fault"), (470, "fault"), (406, "can't tell")])
def test_a_bounce_is_called_from_where_it_lands(tmp_path: Path, land_x: float, outcome: str) -> None:
    report = engine.analyse(ball(tmp_path / "ball.mp4", land_x), PACKS["line_call"], COURT)

    [bounce] = report["events"]
    assert bounce["time"] == pytest.approx(0.62, abs=0.03)
    assert (bounce["x"] * WIDTH, bounce["y"] * HEIGHT) == pytest.approx((land_x, 300), abs=7)
    assert [v["outcome"] for v in report["verdicts"]] == [outcome]
    assert report["experimental"] and report["version"] == 2


@pytest.mark.parametrize("land_x, outcome", [(340, "no fault"), (470, "fault")])
def test_a_shadow_under_the_ball_is_not_taken_for_part_of_it(tmp_path: Path, land_x: float, outcome: str) -> None:
    report = engine.analyse(ball(tmp_path / "ball.mp4", land_x, shadow=True), PACKS["line_call"], COURT)

    assert [v["outcome"] for v in report["verdicts"]] == [outcome]
    assert report["events"][0]["x"] * WIDTH == pytest.approx(land_x, abs=7)


def test_the_path_is_predicted_and_its_error_measured(tmp_path: Path) -> None:
    clip = ball(tmp_path / "ball.mp4", 340)

    report = engine.analyse(clip, PACKS["line_call"], COURT, predict_at=0.35)

    prediction = report["prediction"]
    assert prediction["from"] == pytest.approx(0.35, abs=0.04)
    t, x, y = prediction["path"][5]  # 0.2 seconds later, before the bounce
    assert (x * WIDTH, y * HEIGHT) == pytest.approx((340 + 260 * (t - 0.62), 291 - (464.8 * (0.62 - t) - 450 * (t - 0.62) ** 2)), abs=8)
    errors = {e["ahead"]: e for e in prediction["errors"]}
    assert errors[0.1]["mean"] < 4 and errors[0.25]["mean"] < 12 and errors[0.1]["count"] > 5


def test_too_slow_a_camera_is_not_judged(tmp_path: Path) -> None:
    report = engine.analyse(ball(tmp_path / "slow.mp4", 470, fps=15), PACKS["line_call"], COURT)

    [verdict] = report["verdicts"]
    assert verdict["outcome"] == "can't tell" and "frames a second" in verdict["why"]


@pytest.mark.parametrize("order, outcomes", [
    ([RED, GREEN, BLUE], ["no fault", "no fault", "no fault"]),
    ([GREEN, RED, BLUE], ["no fault", "fault", "no fault"]),
    ([RED, BLUE], ["no fault", "fault", "no fault"]),
    ([RED], ["no fault", "can't tell", "can't tell"]),
])
def test_parts_are_checked_for_their_order(tmp_path: Path, order: list, outcomes: list) -> None:
    area = {"area": fractions((150, 150), (480, 260))}

    report = engine.analyse(parts(tmp_path / "parts.mp4", order), PACKS["parts_in_order"], area)

    assert [v["outcome"] for v in report["verdicts"]] == outcomes
    assert report["prediction"] is None


def test_a_camera_that_moved_is_not_judged(tmp_path: Path) -> None:
    def panning(frame: np.ndarray, t: float) -> np.ndarray:
        return np.roll(frame, int(40 * t), axis=1)

    report = engine.analyse(write(tmp_path / "pan.mp4", 1.2, 30, panning), PACKS["line_call"], COURT)

    assert [v["why"] for v in report["verdicts"]] == ["The camera moved, so what was marked is no longer where it was."]


def test_the_same_colour_outside_the_work_area_is_not_a_part(tmp_path: Path) -> None:
    def cluttered(frame: np.ndarray, t: float) -> None:
        cv2.rectangle(frame, (20, 290), (110, 350), RED, -1)  # larger than a part, and there from the start
        for number, colour in enumerate((RED, GREEN, BLUE)):
            if t >= 0.5 + number:
                cv2.rectangle(frame, (180 + 100 * number, 180), (220 + 100 * number, 220), colour, -1)

    area = {"area": fractions((150, 150), (480, 260))}

    report = engine.analyse(write(tmp_path / "clutter.mp4", 4.5, 15, cluttered), PACKS["parts_in_order"], area)

    assert [v["outcome"] for v in report["verdicts"]] == ["no fault"] * 3


def test_what_has_to_be_marked_is_asked_for(tmp_path: Path) -> None:
    with pytest.raises(engine.CannotAnalyse, match="Mark two ends of the line"):
        engine.analyse(str(tmp_path / "none.mp4"), PACKS["line_call"], {})
