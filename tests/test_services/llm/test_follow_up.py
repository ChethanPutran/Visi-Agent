"""A follow-up is searched together with the question it follows from."""
from types import SimpleNamespace

from src.services.llm_service.app.agent.core.video_agent import follow_up_search
from src.services.llm_service.app.agent.tools.video_search import VideoSearchTool

EARLIER = [{"role": "user", "content": "when is the inspector coming"}, {"role": "assistant", "content": "Friday."}]


def test_only_a_question_that_points_back_takes_the_one_before() -> None:
    assert follow_up_search("and who is coming before that?", EARLIER) == (
        "when is the inspector coming and who is coming before that?")
    assert follow_up_search("who ordered the bread", EARLIER) is None
    assert follow_up_search("what did she say", []) is None


def test_the_matches_of_both_searches_are_given_once() -> None:
    def line(number: int) -> SimpleNamespace:
        return SimpleNamespace(metadata={"lines": [(number, number, number + 1, f"line {number}")]})

    class Store:
        def similarity_search(self, query: str, k: int) -> list:
            return [line(9), line(0)] if query == "alone" else [line(0), line(5)]

    found = VideoSearchTool(Store()).excerpts("alone", k=2, also="both")

    assert sorted(e["start"] for e in found) == [0, 5, 9]
