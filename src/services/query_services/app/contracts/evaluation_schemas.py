from enum import Enum
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field


class EvaluationMode(str, Enum):
    SEARCH = "search"  # local: what would be sent with the question
    ANSWER = "answer"  # the written answer too, which uses the Gemini key
    JUDGE = "judge"  # and the judge model grades that answer: a second call


class Verdict(str, Enum):
    CORRECT = "correct"
    CHECK = "check"  # the expected words are not in the answer: read it


class EvaluationVideo(BaseModel):
    name: str
    video_id: Optional[str] = None
    ready: bool = False
    policy: Optional[str] = None
    words: int = 0
    wrong: Optional[int] = None  # words the transcript got wrong, once processed
    chunks: int = 0  # entries in the search index
    answer_lines: int = 0  # lines of this video that hold an answer
    split_lines: int = 0  # of those, divided between transcript segments
    missing_lines: int = 0  # and not transcribed at all
    frames: int = 0  # scenes with a description
    shown_needed: int = 0  # facts on screen that a question asks for
    shown_found: int = 0  # of those, in the frame descriptions


class EvaluationQuestion(BaseModel):
    id: int
    kind: str
    question: str
    expected: str


class EvaluationRequest(BaseModel):
    question_id: int
    mode: EvaluationMode = EvaluationMode.SEARCH
    # The same for every question of one "Run all", which puts them in the run history
    run_id: Optional[str] = Field(None, max_length=40)


class EvaluationExcerpt(BaseModel):
    video: str
    start: float
    end: float
    text: str


class Measures(BaseModel):
    hit: float
    recall: float
    precision: float
    ndcg: float


class RetrievalMetrics(BaseModel):
    reciprocal_rank: float
    at: Dict[int, Measures]  # by cutoff K


class JudgeScores(BaseModel):
    faithfulness: float = Field(ge=0, le=1)
    answer_relevance: float = Field(ge=0, le=1)
    correctness: float = Field(ge=0, le=1)
    context_relevance: float = Field(ge=0, le=1)
    context_utilization: float = Field(ge=0, le=1)
    completeness: float = Field(ge=0, le=1)
    contradiction: bool
    unsupported: List[str] = []


class EvaluationResult(BaseModel):
    lines_found: int  # of the lines that hold the answer, how many are in the excerpts
    lines_needed: int  # 0 if the answer is only shown, or in no video
    excerpts: List[EvaluationExcerpt]
    answer: Optional[str] = None
    verdict: Optional[Verdict] = None  # None unless Gemini wrote the answer
    seconds: float  # all of it
    search_ms: float
    answer_seconds: Optional[float] = None
    metrics: Optional[RetrievalMetrics] = None  # None if no line holds the answer
    calls: int = 0
    tokens: int = 0  # 0 if the model did not report them
    cost: Optional[float] = None  # dollars; None if a price or the tokens are not known
    judge: Optional[JudgeScores] = None
    judge_error: Optional[str] = None


class EvaluationStart(BaseModel):
    mode: EvaluationMode = EvaluationMode.SEARCH
    resume: bool = False  # finish the last run of this mode, asking only what it did not


class EvaluationProgress(BaseModel):
    """A "Run all" as it stands. It carries on in the backend whether or not a page is watching."""

    run_id: str
    mode: EvaluationMode
    total: int
    running: bool = True
    stopped: bool = False  # asked to stop
    error: Optional[str] = None  # why it ended early
    failed_question: Optional[int] = None
    results: Dict[int, EvaluationResult] = {}  # by question ID, as they arrive


class EvaluationRun(BaseModel):
    """One "Run all", summed up."""

    id: str
    started: str
    mode: EvaluationMode
    answer_model: str = ""  # empty for a search run
    judge_model: str = ""
    reasoning: str = ""  # levels that were set, empty for the models' defaults
    shared_videos: int  # sample videos that were not Private, so could be sent
    videos: int
    asked: int
    total: int
    passed: int
    checked: int  # results that could pass or fail
    correctness: Optional[float] = None
    faithfulness: Optional[float] = None
    hallucination_rate: Optional[float] = None
    recall_at_5: Optional[float] = None
    mrr: Optional[float] = None
    cost: Optional[float] = None  # None if that of any call is not known


class EvaluationRunDetail(BaseModel):
    """One past run with everything it produced."""

    run: EvaluationRun
    results: Dict[int, EvaluationResult]  # by question ID


class EvaluationOverview(BaseModel):
    videos: List[EvaluationVideo]
    questions: List[EvaluationQuestion]
    calls_left: int
    answer_model: str  # provider:model
    judge_model: str
    answer_reasoning: str = ""  # "" for the model's default
    judge_reasoning: str = ""
    # Dollars per million tokens, in and out; None if not known
    answer_price: Optional[Tuple[float, float]] = None
    judge_price: Optional[Tuple[float, float]] = None
    # The saved results that the current models produced, by mode and then question ID
    results: Dict[EvaluationMode, Dict[int, EvaluationResult]] = {}
    history: List[EvaluationRun] = []  # newest first
    # Questions the last run of each mode still has to ask, where it can be continued with the current models
    resumable: Dict[EvaluationMode, int] = {}
