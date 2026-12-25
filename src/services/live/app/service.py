"""Live video: short pieces from a camera, transcribed as they arrive and searchable while it runs.

The delay stays bounded because only a few pieces may wait for transcription; when more arrive, the
oldest is skipped and shown as a gap. Skipped pieces are still part of the recording.
"""
import asyncio
import re
import shutil
import subprocess
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

import numpy as np
from fastapi import UploadFile
from starlette.datastructures import Headers

from src.services.video_processing.app.processors.chunker import frame_at
from src.shared.contracts.video_metadata import VideoPolicy
from src.shared.logging.logger import get_logger

logger = get_logger(__name__)

MOST_WAITING = 2  # pieces queued for transcription; with 10 s pieces the delay stays near 30 s
MOST_PIECES = 720  # two hours
NOW_SECONDS = 60
MOST_LINES = 40
NO_SPEECH = 0.6  # above this, Whisper is likely writing words for noise

Transcribe = Callable[[str], List[Dict[str, Any]]]


class NoSession(Exception):
    """The live session is over or never started."""


class TooLong(Exception):
    """The session has reached its longest length."""


@dataclass
class Piece:
    number: int
    start: float
    end: float
    path: Path


@dataclass
class Session:
    id: str
    folder: Path
    pieces: List[Piece] = field(default_factory=list)
    waiting: Deque[Piece] = field(default_factory=deque)
    said: List[Dict[str, Any]] = field(default_factory=list)
    gaps: List[Dict[str, Any]] = field(default_factory=list)
    vectors: List[List[float]] = field(default_factory=list)  # of `said`, made when first searched
    heard_until: float = 0.0
    worker: Optional[asyncio.Task] = None


def clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def time_window(question: str) -> Optional[float]:
    """How many seconds back the question asks about, or None if it does not say."""
    asked = re.search(r"\b(?:last|past)\s+(\d+)?\s*(second|minute)s?\b", question, re.IGNORECASE)
    if asked:
        return float(asked[1] or 1) * (60 if asked[2].lower() == "minute" else 1)
    if re.search(r"\b(now|just|currently|happening)\b", question, re.IGNORECASE):
        return NOW_SECONDS
    return None


