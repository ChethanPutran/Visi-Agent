"""The one way out: nothing is sent to a model unless the video's policy and the daily limit allow it.

The check sits on the model itself (`handler`), because one question can make several model calls.
A call made outside `sending()` is refused.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator, Optional, Sequence, Tuple, Union

from langchain_core.callbacks import BaseCallbackHandler

from src.shared.contracts.video_metadata import VideoPolicy
from src.shared.logging.logger import get_logger
from src.shared.storage.repository.catalogue import Catalogue

logger = get_logger(__name__)

# (video IDs, what kind of data) for the request being made
_sending: ContextVar[Optional[Tuple[Tuple[str, ...], str]]] = ContextVar("sending", default=None)


class NotAllowed(Exception):
    """Nothing may be sent for this video, or the call did not go through the gate."""


class DailyLimitReached(Exception):
    """No more model calls today."""


class OutboundGate:
    def __init__(self, catalogue: Catalogue, daily_limit: int):
        self.catalogue = catalogue
        self.daily_limit = daily_limit
        self.handler = _GateHandler(self)

    def allows(self, video_id: str) -> bool:
        metadata = self.catalogue.get_metadata(video_id)
        return metadata is not None and metadata.policy != VideoPolicy.PRIVATE

    def remaining(self) -> int:
        return max(self.daily_limit - self.catalogue.calls_today(), 0)

    @contextmanager
    def sending(self, video_ids: Union[str, Sequence[str]], what: str) -> Iterator[None]:
        """Model calls made inside are for these videos, and send this kind of data."""
        ids = (video_ids,) if isinstance(video_ids, str) else tuple(video_ids)
        token = _sending.set((ids, what))
        try:
            yield
        finally:
            _sending.reset(token)

    def record_call(self) -> None:
        """Count one model call, or raise to stop it before anything is sent."""
        context = _sending.get()
        if context is None:
            raise NotAllowed("A model call was made without a policy check")
        video_ids, what = context
        if not video_ids:
            raise NotAllowed("A model call was made for no video")
        for video_id in video_ids:
            if not self.allows(video_id):
                raise NotAllowed(f"Video {video_id} is private")
        if not self.catalogue.record_call(video_ids, what, self.daily_limit):
            raise DailyLimitReached(f"Daily limit of {self.daily_limit} model calls reached")
        logger.info(f"Sending {what} of video {', '.join(video_ids)} to the model "
                    f"({self.remaining()} calls left today)")


class _GateHandler(BaseCallbackHandler):
    raise_error = True  # otherwise LangChain logs the error and sends anyway
    run_inline = True  # keeps the context of the request

    def __init__(self, gate: OutboundGate):
        self.gate = gate

    def on_chat_model_start(self, *args: Any, **kwargs: Any) -> None:
        self.gate.record_call()
