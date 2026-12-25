#!/usr/bin/env python3
"""Measure how well questions about a video are answered, using the questions in evaluation/.

    .venv/bin/python scripts/evaluate.py                 # search only: nothing leaves this machine
    .venv/bin/python scripts/evaluate.py --speech        # also reads the talks aloud and scores what Whisper hears
    .venv/bin/python scripts/evaluate.py --gemini        # also asks Gemini and grades the answers (uses your key)
    .venv/bin/python scripts/evaluate.py --videos        # search over the videos of make_multi_videos.py, as heard
    .venv/bin/python scripts/evaluate.py MY_SET.json     # your own questions; keep sets about real videos in data/

Search only reports whether the lines holding the answer are among those sent with the question. It cannot tell
whether a question the video does not answer is admitted to be unanswerable; only --gemini checks that.

--speech needs espeak. A computer voice is not a person in a real room, so treat its scores as a rough guide.

A set is {"segments": [{"start", "end", "text"}], "questions": [{"question", "answer_at", "expect"}]}.
`answer_at` is [start, end] in seconds, or null if the video does not answer the question. A written answer is
graded as correct if it contains any of the `expect` phrases as whole words. That grading is rough, so read the answers.
"""
import argparse
import asyncio
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import wave
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.services.llm_service.app.agent.core.video_agent import VideoAnalyticsAgent  # noqa: E402
from src.services.llm_service.app.agent.tools.video_search import VideoSearchTool, search_across  # noqa: E402
from src.services.llm_service.app.gate import OutboundGate  # noqa: E402
from src.shared.config.settings import settings  # noqa: E402
from src.shared.contracts.video_metadata import VideoMetadata, VideoPolicy  # noqa: E402
from src.shared.storage.providers.vector.faiss_provider import FaissVectorProvider  # noqa: E402
from src.shared.storage.repository.catalogue import Catalogue  # noqa: E402
from src.shared.storage.repository.video_repository import VideoRepository  # noqa: E402

PAUSE_SECONDS = 0.4  # silence between spoken lines
WORDS_PER_MINUTE = 150
UNITS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
         "seventeen eighteen nineteen").split()
TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10)))
ADMITS_UNKNOWN = re.compile(
    r"(\bnot\b|n't\b)[^.]{0,40}?\b(mention|say|said|state|specif|provid|contain|includ|discuss|cover|indicat|inform|tell|know)"
    r"|\bno (information|mention|details?)\b|\b(cannot|can't|unable to) (determine|answer|find)\b", re.IGNORECASE)


async def index(questions_set: Dict[str, Any], folder: Path, embeddings: Any) -> Any:
    """Build the search index the way the app does."""
    repo = VideoRepository(None, FaissVectorProvider(embeddings, str(folder / "vectors")), None, None)
    video_id = str(uuid.uuid4())
    await repo.index_transcript(video_id, {"segments": questions_set["segments"]})
    return await repo.get_vector_store(video_id)


def rank_of_answer(store: Any, question: Dict[str, Any]) -> Optional[int]:
    """Position (from 1) of the first excerpt that overlaps the answer, among those the model would be sent."""
    start, end = question["answer_at"]
    for rank, found in enumerate(VideoSearchTool(store).excerpts(question["question"]), 1):
        if found["start"] < end and found["end"] > start:
            return rank
    return None


def is_correct(answer: str, question: Dict[str, Any]) -> bool:
    if question["answer_at"] is None:
        return bool(ADMITS_UNKNOWN.search(answer))
    # Whole words, so that "no" is not found in "not"; common endings are allowed. A number may be followed by
    # its unit ("500g"), but not by more digits: "9" is not found in "90".
    return any(re.search(rf"(?<!\w){re.escape(phrase)}" + (r"(?!\d)" if phrase[-1].isdigit() else r"(s|d|ed|ing)?(?!\w)"),
                         answer, re.IGNORECASE) for phrase in question["expect"])


def search_scores(store: Any, questions: List[Dict[str, Any]]) -> Dict[str, Any]:
    started = time.perf_counter()
    ranks = {q["question"]: rank_of_answer(store, q) for q in questions if q["answer_at"] is not None}
    seconds = time.perf_counter() - started
    sent = [sum(e["lines"] for e in VideoSearchTool(store).excerpts(q["question"]))
            for q in questions if q["answer_at"] is not None]
    return {"lines_sent": sum(sent) / max(len(sent), 1),"answerable": len(ranks), "found": sum(rank is not None for rank in ranks.values()),
            "first": sum(rank == 1 for rank in ranks.values()),
            "missed": [question for question, rank in ranks.items() if rank is None],
            "search_ms": 1000 * seconds / max(len(ranks), 1)}


