"""Speech and picture chunks, on small videos generated with ffmpeg."""
import shutil
import subprocess
from pathlib import Path
from random import Random

import pytest

from src.services.video_processing.app.processors.chunker import build_chunks, distance
from src.shared.contracts.chunks import Chunk, Track

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")

# Matching chunks differ by at most this; unrelated ones by clearly more
SAME, DIFFERENT = 0.2, 0.3

# Each scene has its own texture and its own mix of tones, broad enough to resemble real footage
SCENES = {"a": 1, "b": 2, "c": 3, "d": 4}


def picture(seed: int) -> str:
    random = Random(seed)
    waves = "+".join(f"25*sin(X*{random.uniform(.02, .2):.3f}+Y*{random.uniform(-.2, .2):.3f}+{random.uniform(0, 6):.2f})"
                     for _ in range(5))
    return f"color=c=black:size=160x120:rate=20:duration=7,format=gray,geq=lum='128+{waves}'"


def sound(seed: int) -> str:
    """Six seconds of tones that come and go, then a one-second pause."""
    random = Random(seed)
    tones = "+".join(
        f"sin(2*PI*{200 * 17 ** (i / 24) * random.uniform(.97, 1.03):.0f}*t)"
        f"*(1+sin(2*PI*{random.uniform(.3, 2):.2f}*t+{random.uniform(0, 6):.2f}))" for i in range(24))
    return f"aevalsrc='0.02*({tones})*lt(t,6)':s=16000:d=7"


def ffmpeg(*arguments: object) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, arguments)], check=True)


@pytest.fixture(scope="module")
def clips(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One 7-second clip per scene: 6 seconds of tones, then a 1-second pause."""
    folder = tmp_path_factory.mktemp("clips")
    for name, seed in SCENES.items():
        ffmpeg("-f", "lavfi", "-i", picture(seed), "-f", "lavfi", "-i", sound(seed),
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", folder / f"{name}.mp4")
    return folder


def join(clips: Path, names: str, output: str, *encoding: str) -> str:
    inputs = [part for name in names for part in ("-i", clips / f"{name}.mp4")]
    streams = "".join(f"[{i}:v][{i}:a]" for i in range(len(names)))
    ffmpeg(*inputs, "-filter_complex", f"{streams}concat=n={len(names)}:v=1:a=1[v][a]", "-map", "[v]", "-map", "[a]",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", *encoding, clips / output)
    return str(clips / output)


# Cut where the content changes, unlike the sound windows
CONTENT_TRACKS = (Track.SPEECH, Track.PICTURE)


def track(chunks: list[Chunk], kind: Track) -> list[Chunk]:
    return [c for c in chunks if c.track == kind]


@pytest.fixture(scope="module")
def original(clips: Path) -> list[Chunk]:
    return build_chunks(join(clips, "abc", "original.mp4"))


def test_speech_is_cut_in_the_pauses(original: list[Chunk]) -> None:
    speech = track(original, Track.SPEECH)
    assert [c.start for c in speech] == pytest.approx([0, 6.5, 13.5], abs=0.2)
    assert speech[-1].end == pytest.approx(21, abs=0.2)


def test_picture_is_cut_at_scene_changes(original: list[Chunk]) -> None:
    picture = track(original, Track.PICTURE)
    assert [c.start for c in picture] == pytest.approx([0, 7, 14], abs=0.3)
    assert [c.position for c in picture] == [0, 1, 2]


def test_reencoded_copy_has_close_fingerprints(clips: Path, original: list[Chunk]) -> None:
    copy = build_chunks(join(clips, "abc", "copy.mp4", "-crf", "35", "-b:a", "48k", "-r", "25"))
    assert len(copy) == len(original)
    for before, after in zip(original, copy):
        assert after.start == pytest.approx(before.start, abs=0.3)
        assert distance(before.fingerprint, after.fingerprint) < SAME, (before.track, before.position)


def test_different_content_has_distant_fingerprints(original: list[Chunk]) -> None:
    for kind in Track:
        chunks = track(original, kind)
        for i, first in enumerate(chunks):
            for second in chunks[i + 1:]:
                assert distance(first.fingerprint, second.fingerprint) > DIFFERENT, (kind, i)


def test_inserted_footage_leaves_later_chunks_recognisable(clips: Path, original: list[Chunk]) -> None:
    edited = build_chunks(join(clips, "adbc", "inserted.mp4"))
    for kind in CONTENT_TRACKS:
        before, after = track(original, kind), track(edited, kind)
        assert len(after) == len(before) + 1
        for old, new in zip(before[1:], after[2:]):
            assert new.start == pytest.approx(old.start + 7, abs=0.3)
            assert distance(old.fingerprint, new.fingerprint) < SAME, (kind, old.position)


def test_long_stretch_without_pauses_or_cuts_is_still_split(tmp_path: Path) -> None:
    ffmpeg("-f", "lavfi", "-i", "color=c=gray:size=64x64:rate=5:duration=70",
           "-f", "lavfi", "-i", "sine=frequency=440:duration=70", "-c:v", "libx264", "-c:a", "aac",
           tmp_path / "long.mp4")
    chunks = build_chunks(str(tmp_path / "long.mp4"))
    for kind in Track:
        lengths = [c.end - c.start for c in track(chunks, kind)]
        assert sum(lengths) == pytest.approx(70, abs=0.5)
        assert max(lengths) <= 30.1 and min(lengths) >= 1.9


def test_sound_is_also_cut_at_fixed_times(original: list[Chunk]) -> None:
    sound = track(original, Track.SOUND)
    assert [c.start for c in sound] == [0, 5, 10, 15]
    assert sound[-1].end == pytest.approx(21, abs=0.2)  # a short tail joins the last window


def test_video_without_sound_has_only_picture_chunks(tmp_path: Path) -> None:
    ffmpeg("-f", "lavfi", "-i", "testsrc=size=64x64:rate=5:duration=4", "-c:v", "libx264", tmp_path / "mute.mp4")
    assert {c.track for c in build_chunks(str(tmp_path / "mute.mp4"))} == {Track.PICTURE}


@pytest.mark.parametrize("content", [None, b"not a video"])
def test_missing_or_broken_file_is_an_error(tmp_path: Path, content: bytes | None) -> None:
    if content:
        (tmp_path / "v.mp4").write_bytes(content)
    with pytest.raises((FileNotFoundError, RuntimeError)):
        build_chunks(str(tmp_path / "v.mp4"))