class LiveService:
    """One live session at a time: the program has one user and one camera."""

    def __init__(self, folder: Path, transcribe: Transcribe, embeddings: Any, llm_service: Any, video_service: Any):
        self.folder = Path(folder)
        self.transcribe = transcribe
        self.embeddings = embeddings
        self.llm = llm_service
        self.videos = video_service
        self.session: Optional[Session] = None
        shutil.rmtree(self.folder, ignore_errors=True)  # left by a run that stopped during a session

    def start(self, policy: VideoPolicy) -> str:
        if self.session:
            self._discard(self.session)
        session_id = str(uuid.uuid4())
        self.session = Session(session_id, self.folder / session_id)
        self.session.folder.mkdir(parents=True)
        self.llm.gate.temporary[session_id] = policy
        return session_id

    def set_policy(self, session_id: str, policy: VideoPolicy) -> None:
        self._get(session_id)
        self.llm.gate.temporary[session_id] = policy

    def policy(self, session_id: str) -> VideoPolicy:
        return self.llm.gate.temporary[session_id]

    async def add(self, session_id: str, number: int, start: float, seconds: float, data: bytes) -> Dict[str, Any]:
        session = self._get(session_id)
        if len(session.pieces) >= MOST_PIECES:
            raise TooLong("The live session has reached two hours. Stop it and start another.")
        if session.pieces and number <= session.pieces[-1].number:
            return self.status(session_id)  # sent twice
        end_before = session.pieces[-1].end if session.pieces else 0.0
        if start - end_before > 2:
            session.gaps.append({"start": end_before, "end": start, "why": "nothing arrived from the camera"})
        piece = Piece(number, start, start + seconds, session.folder / f"{number:05d}.webm")
        await asyncio.to_thread(piece.path.write_bytes, data)
        session.pieces.append(piece)
        session.waiting.append(piece)
        while len(session.waiting) > MOST_WAITING:
            skipped = session.waiting.popleft()
            session.gaps.append({"start": skipped.start, "end": skipped.end, "why": "skipped to keep up"})
        if session.worker is None or session.worker.done():
            session.worker = asyncio.create_task(self._listen(session))
        return self.status(session_id)

    async def _listen(self, session: Session) -> None:
        while session.waiting and self.session is session:
            piece = session.waiting.popleft()
            try:
                segments = await asyncio.to_thread(self.transcribe, str(piece.path))
            except Exception as e:
                logger.warning(f"Could not transcribe a live piece: {type(e).__name__}")
                session.gaps.append({"start": piece.start, "end": piece.end, "why": "could not be read"})
                continue
            session.said += [
                {"start": round(piece.start + s["start"], 1), "end": round(min(piece.start + s["end"], piece.end), 1),
                 "text": s["text"].strip()}
                for s in segments if s["text"].strip() and s.get("no_speech_prob", 0) <= NO_SPEECH]
            session.heard_until = piece.end

    def status(self, session_id: str) -> Dict[str, Any]:
        session = self._get(session_id)
        received = session.pieces[-1].end if session.pieces else 0.0
        behind = received - max([session.heard_until] + [g["end"] for g in session.gaps])
        return {"session_id": session.id, "policy": self.policy(session_id).value, "received": round(received, 1),
                "behind": round(max(behind, 0.0), 1), "said": session.said, "gaps": session.gaps}

    async def ask(self, session_id: str, question: str) -> Dict[str, Any]:
        session = self._get(session_id)
        now = session.pieces[-1].end if session.pieces else 0.0
        window = time_window(question)
        if window is not None:
            lines = [s for s in session.said if s["end"] >= now - window][-MOST_LINES:]
        else:
            lines = await asyncio.to_thread(self._closest, session, question)
        gaps = [g for g in session.gaps if window is None or g["end"] >= now - window]
        frame = None
        if window is not None and self.policy(session_id) == VideoPolicy.FULL and session.pieces:
            frame = await asyncio.to_thread(self._latest_frame, session.pieces[-1])
        answer = await self.llm.answer_live(session_id, question, self._written(lines, gaps), frame, clock(now))
        return {"answer": answer, "lines": lines}

    async def stop(self, session_id: str, keep: bool) -> Optional[str]:
        """End the session. A kept recording joins the library; otherwise nothing of it remains."""
        session = self._get(session_id)
        policy = self.policy(session_id)
        session.waiting.clear()
        try:
            if not keep or not session.pieces:
                return None
            recording = await asyncio.to_thread(self._join, session)
            with open(recording, "rb") as file:
                name = f"live-{datetime.now():%Y-%m-%d-%H%M%S}.mp4"
                upload = await self.videos.upload_video(
                    UploadFile(file, filename=name, headers=Headers({"content-type": "video/mp4"})), policy)
            await self.videos.queue_upload(upload, True)
            return upload.metadata.id
        except Exception:
            keep = None  # the pieces are all there is of the recording: leave them for another try
            raise
        finally:
            if keep is not None:
                self._discard(session)

    def _get(self, session_id: str) -> Session:
        if not self.session or self.session.id != session_id:
            raise NoSession("The live session has ended. Start it again.")
        return self.session

    def _discard(self, session: Session) -> None:
        self.llm.gate.temporary.pop(session.id, None)
        shutil.rmtree(session.folder, ignore_errors=True)
        if self.session is session:
            self.session = None

    def _closest(self, session: Session, question: str) -> List[Dict[str, Any]]:
        """The lines nearest the question in meaning, and the latest few, in time order."""
        if len(session.said) <= MOST_LINES:
            return list(session.said)
        new = session.said[len(session.vectors):]
        session.vectors += self.embeddings.embed_documents([s["text"] for s in new])
        vectors = np.array(session.vectors[:len(session.said)])
        wanted = np.array(self.embeddings.embed_query(question))
        scores = vectors @ wanted / (np.linalg.norm(vectors, axis=1) * np.linalg.norm(wanted) + 1e-9)
        chosen = set(np.argsort(-scores)[:MOST_LINES - 5]) | set(range(len(vectors) - 5, len(vectors)))
        return [session.said[i] for i in sorted(chosen)]

    @staticmethod
    def _written(lines: List[Dict[str, Any]], gaps: List[Dict[str, Any]]) -> str:
        entries: List[Tuple[float, str]] = [(s["start"], f"[{clock(s['start'])}] {s['text']}") for s in lines]
        entries += [(g["start"], f"[{clock(g['start'])}-{clock(g['end'])}] (not heard: {g['why']})") for g in gaps]
        return "\n".join(text for _, text in sorted(entries))

    @staticmethod
    def _latest_frame(piece: Piece) -> Optional[bytes]:
        for at in (max(piece.end - piece.start - 1, 0), 0):
            try:
                return frame_at(str(piece.path), at, 1280)
            except RuntimeError:
                continue
        return None

    @staticmethod
    def _join(session: Session) -> Path:
        listing = session.folder / "pieces.txt"
        listing.write_text("".join(f"file '{piece.path.resolve()}'\n" for piece in session.pieces))
        joined = session.folder / "recording.mp4"
        done = subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-vf",
             "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
             "-c:a", "aac", str(joined)], capture_output=True, timeout=900)
        if done.returncode != 0:
            raise RuntimeError("The pieces of the recording could not be joined")
        return joined
