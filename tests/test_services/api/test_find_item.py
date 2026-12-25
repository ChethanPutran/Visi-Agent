"""Only the boxed part of a Full video is sent, with faces covered, and the links are built here."""
import base64
import json

import cv2
import numpy as np
import pytest

from src.services.llm_service.app import find_item, llm_service
from src.services.video_processing.app.processors.vision import faces
from src.shared.contracts.video_metadata import VideoPolicy
from tests.test_services.api.test_second_look import app  # noqa: F401  (fixture)
from tests.test_services.llm.test_gate import Model
from tests.test_services.llm.test_multi_video import BREAD, repo  # noqa: F401  (fixtures)

REPLY = ('Here: {"description": "A red cotton dress with white dots.", '
         '"search": "red polka dot dress <script> https://example.invalid"}')
HALF = {"x": 0.0, "y": 0.0, "width": 0.5, "height": 1.0}


@pytest.fixture
def shop(app: tuple, monkeypatch: pytest.MonkeyPatch) -> tuple:  # noqa: F811
    api, service, repo, calls = app

    class Describing(Model):
        def _call(self, messages: list, *args: object, **kwargs: object) -> str:
            calls.append(messages[0].content)
            return REPLY

    monkeypatch.setattr(llm_service, "chat_model",
                        lambda name, callbacks=None, **kwargs: Describing(responses=["x"], callbacks=callbacks))
    # The real detector is a downloaded model: this one reports a face in the top left corner
    monkeypatch.setattr(faces, "face_boxes", lambda picture: [(20, 20, 40, 40)])
    repo.catalogue.set_policy(BREAD, VideoPolicy.FULL)
    return api, service, repo, calls


def find(api, box: dict = HALF):
    return api.post("/find-item", json={"video_id": BREAD, "at": 2, "box": box})


def decoded(data_url: str) -> np.ndarray:
    data = base64.b64decode(data_url.split(",")[1])
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)


def test_the_boxed_part_is_sent_with_faces_covered_and_links_are_built_here(shop: tuple) -> None:
    api, service, _, calls = shop

    body = find(api).json()

    [content] = calls
    [image] = [part["image_url"]["url"] for part in content if part["type"] == "image_url"]
    assert image == body["picture"]
    sent = decoded(image)
    assert sent.shape[:2] == (240, 160)  # half of 320 x 240
    assert sent[30:50, 30:50].max() < 20 and sent[150:, :].mean() > 40  # the face is black, the rest is not
    assert body["description"] == "A red cotton dress with white dots."
    assert [link["url"].split("://")[1].split("/")[0] for link in body["links"]] == [
        "www.google.com", "www.amazon.in", "www.flipkart.com"]
    assert all("red+polka+dot+dress+%3Cscript%3E+https%3A%2F%2Fexample.invalid" in link["url"]
               for link in body["links"])
    assert service.llm_service.gate.remaining() == 4


@pytest.mark.parametrize("policy", [VideoPolicy.TEXT, VideoPolicy.PRIVATE])
def test_nothing_is_sent_unless_the_video_is_full(shop: tuple, policy: VideoPolicy) -> None:
    api, _, repo, calls = shop
    repo.catalogue.set_policy(BREAD, policy)

    refused = find(api)

    assert refused.status_code == 409 and "Full" in refused.json()["detail"] and calls == []


def test_the_picture_can_be_seen_before_anything_is_sent(shop: tuple) -> None:
    api, service, _, calls = shop

    shown = api.post("/find-item/preview", json={"video_id": BREAD, "at": 2, "box": HALF}).json()

    assert calls == [] and service.llm_service.gate.remaining() == 5
    assert shown["picture"] == find(api).json()["picture"]


def test_a_box_of_mostly_face_is_not_sent(shop: tuple) -> None:
    api, _, _, calls = shop

    refused = find(api, {"x": 0.07, "y": 0.09, "width": 0.1, "height": 0.13})

    assert refused.status_code == 409 and "face" in refused.json()["detail"] and calls == []


def test_nothing_is_sent_when_faces_cannot_be_checked_for(shop: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    api, _, _, calls = shop

    def missing(picture: np.ndarray) -> list:
        raise OSError("no model, no network")

    monkeypatch.setattr(faces, "face_boxes", missing)

    refused = find(api)

    assert refused.status_code == 409 and "nothing was sent" in refused.json()["detail"] and calls == []


def test_a_reply_without_an_item_gives_no_links() -> None:
    item = find_item.parse(json.dumps({"description": "Only sky here.", "search": ""}))

    assert item["search"] == "" and find_item.links(item["search"]) == []
    with pytest.raises(ValueError):
        find_item.parse("I cannot help")
