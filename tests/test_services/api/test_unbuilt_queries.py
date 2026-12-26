"""Queries that are not built say so, instead of failing with a server error or an empty answer (ISS-0014)."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services.api_gateway.app.dependencies.services import get_query_service
from src.services.api_gateway.app.routes.query_routes import router
from src.services.query_services.app.handlers.query_service import QueryService

RANGE = {"start": 0, "end": 5}


@pytest.mark.parametrize("method, path, body", [
    ("post", "/temporal", {"video_id": "v", "question": "what happens", "start_time": 0, "end_time": 5}),
    ("post", "/compare", {"video_id": "v", "question": "compare", "timeframe1": RANGE, "timeframe2": RANGE}),
    ("post", "/search", {"video_id": "v", "question": "find it", "query": "radiation"}),
    ("get", "/v/suggestions", None),
])
def test_unbuilt_query_answers_501(method: str, path: str, body: dict) -> None:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_query_service] = lambda: QueryService.__new__(QueryService)
    response = TestClient(app).request(method, path, json=body)
    assert response.status_code == 501, response.text
    assert "not built" in response.json()["detail"]
