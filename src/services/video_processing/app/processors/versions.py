"""What an edited video has in common with the version before it, so that only the changed parts are done again."""
import difflib
import re
import tempfile
from typing import Any, Callable, Dict, List, NamedTuple, Optional

from src.services.video_processing.app.processors.chunker import KEEP_TIME, SAME_CHUNK_DISTANCE, SAME_CHUNK_SECONDS, _run, distance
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
         "-vn", *KEEP_TIME, "-ac", "1", "-ar", "16000", path)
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


def _words(transcript: Optional[Dict[str, Any]]) -> List[tuple]:
    """(word as compared, word as said, start, end) for each word, with the times of its segment."""
    return [(re.sub(r"\W+", "", word.lower()), word, segment["start"], segment["end"])
            for segment in (transcript or {}).get("segments", []) for word in segment["text"].split()
            if re.sub(r"\W+", "", word)]


def speech_changes(before: Optional[Dict[str, Any]], after: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """What is said differently, ignoring capitals and punctuation. Times are in the new video, except for what
    was removed, which has its times in the old one. Each change gives the whole lines it touches.
    """
    old, new = _words(before), _words(after)
    matcher = difflib.SequenceMatcher(a=[w[0] for w in old], b=[w[0] for w in new], autojunk=False)
    changes: List[Dict[str, Any]] = []
    for tag, i, j, k, l in matcher.get_opcodes():
        if tag == "equal":
            continue
        kind = {"replace": "modified", "delete": "removed", "insert": "added"}[tag]
        times = new[k:l] or old[i:j]
        change = {"track": "speech", "type": kind, "start": times[0][2], "end": times[-1][3],
                  "before": _lines(old, i, j), "after": _lines(new, k, l)}
        last = changes[-1] if changes else None
        # Several edits within one line are one change
        if last and (last["type"], last["start"], last["end"]) == (kind, change["start"], change["end"]):
            continue
        changes.append(change)
    return changes


def _lines(words: List[tuple], first: int, last: int) -> str:
    """The whole lines holding these words, so that a change can be read in its sentence."""
    if first >= last:
        return ""
    start, end = words[first][2], words[last - 1][3]
    return " ".join(said for _, said, a, b in words if a >= start and b <= end)


def picture_changes(old: List[Chunk], new: List[Chunk], before: List[Dict[str, Any]],
                    after: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The stretches whose picture differs, with what was described there, where frames were read."""
    def shown(entries: List[Dict[str, Any]], start: float, end: float) -> str:
        return " ".join(e["description"] for e in entries
                        if e.get("description") and e["start"] < end and e["end"] > start)

    kept = unchanged(old, new, Track.PICTURE)
    duration = max((c.end for c in new if c.track == Track.PICTURE), default=0.0)
    old_end = max((c.end for c in old if c.track == Track.PICTURE), default=0.0)
    # The same stretch of the old video: what lies between the kept parts around it
    changes, replaced = [], []
    for start, end in changed(kept, duration):
        first = max((k.old_start + k.end - k.start for k in kept if k.end <= start + SLIVER), default=0.0)
        last = min((k.old_start for k in kept if k.start >= end - SLIVER), default=old_end)
        if last - first > SLIVER:
            replaced.append((first, last))
        changes.append({"track": "picture", "type": "modified" if last - first > SLIVER else "added",
                        "start": start, "end": end, "before": shown(before, first, last),
                        "after": shown(after, start, end)})
    for first, last in changed([Kept(k.old_start, k.old_start + k.end - k.start, k.start) for k in kept], old_end):
        if not any(a < last and b > first for a, b in replaced):  # else already told as modified
            changes.append({"track": "picture", "type": "removed", "start": first, "end": last,
                            "before": shown(before, first, last), "after": ""})
    return changes


def as_text(changes: List[Dict[str, Any]], number: int) -> str:
    """The record of changes as a model or a person reads it."""
    if not changes:
        return f"Compared with version {number}, no change was found in what is said or shown."
    lines = [f"Changes since version {number}:"]
    for c in changes:
        where = "old video" if c["type"] == "removed" else "new video"
        said = "".join(f' {label}: "{c[key]}"' for label, key in (("before", "before"), ("after", "after")) if c[key])
        lines.append(f"- {c['track']} {c['type']}, {c['start']:.0f}s to {c['end']:.0f}s in the {where}.{said}")
    return "\n".join(lines)
