"""What differs between a video and the version it replaced is found, shown and sent with questions about it."""
import asyncio
from pathlib import Path

import pytest

from src.services.llm_service.app import llm_service
from src.services.llm_service.app.gate import OutboundGate
from src.services.video_processing.app.processors.versions import as_text, picture_changes, speech_changes
from src.shared.contracts.chunks import Chunk, Track
from tests.test_services.llm.test_multi_video import BREAD, Repo, repo, sent  # noqa: F401  (fixtures)


def said(*lines: str) -> dict:
    return {"segments": [{"start": n * 5, "end": n * 5 + 5, "text": text} for n, text in enumerate(lines)]}


def test_changed_words_are_found_whatever_the_punctuation() -> None:
    before = said("Welcome to the show.", "We save you 40% on costs.", "Goodbye.")
    after = said("welcome to the show", "We save you 58% on costs.", "Goodbye.", "Call us today.")

    changes = speech_changes(before, after)

    assert [(c["type"], c["start"], c["end"]) for c in changes] == [("modified", 5, 10), ("added", 15, 20)]
    assert (changes[0]["before"], changes[0]["after"]) == ("We save you 40% on costs.", "We save you 58% on costs.")
    assert speech_changes(before, before) == []
    assert "40%" in as_text(changes, 1) and "no change" in as_text([], 1)


def test_a_different_picture_is_reported_with_its_stretch() -> None:
    def pictures(*prints: str) -> list:
        return [Chunk(track=Track.PICTURE, position=n, start=n * 10, end=n * 10 + 10, fingerprint=p)
                for n, p in enumerate(prints)]

    changes = picture_changes(pictures("0000", "ffff", "0f0f"), pictures("0000", "3333", "0f0f"),
                              [{"start": 10, "end": 20, "description": "a red door"}],
                              [{"start": 10, "end": 20, "description": "a blue door"}])

    assert changes == [{"track": "picture", "type": "modified", "start": 10, "end": 20,
                        "before": "a red door", "after": "a blue door"}]


def test_a_question_about_changes_is_sent_the_record(repo: Repo, sent: list, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
                                                     tmp_path: Path) -> None:
    async def changes(video_id: str) -> dict:
        return {"since_version": 1, "changes": speech_changes(said("forty percent"), said("fifty percent"))}

    monkeypatch.setattr(repo, "get_changes", changes, raising=False)
    monkeypatch.setattr(llm_service.LLMService, "_instance", None)
    llm = llm_service.LLMService(repo, mock=False, gate=OutboundGate(repo.catalogue, 9))

    async def ask(question: str) -> str:
        sent.clear()
        await llm.chat(question, [{"role": "user", "content": question}], BREAD)
        return str(sent)

    assert "Changes since version 1" in asyncio.run(ask("what changed in the new version?"))
    assert "Changes since version" not in asyncio.run(ask("how long does the bread bake"))


@pytest.mark.parametrize("question", ["What was removed?", "Has anything been cut?", "what got added"])
def test_asking_what_was_added_or_removed_asks_about_changes(question: str) -> None:
    assert llm_service.ABOUT_CHANGES.search(question)


def test_a_question_that_only_mentions_cutting_does_not() -> None:
    assert not llm_service.ABOUT_CHANGES.search("How do you cut the dough?")


def test_cut_footage_is_reported_beside_a_change_elsewhere() -> None:
    def pictures(*prints: str) -> list:
        return [Chunk(track=Track.PICTURE, position=n, start=n * 10, end=n * 10 + 10, fingerprint=p)
                for n, p in enumerate(prints)]

    changes = picture_changes(pictures("0000", "ffff", "0f0f", "f0f0", "00ff"),
                              pictures("0000", "3333", "0f0f", "00ff"), [], [])

    assert [(c["type"], c["start"], c["end"]) for c in changes] == [("modified", 10, 20), ("removed", 30, 40)]
