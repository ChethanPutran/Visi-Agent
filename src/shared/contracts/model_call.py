"""One call to a model, as recorded against the processing run that made it."""
from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class ModelCall(BaseModel):
    at: datetime
    what: str  # the kind of data sent
    model: str = ""
    input_tokens: int = 0  # 0 if the model did not report them
    output_tokens: int = 0
    seconds: Optional[float] = None  # None while it is running, or if it was never sent
    error: Optional[str] = None