async def evaluate_across(paths: List[Path], embeddings: Any) -> Dict[str, Any]:
    """Put every question to all the sets at once, as a multi-video question, and see if the right one is picked."""
    sets = {path.stem: json.loads(path.read_text()) for path in paths}
    with tempfile.TemporaryDirectory() as temporary:
        stores = {name: await index(made, Path(temporary) / name, embeddings) for name, made in sets.items()}
        total, found, first, missed = 0, 0, 0, []
        for name, made in sets.items():
            for question in made["questions"]:
                if question["answer_at"] is None:
                    continue
                start, end = question["answer_at"]
                excerpts = search_across(stores, question["question"])
                total += 1
                first += excerpts[0]["video_id"] == name
                if any(e["video_id"] == name and e["start"] < end and e["end"] > start for e in excerpts):
                    found += 1
                else:
                    missed.append(f"{name}: {question['question']}")
    return {"videos": len(sets), "answerable": total, "found": found, "right_video_first": first, "missed": missed}


def report_across(result: Dict[str, Any]) -> None:
    print(f"\nall {result['videos']} sets asked together")
    print(f"  answer among the excerpts sent: {result['found']}/{result['answerable']}")
    print(f"  right video listed first:        {result['right_video_first']}/{result['answerable']}")
    for question in result["missed"]:
        print(f"  missed: {question}")


async def evaluate_videos(folder: Path, embeddings: Any,
                          transcribe: Callable[[str], Dict[str, Any]]) -> Dict[str, Any]:
    """Transcribe the invented videos and see which lines a question across all of them would send."""
    truth = json.loads((folder / "truth.json").read_text())
    said, heard = [], {}
    for name, lines in truth["videos"].items():
        said += words(" ".join(line["text"] for line in lines))
        heard[name] = transcribe(str(folder / f"{name}.mp4"))["segments"]

    kinds: Dict[str, List[int]] = {}  # kind: [questions with every line sent, questions]
    missed = []
    with tempfile.TemporaryDirectory() as temporary:
        stores = {name: await index({"segments": segments}, Path(temporary) / name, embeddings)
                  for name, segments in heard.items()}
        for question in truth["questions"]:
            if not question["needs"]:  # only shown, or not in any video
                continue
            excerpts = search_across(stores, question["question"])
            found = [any(e["video_id"] == need["video"] and e["start"] < need["end"] and e["end"] > need["start"]
                         for e in excerpts) for need in question["needs"]]
            counted = kinds.setdefault(question["kind"], [0, 0])
            counted[0] += all(found)
            counted[1] += 1
            if not all(found):
                missed.append(f"{question['question']} ({sum(found)} of {len(found)} lines)")
    got = words(" ".join(s["text"] for segments in heard.values() for s in segments))
    return {"videos": len(heard), "words": len(said), "wrong": word_errors(said, got), "kinds": kinds, "missed": missed}


def report_videos(result: Dict[str, Any]) -> None:
    print(f"\n{result['videos']} videos, transcribed and asked together")
    print(f"  words wrong: {result['wrong']}/{result['words']} ({result['wrong'] / result['words']:.0%})")
    for kind, (complete, total) in result["kinds"].items():
        print(f"  {kind}: every needed line sent for {complete}/{total}")
    for question in result["missed"]:
        print(f"  missed: {question}")


def words(text: str) -> List[str]:
    """Words for comparing, with numbers as digits: "five hundred" and "500" are the same thing heard."""
    found: List[str] = []
    total: Optional[int] = None
    text = re.sub(r"(?<=\d),(?=\d)", "", text.lower())
    text = re.sub(r"(?<=\d)g\b", " grams", text)  # "500g" is "500 grams"
    text = re.sub(r"\b(\d+00),? and (\d\d?)\b", lambda m: str(int(m[1]) + int(m[2])), text)  # "200 and 50"
    tokens = re.findall(r"[a-z0-9']+", text)
    for position, token in enumerate(tokens):
        value = UNITS.index(token) if token in UNITS else TENS.get(token)
        if value is not None:
            # "twenty six" and "hundred and fifty" are one number; "one two" is two
            if total is not None and not (total % 100 == 0 or (total % 10 == 0 and total % 100 >= 20 and value < 10)):
                found.append(str(total))
                total = None
            total = (total or 0) + value
        elif token in ("hundred", "thousand") and total is not None:
            total = total * 100 if token == "hundred" else total * 1000
        elif token == "and" and total is not None and total >= 100 and tokens[position + 1:] \
                and (tokens[position + 1] in UNITS or tokens[position + 1] in TENS):
            continue
        else:
            if total is not None:
                found.append(str(total))
                total = None
            found.append(token)
    return found + ([str(total)] if total is not None else [])


