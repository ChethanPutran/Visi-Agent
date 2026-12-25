"""A question about several videos takes enough matches to reach the lines of a second video."""
from types import SimpleNamespace

from src.services.llm_service.app.agent.tools.video_search import search_across


class Store:
    """Matches of one video, each one line, all closer than `first`."""

    def __init__(self, first: float, count: int) -> None:
        self.first, self.count = first, count

    def similarity_search_with_score(self, query: str, k: int) -> list:
        # Numbered two apart, so that no two join into one excerpt
        matches = [SimpleNamespace(metadata={"lines": [(n * 2, n, n + 1, "words")]}) for n in range(self.count)]
        return [(match, self.first + n / 1000) for n, match in enumerate(matches)][:k]


def test_the_second_video_is_reached_past_many_matches_of_the_first() -> None:
    found = search_across({"a": Store(0, 25), "b": Store(1, 25)}, "question")

    assert [sum(e["video_id"] == name for e in found) for name in ("a", "b")] == [25, 5]
