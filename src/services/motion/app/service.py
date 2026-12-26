"""Activity packs run over the videos in the library. The last report of each video is kept with it."""
import asyncio
import json
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import engine
from .packs import load
from src.shared.storage.repository.video_repository import VideoRepository


class NoSuchVideo(Exception):
    pass


class MotionService:
    def __init__(self, repository: VideoRepository, own_packs: Optional[Path] = None) -> None:
        self.repository = repository
        self.packs = load(own_packs)
        self._one_at_a_time = asyncio.Lock()  # each run holds frames in memory

    def activities(self) -> List[Dict[str, Any]]:
        return [{"name": p.name, "title": p.title, "version": p.version, "description": p.description,
                 "experimental": p.experimental, "markings": [{"name": m.name, "kind": m.kind, "points": m.points, "ask": m.ask}
                                                              for m in p.markings]}
                for p in self.packs.values()]

    async def _video(self, video_id: str) -> Any:
        metadata = await self.repository.get_video_metadata(video_id)
        if metadata is None:
            raise NoSuchVideo("Video not found")
        return metadata

    async def analyse(self, video_id: str, pack: str, markings: Dict[str, List[List[float]]], start: float = 0,
                      end: Optional[float] = None, predict_at: Optional[float] = None) -> Dict[str, Any]:
        metadata = await self._video(video_id)
        if pack not in self.packs:
            raise engine.CannotAnalyse(f"There is no activity called {pack}.")
        async with self._one_at_a_time:
            report = await asyncio.to_thread(
                engine.analyse, metadata.storage_path, self.packs[pack], markings, start, end, predict_at)
        await self.repository.storage.save_file(BytesIO(json.dumps(report).encode("utf-8")), f"motion/{video_id}.json")
        return report

    async def last_report(self, video_id: str) -> Optional[Dict[str, Any]]:
        await self._video(video_id)
        path = f"motion/{video_id}.json"
        if not await self.repository.storage.file_exists(path):
            return None
        with await self.repository.storage.get_file(path) as file:
            return json.loads(file.read())
