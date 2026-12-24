"""SQLite in WAL mode. One connection, one lock: writes are short and rare."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

MIGRATIONS = [
    """
    CREATE TABLE project (id TEXT PRIMARY KEY, title TEXT NOT NULL, language TEXT NOT NULL, voice_engine TEXT NOT NULL, voice_id TEXT NOT NULL,
        settings_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE block (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES project(id) ON DELETE CASCADE, position INTEGER NOT NULL, text TEXT NOT NULL,
        voice_engine TEXT, voice_id TEXT, pause_ms INTEGER NOT NULL DEFAULT 600, active_take_id TEXT, pinned INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX block_order ON block(project_id, position);
    CREATE TABLE take (id TEXT PRIMARY KEY, block_id TEXT NOT NULL, text TEXT NOT NULL, spoken_text TEXT NOT NULL, request_key TEXT NOT NULL, engine TEXT NOT NULL, model TEXT,
        voice_id TEXT NOT NULL, settings_json TEXT NOT NULL, timings_json TEXT NOT NULL, timing_kind TEXT NOT NULL, duration REAL NOT NULL, lufs REAL,
        path TEXT NOT NULL, source TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
    CREATE INDEX take_block ON take(block_id, created_at);
    CREATE TABLE render (id TEXT PRIMARY KEY, title TEXT NOT NULL, language TEXT NOT NULL, voices TEXT NOT NULL, engines TEXT NOT NULL, models TEXT NOT NULL DEFAULT '',
        preset TEXT NOT NULL DEFAULT '', snapshot_json TEXT NOT NULL, duration REAL NOT NULL, path TEXT NOT NULL, created_at TEXT NOT NULL, deleted_at TEXT);
    CREATE INDEX render_new ON render(created_at DESC);
    CREATE VIRTUAL TABLE render_search USING fts5(render_id UNINDEXED, title, script, voices, tokenize = "unicode61 remove_diacritics 0 categories 'L* N* Co Mn Mc'");
    CREATE TABLE preset (id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, values_json TEXT NOT NULL);
    CREATE TABLE lexicon (language TEXT NOT NULL, written TEXT NOT NULL, spoken TEXT NOT NULL, position INTEGER NOT NULL, PRIMARY KEY (language, written));
    CREATE TABLE favourite (engine TEXT NOT NULL, voice_id TEXT NOT NULL, PRIMARY KEY (engine, voice_id));
    CREATE TABLE voice_fact (voice_key TEXT PRIMARY KEY, hz INTEGER, print_json TEXT NOT NULL);
    """,
]


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA synchronous = NORMAL")
        self._db.execute("PRAGMA foreign_keys = ON")
        self._migrate()

    def _migrate(self) -> None:
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise RuntimeError("This data was made by a newer Fab Voice Studio. Update the app to open it.")
        if 0 < version < len(MIGRATIONS):
            with sqlite3.connect(self.path.with_name(f"{self.path.stem}.before-v{len(MIGRATIONS)}.db")) as copy:
                self._db.backup(copy)
        for n in range(version, len(MIGRATIONS)):
            self._db.executescript(f"BEGIN; {MIGRATIONS[n]} PRAGMA user_version = {n + 1}; COMMIT;")

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    def rows(self, sql: str, *args: object) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def close(self) -> None:
        with self._lock:
            self._db.close()
