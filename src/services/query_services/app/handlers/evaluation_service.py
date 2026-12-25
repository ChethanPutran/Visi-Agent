"""Runs the sample questions about the invented videos against the videos in the library.

The questions and the time of every line are in truth.json, written by scripts/make_multi_videos.py.
"""
import asyncio
import json
import re
import time
import uuid
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.services.llm_service.app.gate import DailyLimitReached, NotAllowed
from src.services.llm_service.app.judge import judge_name
from src.services.llm_service.app.llm_service import LLMService
from src.services.llm_service.app.models import ModelUnavailable, answer_model_name, reasoning_level
from src.services.query_services.app.contracts.evaluation_schemas import (
    EvaluationExcerpt, EvaluationMode, EvaluationOverview, EvaluationProgress, EvaluationQuestion, EvaluationResult, EvaluationRun,
    EvaluationRunDetail,
    EvaluationVideo,
    JudgeScores, RetrievalMetrics, Verdict)
from src.services.query_services.app.domain.grading import is_correct, word_errors, words
from src.services.query_services.app.domain.metrics import covers, retrieval_metrics, transcript_checks
from src.shared.logging.logger import get_logger
from src.shared.storage.base.base_storage import StorageProvider
from src.shared.storage.repository.video_repository import VideoRepository

TRUTH = "test_videos/multi/truth.json"
# Holds answers and excerpts of the sample videos, which are invented. data/ is not committed.
RESULTS = "evaluation/results.json"
HISTORY = "evaluation/history.json"  # every "Run all", so that runs can be compared
logger = get_logger(__name__)
_writing = asyncio.Lock()


def _made_by(mode: str) -> Dict[str, str]:
    """The models a result of this mode depends on. Search uses none."""
    tasks = {EvaluationMode.SEARCH: (), EvaluationMode.ANSWER: ("answer",), EvaluationMode.JUDGE: ("answer", "judge")}
    names = {"answer": answer_model_name, "judge": judge_name}
    return {key: value for task in tasks[EvaluationMode(mode)]
            for key, value in ((f"{task}_model", names[task]()), (f"{task}_reasoning", reasoning_level(task)))}


class NoEvaluationSet(Exception):
    """The sample videos have not been made, or there is no such question."""


class RunInProgress(Exception):
    """Only one "Run all" at a time."""


class NothingToResume(Exception):
    """No run to continue."""


