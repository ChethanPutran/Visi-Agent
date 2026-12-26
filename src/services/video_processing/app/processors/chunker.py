"""Splits a video into speech chunks at pauses, picture chunks at scene changes and sound chunks at fixed times,
and fingerprints each.

Cuts depend on the content, not on fixed times, so footage inserted or removed earlier in a video leaves the later
chunks as they were. Fingerprints are compared with `distance`, because a re-encoded copy is close but not identical.
On re-encoded copies of two test videos, matching chunks differed by at most 0.15 and unrelated ones by at least 0.36.
"""
import subprocess
from pathlib import Path
from typing import List

import numpy as np

from src.shared.contracts.chunks import Chunk, Track

# Raise this when a change here gives different chunks, so that stored ones are made again
CHUNKER_VERSION = 2

SAMPLE_RATE = 8000
SOUND_FRAME_SECONDS = 0.03
MIN_PAUSE_SECONDS = 0.4
# A frame is quiet below this share of the loud frames' level, or below the floor in any case
QUIET_SHARE = 0.1
QUIET_FLOOR = 100.0
MIN_SPEECH_SECONDS = 5.0
MAX_SPEECH_SECONDS = 30.0
SOUND_WINDOW_SECONDS = 5

PICTURES_PER_SECOND = 4
PICTURE_SIZE = 32
# Mean change in grey level (0 to 255) between neighbouring samples that counts as a new scene
SCENE_CHANGE = 25.0
MIN_SCENE_SECONDS = 2.0
MAX_SCENE_SECONDS = 30.0

SOUND_SLICES, SOUND_BANDS = 17, 9
HASH_SIZE = 8


# Silence goes where the sound has gaps. Without it they are dropped, and every time after one is too early
KEEP_TIME = ("-af", "aresample=async=1:first_pts=0")


def build_chunks(video_path: str) -> List[Chunk]:
    """All tracks of a video. A video without sound has only picture chunks."""
    if not Path(video_path).is_file():
        raise FileNotFoundError(f"Video file not found: {video_path}")
    streams = _run("ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", video_path)
    heard: List[Chunk] = []
    if b"audio" in streams:
        samples = _samples(video_path)
        heard = _speech_chunks(samples) + _sound_chunks(samples)
    return heard + _picture_chunks(video_path)


def distance(first: str, second: str) -> float:
    """Share of differing bits between two fingerprints: 0 is the same, about 0.5 is unrelated."""
    if len(first) != len(second):
        return 1.0
    return bin(int(first, 16) ^ int(second, 16)).count("1") / (len(first) * 4)


# Chosen from re-encoded test videos: matching chunks differed by at most 0.15, unrelated ones by at least 0.36
SAME_CHUNK_DISTANCE = 0.25
SAME_CHUNK_SECONDS = 1.0
# Share of a track's time that must match, both ways round
COPY_SHARE = 0.9
# Speech chunks are left out: a re-encode can move a pause cut, and the sound windows cover the same audio
COMPARED_TRACKS = (Track.PICTURE, Track.SOUND)


def looks_like_copy(first: List[Chunk], second: List[Chunk]) -> bool:
    """True if two videos have the same sound and picture at the same times, give or take re-encoding."""
    tracks = {c.track for c in first if c.track in COMPARED_TRACKS}
    if not tracks or tracks != {c.track for c in second if c.track in COMPARED_TRACKS}:
        return False
    for track in tracks:
        one, other = [c for c in first if c.track == track], [c for c in second if c.track == track]
        if min(_share_found(one, other), _share_found(other, one)) < COPY_SHARE:
            return False
    return True


def _share_found(chunks: List[Chunk], others: List[Chunk]) -> float:
    found = sum(c.end - c.start for c in chunks if any(
        abs(c.start - o.start) <= SAME_CHUNK_SECONDS and abs(c.end - o.end) <= SAME_CHUNK_SECONDS
        and distance(c.fingerprint, o.fingerprint) <= SAME_CHUNK_DISTANCE for o in others))
    return found / sum(c.end - c.start for c in chunks)


def _run(*command: str) -> bytes:
    done = subprocess.run(command, capture_output=True)
    if done.returncode != 0:
        raise RuntimeError(f"{command[0]} failed: {done.stderr.decode(errors='replace').strip()[-300:]}")
    return done.stdout


def frame_at(video_path: str, seconds: float, width: int = 480) -> bytes:
    """The picture at this time as a JPEG, no wider than `width`. Raises RuntimeError if there is none."""
    picture = _run("ffmpeg", "-v", "error", "-ss", f"{seconds:.3f}", "-i", video_path, "-frames:v", "1",
                   "-vf", f"scale='min({width},iw)':-2", "-f", "image2pipe", "-c:v", "mjpeg", "-")
    if not picture:
        raise RuntimeError("There is no picture at that time")
    return picture


def _cut_points(scores: np.ndarray, candidates: List[int], shortest: int, longest: int) -> List[int]:
    """Positions to cut a track of len(scores) steps, ends included.

    Cuts at the first candidate that gives a long enough piece. Where there is none for `longest` steps,
    cuts at the highest score in the allowed range.
    """
    cuts, length = [0], len(scores)
    while True:
        low, high = cuts[-1] + shortest, cuts[-1] + longest
        usable = next((c for c in candidates if low <= c <= high and c <= length - shortest), None)
        if usable is not None:
            cuts.append(usable)
        elif high < length:
            end = min(high, length - shortest)
            cuts.append(low + int(np.argmax(scores[low:end + 1])) if end > low else high)
        else:
            return cuts + [length]


