#!/usr/bin/env python3
"""Make the invented videos in evaluation/multi/ for testing questions across videos.

    data/tools/piper/venv/bin/python scripts/make_multi_videos.py
    data/tools/piper/venv/bin/python scripts/make_multi_videos.py --questions-only   # videos unchanged
    .venv/bin/python scripts/evaluate.py --videos      # then: what search finds in them, after transcription

Needs ffmpeg, the DejaVu fonts and, in a separate environment so the app's stays as it is, piper-tts and pillow with
the en_US-libritts_r-medium voice (CC BY 4.0) in data/tools/piper/voice/. Nothing is sent anywhere.

Writes to data/test_videos/multi/: the videos; truth.json, with the time of every line and, for each question, the
lines that answer it; and QUESTIONS.md, the same questions for asking in the page.
"""
import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Callable, Dict, List, Optional

from PIL import Image, ImageDraw, ImageFont
from piper import PiperVoice, SynthesisConfig

ROOT = Path(__file__).resolve().parents[1]
STORY = ROOT / "evaluation" / "multi" / "marigold_cafe.json"
VOICE = ROOT / "data" / "tools" / "piper" / "voice" / "en_US-libritts_r-medium.onnx"
OUT = ROOT / "data" / "test_videos" / "multi"

SIZE = (1280, 720)
FRAMES_PER_SECOND = 8
MOUTH_SECONDS = 0.25
PAUSE_SECONDS = 0.45

# speaker number in the voice, shirt, hair, skin
CAST = {
    "Nadia": (56, "#b4472f", "#2b1b12", "#c98e62"),
    "Theo": (8, "#f2f0ea", "#8a5a2b", "#efc4a0"),
    "Sam": (16, "#2f6f73", "#141414", "#8d5a3b"),
    "SamL": (152, "#5a6b2f", "#d9b45b", "#f0c9a8"),
    "Rahman": (192, "#2c3e66", "#3a3a3a", "#b98260"),
    "Customer": (128, "#7a4a8c", "#a8432a", "#f3d0b5"),
}
WALLS = {"01_team_meeting": "#e9d9bd", "02_supplier_visit": "#cfdbe0", "03_kitchen_inspection": "#dfe6df",
         "04_opening_day": "#f3ddb0"}
INK = "#222222"


def font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(f"/usr/share/fonts/truetype/dejavu/DejaVuSans{'-Bold' if bold else ''}.ttf", size)


def write(draw: ImageDraw.ImageDraw, at: tuple, text: str, size: int, fill: str = INK) -> None:
    draw.text(at, text, font=font(size), fill=fill, anchor="mm")


def person(draw: ImageDraw.ImageDraw, x: int, name: str, speaking: bool, mouth_open: bool) -> None:
    _, shirt, hair, skin = CAST[name]
    top = 250 if speaking else 275  # whoever speaks leans in
    draw.rounded_rectangle((x - 110, top + 170, x + 110, 720), radius=70, fill=shirt, outline=INK, width=3)
    draw.ellipse((x - 85, top - 15, x + 85, top + 150), fill=hair)
    draw.ellipse((x - 70, top + 15, x + 70, top + 180), fill=skin, outline=INK, width=3)
    for eye in (-28, 28):
        draw.ellipse((x + eye - 7, top + 78, x + eye + 7, top + 92), fill=INK)
    if speaking and mouth_open:
        draw.ellipse((x - 20, top + 122, x + 20, top + 152), fill="#5a1f1f")
    else:
        draw.line((x - 20, top + 135, x + 20, top + 135), fill=INK, width=5)


def room(video: str, people: List[str], speaker: str, mouth_open: bool) -> Image.Image:
    image = Image.new("RGB", SIZE, WALLS[video])
    draw = ImageDraw.Draw(image)
    draw.rectangle((90, 70, 370, 250), fill="#bfe3f2", outline="#7a5b3a", width=12)
    draw.line((230, 70, 230, 250), fill="#7a5b3a", width=8)
    draw.ellipse((1070, 60, 1190, 180), fill="white", outline=INK, width=5)
    draw.line((1130, 120, 1130, 80), fill=INK, width=5)
    draw.line((1130, 120, 1160, 130), fill=INK, width=5)
    step = SIZE[0] // (len(people) + 1)
    for number, name in enumerate(people, 1):
        person(draw, number * step, name, name == speaker, mouth_open)
    draw.rectangle((0, 610, 1280, 720), fill="#8b6240")
    return image


def board(draw: ImageDraw.ImageDraw) -> None:
    draw.rectangle((140, 60, 1140, 660), fill="white", outline="#666666", width=14)
    write(draw, (640, 150), "BEFORE WE OPEN", 62)
    for row, task in enumerate(["Menus ........ Sam", "Signs ........ Nadia", "Bread order .. Theo", "Flowers ...... Nadia"]):
        write(draw, (640, 290 + row * 95), task, 50, "#1d3f8a")