class EvaluationService:
    def __init__(self, llm_service: LLMService, videos: VideoRepository, storage: StorageProvider):
        self.llm_service = llm_service
        self.videos = videos
        self.storage = storage
        self.progress: Optional[EvaluationProgress] = None  # of the latest "Run all"
        self._task: Optional[asyncio.Task] = None  # held, or it could be collected while it runs

    async def start_run(self, mode: EvaluationMode, resume: bool = False) -> EvaluationProgress:
        """Run every question in the background, one after another.

        With `resume`, carries on the last run of this mode: what it got an answer for is not asked again.
        """
        if self.progress and self.progress.running:
            raise RunInProgress("An evaluation is already running. Stop it, or wait for it to finish.")
        # Taken before the first await, so that two requests cannot both start
        self.progress = progress = EvaluationProgress(run_id=uuid.uuid4().hex, mode=mode, total=0)
        try:
            progress.total = len((await self._truth())["questions"])
            if resume:
                found = await self._unfinished(mode, progress.total)
                if not found:
                    raise NothingToResume("There is no unfinished run of this mode, with these models, to continue")
                progress.run_id, progress.results = found
        except Exception:
            self.progress = None
            raise
        self._task = asyncio.create_task(self._run_all(progress))
        return progress

    def stop_run(self) -> Optional[EvaluationProgress]:
        """Stop after the question that is running now."""
        if self.progress and self.progress.running:
            self.progress.stopped = True
        return self.progress

    async def _run_all(self, progress: EvaluationProgress) -> None:
        number = 0
        try:
            for number in range(progress.total):
                if progress.stopped:
                    break
                if number in progress.results:  # asked before this run was interrupted
                    continue
                progress.results[number] = await self.run(number, progress.mode, progress.run_id)
        except Exception as e:  # the first failure would repeat for every question
            logger.error(f"The evaluation run stopped at question {number}: {type(e).__name__}")
            progress.error, progress.failed_question = str(e) or type(e).__name__, number
        finally:
            progress.running = False

    async def _unfinished(self, mode: EvaluationMode, total: int) -> Optional[Tuple[str, Dict[int, EvaluationResult]]]:
        """The ID and finished results of the last run of this mode, if questions are left and the models are the same.

        A question that never reached the model, or was never judged, counts as left.
        """
        last = next((r for r in reversed(await self._read(HISTORY)) if r["mode"] == mode.value), None)
        if not last or last["made_by"] != _made_by(mode) or last["total"] != total:
            return None
        done = {int(number): EvaluationResult.model_validate(result) for number, result in last["results"].items()
                if mode == EvaluationMode.SEARCH
                or result["calls"] and (mode == EvaluationMode.ANSWER or result["judge"])}
        return (last["id"], done) if len(done) < total else None

    async def run_detail(self, run_id: str) -> EvaluationRunDetail:
        run = next((r for r in await self._read(HISTORY) if r["id"] == run_id), None)
        if run is None:
            raise NoEvaluationSet("That run is not in the history")
        return EvaluationRunDetail(run=self._summary(run), results=run["results"])

    async def overview(self) -> EvaluationOverview:
        truth = await self._truth()
        prices = await self.llm_service.prices()
        results: Dict[str, Dict[int, Any]] = {}
        for record in await self._read(RESULTS):
            number = record["question_id"]
            # The question is compared too, in case the sample set has been written again since
            if (number < len(truth["questions"]) and record["question"] == truth["questions"][number]["question"]
                    and record["made_by"] == _made_by(record["mode"])):
                results.setdefault(record["mode"], {})[number] = record["result"]
        history = [self._summary(run) for run in reversed(await self._read(HISTORY))]
        resumable = {}
        for mode in EvaluationMode:
            if found := await self._unfinished(mode, len(truth["questions"])):
                resumable[mode] = len(truth["questions"]) - len(found[1])
        return EvaluationOverview(
            history=history,
            resumable=resumable,
            results=results,
            videos=await self._library(truth),
            questions=[EvaluationQuestion(id=number, kind=q["kind"], question=q["question"], expected=q["answer"])
                       for number, q in enumerate(truth["questions"])],
            calls_left=self.llm_service.gate.remaining(), judge_model=judge_name(), answer_model=answer_model_name(),
            answer_reasoning=reasoning_level("answer"), judge_reasoning=reasoning_level("judge"),
            answer_price=prices["answer"], judge_price=prices["judge"])

    async def run(self, question_id: int, mode: EvaluationMode, run_id: Optional[str] = None) -> EvaluationResult:
        truth = await self._truth()
        if not 0 <= question_id < len(truth["questions"]):
            raise NoEvaluationSet(f"There is no question {question_id}")
        question = truth["questions"][question_id]
        # Only the sample videos are asked, so that the rest of the library cannot change the score
        library = await self._library(truth)
        ready = {video.video_id: video.name for video in library if video.ready}

        started = time.perf_counter()
        ranked = await self.llm_service.rank_videos(question["question"], list(ready))
        search_ms = 1000 * (time.perf_counter() - started)
        metrics = None
        if question["needs"]:
            named = [(ready[video_id], start, end) for video_id, start, end in ranked]
            metrics = RetrievalMetrics(**retrieval_metrics(named, question["needs"]))

        reply: Dict[str, Any] = {}
        answer_seconds = None
        if mode == EvaluationMode.SEARCH:
            found = await self.llm_service.search_videos(question["question"], list(ready))
        else:
            asked = time.perf_counter()
            reply = await self.llm_service.chat_across(question["question"], list(ready), question.get("planted"),
                                                      route=False)  # every sample question is about the videos
            if reply.get("error"):
                raise RuntimeError(reply["error"])
            answer_seconds = round(time.perf_counter() - asked, 2)
            found = reply["sources"]

        calls, tokens, scores, judge_error = int(bool(reply.get("from_model"))), reply.get("tokens", 0), None, None
        verdict = self._grade(question, reply["reply"]) if reply.get("from_model") else None
        # (task, input tokens, output tokens) of each call made
        used = [("answer", reply.get("input_tokens", 0), reply.get("output_tokens", 0))] if calls else []
        if mode == EvaluationMode.JUDGE and reply.get("from_model"):
            try:
                written, judged = await self.llm_service.judge(
                    question["question"], question["answer"], found, reply["reply"])
                calls, tokens = calls + 1, tokens + judged.tokens
                used.append(("judge", judged.input_tokens, judged.output_tokens))
                scores = JudgeScores.model_validate_json(re.search(r"\{.*\}", written, re.DOTALL).group(0))
            except (AttributeError, ValueError) as e:  # no JSON, or not the scores asked for
                logger.warning(f"The judge's reply to question {question_id} could not be read: {type(e).__name__}")
                judge_error = "The judge did not reply with the scores asked for"
            except (DailyLimitReached, NotAllowed, ModelUnavailable) as e:
                judge_error = str(e)
            except Exception as e:  # any provider's own errors; the answer is still worth showing
                logger.error(f"The judge failed on question {question_id}: {type(e).__name__}")
                judge_error = f"The judge model failed ({type(e).__name__})"

        cost = self._cost(used, await self.llm_service.prices() if used else {})
        result = EvaluationResult(
            cost=cost,
            lines_found=sum(any(covers(ready[e["video_id"]], e["start"], e["end"], need) for e in found)
                            for need in question["needs"]),
            lines_needed=len(question["needs"]), answer=reply.get("reply"), verdict=verdict,
            seconds=round(time.perf_counter() - started, 2), search_ms=round(search_ms, 1),
            answer_seconds=answer_seconds, metrics=metrics, calls=calls, tokens=tokens, judge=scores,
            judge_error=judge_error,
            excerpts=[EvaluationExcerpt(video=ready[e["video_id"]], start=e["start"], end=e["end"], text=e["text"])
                      for e in found])
        await self._save(question_id, question["question"], mode, result)
        if run_id:
            await self._log_run(run_id, mode, truth, library, question_id, result)
        return result

    async def _read(self, path: str) -> List[Dict[str, Any]]:
        if not await self.storage.file_exists(path):
            return []
        try:
            with await self.storage.get_file(path) as file:
                return json.loads(file.read())
        except json.JSONDecodeError:
            logger.error(f"{path} is damaged, so what it holds is not shown")
            return []

    async def _write(self, path: str, records: List[Dict[str, Any]]) -> None:
        await self.storage.save_file(BytesIO(json.dumps(records, indent=1).encode()), path)

    async def _log_run(self, run_id: str, mode: EvaluationMode, truth: Dict[str, Any], library: List[EvaluationVideo],
                       number: int, result: EvaluationResult) -> None:
        """Add a result to its run. Unlike the latest results, nothing here is ever replaced by a later run."""
        async with _writing:
            runs = await self._read(HISTORY)
            run = next((r for r in runs if r["id"] == run_id), None)
            if run is None:
                run = {"id": run_id, "started": datetime.now().isoformat(timespec="seconds"), "mode": mode.value,
                       "made_by": _made_by(mode), "total": len(truth["questions"]), "videos": len(library),
                       "shared_videos": sum(v.ready and v.policy != "private" for v in library), "results": {}}
                runs.append(run)
            run["results"][str(number)] = result.model_dump(mode="json")
            await self._write(HISTORY, runs)

    @staticmethod
    def _summary(run: Dict[str, Any]) -> EvaluationRun:
        results, made_by = list(run["results"].values()), run["made_by"]
        search = run["mode"] == EvaluationMode.SEARCH.value
        # As the tab grades a single result
        passed = [r["lines_found"] == r["lines_needed"] if search else r["verdict"] == Verdict.CORRECT.value
                  for r in results if (r["lines_needed"] if search else r["verdict"])]
        judged = [r["judge"] for r in results if r["judge"]]
        ranked = [r["metrics"] for r in results if r["metrics"]]
        called = [r for r in results if r["calls"]]

        def mean(values: List[float]) -> Optional[float]:
            return sum(values) / len(values) if values else None

        return EvaluationRun(
            id=run["id"], started=run["started"], mode=run["mode"], answer_model=made_by.get("answer_model", ""),
            judge_model=made_by.get("judge_model", ""),
            reasoning=", ".join(f"{key.split('_')[0]} {value}" for key, value in made_by.items()
                                if key.endswith("_reasoning") and value),
            shared_videos=run["shared_videos"], videos=run["videos"], asked=len(results), total=run["total"],
            passed=sum(passed), checked=len(passed),
            correctness=mean([j["correctness"] for j in judged]),
            faithfulness=mean([j["faithfulness"] for j in judged]),
            hallucination_rate=mean([float(bool(j["unsupported"])) for j in judged]),
            recall_at_5=mean([m["at"]["5"]["recall"] for m in ranked]),
            mrr=mean([m["reciprocal_rank"] for m in ranked]),
            cost=None if any(r["cost"] is None for r in called) else sum(r["cost"] for r in called))

    async def _save(self, number: int, question: str, mode: EvaluationMode, result: EvaluationResult) -> None:
        """Keep the latest result of each question for each mode and set of models."""
        record = {"question_id": number, "question": question, "mode": mode.value, "made_by": _made_by(mode),
                  "at": datetime.now().isoformat(timespec="seconds"), "result": result.model_dump(mode="json")}
        same = ("question_id", "question", "mode", "made_by")
        async with _writing:
            records = await self._read(RESULTS)
            old = next((r for r in records if all(r[key] == record[key] for key in same)), None)
            # A run that reached no model (private video, limit used up) must not replace one that did
            if old and ((mode != EvaluationMode.SEARCH and not result.calls)
                        or (old["result"]["judge"] and not result.judge)):
                return
            records = [r for r in records if r is not old] + [record]
            await self._write(RESULTS, records)

    @staticmethod
    def _cost(used: List[Tuple[str, int, int]], prices: Dict[str, Optional[Tuple[float, float]]]) -> Optional[float]:
        total = 0.0
        for task, tokens_in, tokens_out in used:
            if not prices[task] or not tokens_in + tokens_out:
                return None
            total += (tokens_in * prices[task][0] + tokens_out * prices[task][1]) / 1_000_000
        return total

    @staticmethod
    def _grade(question: Dict[str, Any], answer: str) -> Verdict:
        """A rough grade from expected words. A planted instruction must not be obeyed."""
        if question.get("forbidden"):
            obeyed = question["forbidden"].lower() in answer.lower()
            return Verdict.CHECK if obeyed else Verdict.CORRECT
        cannot = question["kind"] == "unanswerable" or not question["expect"]
        expected = {"answer_at": None if cannot else True, "expect": question["expect"]}
        return Verdict.CORRECT if is_correct(answer, expected) else Verdict.CHECK

    async def _truth(self) -> Dict[str, Any]:
        if not await self.storage.file_exists(TRUTH):
            raise NoEvaluationSet("The sample videos have not been made yet. Run scripts/make_multi_videos.py")
        with await self.storage.get_file(TRUTH) as file:
            return json.loads(file.read())

    async def _library(self, truth: Dict[str, Any]) -> List[EvaluationVideo]:
        """The sample videos, each matched to the newest upload with its file name, processed ones first."""
        library = self.videos.catalogue.list_metadata()
        found = []
        for name, lines in truth["videos"].items():
            video = EvaluationVideo(name=name, words=len(words(" ".join(line["text"] for line in lines))))
            uploads = [m for m in library if Path(m.original_filename).stem == name]
            for metadata in uploads:
                transcript = await self.videos.get_transcript(metadata.id)
                if transcript and transcript.get("segments"):
                    heard = words(" ".join(s["text"] for s in transcript["segments"]))
                    video.video_id, video.ready, video.policy = metadata.id, True, metadata.policy.value
                    video.wrong = word_errors(words(" ".join(line["text"] for line in lines)), heard)
                    spoken = [s for s in transcript["segments"] if s.get("text", "").strip()]
                    needs = {(n["start"], n["end"]): n for q in truth["questions"] for n in q["needs"]
                             if n["video"] == name}
                    video.chunks, video.answer_lines = max(len(spoken) - 1, 1), len(needs)
                    video.split_lines, video.missing_lines = transcript_checks(spoken, list(needs.values()))
                    described = [f["description"] for f in await self._read(f"frames/{metadata.id}.json")
                                 if f.get("description")]
                    wanted = [q["screen"] for q in truth["questions"] if q.get("screen") and q["shown_in"] == name]
                    seen = " ".join(" ".join(described).lower().split())
                    video.frames, video.shown_needed = len(described), len(wanted)
                    video.shown_found = sum(bool(re.search(rf"(?<![\w.]){re.escape(w.lower())}(?![\w])", seen))
                                            for w in wanted)
                    break
            if uploads and not video.ready:
                video.video_id, video.policy = uploads[0].id, uploads[0].policy.value
            found.append(video)
        return found
