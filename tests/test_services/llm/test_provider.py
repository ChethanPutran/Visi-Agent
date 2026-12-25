"""Each task can use its own provider and model, providers can be added, and keys do not cross over."""
import asyncio
import io
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from src.services.api_gateway.app.dependencies.services import get_llm_service
from src.services.api_gateway.app.routes.settings_routes import router
from src.services.llm_service.app import llm_service, models
from src.services.llm_service.app.agent.core.video_agent import VideoAnalyticsAgent
from src.services.llm_service.app.gate import OutboundGate
from src.shared.config.settings import settings
from src.shared.storage.providers.blobs.local_storage import LocalStorageProvider


@pytest.fixture(autouse=True)
def configured(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in (("AIROUTER_API_KEY", SecretStr("a-key")), ("GEMINI_API_KEY", SecretStr("g-key")),
                        ("ANSWER_MODEL", "airouter:some/answerer"), ("JUDGE_MODEL", ""), ("VISION_MODEL", ""),
                        ("JUDGE_API_KEY", None), ("JUDGE_BASE_URL", "")):
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(models, "_providers", {})
    monkeypatch.setattr(models, "_tasks", {})


def service(folder: Path, monkeypatch: pytest.MonkeyPatch) -> llm_service.LLMService:
    monkeypatch.setattr(llm_service.LLMService, "_instance", None)

    class Repo:
        storage = LocalStorageProvider(str(folder))
        catalogue = None

    return llm_service.LLMService(Repo(), mock=False, gate=OutboundGate(None, 1))


@pytest.fixture
def llm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> llm_service.LLMService:
    return service(tmp_path, monkeypatch)


@pytest.fixture
def api(llm: llm_service.LLMService) -> TestClient:
    app = FastAPI()
    app.include_router(router, prefix="/settings")
    app.dependency_overrides[get_llm_service] = lambda: llm
    return TestClient(app)


def used(api: TestClient) -> dict:
    return {task: (t["provider"], t["model"]) for task, t in api.get("/settings/models").json()["tasks"].items()}


def test_each_task_takes_its_own_provider_and_is_remembered(
        api: TestClient, llm: llm_service.LLMService, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert used(api) == {"answer": ("airouter", "some/answerer"), "judge": ("airouter", "some/answerer"),
                         "vision": ("", "")}  # no frame reading
    llm.agent_pool["x"] = object()
    reply = api.put("/settings/models", json={"judge": {"provider": "google", "model": "gemini-2.5-pro"},
                                              "vision": {"provider": "airouter", "model": "google/seeing"}})
    assert reply.status_code == 200 and llm.agent_pool == {}
    assert used(api) == {"answer": ("airouter", "some/answerer"), "judge": ("google", "gemini-2.5-pro"),
                         "vision": ("airouter", "google/seeing")}
    assert type(models.chat_model(models.judge_model_name())).__name__ == "ChatGoogleGenerativeAI"
    assert VideoAnalyticsAgent().llm.model_name == "some/answerer"

    models.load({})
    asyncio.run(service(tmp_path, monkeypatch).load_model_settings())  # a restart
    assert models.judge_model_name() == "google_genai:gemini-2.5-pro"
    api.put("/settings/models", json={"vision": {"model": ""}})
    assert models.vision_model_name() == ""


def test_an_added_provider_gets_only_its_own_key(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PROVIDERS__OTHER__API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "not-for-them")
    added = api.post("/settings/providers", json={"name": "other", "base_url": "https://other.example/v1/"}).json()
    other = next(p for p in added["providers"] if p["name"] == "other")
    assert (other["base_url"], other["usable"], other["key_name"]) == (
        "https://other.example/v1", False, "LLM_PROVIDERS__OTHER__API_KEY")
    choice = {"answer": {"provider": "other", "model": "m"}}
    assert api.put("/settings/models", json=choice).status_code == 409
    monkeypatch.setenv("LLM_PROVIDERS__OTHER__API_KEY", "their-key")
    assert api.put("/settings/models", json=choice).status_code == 200
    made = VideoAnalyticsAgent().llm
    assert (made.openai_api_base, made.openai_api_key.get_secret_value()) == ("https://other.example/v1", "their-key")
    assert "their-key" not in api.get("/settings/models").text and "a-key" not in api.get("/settings/models").text

    assert api.delete("/settings/providers/other").status_code == 422  # still answering
    api.put("/settings/models", json={"answer": {"provider": "airouter", "model": "m"}})
    assert api.delete("/settings/providers/other").status_code == 200


def test_a_server_on_this_machine_needs_no_key(api: TestClient) -> None:
    api.post("/settings/providers", json={"name": "ollama", "base_url": "http://localhost:11434/v1"})
    assert api.put("/settings/models", json={"answer": {"provider": "ollama", "model": "llama3.1"}}).status_code == 200
    assert models.chat_model(models.answer_model_name()).openai_api_key.get_secret_value() == "not-needed"


@pytest.mark.parametrize("name, url", [("airouter", "https://x.example/v1"), ("Bad Name", "https://x.example/v1"),
                                       ("plain", "http://x.example/v1"), ("file", "file:///etc/passwd")])
def test_unsafe_providers_are_refused(api: TestClient, name: str, url: str) -> None:
    assert api.post("/settings/providers", json={"name": name, "base_url": url}).status_code == 422


def test_a_refused_change_changes_nothing(api: TestClient) -> None:
    reply = api.put("/settings/models", json={"answer": {"provider": "google", "model": "gemini-2.5-pro"},
                                              "judge": {"provider": "nowhere", "model": "m"}})
    assert reply.status_code == 422 and models.answer_model_name() == "airouter:some/answerer"


def test_listing_models_keeps_only_the_usable_kind(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    listed = {"data": [{"id": "b/chat", "type": "language", "tags": ["vision"],
                        "pricing": {"prompt": "0.1", "completion": "0.4"}},
                       {"id": "a/chat", "tags": []}, {"id": "c/embed", "type": "embedding"}]}
    asked = []
    monkeypatch.setattr(models.urllib.request, "urlopen",
                        lambda request, timeout: asked.append(request) or io.BytesIO(json.dumps(listed).encode()))
    priced = {"name": "b/chat", "label": "b/chat  ($0.1 in, $0.4 out)", "levels": []}
    assert api.get("/settings/providers/airouter/models").json() == [{"name": "a/chat", "label": "a/chat", "levels": []}, priced]
    assert api.get("/settings/providers/airouter/models?vision=true").json() == [priced]
    assert api.get("/settings/providers/nowhere/models").status_code == 404
    assert asked[0].get_header("User-agent") == "visi-agent"


def test_reasoning_levels_follow_the_model() -> None:
    assert models.levels("airouter", "alibaba/qwen3.7-flash", ["reasoning"]) == ["none", "low"]
    assert models.levels("airouter", "new/model", ["reasoning"]) == list(models.LEVELS)
    assert models.levels("airouter", "new/model", ["vision"]) == []
    assert models.levels("google", "gemini-2.5-pro") == ["low", "medium", "high"]


def test_reasoning_is_saved_for_the_model_it_was_chosen_for(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(models.settings, "ANSWER_MODEL", "airouter:alibaba/qwen3.7-flash")
    monkeypatch.setattr(models, "usable", lambda provider: True)
    body = {"answer": {"provider": "airouter", "model": "alibaba/qwen3.7-flash", "reasoning": "low"}}
    answer = api.put("/settings/models", json=body).json()["tasks"]["answer"]
    assert (answer["reasoning"], answer["levels"], answer["from_page"]) == ("low", ["none", "low"], False)
    monkeypatch.setattr(models.settings, "ANSWER_MODEL", "airouter:other/model")
    assert models.reasoning_level("answer") == ""  # chosen for the model that was there before
    body["answer"]["reasoning"] = "high"
    assert api.put("/settings/models", json=body).status_code == 422


@pytest.mark.parametrize("name, level, expected", [
    ("airouter:a/b", "low", {"reasoning_effort": "low"}), ("airouter:a/b", "", {}),
    ("google_genai:gemini-2.5-flash", "none", {"thinking_budget": 0}),
    ("google_genai:gemini-3-flash-preview", "high", {"thinking_level": "high"}),
])
def test_the_level_reaches_the_model(monkeypatch: pytest.MonkeyPatch, name: str, level: str, expected: dict) -> None:
    import langchain.chat_models

    built = {}
    monkeypatch.setattr(langchain.chat_models, "init_chat_model", lambda target, **options: built.update(options))
    models.chat_model(name, key="k", reasoning=level)
    assert {k: v for k, v in built.items() if k.startswith(("reasoning", "thinking"))} == expected


def test_the_daily_limit_is_set_in_the_page_and_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(models, "_limits", {})

    class Counted:
        def calls_today(self) -> int:
            return 3

    def client() -> TestClient:
        llm = service(tmp_path, monkeypatch)  # as after a restart
        llm.gate.catalogue = Counted()
        asyncio.run(llm.load_model_settings())
        app = FastAPI()
        app.include_router(router, prefix="/settings")
        app.dependency_overrides[get_llm_service] = lambda: llm
        return TestClient(app)

    first = client()
    assert first.get("/settings/limits").json() == {"daily_calls": 1, "calls_left": 0}  # from the env file
    assert first.put("/settings/limits", json={"daily_calls": 150}).json() == {"daily_calls": 150, "calls_left": 147}
    models._limits.clear()
    assert client().get("/settings/limits").json()["daily_calls"] == 150
    assert client().put("/settings/limits", json={"daily_calls": -1}).status_code == 422
    assert client().put("/settings/limits", json={"daily_calls": 0}).json()["calls_left"] == 0
