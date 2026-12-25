"""AIRouter is used when a model is named for it. Models are only built here: nothing is sent."""
import pytest
from pydantic import SecretStr

from src.services.llm_service.app import judge, models
from src.services.llm_service.app.agent.core.video_agent import VideoAnalyticsAgent
from src.shared.config.settings import Settings, settings


@pytest.fixture(autouse=True)
def configured(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in (("AIROUTER_API_KEY", SecretStr("test-key")), ("ANSWER_MODEL", ""), ("JUDGE_MODEL", ""),
                        ("JUDGE_API_KEY", None), ("JUDGE_BASE_URL", "")):
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(models, "_tasks", {})
    monkeypatch.setattr(models, "_providers", {})


def test_the_answering_agent_and_the_judge_can_use_airouter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ANSWER_MODEL", "airouter:alibaba/qwen3.7-flash")
    made = VideoAnalyticsAgent().llm
    assert (made.model_name, made.openai_api_base) == ("alibaba/qwen3.7-flash", "https://api.airouter.in/v1")
    assert judge.judge_name() == "airouter:alibaba/qwen3.7-flash"  # the same model unless one is named
    monkeypatch.setattr(settings, "JUDGE_MODEL", "airouter:openai/gpt-5.6-luna")
    assert judge.judge_model([]).model_name == "openai/gpt-5.6-luna"


def test_without_its_key_airouter_is_not_called_with_another(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "AIROUTER_API_KEY", None)
    monkeypatch.setenv("OPENAI_API_KEY", "some-other-key")
    with pytest.raises(models.ModelUnavailable, match="AIROUTER_API_KEY"):
        models.chat_model("airouter:alibaba/qwen3.7-flash")


def test_the_key_can_have_the_name_pai_gives_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AIROUTER_API_KEY", raising=False)
    monkeypatch.setenv("LLM_PROVIDERS__AIROUTER__API_KEY", "test-key")
    assert Settings(_env_file=None).AIROUTER_API_KEY.get_secret_value() == "test-key"
