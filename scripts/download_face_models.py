"""Downloads the two face models once, so that face matching never has to go online."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.services.face_matching.app.matcher import RECOGNISER  # noqa: E402
from src.services.video_processing.app.processors.vision import faces  # noqa: E402

for model in (faces.DETECTOR, RECOGNISER):
    print(faces.model_path(*model))
