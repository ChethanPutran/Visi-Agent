"""A question about several videos: private ones are left out, the videos used are named, one call is made.

The real route, services and agent run with real FAISS indexes, word-counting embeddings and a stand-in model.
"""
import asyncio
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services.api_gateway.app.dependencies.services import get_query_service
from src.services.api_gateway.app.routes.query_routes import router
from src.services.llm_service.app import llm_service
from src.services.llm_service.app.agent.core.video_agent import VideoAnalyticsAgent
from src.services.llm_service.app.agent.tools.video_search import search_across
from src.services.llm_service.app.gate import NotAllowed, OutboundGate
from src.services.query_services.app.handlers.query_service import QueryService
from src.shared.contracts.video_metadata import VideoPolicy
from src.shared.storage.providers.vector.faiss_provider import FaissVectorProvider
from src.shared.storage.repository.catalogue import Catalogue
from src.shared.storage.repository.video_repository import VideoRepository
from tests.test_repo.test_evaluation import Words
from tests.test_services.llm.test_gate import Model
from src.shared.storage.providers.blobs.local_storage import LocalStorageProvider
from src.shared.storage.repository.chat_repository import ChatRepository
from tests.test_services.video.test_video_records import LocalCache, video

BREAD, BIKE, SECRET, NEW = (f"{n}0000000-0000-0000-0000-000000000000" for n in "1234")
LINES = {BREAD: ["knead the bread dough", "bake the bread for an hour"],
         BIKE: ["oil the bike chain", "pump the bike tyres"],
         SECRET: ["the secret bread recipe uses honey", "tell nobody"]}


class Repo(VideoRepository):
    """Real catalogue and indexes; transcripts from memory."""

    async def get_transcript(self, video_id: str, format: str = "json") -> dict | None:
        lines = LINES.get(video_id)
        return lines and {"segments": [{"start": i * 5, "end": i * 5 + 5, "text": t} for i, t in enumerate(lines)]}


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    catalogue = Catalogue(tmp_path / "catalogue.db")
    for video_id, name in ((BREAD, "bread.mp4"), (BIKE, "bike.mp4"), (SECRET, "secret.mp4"), (NEW, "new.mp4")):
        catalogue.save_metadata(video(video_id).model_copy(update={"filename": name}))
    for video_id in (BREAD, BIKE, NEW):
        catalogue.set_policy(video_id, VideoPolicy.TEXT)
    return Repo(LocalStorageProvider(str(tmp_path)), FaissVectorProvider(Words(), str(tmp_path / "vectors")),
                LocalCache(str(tmp_path / "cache")), catalogue)


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list:
    """Replaces Gemini, and lists the prompt of each model call that got through."""
    calls: list = []

    class Counting(Model):
        def _call(self, messages: list, *args: object, **kwargs: object) -> str:
            calls.append("\n".join(m.content for m in messages))
            return "Knead it, then bake it."

    def init(agent: VideoAnalyticsAgent, model: object, callbacks: list | None = None) -> None:
        agent.llm = Counting(responses=["unused"], callbacks=callbacks)

    monkeypatch.setattr(VideoAnalyticsAgent, "_init_llm", init)
    monkeypatch.setattr(llm_service.LLMService, "_instance", None)
    return calls


def client(repo: Repo, limit: int = 50) -> TestClient:
    llm = llm_service.LLMService(repo, mock=False, gate=OutboundGate(repo.catalogue, limit))
    app = FastAPI()
    app.include_router(router)
    service = QueryService(llm, ChatRepository(repo.storage, repo.cache))
    app.dependency_overrides[get_query_service] = lambda: service
    return TestClient(app)


def ask(api: TestClient, *video_ids: str, question: str = "how do I bake bread"):
    return api.post("/multi-video", json={"question": question, "video_ids": list(video_ids)})


def test_the_answer_names_its_videos_and_leaves_private_ones_out(repo: Repo, sent: list) -> None:
    reply = ask(client(repo), BREAD, BIKE, SECRET, NEW)
    assert reply.status_code == 200, reply.text
    answer = reply.json()["answer"]
    assert answer.startswith("Knead it, then bake it.")
    assert "Videos used: bread.mp4" in answer
    assert "Left out because they are private: secret.mp4" in answer
    assert "Not searched, not processed yet: new.mp4" in answer
    assert {v["name"] for v in reply.json()["videos_used"]} <= {"bread.mp4", "bike.mp4"}
    assert len(sent) == 1
    assert "[bread.mp4, 0s-10s] knead the bread dough" in sent[0]
    assert "honey" not in sent[0] and "secret.mp4" not in sent[0]


