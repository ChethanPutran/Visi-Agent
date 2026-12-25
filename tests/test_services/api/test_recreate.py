"""A visual is rebuilt from one frame of a Full video, shown with that frame's time, and saved."""
import asyncio
from pathlib import Path

import pytest

from src.services.llm_service.app.recreate import sharpest_frame, speech_near
from src.shared.contracts.video_metadata import VideoPolicy
from src.shared.storage.providers.blobs.local_storage import LocalStorageProvider
from tests.test_services.api.test_second_look import app  # noqa: F401  (fixture)
from tests.test_services.llm.test_multi_video import BREAD, repo  # noqa: F401  (fixtures)


@pytest.fixture(autouse=True)
def storage(app: tuple, tmp_path: Path) -> None:  # noqa: F811
    app[2].storage = LocalStorageProvider(str(tmp_path / "data"))


def recreate(api, start: float = 0, end: float = 10):
    return api.post("/recreate", json={"video_id": BREAD,
                                       "source": {"video_id": BREAD, "start": start, "end": end}})


def test_one_frame_is_sent_once_and_the_result_is_saved(app: tuple) -> None:  # noqa: F811
    api, service, repo, calls = app
    repo.catalogue.set_policy(BREAD, VideoPolicy.FULL)

    first = recreate(api).json()
    again = recreate(api).json()

    assert first == again and first["content"] == "A test card." and 0 < first["at"] < 10
    [content] = calls  # the second time costs nothing
    assert "Said around this time:" in content[0]["text"]
    assert sum(part["type"] == "image_url" for part in content) == 1
    history = api.get(f"/history/{BREAD}").json()["history"]
    assert history[1]["recreated"] == first["at"] and history[1]["frames"]


@pytest.mark.parametrize("policy", [VideoPolicy.TEXT, VideoPolicy.PRIVATE])
def test_nothing_is_sent_or_shown_unless_the_video_is_full(app: tuple, policy: VideoPolicy) -> None:  # noqa: F811
    api, _, repo, calls = app
    repo.catalogue.set_policy(BREAD, VideoPolicy.FULL)
    recreate(api)
    repo.catalogue.set_policy(BREAD, policy)
    calls.clear()

    refused = recreate(api)

    assert refused.status_code == 409 and "Full" in refused.json()["detail"]
    assert calls == []


def test_a_part_past_the_end_is_refused(app: tuple) -> None:  # noqa: F811
    api, _, repo, calls = app
    repo.catalogue.set_policy(BREAD, VideoPolicy.FULL)

    assert recreate(api, 100, 110).status_code == 409
    assert calls == []


def test_only_speech_around_the_part_goes_with_the_frame() -> None:
    lines = [{"start": s, "end": s + 5, "text": f"line {s}"} for s in (0, 20, 40, 60)]

    assert speech_near(lines, 30, 35) == "line 20 line 40"


def test_the_frame_with_most_detail_is_chosen(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.services.llm_service.app import recreate as module
    monkeypatch.setattr(module, "frame_at", lambda path, at, width: b"x" * (50 if 4 < at < 6 else 10))

    assert sharpest_frame("clip.mp4", 0, 12)[0] == 5.0


def test_the_scene_with_text_is_looked_in_first() -> None:
    from src.services.llm_service.app.recreate import span_with_text

    scenes = [{"start": 0, "end": 57, "on_screen_text": ""}, {"start": 57, "end": 60, "on_screen_text": "TOTAL 486"},
              {"start": 60, "end": 70, "on_screen_text": "OPEN"}]

    # the scene with the most text in the part, without its last second, which may already show the next
    assert span_with_text(scenes, 55, 62) == (57, 59)
    assert span_with_text(scenes, 58, 58.5) == (58, 58.5)  # never outside the part
    assert span_with_text(scenes, 59.5, 59.8) == (59.5, 59.5)
    assert span_with_text(scenes, 10, 20) == (10, 20)  # no text: the whole part


def test_two_parts_rebuilt_together_are_both_saved(app: tuple, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    from src.services.llm_service.app import recreate as module
    _, service, repo, _ = app
    repo.catalogue.set_policy(BREAD, VideoPolicy.FULL)

    async def ask(*_: object) -> str:
        await asyncio.sleep(0.05)
        return "A test card."

    monkeypatch.setattr(module, "ask", ask)

    async def run() -> dict:
        llm = service.llm_service
        await asyncio.gather(llm.recreate(BREAD, 0, 5), llm.recreate(BREAD, 5, 10))
        return await repo.get_recreations(BREAD)

    assert len(asyncio.run(run())) == 2
