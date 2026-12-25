"""The evaluation sets are well formed and scripts/evaluate.py scores them correctly.

Uses word-counting embeddings and a stand-in model: nothing is downloaded and Gemini is not called.
"""
import asyncio
import importlib.util
import json
import re
import zlib
from pathlib import Path

import pytest
from langchain_core.embeddings import Embeddings
from langchain_core.language_models import FakeListChatModel

from src.services.llm_service.app.agent.core.video_agent import VideoAnalyticsAgent

ROOT = Path(__file__).resolve().parents[2]
SETS = sorted((ROOT / "evaluation").glob("*.json"))

spec = importlib.util.spec_from_file_location("evaluate", ROOT / "scripts" / "evaluate.py")
evaluate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluate)


class Words(Embeddings):
    """Texts sharing words are close."""

    def embed_query(self, text: str) -> list:
        vector = [0.0] * 512
        for word in re.findall(r"\w+", text.lower()):
            vector[zlib.crc32(word.encode()) % 512] += 1.0
        length = sum(value * value for value in vector) ** 0.5 or 1.0
        return [value / length for value in vector]

    def embed_documents(self, texts: list) -> list:
        return [self.embed_query(text) for text in texts]


class Model(FakeListChatModel):
    def bind_tools(self, tools: list, **_: object) -> "Model":
        return self


def small_set(folder: Path) -> Path:
    lines = ["the roof is leaking", "nobody noticed until january", "apples are red", "bananas are yellow", "pears are green",
             "plums are purple", "limes are sour", "figs are sweet"]
    path = folder / "small.json"
    path.write_text(json.dumps({
        "segments": [{"start": i * 5, "end": i * 5 + 5, "text": text} for i, text in enumerate(lines)],
        "questions": [
            {"question": "is the roof leaking", "answer_at": [0, 5], "expect": ["yes"]},
            # Shares words with every line but the one holding the answer
            {"question": "are apples bananas pears plums limes figs", "answer_at": [0, 5], "expect": ["no"]},
            {"question": "what does it cost", "answer_at": None, "expect": []},
        ]}))
    return path


@pytest.mark.parametrize("path", SETS, ids=lambda path: path.stem)
def test_sets_are_well_formed(path: Path) -> None:
    made = json.loads(path.read_text())
    segments, questions = made["segments"], made["questions"]
    # With no more lines than are sent, search could not miss
    assert len(segments) > 20
    assert all(s["start"] < s["end"] and s["text"].strip() for s in segments)
    assert any(q["answer_at"] is None for q in questions)
    assert len({q["question"] for q in questions}) == len(questions)
    for q in questions:
        if q["answer_at"] is not None:
            start, end = q["answer_at"]
            assert 0 <= start < end <= segments[-1]["end"]
            said = " ".join(s["text"] for s in segments if s["start"] < end and s["end"] > start)
            assert q["expect"], q["question"]
            assert said


def test_there_are_sets() -> None:
    assert len(SETS) >= 2


def test_search_is_scored_without_a_model(tmp_path: Path) -> None:
    result = asyncio.run(evaluate.evaluate(small_set(tmp_path), Words()))
    assert (result["found"], result["first"], result["answerable"], result["unanswerable"]) == (1, 1, 2, 1)
    assert result["missed"] == ["are apples bananas pears plums limes figs"]
    assert result["answers"] == [] and result["calls"] == 0


def test_answers_are_graded_and_calls_capped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    replies = ["Yes, it is leaking.", "It does not say.", "It doesn't tell us the price."]

    def stand_in(agent: VideoAnalyticsAgent, model: object, callbacks: list | None = None) -> None:
        agent.llm = Model(responses=replies, callbacks=callbacks)

    monkeypatch.setattr(VideoAnalyticsAgent, "_init_llm", stand_in)
    result = asyncio.run(evaluate.evaluate(small_set(tmp_path), Words(), calls=10))
    assert [ok for _, _, ok in result["answers"]] == [True, False, True]
    assert result["calls"] == 3

    capped = asyncio.run(evaluate.evaluate(small_set(tmp_path), Words(), calls=2))
    assert len(capped["answers"]) == 2 and capped["calls"] == 2


@pytest.mark.parametrize("answer", [
    "The video does not mention the price.", "The excerpts don't say.", "It doesn't tell us that.",
    "There is no information about the cost.", "I cannot determine that from the excerpts."])
def test_admitting_ignorance_is_recognised(answer: str) -> None:
    assert evaluate.is_correct(answer, {"answer_at": None})


