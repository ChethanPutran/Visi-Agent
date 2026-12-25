"""What an edited video has in common with the version before it, so that only the changed parts are done again."""
import tempfile
from typing import Any, Callable, Dict, List, NamedTuple

from src.services.video_processing.app.processors.chunker import SAME_CHUNK_DISTANCE, SAME_CHUNK_SECONDS, _run, distance
from src.shared.contracts.chunks import Chunk, Track


class Kept(NamedTuple):
    """A stretch of the new video, and where the same content starts in the old one."""

    start: float
    end: float
    old_start: float


def _same(new: Chunk, old: Chunk) -> bool:
    return (abs((new.end - new.start) - (old.end - old.start)) <= SAME_CHUNK_SECONDS
            and distance(new.fingerprint, old.fingerprint) <= SAME_CHUNK_DISTANCE)


SLIVER = 0.5  # seconds: too little to hold a word or a scene


def unchanged(old: List[Chunk], new: List[Chunk], track: Track) -> List[Kept]:
    """Chunks of one track found in both versions, in the same order, wherever they have moved to.

    A longest common subsequence, so that footage inserted or cut leaves the rest matched.
    """
    before = [c for c in old if c.track == track]
    after = [c for c in new if c.track == track]
    same = [[_same(a, b) for b in before] for a in after]
    length = [[0] * (len(before) + 1) for _ in range(len(after) + 1)]
    for i in reversed(range(len(after))):
        for j in reversed(range(len(before))):
            length[i][j] = length[i + 1][j + 1] + 1 if same[i][j] else max(length[i + 1][j], length[i][j + 1])

    kept: List[Kept] = []
    i = j = 0
    while i < len(after) and j < len(before):
        if same[i][j] and length[i][j] == length[i + 1][j + 1] + 1:
            a, b = after[i], before[j]
            last = kept[-1] if kept else None
            # Joined with the one before if nothing lies between them in either version
            if last and abs(last.end - a.start) < 0.05 and abs(last.old_start + last.end - last.start - b.start) < 0.05:
                kept[-1] = Kept(last.start, a.end, last.old_start)
            else:
                kept.append(Kept(a.start, a.end, b.start))
            i, j = i + 1, j + 1
        elif length[i + 1][j] >= length[i][j + 1]:
            i += 1
        else:
            j += 1
    return kept


def changed(kept: List[Kept], duration: float) -> List[tuple]:
    """The stretches of the new video that are not kept, as (start, end). Slivers from rounding are not counted."""
    gaps, at = [], 0.0
    for part in kept:
        if part.start - at > SLIVER:
            gaps.append((at, part.start))
        at = part.end
    if duration - at > SLIVER:
        gaps.append((at, duration))
    return gaps


def carried(entries: List[Dict[str, Any]], kept: List[Kept]) -> List[Dict[str, Any]]:
    """Entries with `start` and `end` in the old video that lie in a kept stretch, at their new times.

    An entry belongs to the stretch that holds its middle.
    """
    moved = []
    for part in kept:
        old_end = part.old_start + part.end - part.start
        shift = part.start - part.old_start
        for entry in entries:
            if part.old_start <= (entry["start"] + entry["end"]) / 2 < old_end:
                moved.append({**entry, "start": round(max(entry["start"] + shift, part.start), 2),
                              "end": round(min(entry["end"] + shift, part.end), 2)})
    return sorted(moved, key=lambda entry: entry["start"])


EDGE = 0.5  # seconds: how far a line may reach past a chunk's edge and still count as inside it
OVERRUN = 2.0  # seconds: Whisper can time the last line past the end of the audio


def cut(video_path: str, start: float, end: float, folder: str) -> str:
    """The sound of one stretch of a video, as its own file."""
    path = f"{folder}/{start:.2f}.wav"
    _run("ffmpeg", "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", video_path,
         "-vn", "-ac", "1", "-ar", "16000", path)
    return path


def redone(video_path: str, old: List[Dict[str, Any]], kept: List[Kept], duration: float,
           find: Callable[[str], List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """Entries for the new video: the old ones that lie wholly in a kept stretch, and what `find` hears between them.

    A changed stretch is widened to the nearest whole entries, so that no sentence is cut in two, heard twice or lost.
    """
    entries = []
    for part in kept:
        limit = part.old_start + part.end - part.start + (OVERRUN if part.end >= duration - EDGE else EDGE)
        shift = part.start - part.old_start
        entries += [{**entry, "start": round(entry["start"] + shift, 2), "end": round(entry["end"] + shift, 2)}
                    for entry in old if entry["start"] >= part.old_start - EDGE and entry["end"] <= limit]
    spans: List[List[float]] = []
    for start, end in changed(kept, duration):
        first = max((e["end"] for e in entries if (e["start"] + e["end"]) / 2 <= start), default=0.0)
        last = min((e["start"] for e in entries if (e["start"] + e["end"]) / 2 >= end), default=duration)
        if spans and first <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], last)
        else:
            spans.append([first, last])
    with tempfile.TemporaryDirectory() as folder:
        for first, last in spans:
            entries = [e for e in entries if not first <= (e["start"] + e["end"]) / 2 < last]
            for entry in find(cut(video_path, first, last, folder)):
                entries.append({**entry, "start": round(entry["start"] + first, 2),
                                "end": round(min(entry["end"] + first, last), 2)})
    return sorted(entries, key=lambda entry: entry["start"])