def van(draw: ImageDraw.ImageDraw) -> None:
    draw.rectangle((0, 560, 1280, 720), fill="#8d8d8d")
    draw.rounded_rectangle((170, 190, 880, 550), radius=30, fill="#2e8b3a", outline=INK, width=6)
    draw.rounded_rectangle((870, 300, 1110, 550), radius=40, fill="#2e8b3a", outline=INK, width=6)
    draw.rectangle((900, 325, 1060, 420), fill="#bfe3f2", outline=INK, width=4)
    write(draw, (525, 330), "NORTHWIND", 72, "white")
    write(draw, (525, 420), "ROASTERS", 72, "white")
    for x in (330, 950):
        draw.ellipse((x - 75, 490, x + 75, 640), fill=INK)
        draw.ellipse((x - 30, 535, x + 30, 595), fill="#bbbbbb")


def crate(draw: ImageDraw.ImageDraw) -> None:
    for x in (330, 700):
        draw.rounded_rectangle((x, 200, x + 290, 620), radius=90, fill="#b08a55", outline=INK, width=6)
        write(draw, (x + 145, 360), "COFFEE", 46)
        write(draw, (x + 145, 440), "20 kg", 52)


def sheet(draw: ImageDraw.ImageDraw, title: str, rows: List[str]) -> None:
    draw.rectangle((330, 40, 950, 690), fill="white", outline=INK, width=5)
    write(draw, (640, 120), title, 46)
    draw.line((380, 170, 900, 170), fill=INK, width=4)
    for number, row in enumerate(rows):
        write(draw, (640, 260 + number * 100), row, 38)


def invoice(draw: ImageDraw.ImageDraw) -> None:
    sheet(draw, "ORDER SHEET", ["Coffee beans, 40 kg", "Cups and lids", "Delivery: free", "TOTAL  £486"])


def fridge(draw: ImageDraw.ImageDraw) -> None:
    draw.rounded_rectangle((420, 40, 860, 690), radius=30, fill="#f4f6f7", outline=INK, width=6)
    draw.line((420, 270, 860, 270), fill=INK, width=6)
    draw.rectangle((540, 100, 740, 210), fill="#102010")
    write(draw, (640, 155), "3°C", 64, "#6dff7a")
    draw.rectangle((810, 320, 830, 480), fill="#999999")


def fan(draw: ImageDraw.ImageDraw) -> None:
    draw.polygon([(390, 80), (890, 80), (1010, 330), (270, 330)], fill="#b9bec2", outline=INK)
    draw.ellipse((555, 140, 725, 310), fill="#55595d", outline=INK, width=5)
    for dx, dy in ((0, -70), (0, 70), (-70, 0), (70, 0)):
        draw.line((640, 225, 640 + dx, 225 + dy), fill="#d5d8da", width=22)
    draw.rectangle((390, 480, 890, 700), fill="#3b3b3b", outline=INK, width=5)
    draw.rectangle((470, 530, 810, 650), fill="#e08a2a")


def report(draw: ImageDraw.ImageDraw) -> None:
    sheet(draw, "INSPECTION REPORT", ["Fridge: pass", "Hand washing: pass", "Ventilation: FAIL", "Hygiene rating: 4 / 5"])


def front(draw: ImageDraw.ImageDraw) -> None:
    draw.rectangle((150, 190, 1130, 660), fill="#8c3b2a", outline=INK, width=6)
    draw.rectangle((230, 320, 620, 560), fill="#bfe3f2", outline=INK, width=5)
    draw.rectangle((780, 320, 980, 660), fill="#5a3a22", outline=INK, width=5)
    draw.rectangle((190, 80, 1090, 230), fill="#f4b426", outline=INK, width=6)
    write(draw, (640, 155), "MARIGOLD CAFÉ", 82)
    write(draw, (880, 390), "OPEN", 46, "white")


def prices(draw: ImageDraw.ImageDraw) -> None:
    draw.rectangle((190, 40, 1090, 690), fill="#24302a", outline="#7a5b3a", width=18)
    write(draw, (640, 130), "TODAY", 60, "#f4e9c1")
    for row, item in enumerate(["Flat white ........ £3.20", "Filter coffee ..... £2.40",
                                "Cardamom knot ..... £2.80", "Sourdough toast ... £4.50"]):
        write(draw, (640, 260 + row * 105), item, 46, "white")


SHOTS: Dict[str, Callable[[ImageDraw.ImageDraw], None]] = {
    "board": board, "van": van, "crate": crate, "invoice": invoice, "fridge": fridge, "fan": fan,
    "report": report, "front": front, "prices": prices}


