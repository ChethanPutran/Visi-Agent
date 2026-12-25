"""The catalogue: a SQLite database with one record per video, its chunks, the processing jobs still to be done, and
what was sent to the model.

Details and processing status are stored as JSON in separate columns, so saving one never overwrites the other.
"""
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import List, NamedTuple, Optional, Sequence, Tuple

from src.services.video_processing.app.contracts.schemas import VideoProcessingStatus
from src.shared.contracts.chunks import Chunk, Track
from src.shared.contracts.video_metadata import VideoMetadata, VideoPolicy

SCHEMA_VERSION = 5
LOCK_TIMEOUT_SECONDS = 10

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    id          TEXT PRIMARY KEY,
    uploaded_at TEXT NOT NULL,
    metadata    TEXT NOT NULL,
    processing  TEXT
) STRICT;
CREATE TABLE IF NOT EXISTS jobs (
    video_id TEXT PRIMARY KEY,
    vision   INTEGER NOT NULL,
    state    TEXT NOT NULL CHECK (state IN ('queued', 'running')),
    attempts INTEGER NOT NULL DEFAULT 0,
    added_at TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS chunk_sets (
    video_id TEXT PRIMARY KEY,
    chunker  INTEGER NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS chunks (
    video_id    TEXT NOT NULL,
    track       TEXT NOT NULL CHECK (track IN ('speech', 'picture', 'sound')),
    position    INTEGER NOT NULL,
    start       REAL NOT NULL,
    "end"       REAL NOT NULL,
    fingerprint TEXT NOT NULL,
    PRIMARY KEY (video_id, track, position)
) STRICT;
CREATE TABLE IF NOT EXISTS sent (
    at       TEXT NOT NULL,
    video_id TEXT NOT NULL,
    what     TEXT NOT NULL
) STRICT;
CREATE TABLE IF NOT EXISTS summary_cache (
    video_id TEXT PRIMARY KEY,
    key      TEXT NOT NULL,
    summary  TEXT NOT NULL
) STRICT;
"""


class Job(NamedTuple):
    """A job a worker has taken. `attempts` counts this run."""

    vision: bool
    attempts: int


class Catalogue:
    def __init__(self, database: Path):
        self._database = database
        database.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise RuntimeError(f"{database} was made by a newer version of the app. Update the app to use it.")
            # Every statement only adds what is missing, so this also upgrades an older database
            if 0 < version < 4:
                # Chunks are made from the video, so drop them and let them be made again
                db.executescript("DROP TABLE IF EXISTS chunks; DROP TABLE IF EXISTS chunk_sets;")
            db.executescript(SCHEMA)
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _connect(self) -> sqlite3.Connection:
        # One short connection per operation, so any thread or process can use the catalogue
        return sqlite3.connect(self._database, timeout=LOCK_TIMEOUT_SECONDS)

    def save_metadata(self, metadata: VideoMetadata) -> None:
        """Add a video, or replace the details of an existing one. Keeps the policy of an existing one."""
        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT INTO videos (id, uploaded_at, metadata) VALUES (?, ?, ?) "
                "ON CONFLICT (id) DO UPDATE SET uploaded_at = excluded.uploaded_at, "
                # Only set_policy changes it, so that saving details read earlier cannot loosen it
                "metadata = json_set(excluded.metadata, '$.policy', "
                "coalesce(json_extract(videos.metadata, '$.policy'), 'private'))",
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

    def set_policy(self, video_id: str, policy: VideoPolicy) -> bool:
        """Returns False if the video is not recorded."""
        with closing(self._connect()) as db, db:
            changed = db.execute("UPDATE videos SET metadata = json_set(metadata, '$.policy', ?) WHERE id = ?",
                                 (policy.value, video_id))
            return changed.rowcount == 1

    def record_call(self, video_ids: Sequence[str], what: str, daily_limit: int) -> bool:
        """Note one model call, with a row for each video it sends. Returns False, noting nothing, if today's limit
        is used up. Rows of one call share their time, which is how calls are counted.
        """
        now = datetime.now()
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")  # so that two calls cannot both take the last place
            used = db.execute("SELECT count(DISTINCT at) FROM sent WHERE date(at) = ?",
                              (now.date().isoformat(),)).fetchone()[0]
            if used >= daily_limit:
                return False
            db.executemany("INSERT INTO sent (at, video_id, what) VALUES (?, ?, ?)",
                           [(now.isoformat(), video_id, what) for video_id in video_ids])
            return True

    def calls_today(self) -> int:
        with closing(self._connect()) as db:
            return db.execute("SELECT count(DISTINCT at) FROM sent WHERE date(at) = ?",
                              (datetime.now().date().isoformat(),)).fetchone()[0]

    def sent_log(self) -> List[Tuple[str, str]]:
        """(video ID, kind of data) for every video in every model call, oldest first. Kept after a video is deleted."""
        with closing(self._connect()) as db:
            return db.execute("SELECT video_id, what FROM sent ORDER BY rowid").fetchall()

    def cached_summary(self, video_id: str, key: Optional[str] = None) -> Optional[str]:
        with closing(self._connect()) as db:
            row = db.execute("SELECT key, summary FROM summary_cache WHERE video_id = ?", (video_id,)).fetchone()
        return row[1] if row and key in (None, row[0]) else None

    def cache_summary(self, video_id: str, key: str, summary: str) -> None:
        with closing(self._connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO summary_cache (video_id, key, summary) VALUES (?, ?, ?)",
                       (video_id, key, summary))

    def forget_summary(self, video_id: str) -> None:
        """Drop the kept summary, when the video it describes has changed."""
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM summary_cache WHERE video_id = ?", (video_id,))

    def find_by_hash(self, content_hash: str) -> List[VideoMetadata]:
        """Videos with exactly this file content, earliest first."""
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT metadata FROM videos WHERE json_extract(metadata, '$.content_hash') = ? "
                "ORDER BY uploaded_at, id", (content_hash,)).fetchall()
        return [VideoMetadata.model_validate_json(row[0]) for row in rows]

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
            db.execute("DELETE FROM jobs WHERE video_id = ?", (video_id,))
            db.execute("DELETE FROM chunks WHERE video_id = ?", (video_id,))
            db.execute("DELETE FROM chunk_sets WHERE video_id = ?", (video_id,))
            db.execute("DELETE FROM summary_cache WHERE video_id = ?", (video_id,))
            db.execute("DELETE FROM videos WHERE id = ?", (video_id,))

    def save_chunks(self, video_id: str, chunks: List[Chunk], chunker: int) -> None:
        """Replace a video's chunks. Raises LookupError if the video is not recorded."""
        with closing(self._connect()) as db, db:
            # Writing first locks the database, so the video cannot be deleted before the chunks are in
            db.execute("INSERT OR REPLACE INTO chunk_sets (video_id, chunker) VALUES (?, ?)", (video_id, chunker))
            if db.execute("SELECT 1 FROM videos WHERE id = ?", (video_id,)).fetchone() is None:
                raise LookupError(f"Video {video_id} does not exist; it may have been deleted")
            db.execute("DELETE FROM chunks WHERE video_id = ?", (video_id,))
            db.executemany(
                'INSERT INTO chunks (video_id, track, position, start, "end", fingerprint) VALUES (?, ?, ?, ?, ?, ?)',
                [(video_id, c.track.value, c.position, c.start, c.end, c.fingerprint) for c in chunks])

    def has_chunks(self, video_id: str, chunker: int) -> bool:
        """True if this chunker version has already been run, even if it found no chunks."""
        with closing(self._connect()) as db:
            return db.execute("SELECT 1 FROM chunk_sets WHERE video_id = ? AND chunker = ?",
                              (video_id, chunker)).fetchone() is not None

    def get_chunks(self, video_id: str) -> List[Chunk]:
        """Speech, sound, then picture chunks, each in order."""
        with closing(self._connect()) as db:
            rows = db.execute(
                'SELECT track, position, start, "end", fingerprint FROM chunks WHERE video_id = ? '
                "ORDER BY track DESC, position", (video_id,)).fetchall()
        return [Chunk(track=Track(t), position=p, start=a, end=b, fingerprint=f) for t, p, a, b, f in rows]

    def add_job(self, video_id: str, vision: bool) -> bool:
        """Queue a video, starting its attempts again. Returns False if it is being processed now."""
        with closing(self._connect()) as db, db:
            added = db.execute(
                "INSERT INTO jobs (video_id, vision, state, added_at) VALUES (?, ?, 'queued', ?) "
                "ON CONFLICT (video_id) DO UPDATE SET vision = excluded.vision, attempts = 0 WHERE state = 'queued'",
                (video_id, vision, datetime.now().isoformat()))
            return added.rowcount == 1

    def claim_job(self, video_id: str) -> Optional[Job]:
        """Take a queued job. Returns None if there is none, so a repeated queue message does nothing."""
        with closing(self._connect()) as db, db:
            row = db.execute(
                "UPDATE jobs SET state = 'running', attempts = attempts + 1 "
                "WHERE video_id = ? AND state = 'queued' RETURNING vision, attempts", (video_id,)).fetchone()
        return Job(bool(row[0]), row[1]) if row else None

    def finish_job(self, video_id: str) -> None:
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM jobs WHERE video_id = ?", (video_id,))

    def has_job(self, video_id: str) -> bool:
        with closing(self._connect()) as db:
            return db.execute("SELECT 1 FROM jobs WHERE video_id = ?", (video_id,)).fetchone() is not None

    def queued_jobs(self) -> List[str]:
        """Video IDs waiting to be processed, oldest first."""
        with closing(self._connect()) as db:
            rows = db.execute("SELECT video_id FROM jobs WHERE state = 'queued' ORDER BY added_at").fetchall()
        return [row[0] for row in rows]

    def recover_jobs(self, max_attempts: int) -> Tuple[List[str], List[str]]:
        """Deal with jobs that were running when the server stopped.

        Returns the video IDs queued again, and those given up after `max_attempts` runs.
        """
        with closing(self._connect()) as db, db:
            abandoned = db.execute(
                "DELETE FROM jobs WHERE state = 'running' AND attempts >= ? RETURNING video_id",
                (max_attempts,)).fetchall()
            requeued = db.execute(
                "UPDATE jobs SET state = 'queued' WHERE state = 'running' RETURNING video_id").fetchall()
        return [row[0] for row in requeued], [row[0] for row in abandoned]
