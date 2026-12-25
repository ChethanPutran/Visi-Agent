"""Without an env file the API is reachable from this machine only, and offers no protection it does not have."""
import pytest

from src.shared.config.settings import Settings


def test_listens_on_this_machine_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_HOST", raising=False)
    assert Settings(_env_file=None).APP_HOST == "127.0.0.1"


def test_no_settings_for_missing_protections() -> None:
    assert not {"REQUIRE_AUTH", "API_KEY_HEADER", "RATE_LIMIT_ENABLED"} & set(Settings.model_fields)