def word_errors(said: List[str], heard: List[str]) -> int:
    """The fewest words to change, add or remove to turn what was said into what was heard."""
    row = list(range(len(heard) + 1))
    for i, word in enumerate(said, 1):
        previous, row[0] = row[0], i
        for j, other in enumerate(heard, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (word != other))
    return row[-1]


def speak(segments: List[Dict[str, Any]], folder: Path) -> Tuple[Path, List[Tuple[float, float]]]:
    """Read the lines into one audio file. Returns it with the start and end of each line in it."""
    path, line = folder / "speech.wav", folder / "line.wav"
    times: List[Tuple[float, float]] = []
    elapsed = 0.0
    with wave.open(str(path), "wb") as whole:
        for segment in segments:
            subprocess.run(["espeak", "-v", "en", "-s", str(WORDS_PER_MINUTE), "-w", str(line), segment["text"]],
                           check=True)
            with wave.open(str(line), "rb") as spoken:
                if not times:
                    whole.setparams(spoken.getparams())
                rate, size = spoken.getframerate(), spoken.getsampwidth() * spoken.getnchannels()
                sound = spoken.readframes(spoken.getnframes())
            pause = bytes(int(rate * PAUSE_SECONDS) * size)
            whole.writeframes(sound + pause)
            times.append((elapsed, elapsed + len(sound) / size / rate))
            elapsed += (len(sound) + len(pause)) / size / rate
    return path, times


async def evaluate_speech(path: Path, embeddings: Any, transcribe: Callable[[str], Dict[str, Any]],
                          say: Callable = speak) -> Dict[str, Any]:
    """Read the set aloud, transcribe it, and see what survives: the words, the answers and search."""
    questions_set = json.loads(path.read_text())
    lines = questions_set["segments"]
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        audio, times = say(lines, folder)
        started = time.perf_counter()
        heard = transcribe(str(audio))["segments"]
        transcribing = time.perf_counter() - started

        # The answers are now at different times: find the lines that held them, then where those were spoken
        questions, answerable = [], []
        for question in questions_set["questions"]:
            if question["answer_at"] is None:
                continue
            start, end = question["answer_at"]
            held = [i for i, line in enumerate(lines) if line["start"] < end and line["end"] > start]
            moved = {**question, "answer_at": [times[held[0]][0], times[held[-1]][1]]}
            questions.append(moved)
            if is_correct(" ".join(lines[i]["text"] for i in held), question):
                answerable.append(moved)

        lost = []
        for question in answerable:
            start, end = question["answer_at"]
            around = " ".join(s["text"] for s in heard if s["start"] < end and s["end"] > start)
            if not (is_correct(around, question) or is_correct(" ".join(words(around)), question)):
                lost.append(question["question"])

        store = await index({"segments": heard}, folder, embeddings)
        said = words(" ".join(line["text"] for line in lines))
        return {"name": path.stem, "words": len(said),
                "wrong": word_errors(said, words(" ".join(s["text"] for s in heard))),
                "checked": len(answerable), "lost": lost, "audio_seconds": times[-1][1],
                "transcribing_seconds": transcribing, **search_scores(store, questions)}


class Asker:
    """Asks the real agent through the outbound gate, with its own record of calls in a temporary folder."""

    def __init__(self, folder: Path, limit: int, store: Any) -> None:
        catalogue = Catalogue(folder / "catalogue.db")
        self.video_id = str(uuid.uuid4())
        catalogue.save_metadata(VideoMetadata(
            id=self.video_id, filename="evaluation", original_filename="evaluation", file_size=0,
            content_type="video/mp4", format="mp4", upload_time=datetime.now(), storage_path="none"))
        catalogue.set_policy(self.video_id, VideoPolicy.TEXT)
        self.gate = OutboundGate(catalogue, limit)
        self.agent = VideoAnalyticsAgent(settings.LLM_MODEL, callbacks=[self.gate.handler])
        self.agent.load_video(store)

    async def ask(self, question: str) -> str:
        with self.gate.sending(self.video_id, "evaluation question and excerpts"):
            response = await self.agent.chat(question, [{"role": "user", "content": question}])
        if response.get("error"):
            raise RuntimeError(f"Stopped at {question!r}: {response['error']}")
        return response["answer"]


