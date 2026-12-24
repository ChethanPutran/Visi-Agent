"""A chunk is a stretch of a video's speech, sound or picture, with a fingerprint of its content."""
from enum import Enum

from pydantic import BaseModel, Field


class Track(str, Enum):
    SPEECH = "speech"
    PICTURE = "picture"
    SOUND = "sound"  # fixed windows, for comparing two videos whatever their pauses


class Chunk(BaseModel):
    """Times are in seconds from the start of the video."""

    track: Track
    position: int = Field(..., ge=0, description="Order within the track, from 0")
    start: float = Field(..., ge=0)
    end: float = Field(..., gt=0)
    fingerprint: str = Field(..., description="Hex bits; similar content gives similar bits")