def _samples(video_path: str) -> np.ndarray:
    raw = _run("ffmpeg", "-v", "error", "-i", video_path, "-vn", *KEEP_TIME, "-ac", "1", "-ar", str(SAMPLE_RATE),
               "-f", "s16le", "-")
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32)


def _sound_chunks(samples: np.ndarray) -> List[Chunk]:
    """Windows at the same times in every video. A tail under half a window joins the one before."""
    window = SOUND_WINDOW_SECONDS * SAMPLE_RATE
    if len(samples) < SAMPLE_RATE:
        return []
    starts = list(range(0, max(len(samples) - window // 2, 1), window))
    return [Chunk(track=Track.SOUND, position=position, start=a / SAMPLE_RATE, end=round(b / SAMPLE_RATE, 2),
                  fingerprint=_sound_fingerprint(samples[a:b]))
            for position, (a, b) in enumerate(zip(starts, starts[1:] + [len(samples)]))]


def _speech_chunks(samples: np.ndarray) -> List[Chunk]:
    step = int(SAMPLE_RATE * SOUND_FRAME_SECONDS)
    count = len(samples) // step
    if count == 0:
        return []
    levels = np.sqrt(np.mean(samples[:count * step].reshape(count, step) ** 2, axis=1))
    quiet = levels < max(QUIET_FLOOR, QUIET_SHARE * np.percentile(levels, 95))

    # The middle of each long enough pause
    pauses, start = [], None
    for index, is_quiet in enumerate(np.append(quiet, False)):
        if is_quiet and start is None:
            start = index
        elif not is_quiet and start is not None:
            if (index - start) * SOUND_FRAME_SECONDS >= MIN_PAUSE_SECONDS:
                pauses.append((start + index) // 2)
            start = None

    cuts = _cut_points(-levels, pauses, round(MIN_SPEECH_SECONDS / SOUND_FRAME_SECONDS),
                       round(MAX_SPEECH_SECONDS / SOUND_FRAME_SECONDS))
    return [Chunk(track=Track.SPEECH, position=position, start=round(a * SOUND_FRAME_SECONDS, 2),
                  end=round(b * SOUND_FRAME_SECONDS, 2), fingerprint=_sound_fingerprint(samples[a * step:b * step]))
            for position, (a, b) in enumerate(zip(cuts, cuts[1:]))]


def _sound_fingerprint(samples: np.ndarray) -> str:
    """One bit for each rise or fall of the energy difference between neighbouring bands over time."""
    energy = np.zeros((SOUND_SLICES, SOUND_BANDS))
    for row, piece in enumerate(np.array_split(samples, SOUND_SLICES)):
        spectrum = np.abs(np.fft.rfft(piece)) ** 2
        frequencies = np.fft.rfftfreq(len(piece), 1 / SAMPLE_RATE)
        edges = np.geomspace(200, 3500, SOUND_BANDS + 1)
        energy[row] = [spectrum[(frequencies >= a) & (frequencies < b)].sum() for a, b in zip(edges, edges[1:])]
    difference = np.diff(np.log1p(energy), axis=1)
    return _hex(np.diff(difference, axis=0) > 0)


def _picture_chunks(video_path: str) -> List[Chunk]:
    size = PICTURE_SIZE
    raw = _run("ffmpeg", "-v", "error", "-i", video_path, "-an",
               "-vf", f"fps={PICTURES_PER_SECOND},scale={size}:{size}", "-pix_fmt", "gray", "-f", "rawvideo", "-")
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, size, size).astype(np.float32)
    if len(frames) == 0:
        return []
    changes = np.concatenate([[0.0], np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2))])
    scenes = [int(i) for i in np.flatnonzero(changes >= SCENE_CHANGE)]
    cuts = _cut_points(changes, scenes, round(MIN_SCENE_SECONDS * PICTURES_PER_SECOND),
                       round(MAX_SCENE_SECONDS * PICTURES_PER_SECOND))
    return [Chunk(track=Track.PICTURE, position=position, start=a / PICTURES_PER_SECOND,
                  end=b / PICTURES_PER_SECOND, fingerprint=_picture_fingerprint(frames[a:b]))
            for position, (a, b) in enumerate(zip(cuts, cuts[1:]))]


def _picture_fingerprint(frames: np.ndarray) -> str:
    """Perceptual hashes of three frames spread through the chunk: which coarse patterns are above average."""
    size = PICTURE_SIZE
    waves = np.cos(np.pi * np.outer(np.arange(size), 2 * np.arange(size) + 1) / (2 * size))
    bits = []
    for share in (0.25, 0.5, 0.75):
        coarse = (waves @ frames[int(share * (len(frames) - 1))] @ waves.T)[:HASH_SIZE, :HASH_SIZE]
        bits.append(coarse > np.median(coarse))
    return _hex(np.stack(bits))


def _hex(bits: np.ndarray) -> str:
    return np.packbits(bits.reshape(-1)).tobytes().hex()
