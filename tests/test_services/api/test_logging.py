"""Chatter from the HTTP and model libraries stays out of the logs."""
import logging

import pytest

from src.shared.config import logging_config


@pytest.mark.parametrize("name", ["httpcore2.http11", "httpx2", "sentence_transformers.util.file_io",
                                  "huggingface_hub.utils._http"])
def test_library_chatter_is_not_logged(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setattr(logging_config.logging.config, "dictConfig", lambda config: None)
    monkeypatch.delenv("HF_HUB_DISABLE_PROGRESS_BARS", raising=False)
    levels = {key: logging.getLogger(key).level for key in logging_config.NOISY_LOGGERS}
    try:
        logging_config.setup_logging("DEBUG")
        logger = logging.getLogger(name)
        assert not logger.isEnabledFor(logging.INFO)
        assert logger.isEnabledFor(logging.ERROR)
    finally:
        for key, level in levels.items():
            logging.getLogger(key).setLevel(level)
