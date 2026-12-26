"""The API and the page can be told apart from other Python programs in a process list."""
import runpy
from pathlib import Path

import flask
import pytest
import uvicorn
from setproctitle import getproctitle, setproctitle

from src.main import run_api

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def keep_own_name():
    name = getproctitle()
    yield
    setproctitle(name)


def test_api_process_name(monkeypatch: pytest.MonkeyPatch) -> None:
    names = []
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: names.append(getproctitle()))
    monkeypatch.setattr("src.shared.config.logging_config.setup_logging", lambda *args: None)
    run_api()
    assert names == ["visi-agent-backend"]


def test_page_process_name(monkeypatch: pytest.MonkeyPatch) -> None:
    names = []
    monkeypatch.setattr(flask.Flask, "run", lambda *args, **kwargs: names.append(getproctitle()))
    runpy.run_path(str(ROOT / "frontend" / "app.py"), run_name="__main__")
    assert names == ["visi-agent-ui"]
