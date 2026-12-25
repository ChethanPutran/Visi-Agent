"""Faces are matched only here, only with the passphrase, and never for a video whose frames are sent."""
import json
import socket
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from scripts.measure_faces import error_rates
from src.services.api_gateway.app.dependencies.services import get_face_service, get_video_service
from src.services.api_gateway.app.routes import people_routes
from src.services.face_matching.app import matcher
from src.services.face_matching.app.service import FaceService
from src.services.face_matching.app.store import FaceStore
from src.shared.contracts.video_metadata import VideoPolicy
from tests.test_services.llm.test_multi_video import BREAD, repo  # noqa: F401  (fixtures)
from tests.test_services.api.test_second_look import app  # noqa: F401  (fixture)

SECRET = {"X-Face-Passphrase": "correct%20horse"}


def unit(*values: float) -> np.ndarray:
    return np.array(values) / np.linalg.norm(values)


ASHA, RAVI, STRANGER = unit(1, 0, 0), unit(0, 1, 0), unit(0, 0, 1)


def picture(who: int) -> bytes:
    return cv2.imencode(".png", np.full((200, 200, 3), who, np.uint8))[1].tobytes()


@pytest.fixture
def faces(app: tuple, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple:  # noqa: F811
    """The people API over one real clip. The stand-in reads who is shown from how bright the picture is."""
    _, service, repo, calls = app  # noqa: F811
    shown = {"clip": ASHA}

    def faces_in(image: np.ndarray) -> list:
        level = int(image[0, 0, 0])
        embedding = {10: ASHA, 20: RAVI}.get(level, shown["clip"])
        return [] if level == 30 else [{"size": 100, "score": 0.9, "crop": image[:100, :100], "embedding": embedding}]

    monkeypatch.setattr(matcher, "faces_in", faces_in)
    store = FaceStore(tmp_path / "people")

    class Videos:
        repository = repo

    api = FastAPI()
    api.include_router(people_routes.router, prefix="/people")
    api.dependency_overrides[get_face_service] = lambda: FaceService(store)
    api.dependency_overrides[get_video_service] = lambda: Videos()
    return TestClient(api, client=("127.0.0.1", 5000)), store, repo, shown, calls


def enrol(api: TestClient, name: str, who: int, consent: str = "true"):
    return api.post("/people", headers=SECRET, data={"name": name, "consent": consent},
                    files=[("images", ("face.png", picture(who), "image/png"))])


def search(api: TestClient):
    return api.post("/people/search", headers=SECRET, json={"video_id": BREAD})


def test_an_enrolled_person_is_found_without_the_network(faces: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    api, store, _, shown, calls = faces
    enrol(api, "Asha Verma", 10)
    enrol(api, "Ravi Kumar", 20)

    def blocked(*args: object) -> None:
        raise AssertionError("face matching tried to use the network")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    [face] = search(api).json()

    assert face["result"] == "likely match" and face["name"] == "Asha Verma" and face["face"].startswith("data:image")
    assert len(face["times"]) == 6 and calls == []
    shown["clip"] = STRANGER
    [face] = search(api).json()
    assert face["result"] == "no confident match" and "name" not in face


def test_names_and_faces_are_encrypted_and_stay_out_of_the_audit_log(faces: tuple) -> None:
    api, store, _, _, _ = faces
    person = enrol(api, "Asha Verma", 10).json()
    search(api)
    api.post("/people/confirm", headers=SECRET, json={"video_id": BREAD, "profile_id": person["id"], "correct": True})

    assert b"Asha" not in store.file.read_bytes() and b"embeddings" not in store.file.read_bytes()
    log = store.log.read_text()
    assert "Asha" not in log and [json.loads(line)["action"] for line in log.splitlines()] == [
        "enrolled", "searched", "confirmed"]

    assert api.delete(f"/people/{person['id']}", headers=SECRET).status_code == 200
    assert api.get("/people", headers=SECRET).json() == [] and store.people("correct horse") == []


def test_nobody_gets_in_without_the_passphrase_or_from_another_computer(faces: tuple) -> None:
    api, _, _, _, _ = faces
    enrol(api, "Asha Verma", 10)

    assert api.get("/people", headers={"X-Face-Passphrase": "a wrong one"}).status_code == 401
    assert api.get("/people", headers={"X-Face-Passphrase": "short"}).status_code == 401
    assert api.get("/people").status_code == 422
    other = TestClient(api.app, client=("192.168.1.20", 5000))
    assert other.get("/people", headers=SECRET).status_code == 403


def test_a_video_set_to_full_is_not_searched(faces: tuple) -> None:
    api, _, repo, _, _ = faces
    enrol(api, "Asha Verma", 10)
    repo.catalogue.set_policy(BREAD, VideoPolicy.FULL)

    refused = search(api)

    assert refused.status_code == 409 and "Full" in refused.json()["detail"]


def test_enrolment_needs_consent_and_one_face(faces: tuple) -> None:
    api, store, _, _, _ = faces

    assert enrol(api, "Asha Verma", 10, consent="false").status_code == 409
    assert "0 faces" in enrol(api, "Asha Verma", 30).json()["detail"]
    assert not store.file.exists()


def test_doubtful_faces_are_not_named() -> None:
    people = [{"id": "a", "name": "A", "embeddings": [list(ASHA)]}, {"id": "b", "name": "B", "embeddings": [list(RAVI)]}]

    assert matcher.compare({"size": 30, "embedding": ASHA}, people)["result"] == "can't tell"
    assert matcher.compare({"size": 100, "embedding": unit(1, 1, 0)}, people)["result"] == "can't tell"
    assert matcher.compare({"size": 100, "embedding": STRANGER}, people)["result"] == "no confident match"


def test_a_face_only_somewhat_alike_is_not_named() -> None:
    people = [{"id": "a", "name": "A", "embeddings": [list(ASHA)]}]
    alike = np.array([0.4, 0.0, np.sqrt(1 - 0.4 ** 2)])  # enough to group two views, not to name someone

    assert matcher.compare({"size": 100, "embedding": alike}, people)["result"] == "no confident match"


def test_face_models_are_never_downloaded_while_matching(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(matcher, "model_folder", lambda kind: str(tmp_path))

    with pytest.raises(matcher.ModelsMissing, match="download_face_models"):
        matcher.saved(matcher.RECOGNISER)


def test_error_rates_count_missed_and_mistaken_pairs() -> None:
    rates = error_rates({"a": [ASHA, unit(1, 3, 0)], "b": [RAVI]}, 0.5)

    assert rates == {"same_pairs": 1, "missed": 1.0, "different_pairs": 2, "false_match": 0.5}


def test_the_api_serves_the_face_database() -> None:
    from src.services.api_gateway.app.main import app as api

    assert "/api/v1/people/search" in api.openapi()["paths"]