async def evaluate(path: Path, embeddings: Any, calls: int = 0) -> Dict[str, Any]:
    """Score one set. With `calls` above 0, also ask the model, making at most that many calls."""
    questions_set = json.loads(path.read_text())
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        started = time.perf_counter()
        store = await index(questions_set, folder, embeddings)
        indexing = time.perf_counter() - started
        questions = questions_set["questions"]
        scores = search_scores(store, questions)
        result: Dict[str, Any] = {
            "name": path.stem, "unanswerable": len(questions) - scores["answerable"], **scores,
            "index_seconds": indexing, "answers": [], "calls": 0}
        if calls:
            asker = Asker(folder, calls, store)
            try:
                for question in questions:
                    if asker.gate.remaining() == 0:
                        break
                    answer = await asker.ask(question["question"])
                    result["answers"].append((question, answer, is_correct(answer, question)))
            finally:
                result["calls"] = calls - asker.gate.remaining()
    return result


def report(result: Dict[str, Any]) -> None:
    print(f"\n{result['name']}: {result['answerable']} answerable questions, {result['unanswerable']} not")
    print(f"  answer among the excerpts sent: {result['found']}/{result['answerable']}")
    print(f"  transcript lines sent a question: {result['lines_sent']:.1f}")
    print(f"  answer in the first excerpt:     {result['first']}/{result['answerable']}")
    for question in result["missed"]:
        print(f"  missed: {question}")
    print(f"  time: {result['index_seconds']:.1f} s to index, {result['search_ms']:.0f} ms a search")
    if not result["answers"]:
        return
    for answerable, label in ((True, "correct answers"), (False, "admitted it could not tell")):
        graded = [ok for q, _, ok in result["answers"] if (q["answer_at"] is not None) == answerable]
        print(f"  {label}: {sum(graded)}/{len(graded)}")
    for question, answer, ok in result["answers"]:
        print(f"  [{'ok' if ok else 'CHECK'}] {question['question']}\n        {answer}")
    print(f"  model calls: {result['calls']}")


def report_speech(result: Dict[str, Any]) -> None:
    print(f"\n{result['name']}, read aloud and transcribed")
    print(f"  words wrong: {result['wrong']}/{result['words']} ({result['wrong'] / result['words']:.0%})")
    print(f"  answer words heard: {result['checked'] - len(result['lost'])}/{result['checked']}")
    for question in result["lost"]:
        print(f"  misheard: {question}")
    print(f"  answer among the excerpts sent: {result['found']}/{result['answerable']}, "
          f"first: {result['first']}/{result['answerable']}")
    for question in result["missed"]:
        print(f"  missed: {question}")
    print(f"  time: {result['transcribing_seconds']:.0f} s to transcribe {result['audio_seconds']:.0f} s of audio")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sets", nargs="*", type=Path, help="question sets (default: all in evaluation/)")
    parser.add_argument("--speech", action="store_true", help="also score Whisper on the lines read by espeak")
    parser.add_argument("--videos", action="store_true",
                        help="only score search over data/test_videos/multi (see scripts/make_multi_videos.py)")
    parser.add_argument("--gemini", action="store_true", help="send the excerpts and questions to Gemini")
    parser.add_argument("--calls", type=int, default=settings.GEMINI_DAILY_LIMIT,
                        help="most Gemini calls to make in this run (default: %(default)s); "
                             "they are not counted in the app's daily limit")
    arguments = parser.parse_args()
    if arguments.speech and not shutil.which("espeak"):
        parser.error("--speech needs espeak; install it with: sudo apt install espeak")

    from src.shared.storage.factories.vector_storage_service import VectorStoreService
    embeddings = VectorStoreService("faiss").provider.embedding_model

    if arguments.videos:
        folder = ROOT / "data" / "test_videos" / "multi"
        if not (folder / "truth.json").is_file():
            parser.error("there are no videos yet; make them with scripts/make_multi_videos.py")
        from src.services.video_processing.app.processors.audio.transcriber import Transcriber
        report_videos(asyncio.run(evaluate_videos(folder, embeddings, Transcriber().transcribe_audio)))
        return

    left = arguments.calls if arguments.gemini else 0
    paths = arguments.sets or sorted((ROOT / "evaluation").glob("*.json"))
    for path in paths:
        if arguments.gemini and left <= 0:
            print(f"\n{path.stem}: skipped, the {arguments.calls} calls are used up")
            continue
        result = asyncio.run(evaluate(path, embeddings, left))
        left -= result["calls"]
        report(result)
        if arguments.speech:
            from src.services.video_processing.app.processors.audio.transcriber import Transcriber
            report_speech(asyncio.run(evaluate_speech(path, embeddings, Transcriber().transcribe_audio)))
    if len(paths) > 1:
        report_across(asyncio.run(evaluate_across(paths, embeddings)))


if __name__ == "__main__":
    main()
