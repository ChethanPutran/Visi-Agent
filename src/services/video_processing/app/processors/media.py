"""Read what a video file really is."""
import json
import os
import subprocess
from dataclasses import dataclass
from typing import Optional

NOT_A_VIDEO = "Could not read that file as a video"


class NotAVideo(ValueError):
    """The file holds neither pictures that move nor sound."""


@dataclass
class Media:
    file_size: int
    duration: Optional[float]  # unknown for some recordings made in a browser
    width: Optional[int]
    height: Optional[int]
    fps: Optional[float]


def measure(video_path: str) -> Media:
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-of", "json", "-show_entries",
         "format=format_name,duration:stream=codec_type,width,height,avg_frame_rate:stream_disposition=attached_pic",
         video_path], capture_output=True, text=True, timeout=60)
    found = json.loads(probe.stdout or "{}") if probe.returncode == 0 else {}
    container = found.get("format", {})
    name = container.get("format_name", "")
    streams = [s for s in found.get("streams", []) if not s.get("disposition", {}).get("attached_pic")]
    if name == "image2" or name.endswith("_pipe") or not any(s["codec_type"] in ("video", "audio") for s in streams):
        raise NotAVideo(NOT_A_VIDEO)

    picture = next((s for s in streams if s["codec_type"] == "video"), {})
    frames, _, per = picture.get("avg_frame_rate", "0/0").partition("/")
    duration = container.get("duration")
    return Media(
        file_size=os.path.getsize(video_path),
        duration=round(float(duration), 2) if duration else None,
        width=picture.get("width"),
        height=picture.get("height"),
        fps=round(int(frames) / int(per), 2) if int(per or 0) else None,
    )
