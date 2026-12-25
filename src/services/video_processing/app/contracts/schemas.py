
# Request schemas
from pydantic import BaseModel, ConfigDict, Field, field_serializer
from typing import Optional, List, Dict, Any
from datetime import datetime
from enum import Enum
from src.shared.contracts.model_call import ModelCall
from src.shared.contracts.video_metadata import VideoFormat
from src.services.api_gateway.app.schemas.video_schemas import VideoStatus



class ProcessingStage(str, Enum):
    AUDIO_EXTRACTION = "audio_extraction"
    TRANSCRIPTION = "transcription"
    FRAME_EXTRACTION = "frame_extraction"
    VISION_ANALYSIS = "vision_analysis"
    SUMMARIZATION = "summarization"
    INDEXING = "indexing"
    INITIATING = "initiating"
    NOT_STARTED = "not_started"
    COMPLETED = "completed"
    FAILED = "failed"
    QUEUED = "queued"


class VideoProcessingRequest(BaseModel):
    """Schema for video processing request"""
    video_id: str = Field(..., description="ID of the video to process")
    enable_vision_analysis: bool = Field(
        default=True,
        description="Whether to enable GPT-4 Vision analysis"
    )
    enable_summarization: bool = Field(
        default=True,
        description="Whether to generate a summary"
    )
    frame_interval: int = Field(
        default=2,
        ge=1,
        le=30,
        description="Interval in seconds between frames to analyze"
    )
    whisper_model: str = Field(
        default="base",
        description="Whisper model to use for transcription"
    )


class ProcessingStageInfo(BaseModel):
    """Information about a processing stage"""
    stage: ProcessingStage = Field(..., description="Processing stage")
    status: VideoStatus = Field(..., description="Stage status")
    start_time: Optional[datetime] = Field(
        None, description="Stage start time")
    end_time: Optional[datetime] = Field(None, description="Stage end time")
    duration: Optional[float] = Field(
        None, description="Stage duration in seconds")
    progress: Optional[float] = Field(
        None, ge=0.0, le=1.0, description="Progress (0.0 to 1.0)")
    message: Optional[str] = Field(None, description="Status message")
    error: Optional[str] = Field(None, description="Error message if failed")


class VideoProcessingStatus(BaseModel):
    """Schema for video processing status"""
    video_id: str = Field(..., description="Video ID")
    status: VideoStatus = Field(..., description="Overall status")
    current_stage: Optional[ProcessingStage] = Field(
        None, description="Current processing stage")
    progress: float = Field(0.0, ge=0.0, le=1.0,
                            description="Overall progress (0.0 to 1.0)")
    estimated_completion: Optional[datetime] = Field(
        None, description="Estimated completion time")
    stages: List[ProcessingStageInfo] = Field(
        default_factory=list, description="Stage information")
    message: Optional[str] = Field(None, description="Status message")
    error: Optional[str] = Field(None, description="Error message if failed")
    calls: Optional[List[ModelCall]] = Field(
        None, description="Model calls of this run; None if it ran before they were recorded")
    created_at: datetime = Field(
        default_factory=datetime.utcnow, description="Status timestamp")
    updated_at: datetime = Field(
        default_factory=datetime.utcnow, description="Last update timestamp")

    model_config = ConfigDict(from_attributes=True)

    # 2. Use a field_serializer to replace the old json_encoders logic
    @field_serializer('estimated_completion', 'created_at', 'updated_at')
    def serialize_dt(self, dt: datetime, _info):
        return dt.isoformat() if dt else None

class BatchVideoRequest(BaseModel):
    """Schema for batch video processing"""
    video_ids: List[str] = Field(
        ...,
        min_length=1,
        max_length=100,
        description="List of video IDs to process"
    )
    parallel_processing: bool = Field(
        default=True,
        description="Whether to process videos in parallel"
    )
    options: Optional[VideoProcessingRequest] = Field(
        default=None,
        description="Processing options for all videos"
    )


class SceneDescription(BaseModel):
    start: float
    end: float
    description: str


class HeardSound(BaseModel):
    start: float
    end: float
    sounds: List[str]


class VideoDetails(BaseModel):
    """Everything saved about a video and its latest processing run"""
    video_id: str
    name: str
    policy: str
    file_size: int
    duration: Optional[float] = None
    width: Optional[int] = None
    height: Optional[int] = None
    fps: Optional[float] = None
    uploaded_at: datetime
    status: Optional[VideoProcessingStatus] = None
    transcript: List[Dict[str, Any]] = []  # start, end, text
    scenes: List[SceneDescription] = []
    sounds: List[HeardSound] = []
    changes: Optional[Dict[str, Any]] = None  # since_version and changes, after a replacement
    summary: Optional[str] = None
    chunks: Dict[str, int] = {}  # speech, sound and picture
