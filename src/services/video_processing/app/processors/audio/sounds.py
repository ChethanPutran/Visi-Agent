"""What is heard besides speech: music, applause, a siren. A local model, so nothing leaves this machine."""
import threading
from typing import Any, Dict, List, Tuple

import numpy as np

from src.services.video_processing.app.processors.chunker import KEEP_TIME, _run
from src.shared.config.settings import settings
from src.shared.logging.logger import get_logger
from src.shared.model_cache import load_offline_first, model_folder

logger = get_logger(__name__)

SAMPLE_RATE = 16000  # what the model was trained on
WINDOW_SECONDS = 10
AT_LEAST = 0.2  # how sure the model must be of a sound
MOST_SOUNDS = 4
# The transcript has the speech, and the room or silence says nothing anyone would ask about
IGNORED = {"Speech", "Speech synthesizer", "Narration, monologue", "Male speech, man speaking",
           "Female speech, woman speaking", "Child speech, kid speaking", "Conversation", "Silence",
           "Inside, small room", "Inside, large room or hall"}

_model: Any = None
_lock = threading.Lock()


def _load() -> Tuple[Any, Any]:
    global _model
    with _lock:
        if _model is None:
            # Imported here: they take seconds, which the start of the API should not wait for
            from transformers import ASTForAudioClassification, AutoFeatureExtractor

            def load(offline: bool) -> Tuple[Any, Any]:
                options = {"cache_dir": model_folder("huggingface"), "local_files_only": offline}
                return (AutoFeatureExtractor.from_pretrained(settings.SOUND_MODEL, **options),
                        ASTForAudioClassification.from_pretrained(settings.SOUND_MODEL, **options).eval())

            _model = load_offline_first(load)
    return _model


def _classify(window: np.ndarray) -> Dict[str, float]:
    """How sure the model is of each sound it knows, in up to ten seconds of audio."""
    import torch

    features, model = _load()
    with torch.no_grad():
        scores = model(**features(window, sampling_rate=SAMPLE_RATE, return_tensors="pt")).logits[0].sigmoid()
    return {model.config.id2label[number]: float(score) for number, score in enumerate(scores)}


def heard(video_path: str) -> List[Dict[str, Any]]:
    """The sounds other than speech, as {start, end, sounds}. Neighbouring stretches with the same ones are joined."""
    raw = _run("ffmpeg", "-v", "error", "-i", video_path, "-vn", *KEEP_TIME, "-ac", "1", "-ar", str(SAMPLE_RATE),
               "-f", "s16le", "-")
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768
    size = WINDOW_SECONDS * SAMPLE_RATE
    found: List[Dict[str, Any]] = []
    for first in range(0, len(samples), size):
        window = samples[first:first + size]
        if len(window) < SAMPLE_RATE:  # under a second is too little to judge
            continue
        scores = _classify(window)
        sounds = sorted((name for name, score in scores.items() if score >= AT_LEAST and name not in IGNORED),
                        key=lambda name: -scores[name])[:MOST_SOUNDS]
        if not sounds:
            continue
        start, end = first / SAMPLE_RATE, round((first + len(window)) / SAMPLE_RATE, 1)
        if found and found[-1]["end"] == start and set(found[-1]["sounds"]) == set(sounds):
            found[-1]["end"] = end
        else:
            found.append({"start": start, "end": end, "sounds": sounds})
    return found