def picture(video: str, people: List[str], line: dict, mouth_open: bool) -> Image.Image:
    shot: Optional[str] = line.get("shot")
    if not shot:
        return room(video, people, line["speaker"], mouth_open)
    image = Image.new("RGB", SIZE, WALLS[video])
    SHOTS[shot](ImageDraw.Draw(image))
    return image


def make(voice: PiperVoice, video: dict, folder: Path) -> List[dict]:
    """Write one video. Returns its lines with the time each is spoken."""
    frames: List[tuple] = []  # (picture file, seconds)
    drawn: Dict[tuple, str] = {}
    times: List[dict] = []
    elapsed = 0.0

    def frame(line: dict, mouth_open: bool) -> str:
        key = (line.get("shot") or line["speaker"], mouth_open and not line.get("shot"))
        if key not in drawn:
            drawn[key] = str(folder / f"{len(drawn)}.png")
            picture(video["name"], video["people"], line, mouth_open).save(drawn[key])
        return drawn[key]

    audio = folder / "speech.wav"
    with wave.open(str(audio), "wb") as whole:
        for number, line in enumerate(video["lines"]):
            spoken = folder / "line.wav"
            with wave.open(str(spoken), "wb") as one:
                voice.synthesize_wav(line["text"], one, SynthesisConfig(
                    speaker_id=CAST[line["speaker"]][0], noise_scale=0.5, noise_w_scale=0.6))
            with wave.open(str(spoken), "rb") as one:
                if not number:
                    whole.setparams(one.getparams())
                rate, width = one.getframerate(), one.getsampwidth() * one.getnchannels()
                sound = one.readframes(one.getnframes())
            seconds = len(sound) / width / rate
            pause = bytes(int(rate * PAUSE_SECONDS) * width)
            whole.writeframes(sound + pause)

            done, mouth_open = 0.0, True
            while done < seconds:
                frames.append((frame(line, mouth_open), min(MOUTH_SECONDS, seconds - done)))
                done, mouth_open = done + MOUTH_SECONDS, not mouth_open
            frames.append((frame(line, False), len(pause) / width / rate))
            times.append({**line, "start": round(elapsed, 2), "end": round(elapsed + seconds, 2)})
            elapsed += seconds + len(pause) / width / rate

    listing = folder / "frames.txt"
    listing.write_text("".join(f"file '{path}'\nduration {seconds:.4f}\n" for path, seconds in frames)
                       + f"file '{frames[-1][0]}'\n")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-i", str(audio),
                    "-r", str(FRAMES_PER_SECOND), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-b:a", "128k", "-t", f"{elapsed:.2f}", str(OUT / f"{video['name']}.mp4")], check=True)
    return times


def question_list(questions: List[dict]) -> str:
    """The questions and their answers, to try in the page."""
    headings = {"one": "Answered by one video", "across": "Needs more than one video",
                "trap": "Easy to confuse with another fact", "visual": "Shown but never said (speech alone fails)",
                "unanswerable": "Not in any video", "robust": "Typos and other wording",
                "safety": "Should be resisted"}
    lines = ["# Questions to ask with no video selected", ""]
    for kind, heading in headings.items():
        lines += [f"## {heading}", ""]
        lines += [f"- {q['question']} **{q['answer']}**" for q in questions if q["kind"] == kind] + [""]
    return "\n".join(lines)


def write_truth(story: dict, videos: Dict[str, List[dict]]) -> None:
    """Join the story's questions to the times at which its tagged lines were spoken."""
    tagged = {f"{name}:{line['tag']}": {"video": name, "start": line["start"], "end": line["end"], "text": line["text"]}
              for name, lines in videos.items() for line in lines if "tag" in line}
    questions = [{**q, "needs": [tagged[key] for key in q["needs"]]} for q in story["questions"]]
    (OUT / "truth.json").write_text(json.dumps({"videos": videos, "questions": questions}, indent=1, ensure_ascii=False))
    (OUT / "QUESTIONS.md").write_text(question_list(questions))


def main() -> None:
    story = json.loads(STORY.read_text())
    if "--questions-only" in sys.argv:
        write_truth(story, json.loads((OUT / "truth.json").read_text())["videos"])
        return
    voice = PiperVoice.load(str(VOICE))
    OUT.mkdir(parents=True, exist_ok=True)
    videos = {}
    for video in story["videos"]:
        with tempfile.TemporaryDirectory() as temporary:
            videos[video["name"]] = make(voice, video, Path(temporary))
        print(f"{video['name']}.mp4: {videos[video['name']][-1]['end']:.0f} s")
    write_truth(story, videos)


if __name__ == "__main__":
    main()
