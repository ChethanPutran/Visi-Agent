"""Where the local models are kept, and how to load one without going online."""
from pathlib import Path
from typing import Callable, TypeVar

from src.shared.config.settings import settings
from src.shared.logging.logger import get_logger

logger = get_logger(__name__)

Model = TypeVar("Model")


def model_folder(kind: str) -> str:
    return str(Path(settings.MODEL_DIR) / kind)


def load_offline_first(load: Callable[[bool], Model]) -> Model:
    """Call `load(True)` to use the saved copy only. If there is none, call `load(False)` to download it."""
    try:
        return load(True)
    except OSError:
        logger.info(f"Model not found in {settings.MODEL_DIR}; downloading it once")
        return load(False)
