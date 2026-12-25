"""Without an env file the API is reachable from this machine only, and offers no protection it does not have."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.shared.config.settings import Settings


def test_listens_on_this_machine_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_HOST", raising=False)
    assert Settings(_env_file=None).APP_HOST == "127.0.0.1"


def test_no_settings_for_missing_protections() -> None:
    assert not {"REQUIRE_AUTH", "API_KEY_HEADER", "RATE_LIMIT_ENABLED"} & set(Settings.model_fields)


def test_one_process_owns_the_job_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("API_WORKERS", raising=False)
    assert Settings(_env_file=None).API_WORKERS == 1


@pytest.mark.parametrize("environment", ["development", "production"])
def test_logging_starts_without_an_env_file(environment: str, tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    code = "from src.shared.config.logging_config import setup_logging; setup_logging('info')"
    root = Path(__file__).resolve().parents[3]
    # Run from an empty folder, so that no env file is read
    done = subprocess.run([sys.executable, "-B", "-c", code], cwd=tmp_path, capture_output=True, text=True,
                          env={"PATH": os.environ["PATH"], "PYTHONPATH": str(root), "APP_ENV": environment})
    assert done.returncode == 0, done.stderr[-800:]
