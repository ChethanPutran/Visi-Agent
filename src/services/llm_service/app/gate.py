"""The one way out: nothing is sent to a model unless the video's policy and the daily limit allow it.

The check sits on the model itself (`handler`), because one question can make several model calls.
A call made outside `sending()` is refused.
"""
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple, Union

from langchain_core.callbacks import BaseCallbackHandler

from src.shared.contracts.model_call import ModelCall
from src.shared.contracts.video_metadata import VideoPolicy
from src.shared.logging.logger import get_logger
from src.shared.storage.repository.catalogue import Catalogue

logger = get_logger(__name__)

# (video IDs, what kind of data) for the request being made
_sending: ContextVar[Optional[Tuple[Tuple[str, ...], str, bool]]] = ContextVar("sending", default=None)
_usage: ContextVar[Optional["Usage"]] = ContextVar("usage", default=None)
_calls: ContextVar[Optional[List[ModelCall]]] = ContextVar("calls", default=None)


class Usage:
    """Tokens used by the model calls of one request, as the model reports them."""

    tokens = input_tokens = output_tokens = 0


class NotAllowed(Exception):
    """Nothing may be sent for this video, or the call did not go through the gate."""


class DailyLimitReached(Exception):
    """No more model calls today."""


class OutboundGate:
    def __init__(self, catalogue: Catalogue, daily_limit: int):
        self.catalogue = catalogue
        self.daily_limit = daily_limit
        self.handler = _GateHandler(self)
        self.temporary: Dict[str, VideoPolicy] = {}  # live sessions, which are not in the catalogue

    def _policy(self, video_id: str) -> Optional[VideoPolicy]:
        if video_id in self.temporary:
            return self.temporary[video_id]
        metadata = self.catalogue.get_metadata(video_id)
        return metadata.policy if metadata else None

    def allows(self, video_id: str) -> bool:
        return self._policy(video_id) not in (None, VideoPolicy.PRIVATE)

    def allows_frames(self, video_id: str) -> bool:
        return self._policy(video_id) == VideoPolicy.FULL

    def remaining(self) -> int:
        return max(self.daily_limit - self.catalogue.calls_today(), 0)

    @contextmanager
    def recording(self, calls: List[ModelCall]) -> Iterator[None]:
        """Each model call made inside is added to `calls`, including one that is refused."""
        token = _calls.set(calls)
        try:
            yield
        finally:
            _calls.reset(token)

    @contextmanager
    def sending(self, video_ids: Union[str, Sequence[str]], what: str, full: bool = False) -> Iterator[Usage]:
        """Model calls made inside are for these videos, and send this kind of data.

        `full` marks frames or sound, which only a video set to Full may send.
        """
        ids = (video_ids,) if isinstance(video_ids, str) else tuple(video_ids)
        token = _sending.set((ids, what, full))
        used = Usage()
        usage_token = _usage.set(used)
        try:
            yield used
        finally:
            _usage.reset(usage_token)
            _sending.reset(token)

    def record_call(self) -> None:
        """Count one model call, or raise to stop it before anything is sent."""
        context = _sending.get()
        if context is None:
            raise NotAllowed("A model call was made without a policy check")
        video_ids, what, full = context
        if not video_ids:
            raise NotAllowed("A model call was made for no video")
        for video_id in video_ids:
            if not self.allows(video_id):
                raise NotAllowed(f"Video {video_id} is private")
            if full and not self.allows_frames(video_id):
                raise NotAllowed(f"Video {video_id} is not set to Full")
        if not self.catalogue.record_call(video_ids, what, self.daily_limit):
            raise DailyLimitReached(f"Daily limit of {self.daily_limit} model calls reached")
        logger.info(f"Sending {what} of video {', '.join(video_ids)} to the model "
                    f"({self.remaining()} calls left today)")


class _GateHandler(BaseCallbackHandler):
    raise_error = True  # otherwise LangChain logs the error and sends anyway
    run_inline = True  # keeps the context of the request

    def __init__(self, gate: OutboundGate):
        self.gate = gate
        self._running: Dict[Any, Tuple[ModelCall, float]] = {}  # recorded calls not yet answered, by run ID

    def on_chat_model_start(self, *args: Any, **kwargs: Any) -> None:
        calls, context = _calls.get(), _sending.get()
        call = None
        if calls is not None:
            model = (kwargs.get("metadata") or {}).get("ls_model_name", "")
            call = ModelCall(at=datetime.now(), what=context[1] if context else "", model=model)
            calls.append(call)
        try:
            self.gate.record_call()
        except (NotAllowed, DailyLimitReached) as e:
            if call:
                call.error = f"Not sent: {e}"
            raise
        if call:
            self._running[kwargs.get("run_id")] = (call, time.perf_counter())

    def on_llm_error(self, error: BaseException, **kwargs: Any) -> None:
        running = self._running.pop(kwargs.get("run_id"), None)
        if running:
            call, started = running
            # The kind only: a provider's message can quote what was sent
            call.seconds, call.error = round(time.perf_counter() - started, 2), type(error).__name__

    def on_llm_end(self, response: Any, **kwargs: Any) -> None:
        used = _usage.get()
        running = self._running.pop(kwargs.get("run_id"), None)
        if running:
            running[0].seconds = round(time.perf_counter() - running[1], 2)
        for generation in (g for of_prompt in response.generations for g in of_prompt):
            reported = getattr(getattr(generation, "message", None), "usage_metadata", None)
            if not reported:
                continue
            if running:
                running[0].input_tokens += reported["input_tokens"]
                running[0].output_tokens += reported["output_tokens"]
            if used is not None:
                used.tokens += reported["total_tokens"]
                used.input_tokens += reported["input_tokens"]
                used.output_tokens += reported["output_tokens"]
