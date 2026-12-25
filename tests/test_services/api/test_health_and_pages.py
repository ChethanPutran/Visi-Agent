"""The health checks answer, and there are no leftover pages or made-up details."""
from fastapi.testclient import TestClient

from src.services.api_gateway.app.dependencies.services import get_query_service, get_video_service
from src.services.api_gateway.app.main import app


class Healthy:
    async def health_check(self) -> dict:
        return {"healthy": True}


def test_the_detailed_health_check_answers() -> None:
    app.dependency_overrides.update({get_video_service: Healthy, get_query_service: Healthy})
    try:
        response = TestClient(app, base_url="http://localhost").get("/api/v1/health/health/detailed")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200, response.text
    assert response.json()["environment"]["STORAGE_PROVIDER"]


def test_there_are_no_leftover_pages_or_placeholders() -> None:
    api = TestClient(app, base_url="http://localhost")

    assert api.get("/api/v1/home/").status_code == 404
    assert api.get("/api/v1/query/").status_code == 404
    assert "yourusername" not in api.get("/api/v1/health/version").text