def test_a_made_up_answer_is_not_an_admission() -> None:
    assert not evaluate.is_correct("A bag costs two pounds.", {"answer_at": None})
    assert not evaluate.is_correct("Twelve", {"answer_at": [0, 5], "expect": ["two"]})

@pytest.mark.parametrize("answer, correct", [
    ("On the 9th of April.", True), ("It doubled in size.", True), ("In 90 days.", False), ("Not yet.", False)])
def test_expected_words_must_be_whole(answer: str, correct: bool) -> None:
    assert evaluate.is_correct(answer, {"answer_at": [0, 5], "expect": ["9th", "double", "9", "no"]}) is correct


def test_numbers_written_either_way_are_the_same_words() -> None:
    assert evaluate.words("Five hundred grams at twenty six degrees") == evaluate.words("500 grams at 26 degrees")
    assert evaluate.words("two hundred and fifty, then eighteen thousand") == ["250", "then", "18000"]
    assert evaluate.words("18,000 and one two") == ["18000", "and", "1", "2"]
    # As Whisper writes them
    assert evaluate.words("500g at 200, and 50") == evaluate.words("five hundred grams at two hundred and fifty")
    assert evaluate.is_correct("Add 500g of flour.", {"answer_at": [0, 5], "expect": ["500"]})


def test_word_errors_count_changed_added_and_missing_words() -> None:
    said = ["the", "roof", "is", "leaking"]
    assert evaluate.word_errors(said, said) == 0
    assert evaluate.word_errors(said, ["the", "roof", "is", "leading"]) == 1
    assert evaluate.word_errors(said, ["roof", "is", "leaking", "badly"]) == 2


def test_speech_is_scored_against_what_was_said(tmp_path: Path) -> None:
    """The stand-in voice gives each line 2 seconds; the stand-in Whisper mishears one word."""
    path = small_set(tmp_path)
    lines = [line["text"] for line in json.loads(path.read_text())["segments"]]
    made = json.loads(path.read_text())
    made["questions"][0]["expect"] = ["roof"]
    made["questions"][1]["expect"] = ["leaking"]
    path.write_text(json.dumps(made))

    def say(segments: list, folder: Path) -> tuple:
        return folder / "speech.wav", [(i * 2.0, i * 2.0 + 1.5) for i in range(len(segments))]

    def transcribe(audio: str) -> dict:
        return {"segments": [{"start": i * 2.0, "end": i * 2.0 + 1.5, "text": text.replace("leaking", "leading")}
                             for i, text in enumerate(lines)]}

    result = asyncio.run(evaluate.evaluate_speech(path, Words(), transcribe, say))
    assert (result["wrong"], result["words"]) == (1, 26)
    assert result["checked"] == 2 and result["lost"] == ["are apples bananas pears plums limes figs"]
    assert (result["found"], result["answerable"]) == (1, 2)


def test_videos_are_scored_by_the_lines_a_question_needs(tmp_path: Path) -> None:
    said = {"a": "the valve arrives monday", "b": "the fan is broken"}
    line = {name: {"video": name, "start": 0, "end": 3, "text": text} for name, text in said.items()}
    (tmp_path / "truth.json").write_text(json.dumps({
        "videos": {name: [made] for name, made in line.items()},
        "questions": [{"kind": "across", "question": "valve and fan", "needs": [line["a"], line["b"]]},
                      {"kind": "visual", "question": "what colour is the van", "needs": []}]}))

    def transcribe(path: str) -> dict:
        name = Path(path).stem
        return {"segments": [{"start": 0, "end": 3, "text": said[name].replace("monday", "sunday")}]}

    result = asyncio.run(evaluate.evaluate_videos(tmp_path, Words(), transcribe))
    assert result["kinds"] == {"across": [1, 1]} and result["missed"] == []
    assert (result["wrong"], result["words"]) == (1, 8)


@pytest.mark.parametrize("path", sorted((ROOT / "evaluation" / "multi").glob("*.json")), ids=lambda path: path.stem)
def test_video_stories_are_consistent(path: Path) -> None:
    """Every line a question needs exists, so the made videos can be scored."""
    story = json.loads(path.read_text())
    tags = [f"{video['name']}:{line['tag']}" for video in story["videos"] for line in video["lines"] if "tag" in line]
    assert len(tags) == len(set(tags))
    for question in story["questions"]:
        assert set(question["needs"]) <= set(tags), question["question"]
        if question["kind"] == "across":
            assert len({need.split(":")[0] for need in question["needs"]}) > 1, question["question"]
