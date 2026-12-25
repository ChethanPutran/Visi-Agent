"""Sources are written by the program from what was sent, and a claim without one is marked."""
import asyncio

from src.services.llm_service.app import cite, llm_service
from src.services.llm_service.app.gate import OutboundGate
from tests.test_services.llm.test_multi_video import BIKE, BREAD, client, repo, sent  # noqa: F401

FOUND = [{"video_id": "a", "start": 45, "end": 50, "text": "We came to review relief work."},
         {"video_id": "b", "start": 72, "end": 80, "text": "(seen) A sign reads Riverside."},
         {"video_id": "a", "start": 9, "end": 19, "text": "(heard) sirens"}]


def test_excerpts_are_numbered_and_say_what_they_are() -> None:
    lines = cite.number(FOUND).split("\n---\n")

    assert lines[0] == "[1] (said) We came to review relief work."
    assert lines[1].startswith("[2] (seen on screen)") and lines[2].startswith("[3] (heard)")


def test_numbers_become_sources_and_the_rest_is_marked() -> None:
    answer = ("Where:\n- Riverside [2]\n- To review relief work [1, 3]\n- Likely a flood [inferred 2]\n"
              "- When is not stated in the video.\n- The mayor came\n- It rained [9]\n- At 3:15 [9]")

    assert cite.label(answer, FOUND).split("\n") == [
        "Where:",
        "- Riverside (seen on screen, 1:12)",
        "- To review relief work (said, 0:45; heard, 0:09)",
        "- Likely a flood (inferred from: seen on screen, 1:12)",
        "- When is not stated in the video.",
        "- The mayor came (no source given)",
        "- It rained (no source given)",  # a number that stands for nothing
        "- At 3:15 (no source given)",
    ]


def test_across_videos_a_source_names_its_video() -> None:
    assert cite.label("- Riverside [2]", FOUND, {"a": "a.mp4", "b": "b.mp4"}) == "- Riverside (b.mp4, seen on screen, 1:12)"


def test_a_cited_question_across_videos_is_one_call_with_numbered_excerpts(repo, sent: list) -> None:  # noqa: F811
    reply = client(repo).post("/multi-video", json={
        "question": "how is bread made", "video_ids": [BREAD, BIKE], "cite_sources": True}).json()

    [prompt] = sent  # not first asked whether the videos are needed
    assert "[1] (said, " in prompt and "End every claim with the number" in prompt
    assert reply["answer"].startswith("Knead it, then bake it. (no source given)")


def test_a_cited_question_about_one_video(repo, sent: list) -> None:  # noqa: F811
    service = llm_service.LLMService(repo, mock=False, gate=OutboundGate(repo.catalogue, 5))

    result = asyncio.run(service.chat("how is bread made", [{"role": "user", "content": "how is bread made"}],
                                      BREAD, cite=True))

    [prompt] = sent
    assert "[1] (said) " in prompt and "End every claim with the number" in prompt
    assert result["answer"] == "Knead it, then bake it. (no source given)"
    assert result["sources"][0]["video_id"] == BREAD


def test_a_cited_question_is_given_single_lines_with_their_own_times(repo, sent: list) -> None:  # noqa: F811
    service = llm_service.LLMService(repo, mock=False, gate=OutboundGate(repo.catalogue, 5))

    asyncio.run(service.chat("how is bread made", [{"role": "user", "content": "how is bread made"}], BREAD, cite=True))

    lines = [line for line in sent[0].split("Question:")[0].splitlines() if line.startswith("[")]
    assert [line.split("] ")[0] for line in lines] == [f"[{n}" for n in range(1, len(lines) + 1)]
    assert len(lines) > 1  # joined excerpts would be one numbered block


def test_saying_that_something_is_missing_needs_no_source() -> None:
    for line in ("- The mayor is not named or mentioned in the video.", "- The video does not say why."):
        assert cite.label(line, FOUND) == line
