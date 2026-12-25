"""Times are shown as they are: status times in the zone of the rest, excerpt times without float noise."""
from datetime import datetime

from src.services.llm_service.app.llm_service import LLMService
from src.services.video_processing.app.contracts.schemas import ProcessingStage, VideoProcessingStatus


def test_a_new_status_is_stamped_with_local_time_like_its_steps() -> None:
    before = datetime.now()

    status = VideoProcessingStatus(video_id="v", status="uploaded", current_stage=ProcessingStage.QUEUED,
                                   progress=0.0, message="queued")

    assert before <= status.created_at <= status.updated_at <= datetime.now()


def test_excerpt_times_are_rounded() -> None:
    excerpt = {"video_id": "v", "start": 39.78, "end": 49.980000000000004, "text": "hello"}

    assert LLMService._labelled([excerpt], {"v": "talk.mp4"}) == "[talk.mp4, 39.78s-49.98s] hello"
