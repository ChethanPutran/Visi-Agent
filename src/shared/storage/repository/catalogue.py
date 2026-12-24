"""The catalogue: a SQLite database with one record per video.

Details and processing status are stored as JSON in separate columns, so saving one never overwrites the other.
"""
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import List, Optional

from src.services.video_processing.app.contracts.schemas import VideoProcessingStatus
from src.shared.contracts.video_metadata import VideoMetadata

SCHEMA_VERSION = 1
LOCK_TIMEOUT_SECONDS = 10

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    id          TEXT PRIMARY KEY,
    uploaded_at TEXT NOT NULL,
    metadata    TEXT NOT NULL,
    processing  TEXT
) STRICT;
"""


class Catalogue:
    def __init__(self, database: Path):
        self._database = database
        database.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise RuntimeError(f"{database} was made by a newer version of the app. Update the app to use it.")
            db.execute(SCHEMA)
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _connect(self) -> sqlite3.Connection:
        # One short connection per operation, so any thread or process can use the catalogue
        return sqlite3.connect(self._database, timeout=LOCK_TIMEOUT_SECONDS)

    def save_metadata(self, metadata: VideoMetadata) -> None:
        """Add a video, or replace the details of an existing one."""
        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT INTO videos (id, uploaded_at, metadata) VALUES (?, ?, ?) "
                "ON CONFLICT (id) DO UPDATE SET uploaded_at = excluded.uploaded_at, metadata = excluded.metadata",
                (metadata.id, metadata.upload_time.isoformat(), metadata.model_dump_json()))

    def add_if_missing(self, metadata: VideoMetadata, status: Optional[VideoProcessingStatus]) -> bool:
        """Add a video with its status. Returns False, changing nothing, if it is already recorded."""
        with closing(self._connect()) as db, db:
            added = db.execute(
                "INSERT OR IGNORE INTO videos (id, uploaded_at, metadata, processing) VALUES (?, ?, ?, ?)",
                (metadata.id, metadata.upload_time.isoformat(), metadata.model_dump_json(),
                 status.model_dump_json() if status else None))
            return added.rowcount == 1

    def get_metadata(self, video_id: str) -> Optional[VideoMetadata]:
        with closing(self._connect()) as db:
            row = db.execute("SELECT metadata FROM videos WHERE id = ?", (video_id,)).fetchone()
        return VideoMetadata.model_validate_json(row[0]) if row else None

    def list_metadata(self) -> List[VideoMetadata]:
        """All videos, newest upload first."""
        with closing(self._connect()) as db:
            rows = db.execute("SELECT metadata FROM videos ORDER BY uploaded_at DESC, id").fetchall()
        return [VideoMetadata.model_validate_json(row[0]) for row in rows]

    def set_status(self, video_id: str, status: Optional[VideoProcessingStatus]) -> None:
        """Save the processing status. Raises LookupError if the video is not recorded."""
        with closing(self._connect()) as db, db:
            changed = db.execute("UPDATE videos SET processing = ? WHERE id = ?",
                                 (status.model_dump_json() if status else None, video_id))
            if changed.rowcount == 0:
                raise LookupError(f"Video {video_id} does not exist; it may have been deleted")

    def get_status(self, video_id: str) -> Optional[VideoProcessingStatus]:
        with closing(self._connect()) as db:
            row = db.execute("SELECT processing FROM videos WHERE id = ?", (video_id,)).fetchone()
        return VideoProcessingStatus.model_validate_json(row[0]) if row and row[0] else None

    def list_unfinished(self) -> List[VideoProcessingStatus]:
        """Statuses of videos that are queued or being processed."""
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT processing FROM videos WHERE json_extract(processing, '$.status') = 'processing' "
                "OR json_extract(processing, '$.current_stage') = 'queued'").fetchall()
        return [VideoProcessingStatus.model_validate_json(row[0]) for row in rows]

    def delete(self, video_id: str) -> None:
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM videos WHERE id = ?", (video_id,))
