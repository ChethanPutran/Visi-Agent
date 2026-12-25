"""Turns a picture into numbers that are close for pictures of the same place. Runs on this computer."""
import threading
from typing import Any, List, Tuple

import cv2
import numpy as np

from src.shared.model_cache import load_offline_first, model_folder

MODEL = "facebook/dinov2-small"  # Apache 2.0
SIZE = 224

_loaded: Tuple[Any, Any] = None
_lock = threading.Lock()


def _load() -> Tuple[Any, Any]:
    global _loaded
    if _loaded is None:
        from transformers import AutoImageProcessor, AutoModel

        def load(local: bool) -> Tuple[Any, Any]:
            where = {"cache_dir": model_folder("huggingface"), "local_files_only": local}
            return AutoImageProcessor.from_pretrained(MODEL, **where), AutoModel.from_pretrained(MODEL, **where).eval()

        _loaded = load_offline_first(load)
    return _loaded


def embed(pictures: List[np.ndarray]) -> np.ndarray:
    """One unit vector for each picture (BGR, as OpenCV reads it)."""
    import torch

    with _lock:
        processor, model = _load()
        # The whole frame is squeezed to a square: the usual centre crop would drop the sides of a wide picture
        inputs = processor(images=[cv2.cvtColor(p, cv2.COLOR_BGR2RGB) for p in pictures], return_tensors="pt",
                           size={"height": SIZE, "width": SIZE}, do_center_crop=False)
        with torch.no_grad():
            vectors = model(**inputs).last_hidden_state[:, 0].numpy()
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)
