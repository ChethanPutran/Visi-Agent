"""Nothing is sent to the model unless the video's policy allows it and the daily limit has room.

The real agent runs with a stand-in model, so the checks are exercised where Gemini would be called.
"""
import asyncio
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain_core.language_models import FakeListChatModel

from src.services.llm_service.app import llm_service
from src.services.llm_service.app.agent.core.video_agent import VideoAnalyticsAgent
from src.services.llm_service.app.gate import DailyLimitReached, NotAllowed, OutboundGate
from src.shared.contracts.video_metadata import VideoPolicy
from src.shared.storage.repository.catalogue import Catalogue
from tests.test_services.video.test_video_records import VIDEO_A, open_repo, video

SECRET = "the merger is announced on Friday"
TRANSCRIPT = {"text": SECRET, "segments": [{"text": SECRET, "start": 0.0, "end": 3.0}]}


class Model(FakeListChatModel):
    """Answers like a chat model and accepts tools."""

    def bind_tools(self, tools: list, **_: object) -> "Model":
        return self


class Store:
    def similarity_search(self, query: str, k: int = 5) -> list:
        return [SimpleNamespace(page_content=SECRET, metadata={"type": "speech", "start": 0, "end": 3})]


class Repo:
    def __init__(self, catalogue: Catalogue):
        self.catalogue = catalogue

    async def get_transcript(self, video_id: str, format: str = "json") -> dict:
        return TRANSCRIPT

    async def get_video_metadata(self, video_id: str):
        return self.catalogue.get_metadata(video_id)

    async def vector_store_exists(self, video_id: str) -> bool:
        return True

    async def get_vector_store(self, video_id: str) -> Store:
        return Store()


@pytest.fixture
def catalogue(tmp_path: Path) -> Catalogue:
    made = Catalogue(tmp_path / "catalogue.db")
    made.save_metadata(video())
    return made


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list:
    """Replaces Gemini, and lists one entry for each model call that got through."""
    calls: list = []

    class Counting(Model):
        def _call(self, messages: list, *args: object, **kwargs: object) -> str:
            calls.append(messages)
            return "a written answer"

    def init(agent: VideoAnalyticsAgent, model: object, callbacks: list | None = None) -> None:
        agent.llm = Counting(responses=["unused"], callbacks=callbacks)

    monkeypatch.setattr(VideoAnalyticsAgent, "_init_llm", init)
    monkeypatch.setattr(llm_service.LLMService, "_instance", None)
    return calls


def service(catalogue: Catalogue, limit: int = 50) -> llm_service.LLMService:
    return llm_service.LLMService(Repo(catalogue), mock=False, gate=OutboundGate(catalogue, limit))


def ask(made: llm_service.LLMService) -> str:
    history = [{"role": "user", "content": "when is it?"}]
    return asyncio.run(made.chat("when is it?", history, VIDEO_A))["answer"]


def summarise(made: llm_service.LLMService) -> str | None:
    return asyncio.run(made.generate_summary(VIDEO_A, TRANSCRIPT))


def test_videos_are_private_unless_changed(catalogue: Catalogue) -> None:
    assert catalogue.get_metadata(VIDEO_A).policy == VideoPolicy.PRIVATE
    db = sqlite3.connect(catalogue._database)
    with db:  # a record written before there were policies
        db.execute("UPDATE videos SET metadata = json_remove(metadata, '$.policy')")
    db.close()
    assert catalogue.get_metadata(VIDEO_A).policy == VideoPolicy.PRIVATE


def test_only_the_user_changes_the_policy(catalogue: Catalogue) -> None:
    old = catalogue.get_metadata(VIDEO_A)
    catalogue.set_policy(VIDEO_A, VideoPolicy.TEXT)
    catalogue.save_metadata(old)  # processing saving what it read earlier
    assert catalogue.get_metadata(VIDEO_A).policy == VideoPolicy.TEXT
    catalogue.set_policy(VIDEO_A, VideoPolicy.PRIVATE)
    catalogue.save_metadata(old.model_copy(update={"policy": VideoPolicy.FULL}))
    assert catalogue.get_metadata(VIDEO_A).policy == VideoPolicy.PRIVATE


def test_private_video_sends_nothing(catalogue: Catalogue, sent: list) -> None:
    made = service(catalogue)
    answer = ask(made)
    assert summarise(made) is None
    assert "private" in answer
    assert f"[speech 0s-3s] {SECRET}" in answer
    assert sent == []


@pytest.mark.parametrize("policy", [VideoPolicy.TEXT, VideoPolicy.FULL])
def test_allowed_video_is_sent_and_logged_without_content(
        catalogue: Catalogue, sent: list, policy: VideoPolicy) -> None:
    catalogue.set_policy(VIDEO_A, policy)
    made = service(catalogue)
    assert ask(made) == "a written answer"
    assert summarise(made) == "a written answer"
    assert len(sent) == 2
    assert [entry[1] for entry in catalogue.sent_log()] == ["transcript excerpts, question and chat", "transcript"]
    assert SECRET not in str(catalogue.sent_log())


def test_model_cannot_be_called_without_the_gate(catalogue: Catalogue, sent: list) -> None:
    catalogue.set_policy(VIDEO_A, VideoPolicy.TEXT)
    agent = VideoAnalyticsAgent(None, callbacks=[OutboundGate(catalogue, 50).handler])
    with pytest.raises(NotAllowed):
        asyncio.run(agent.generate_summary(VIDEO_A, TRANSCRIPT))
    assert sent == []


def test_policy_made_private_during_a_request_stops_the_next_call(catalogue: Catalogue) -> None:
    catalogue.set_policy(VIDEO_A, VideoPolicy.TEXT)
    gate = OutboundGate(catalogue, 50)
    with gate.sending(VIDEO_A, "transcript"):
        gate.record_call()
        catalogue.set_policy(VIDEO_A, VideoPolicy.PRIVATE)
        with pytest.raises(NotAllowed):
            gate.record_call()


def test_daily_limit(catalogue: Catalogue, sent: list) -> None:
    catalogue.set_policy(VIDEO_A, VideoPolicy.TEXT)
    made = service(catalogue, limit=2)
    assert [ask(made), ask(made)] == ["a written answer"] * 2
    third = ask(made)
    assert "Daily limit of 2" in third and SECRET in third
    assert summarise(made) is None
    assert len(sent) == 2
    with made.gate.sending(VIDEO_A, "transcript"), pytest.raises(DailyLimitReached):
        made.gate.record_call()

    db = sqlite3.connect(catalogue._database)
    with db:  # the next day
        db.execute("UPDATE sent SET at = datetime(at, '-1 day')")
    db.close()
    assert ask(made) == "a written answer"


def test_same_transcript_is_summarised_once(catalogue: Catalogue, sent: list) -> None:
    catalogue.set_policy(VIDEO_A, VideoPolicy.TEXT)
    made = service(catalogue)
    assert summarise(made) == summarise(made)
    assert len(sent) == 1
    catalogue.delete(VIDEO_A)
    assert catalogue.cached_summary(VIDEO_A) is None


def test_unknown_video_sends_nothing(catalogue: Catalogue) -> None:
    assert not OutboundGate(catalogue, 50).allows("no-such-video")
