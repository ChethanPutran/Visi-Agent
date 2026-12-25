"""A spoken question turned into text on this machine. The recording is not kept or logged."""
import os
import tempfile

from src.services.video_processing.app.processors.audio.transcriber import Transcriber
from src.shared.config.settings import settings

LARGEST = 10 * 1024 * 1024  # several minutes of speech from a browser
NO_SPEECH = 0.6  # above this, Whisper is likely writing words for noise


class NotHeard(Exception):
    """No words could be taken from the recording. The message says what to do."""


def words(recording: bytes) -> str:
    """What was said. Blocks while Whisper runs, so call it in a thread."""
    os.makedirs(settings.TEMP_DIR, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=settings.TEMP_DIR) as file:
        file.write(recording)
        file.flush()
        try:
            segments = Transcriber().transcribe_audio(file.name)["segments"]
        except RuntimeError as e:  # ffmpeg could not read it
            raise NotHeard("The recording could not be read. Hold the button and speak again.") from e
    said = " ".join(s["text"].strip() for s in segments if s.get("no_speech_prob", 0) <= NO_SPEECH).strip()
    if not said:
        raise NotHeard("No words were heard. Hold the button while you speak.")
    return said
