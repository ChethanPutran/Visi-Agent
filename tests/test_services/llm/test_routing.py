"""General chat is answered without excerpts; anything not plainly chat is still searched."""
import asyncio

import pytest

from src.services.llm_service.app import llm_service
from src.services.llm_service.app.gate import OutboundGate
from tests.test_services.llm.test_gate import Model
from tests.test_services.llm.test_multi_video import BIKE, BREAD, Repo, repo, sent  # noqa: F401  (fixtures)


@pytest.fixture
def routed(monkeypatch: pytest.MonkeyPatch, sent: list):  # noqa: F811
    """Routing on, with a stand-in that gives the router's reply first and then an answer."""
    def use(decision: str) -> list:
        calls: list = []

        class Router(Model):
            def _call(self, messages: list, *args: object, **kwargs: object) -> str:
                calls.append("\n".join(m.content for m in messages))
                return decision if "reply with only the word SEARCH" in calls[-1] else "From the videos."

        monkeypatch.setattr(llm_service.settings, "ROUTE_MESSAGES", True)
        monkeypatch.setattr(llm_service.VideoAnalyticsAgent, "_init_llm",
                            lambda self, model, callbacks=None: setattr(
                                self, "llm", Router(responses=["x"], callbacks=callbacks)))
        return calls
    return use


def ask(repo: Repo, question: str, **options: object) -> tuple:  # noqa: F811
    llm = llm_service.LLMService(repo, mock=False, gate=OutboundGate(repo.catalogue, 5))
    return asyncio.run(llm.chat_across(question, [BREAD, BIKE], **options)), llm


def test_general_chat_sends_nothing_from_the_videos(repo: Repo, routed) -> None:  # noqa: F811
    calls = routed("CHAT: Why did the chicken cross the road?")
    result, llm = ask(repo, "tell me a joke")
    assert result["answer"] == "Why did the chicken cross the road?" and result["sources"] == []
    assert len(calls) == 1 and "bread" not in calls[0] and llm.gate.remaining() == 4


@pytest.mark.parametrize("decision", ["SEARCH", "I think it is chat", "CHAT:"])
def test_anything_else_is_searched(repo: Repo, routed, decision: str) -> None:  # noqa: F811
    calls = routed(decision)
    result, llm = ask(repo, "is the bread baked for an hour")
    assert result["reply"] == "From the videos." and result["sources"]
    assert len(calls) == 2 and "bread" in calls[1] and llm.gate.remaining() == 3


def test_the_evaluation_does_not_route(repo: Repo, routed) -> None:  # noqa: F811
    calls = routed("CHAT: no")
    result, _ = ask(repo, "is the bread baked for an hour", route=False)
    assert len(calls) == 1 and result["sources"]


@pytest.mark.parametrize("decision, answer, taken", [("CHAT: Glad to help.", "Glad to help.", 1),
                                                     ("SEARCH", "From the videos.", 2)])
def test_one_video_is_routed_too(repo: Repo, routed, decision: str, answer: str, taken: int) -> None:  # noqa: F811
    calls = routed(decision)
    llm = llm_service.LLMService(repo, mock=False, gate=OutboundGate(repo.catalogue, 5))
    message = "that was useful"
    result = asyncio.run(llm.chat(message, [{"role": "user", "content": message}], BREAD))
    assert result["answer"] == answer and len(calls) == taken
    assert "Excerpts" not in calls[0]


def test_a_question_for_a_fact_is_not_to_be_answered_from_general_knowledge() -> None:
    from src.services.llm_service.app.agent.prompts import route_prompt

    rules = route_prompt.format_messages(question="How much is a flat white?", history=[])[0].content

    # A real model answered this one itself; only a real model can show that the rule is followed
    assert "even if you think you know a general answer" in rules and "SEARCH" in rules


@pytest.mark.parametrize("question", ["When do we open the cafe?", "and how much is a flat white", "who ordered bread"])
def test_a_question_for_a_fact_is_searched_without_asking_the_router(repo: Repo, routed, question: str) -> None:  # noqa: F811
    calls = routed("CHAT: We open at 9 AM.")

    result, _ = ask(repo, question)

    assert result["reply"] == "From the videos." and len(calls) == 1