def test_one_call_is_counted_and_each_video_sent_is_logged(repo: Repo, sent: list) -> None:
    api = client(repo, limit=2)
    first = ask(api, BREAD, BIKE, question="bread and bike chain").json()
    assert {v["video_id"] for v in first["videos_used"]} == {BREAD, BIKE}
    assert sorted(entry[0] for entry in repo.catalogue.sent_log()) == [BREAD, BIKE]
    assert repo.catalogue.calls_today() == 1
    ask(api, BREAD, BIKE)
    third = ask(api, BREAD, BIKE).json()["answer"]
    assert "Daily limit of 2" in third and "knead the bread dough" in third
    assert len(sent) == 2


def test_only_private_videos_are_quoted_without_the_model(repo: Repo, sent: list) -> None:
    answer = ask(client(repo), SECRET).json()["answer"]
    assert "private, so nothing was sent" in answer and "honey" in answer
    assert sent == []


def test_a_gate_call_is_refused_if_any_video_is_private(repo: Repo) -> None:
    gate = OutboundGate(repo.catalogue, 50)
    with gate.sending([BREAD, SECRET], "excerpts"), pytest.raises(NotAllowed):
        gate.record_call()
    assert repo.catalogue.sent_log() == []


def test_videos_with_the_same_name_can_be_told_apart(repo: Repo, sent: list) -> None:
    repo.catalogue.save_metadata(video(BIKE).model_copy(update={"filename": "bread.mp4"}))
    answer = ask(client(repo), BREAD, BIKE, question="bread and bike chain").json()["answer"]
    assert "bread.mp4 (10000000)" in answer and "bread.mp4 (20000000)" in answer


def test_the_best_match_comes_first_whichever_video_it_is_in(repo: Repo) -> None:
    async def run() -> list:
        stores = {}
        for video_id in (BREAD, BIKE):
            await repo.index_transcript(video_id, await repo.get_transcript(video_id))
            stores[video_id] = await repo.get_vector_store(video_id)
        return search_across(stores, "pump the bike tyres", k=2)

    assert asyncio.run(run())[0]["video_id"] == BIKE


@pytest.mark.parametrize("video_ids, status", [([NEW], 409), (["no-such-video"], 404), ([], 422)])
def test_requests_that_cannot_be_answered(repo: Repo, sent: list, video_ids: list, status: int) -> None:
    assert ask(client(repo), *video_ids).status_code == status
    assert sent == []


def test_a_follow_up_carries_the_earlier_exchange(repo: Repo, sent: list) -> None:
    api = client(repo)
    ask(api, BREAD, BIKE)
    ask(api, BREAD, BIKE, question="and how long for that")
    assert "how do I bake bread" in sent[1] and "Knead it, then bake it." in sent[1]
    assert "Videos used" not in sent[1]  # the list under an answer is not part of it
    history = api.get("/history").json()["history"]
    assert [m["content"] for m in history if m["role"] == "user"] == ["how do I bake bread", "and how long for that"]


def test_asking_what_was_asked_last_needs_no_model(repo: Repo, sent: list) -> None:
    api = client(repo)
    ask(api, BREAD)
    assert "how do I bake bread" in ask(api, BREAD, question="what did I just ask").json()["answer"]
    assert len(sent) == 1
    assert len(api.get("/history").json()["history"]) == 4  # kept, so that a reload shows it


def test_an_answer_is_not_sent_again_once_its_video_is_private(repo: Repo, sent: list) -> None:
    api = client(repo)
    ask(api, BREAD, question="how long is the bread baked")
    repo.catalogue.set_policy(BREAD, VideoPolicy.PRIVATE)
    ask(api, BREAD, BIKE, question="oil the bike chain")
    assert "how long is the bread baked" not in sent[1] and "bread" not in sent[1]


def test_quoted_transcripts_are_never_part_of_the_history(repo: Repo, sent: list) -> None:
    api = client(repo)
    ask(api, SECRET, question="what is the recipe")  # answered by quoting, on this computer
    ask(api, BREAD, SECRET)
    assert len(sent) == 1 and "honey" not in sent[0] and "what is the recipe" not in sent[0]


def test_history_about_videos_not_asked_about_stays_out(repo: Repo, sent: list) -> None:
    api = client(repo)
    ask(api, BREAD, question="how long is the bread baked")
    ask(api, BIKE, question="oil the bike chain")
    assert "bread" not in sent[1]


def test_deleting_a_video_removes_what_was_said_about_it(repo: Repo, sent: list) -> None:
    api = client(repo)
    ask(api, BREAD, question="how long is the bread baked")
    ask(api, BIKE, question="oil the bike chain")
    asyncio.run(repo._forget_in_library_chat(BREAD))
    history = api.get("/history").json()["history"]
    assert [m["content"] for m in history if m["role"] == "user"] == ["oil the bike chain"]
