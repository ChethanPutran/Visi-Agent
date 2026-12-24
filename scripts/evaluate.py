#!/usr/bin/env python3
"""Measure how well questions about a video are answered, using the questions in evaluation/.

    .venv/bin/python scripts/evaluate.py                 # search only: nothing leaves this machine
    .venv/bin/python scripts/evaluate.py --gemini        # also asks Gemini and grades the answers (uses your key)
    .venv/bin/python scripts/evaluate.py MY_SET.json     # your own questions; keep sets about real videos in data/

Search only reports whether the lines holding the answer are among those sent with the question. It cannot tell
whether a question the video does not answer is admitted to be unanswerable; only --gemini checks that.

A set is {"segments": [{"start", "end", "text"}], "questions": [{"question", "answer_at", "expect"}]}.
`answer_at` is [start, end] in seconds, or null if the video does not answer the question. A written answer is
graded as correct if it contains any of the `expect` phrases as whole words. That grading is rough, so read the answers.
"""
import argparse
import asyncio
import json
import re
import sys
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.services.llm_service.app.agent.core.video_agent import VideoAnalyticsAgent  # noqa: E402
from src.services.llm_service.app.gate import OutboundGate  # noqa: E402
from src.shared.config.settings import settings  # noqa: E402
from src.shared.contracts.video_metadata import VideoMetadata, VideoPolicy  # noqa: E402
from src.shared.storage.providers.vector.faiss_provider import FaissVectorProvider  # noqa: E402
from src.shared.storage.repository.catalogue import Catalogue  # noqa: E402
from src.shared.storage.repository.video_repository import VideoRepository  # noqa: E402

SENT_WITH_QUESTION = 5  # how many excerpts VideoSearchTool sends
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
    for rank, found in enumerate(store.similarity_search(question["question"], k=SENT_WITH_QUESTION), 1):
        if found.metadata["start"] < end and found.metadata["end"] > start:
            return rank
    return None


def is_correct(answer: str, question: Dict[str, Any]) -> bool:
    if question["answer_at"] is None:
        return bool(ADMITS_UNKNOWN.search(answer))
    # Whole words, so that "9" is not found in "90"; common endings are allowed
    return any(re.search(rf"(?<!\w){re.escape(phrase)}(s|d|ed|ing)?(?!\w)", answer, re.IGNORECASE)
               for phrase in question["expect"])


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
        store = await index(questions_set, folder, embeddings)
        questions = questions_set["questions"]
        ranks = {q["question"]: rank_of_answer(store, q) for q in questions if q["answer_at"] is not None}
        result: Dict[str, Any] = {
            "name": path.stem, "answerable": len(ranks), "unanswerable": len(questions) - len(ranks),
            "found": sum(rank is not None for rank in ranks.values()),
            "first": sum(rank == 1 for rank in ranks.values()),
            "missed": [question for question, rank in ranks.items() if rank is None],
            "answers": [], "calls": 0}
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
    print(f"  answer among the {SENT_WITH_QUESTION} excerpts sent: {result['found']}/{result['answerable']}")
    print(f"  answer in the first excerpt:     {result['first']}/{result['answerable']}")
    for question in result["missed"]:
        print(f"  missed: {question}")
    if not result["answers"]:
        return
    for answerable, label in ((True, "correct answers"), (False, "admitted it could not tell")):
        graded = [ok for q, _, ok in result["answers"] if (q["answer_at"] is not None) == answerable]
        print(f"  {label}: {sum(graded)}/{len(graded)}")
    for question, answer, ok in result["answers"]:
        print(f"  [{'ok' if ok else 'CHECK'}] {question['question']}\n        {answer}")
    print(f"  model calls: {result['calls']}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sets", nargs="*", type=Path, help="question sets (default: all in evaluation/)")
    parser.add_argument("--gemini", action="store_true", help="send the excerpts and questions to Gemini")
    parser.add_argument("--calls", type=int, default=settings.GEMINI_DAILY_LIMIT,
                        help="most Gemini calls to make in this run (default: %(default)s); "
                             "they are not counted in the app's daily limit")
    arguments = parser.parse_args()

    from src.shared.storage.factories.vector_storage_service import VectorStoreService
    embeddings = VectorStoreService("faiss").provider.embedding_model

    left = arguments.calls if arguments.gemini else 0
    for path in arguments.sets or sorted((ROOT / "evaluation").glob("*.json")):
        if arguments.gemini and left <= 0:
            print(f"\n{path.stem}: skipped, the {arguments.calls} calls are used up")
            continue
        result = asyncio.run(evaluate(path, embeddings, left))
        left -= result["calls"]
        report(result)


if __name__ == "__main__":
    main()
