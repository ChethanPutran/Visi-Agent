import pytest

from src.shared.config.settings import settings


@pytest.fixture(autouse=True)
def no_routing(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests count the calls of the answering path. test_routing.py turns routing back on."""
    monkeypatch.setattr(settings, "ROUTE_MESSAGES", False)
