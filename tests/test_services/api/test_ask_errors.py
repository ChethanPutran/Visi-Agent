"""A question about a video that cannot be answered says why, instead of failing with 500."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services.api_gateway.app.dependencies.services import get_query_service
from src.services.api_gateway.app.routes import query_routes
from src.services.llm_service.app import llm_service
from src.services.llm_service.app.gate import OutboundGate
from src.services.query_services.app.handlers.query_service import QueryService
from src.shared.storage.repository.video_repository import NothingSaid
from tests.test_services.llm.test_multi_video import BREAD, Repo, repo  # noqa: F401  (fixtures)

UNKNOWN = "00000000-0000-0000-0000-000000000000"


class Silent(Repo):
    """A library whose videos have no search index yet, and a transcript with no words or none at all."""

    transcript: object

    async def vector_store_exists(self, video_id: str) -> bool:
        return False

    async def get_transcript(self, video_id: str) -> object:
        return self.transcript

    async def index_transcript(self, video_id: str, transcript: dict) -> None:
        raise NothingSaid("no speech")

    async def get_chat_history(self, video_id: str) -> list:
        return []


def ask(repo: Repo, monkeypatch: pytest.MonkeyPatch, video_id: str):  # noqa: F811
    monkeypatch.setattr(llm_service.LLMService, "_instance", None)
    service = QueryService(llm_service.LLMService(repo, mock=True, gate=OutboundGate(repo.catalogue, 5)), repo)
    app = FastAPI()
    app.include_router(query_routes.router)
    app.dependency_overrides[get_query_service] = lambda: service
    return TestClient(app).post("/ask", json={"question": "what is baked", "video_id": video_id})


def test_an_unknown_video_is_not_found(repo: Repo, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    repo.__class__ = Silent
    assert ask(repo, monkeypatch, UNKNOWN).status_code == 404


@pytest.mark.parametrize("transcript, said", [(None, "not been processed"), ({"segments": []}, "Nothing was said")])
def test_a_video_with_nothing_to_search_says_so(repo: Repo, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
                                               transcript: object, said: str) -> None:
    repo.__class__ = Silent
    repo.transcript = transcript

    response = ask(repo, monkeypatch, BREAD)

    assert response.status_code == 409, response.text
    assert said in response.json()["detail"]
