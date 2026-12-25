"""Search looks at neighbouring transcript lines together and joins the matches.

A real FAISS index in a temporary folder, with word-counting embeddings: nothing is downloaded.
"""
import asyncio
from pathlib import Path

from langchain_core.documents import Document

from src.services.llm_service.app.agent.tools.video_search import VideoSearchTool
from src.shared.storage.providers.vector.faiss_provider import FaissVectorProvider
from src.shared.storage.repository.video_repository import VideoRepository
from tests.test_repo.test_evaluation import Words

VIDEO = "52bfd035-d5fb-4b79-b881-cda31d350049"
LINES = ["a dense crumb usually means", "the starter was weak", "thank you", "see you next week",
         "bring an apron", "the door is at the back"]


def transcript(lines: list) -> dict:
    return {"segments": [{"start": i * 5, "end": i * 5 + 5, "text": f" {text} "} for i, text in enumerate(lines)]}


def repository(folder: Path) -> VideoRepository:
    return VideoRepository(None, FaissVectorProvider(Words(), str(folder)), None, None)


def search(folder: Path, lines: list, question: str, k: int = 3) -> list:
    async def run() -> list:
        repo = repository(folder)
        await repo.index_transcript(VIDEO, transcript(lines))
        return VideoSearchTool(await repo.get_vector_store(VIDEO)).excerpts(question, k)

    return asyncio.run(run())


def test_the_next_line_comes_with_a_match(tmp_path: Path) -> None:
    best = search(tmp_path, LINES, "why is my crumb dense", k=1)
    assert best[0]["lines"] == 3 and best[0]["text"].startswith("a dense crumb usually means the starter was weak")


def test_matches_that_share_lines_are_joined_without_repeating(tmp_path: Path) -> None:
    found = search(tmp_path, LINES, "starter was weak thank you")
    text = " ".join(e["text"] for e in found)
    assert all(text.count(line) <= 1 for line in LINES)
    assert sum(e["lines"] for e in found) <= 12
    for first in found:  # joined excerpts neither overlap nor touch
        assert all(first is other or first["end"] < other["start"] or other["end"] < first["start"] for other in found)


def test_best_match_comes_first_wherever_it_is(tmp_path: Path) -> None:
    lines = ["hello", "welcome", "one", "two", "three", "four", "the door is at the back", "goodbye"]
    assert "door" in search(tmp_path, lines, "where is the door at the back")[0]["text"]


def test_a_single_line_video_can_be_searched(tmp_path: Path) -> None:
    assert search(tmp_path, ["only this"], "this") == [{"start": 0, "end": 5, "lines": 1, "text": "only this"}]


def test_an_index_from_an_older_version_is_built_again(tmp_path: Path) -> None:
    async def run() -> tuple:
        repo = repository(tmp_path)
        assert not await repo.vector_store_exists(VIDEO)
        old = [Document(page_content="hello", metadata={"type": "transcript", "start": 0, "end": 5})]
        await repo.vector_store.create_vector_from_documents(old, VIDEO)
        before = await repository(tmp_path).vector_store_exists(VIDEO)
        await repo.index_transcript(VIDEO, transcript(LINES))
        return before, await repository(tmp_path).vector_store_exists(VIDEO)

    assert asyncio.run(run()) == (False, True)


def test_the_lines_around_a_match_are_sent_with_it(tmp_path: Path) -> None:
    lines = ["hello", "where do the beans come from", "good question", "mostly colombia", "goodbye"]
    best = search(tmp_path, lines, "where do the beans come from good question", k=1)
    # the matched chunk is lines 2 and 3; the one before and the one after come too
    assert best == [{"start": 0, "end": 20, "lines": 4,
                     "text": "hello where do the beans come from good question mostly colombia"}]
