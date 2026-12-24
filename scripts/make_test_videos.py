#!/usr/bin/env python3
"""Make variants of one video for trying duplicate detection and, later, re-indexing and version comparison.

    .venv/bin/python scripts/make_test_videos.py SOURCE.mp4            # writes data/test_videos/
    .venv/bin/python scripts/make_test_videos.py SOURCE.mp4 --check    # also reports what the detector says

The source should have speech and be at least 30 seconds long. The output is not committed: data/ is ignored.
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]

# What the file is, compared with the source
SAME = "same file"
COPY = "copy"
EDITED = "edited"
OTHER = "different"


def ffmpeg(*arguments: object) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, arguments)], check=True)


def probe(source: Path) -> Tuple[float, int, int, str]:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height,r_frame_rate",
                          "-of", "json", str(source)], check=True, capture_output=True, text=True).stdout
    data = json.loads(out)
    kinds = {stream["codec_type"]: stream for stream in data["streams"]}
    if "audio" not in kinds or "video" not in kinds:
        raise SystemExit(f"{source} needs both picture and sound")
    video = kinds["video"]
    return float(data["format"]["duration"]), video["width"], video["height"], video["r_frame_rate"]


def make(source: Path, folder: Path) -> Dict[str, Tuple[str, str]]:
    """Write the variants and return {file name: (relation to the source, what was changed)}."""
    duration, width, height, rate = probe(source)
    if duration < 30:
        raise SystemExit("The source must be at least 30 seconds long")
    folder.mkdir(parents=True, exist_ok=True)
    encode = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"]
    start, end = round(duration * 0.4, 2), round(duration * 0.55, 2)
    length = round(end - start, 2)
    made: Dict[str, Tuple[str, str]] = {}

    def add(name: str, relation: str, change: str, *arguments: object) -> None:
        ffmpeg(*arguments, *encode, folder / name)
        made[name] = (relation, change)

    shutil.copyfile(source, folder / "01_original.mp4")
    made["01_original.mp4"] = (SAME, "byte for byte, renamed")
    add("02_high_quality.mp4", COPY, "twice the size, high bitrate",
        "-i", source, "-vf", f"scale={width * 2}:{height * 2}:flags=lanczos", "-crf", 17, "-b:a", "256k")
    add("03_low_quality.mp4", COPY, "240 lines, low bitrate",
        "-i", source, "-vf", "scale=-2:240", "-crf", 36, "-b:a", "40k")
    add("04_other_format.mkv", COPY, "MKV, 24 frames a second, quieter",
        "-i", source, "-r", 24, "-af", "volume=0.6", "-crf", 28)
    add("05_watermark.mp4", COPY, "a small box in one corner",
        "-i", source, "-vf", "drawbox=x=iw*0.82:y=ih*0.05:w=iw*0.15:h=ih*0.08:color=white@0.8:t=fill")

    # Other pictures and other words for the middle 15%
    cover = ["-f", "lavfi", "-i", f"testsrc2=size={width}x{height}:rate={rate}:duration={duration}"]
    overlay = f"[0:v][1:v]overlay=enable='between(t,{start},{end})':shortest=1[v]"
    swapped = (f"[0:a]asplit=3[a][b][c];[a]atrim=0:{start},asetpts=PTS-STARTPTS[head];"
               f"[b]atrim={end}:{end + length},areverse,asetpts=PTS-STARTPTS[new];"
               f"[c]atrim={end},asetpts=PTS-STARTPTS[tail];[head][new][tail]concat=n=3:v=0:a=1[s]")
    add("06_picture_changed.mp4", EDITED, f"other pictures from {start}s to {end}s",
        "-i", source, *cover, "-filter_complex", overlay, "-map", "[v]", "-map", "0:a")
    add("07_speech_changed.mp4", EDITED, f"other speech from {start}s to {end}s",
        "-i", source, "-filter_complex", swapped, "-map", "0:v", "-map", "[s]")
    add("08_both_changed.mp4", EDITED, f"other pictures and speech from {start}s to {end}s",
        "-i", source, *cover, "-filter_complex", f"{overlay};{swapped}", "-map", "[v]", "-map", "[s]")

    def part(label: str, begin: float, stop: float) -> str:
        return (f"[0:v]trim={begin}:{stop},setpts=PTS-STARTPTS,fps={rate},setsar=1[v{label}];"
                f"[0:a]atrim={begin}:{stop},asetpts=PTS-STARTPTS,aformat=sample_rates=44100:channel_layouts=stereo[a{label}];")

    extra = ["-f", "lavfi", "-i", f"testsrc2=size={width}x{height}:rate={rate}:duration=10",
             "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=44100:duration=10"]
    inserted = (part("1", 0, start) + part("2", start, duration) +
                "[1:v]setsar=1[vx];[2:a]aformat=sample_rates=44100:channel_layouts=stereo[ax];"
                "[v1][a1][vx][ax][v2][a2]concat=n=3:v=1:a=1[v][a]")
    add("09_part_inserted.mp4", EDITED, f"10s of new footage at {start}s",
        "-i", source, *extra, "-filter_complex", inserted, "-map", "[v]", "-map", "[a]")
    removed = part("1", 0, start) + part("2", end, duration) + "[v1][a1][v2][a2]concat=n=2:v=1:a=1[v][a]"
    add("10_part_removed.mp4", EDITED, f"{start}s to {end}s cut out",
        "-i", source, "-filter_complex", removed, "-map", "[v]", "-map", "[a]")

    add("11_trimmed.mp4", EDITED, "only the first 60%", "-i", source, "-t", round(duration * 0.6, 2))
    add("12_no_sound.mp4", EDITED, "sound removed", "-i", source, "-an")
    add("13_faster.mp4", EDITED, "played 1.25 times faster",
        "-i", source, "-vf", "setpts=PTS/1.25", "-af", "atempo=1.25")
    add("14_unrelated.mp4", OTHER, "generated picture and tones",
        "-f", "lavfi", "-i", f"mandelbrot=size={width}x{height}:rate=24",
        "-f", "lavfi", "-i", "aevalsrc='0.3*sin(2*PI*(300+200*mod(floor(t*3),5))*t)*lt(mod(t,7),6)':s=16000",
        "-t", round(duration, 2))
    return made


def check(source: Path, folder: Path, made: Dict[str, Tuple[str, str]]) -> List[str]:
    """Compare each variant with the source as the app would, and return the files it gets wrong."""
    sys.path.insert(0, str(ROOT))
    from src.services.video_processing.app.processors.chunker import build_chunks, looks_like_copy

    original = build_chunks(str(source))
    wrong = []
    print(f"\n{'file':24} {'really':10} {'reported as':12}")
    for name, (relation, _) in made.items():
        path = folder / name
        if path.read_bytes() == source.read_bytes():
            verdict = SAME
        else:
            verdict = COPY if looks_like_copy(build_chunks(str(path)), original) else "not a copy"
        right = verdict == relation or (verdict == "not a copy" and relation in (EDITED, OTHER))
        if not right:
            wrong.append(name)
        print(f"{name:24} {relation:10} {verdict:12} {'' if right else '<- wrong'}")
    return wrong


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "test_videos")
    parser.add_argument("--check", action="store_true", help="report what duplicate detection says about each file")
    arguments = parser.parse_args()
    if not arguments.source.is_file():
        raise SystemExit(f"No such file: {arguments.source}")

    made = make(arguments.source, arguments.out)
    lines = [f"Variants of {arguments.source.name}", ""]
    lines += [f"{name:24} {relation:10} {change}" for name, (relation, change) in made.items()]
    (arguments.out / "README.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    if arguments.check:
        check(arguments.source, arguments.out, made)


if __name__ == "__main__":
    main()
