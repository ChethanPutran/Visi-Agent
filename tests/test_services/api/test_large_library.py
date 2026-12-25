"""The page sends the whole library with a question about all videos, however large it has grown."""
from src.services.query_services.app.contracts.query_schemas import MultiVideoQueryRequest


def test_a_large_library_can_be_asked_about() -> None:
    ids = [f"video-{number}" for number in range(101)]
    assert MultiVideoQueryRequest(video_ids=ids, question="Who baked bread?").video_ids == ids
