"""Moves documents in and out of the database. The only place that knows column names."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..domain.documents import Block, Preset, Script, Segment, Take, new_id
from ..domain.models import Timing, VoiceFacts, VoiceRef
from ..text.normalizer import nfc
from .database import Database, now


class Scripts:
    def __init__(self, db: Database) -> None:
        self._db = db

    def save(self, s: Script) -> None:
        extra = json.dumps(
            {"models": s.models, "values": s.values, "preset": s.preset, "loudness": s.loudness, "skipped": s.skipped},
            ensure_ascii=False,
        )
        at = now()
        with self._db.write() as w:
            w.execute(
                "INSERT INTO project VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title, voice_engine=excluded.voice_engine, voice_id=excluded.voice_id, settings_json=excluded.settings_json, updated_at=excluded.updated_at",
                (s.id, s.title, s.language, *s.voice, extra, at, at),
            )
            w.execute("DELETE FROM block WHERE project_id=?", (s.id,))
            w.executemany(
                "INSERT INTO block VALUES (?,?,?,?,?,?,?,?,?)",
                [
                    (
                        b.id,
                        s.id,
                        i,
                        b.text,
                        b.voice and b.voice.engine,
                        b.voice and b.voice.id,
                        b.pause_ms,
                        b.take_id,
                        int(b.pinned),
                    )
                    for i, b in enumerate(s.blocks)
                ],
            )

    def load(self, script_id: str) -> Script | None:
        found = self._db.rows("SELECT * FROM project WHERE id=?", script_id)
        if not found:
            return None
        p, extra = found[0], json.loads(found[0]["settings_json"])
        rows = self._db.rows("SELECT * FROM block WHERE project_id=? ORDER BY position", script_id)
        blocks = [
            Block(
                r["id"],
                r["text"],
                VoiceRef(r["voice_engine"], r["voice_id"]) if r["voice_engine"] else None,
                r["pause_ms"],
                r["active_take_id"],
                bool(r["pinned"]),
            )
            for r in rows
        ]
        return Script(
            p["id"],
            p["title"],
            p["language"],
            VoiceRef(p["voice_engine"], p["voice_id"]),
            blocks or [Block(new_id())],
            extra.get("models", {}),
            extra.get("values", {}),
            extra.get("preset", ""),
            extra.get("loudness", "podcast"),
            extra.get("skipped", []),
        )

    def recent(self, language: str | None = None, limit: int = 20) -> list[tuple[str, str, str, str]]:
        """id, title, language, updated_at"""
        rows = self._db.rows(
            "SELECT id, title, language, updated_at FROM project WHERE ? IS NULL OR language=? ORDER BY updated_at DESC LIMIT ?",
            language,
            language,
            limit,
        )
        return [tuple(r) for r in rows]  # type: ignore[misc]

    def delete(self, script_id: str) -> None:
        with self._db.write() as w:
            w.execute("DELETE FROM project WHERE id=?", (script_id,))


class Takes:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(self, t: Take) -> None:
        with self._db.write() as w:
            w.execute(
                "INSERT INTO take VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    t.id,
                    t.block_id,
                    t.text,
                    t.spoken_text,
                    t.key,
                    t.voice.engine,
                    t.model,
                    t.voice.id,
                    json.dumps(t.values),
                    json.dumps(t.timings),
                    t.kind,
                    t.duration,
                    t.lufs,
                    str(t.path),
                    t.source,
                    now(),
                ),
            )

    def of(self, block_ids: list[str]) -> dict[str, list[Take]]:
        out: dict[str, list[Take]] = {b: [] for b in block_ids}
        for i in range(0, len(block_ids), 500):
            part = block_ids[i : i + 500]
            for r in self._db.rows(
                f"SELECT * FROM take WHERE block_id IN ({','.join('?' * len(part))}) ORDER BY created_at, rowid", *part
            ):
                if Path(r["path"]).exists():
                    out[r["block_id"]].append(self._take(r))
        return out

    @staticmethod
    def _take(r: Any) -> Take:
        times = [Timing(*t) for t in json.loads(r["timings_json"])]
        return Take(
            r["id"],
            r["block_id"],
            r["text"],
            r["spoken_text"],
            r["request_key"],
            VoiceRef(r["engine"], r["voice_id"]),
            r["model"],
            json.loads(r["settings_json"]),
            times,
            r["timing_kind"],
            r["duration"],
            r["lufs"],
            Path(r["path"]),
            r["source"],
        )

    def drop_orphans(self, older_than: str) -> list[Path]:
        """Forget takes whose paragraph is gone. Returns the files to delete."""
        where = "created_at < ? AND block_id NOT IN (SELECT id FROM block)"
        paths = [Path(r["path"]) for r in self._db.rows(f"SELECT path FROM take WHERE {where}", older_than)]
        with self._db.write() as w:
            w.execute(f"DELETE FROM take WHERE {where}", (older_than,))
        return paths


@dataclass
class Render:
    id: str
    title: str
    language: str
    voices: str
    engines: str
    models: str
    preset: str
    duration: float
    path: Path
    created_at: str
    blocks: list[dict[str, Any]]
    segments: list[Segment]
    sources: tuple[str, ...] = ()

    @property
    def script(self) -> str:
        return "\n\n".join(b["text"] for b in self.blocks)


def _query(text: str) -> str:
    words = re.findall(r"[\w\u0980-\u09ff]+", nfc(text))
    return " ".join(f'"{w}"*' for w in words)


class Renders:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(self, r: Render) -> None:
        body = json.dumps(
            {
                "blocks": r.blocks,
                "sources": r.sources,
                "segments": [[s.block_id, s.text, s.voice, s.engine, s.kind, s.start, s.end, s.words] for s in r.segments],
            },
            ensure_ascii=False,
        )
        with self._db.write() as w:
            w.execute(
                "INSERT INTO render VALUES (?,?,?,?,?,?,?,?,?,?,?,NULL)",
                (r.id, r.title, r.language, r.voices, r.engines, r.models, r.preset, body, r.duration, str(r.path), r.created_at),
            )
            w.execute("INSERT INTO render_search VALUES (?,?,?,?)", (r.id, nfc(r.title), nfc(r.script), r.voices))

    def search(self, text: str = "", language: str = "", since: str = "", limit: int = 100) -> list[Render]:
        sql, args = "SELECT r.* FROM render r WHERE r.deleted_at IS NULL", []
        if q := _query(text):
            sql += " AND r.id IN (SELECT render_id FROM render_search WHERE render_search MATCH ?)"
            args.append(q)
        elif text.strip():
            return []
        if language:
            sql += " AND r.language=?"
            args.append(language)
        if since:
            sql += " AND r.created_at>=?"
            args.append(since)
        return [self._render(r) for r in self._db.rows(sql + " ORDER BY r.created_at DESC, r.rowid DESC LIMIT ?", *args, limit)]

    def get(self, render_id: str) -> Render | None:
        found = self._db.rows("SELECT * FROM render WHERE id=?", render_id)
        return self._render(found[0]) if found else None

    @staticmethod
    def _render(r: Any) -> Render:
        body = json.loads(r["snapshot_json"])
        segments = [Segment(*s[:7], [Timing(*t) for t in s[7]]) for s in body["segments"]]
        return Render(
            r["id"],
            r["title"],
            r["language"],
            r["voices"],
            r["engines"],
            r["models"],
            r["preset"],
            r["duration"],
            Path(r["path"]),
            r["created_at"],
            body["blocks"],
            segments,
            tuple(body.get("sources", ())),
        )

    def rename(self, render_id: str, title: str) -> None:
        with self._db.write() as w:
            w.execute("UPDATE render SET title=? WHERE id=?", (title, render_id))
            w.execute("UPDATE render_search SET title=? WHERE render_id=?", (nfc(title), render_id))

    def relocate(self, render_id: str, path: Path) -> None:
        with self._db.write() as w:
            w.execute("UPDATE render SET path=? WHERE id=?", (str(path), render_id))

    def mark_deleted(self, render_id: str, deleted: bool) -> None:
        with self._db.write() as w:
            w.execute("UPDATE render SET deleted_at=? WHERE id=?", (now() if deleted else None, render_id))

    def marked(self) -> list[tuple[str, Path]]:
        return [(r["id"], Path(r["path"])) for r in self._db.rows("SELECT id, path FROM render WHERE deleted_at IS NOT NULL")]

    def purge(self, render_id: str) -> None:
        with self._db.write() as w:
            w.execute("DELETE FROM render WHERE id=?", (render_id,))
            w.execute("DELETE FROM render_search WHERE render_id=?", (render_id,))


class Shelf:
    """Small lists: presets, pronunciation, favourites, measured voice facts."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def presets(self) -> list[Preset]:
        return [
            Preset(r["id"], r["name"], json.loads(r["values_json"])) for r in self._db.rows("SELECT * FROM preset ORDER BY name")
        ]

    def save_preset(self, p: Preset) -> None:
        with self._db.write() as w:
            w.execute(
                "INSERT INTO preset VALUES (?,?,?) ON CONFLICT(name) DO UPDATE SET values_json=excluded.values_json",
                (p.id, p.name, json.dumps(p.values)),
            )

    def delete_preset(self, name: str) -> None:
        with self._db.write() as w:
            w.execute("DELETE FROM preset WHERE name=?", (name,))

    def lexicon(self) -> list[tuple[str, str, str]]:
        return [(r["language"], r["written"], r["spoken"]) for r in self._db.rows("SELECT * FROM lexicon ORDER BY position")]

    def set_lexicon(self, entries: list[tuple[str, str, str]]) -> None:
        with self._db.write() as w:
            w.execute("DELETE FROM lexicon")
            w.executemany(
                "INSERT OR REPLACE INTO lexicon VALUES (?,?,?,?)",
                [(lang, nfc(a).strip(), nfc(b).strip(), i) for i, (lang, a, b) in enumerate(entries) if a.strip() and b.strip()],
            )

    def favourites(self) -> set[VoiceRef]:
        return {VoiceRef(r["engine"], r["voice_id"]) for r in self._db.rows("SELECT * FROM favourite")}

    def set_favourite(self, v: VoiceRef, on: bool) -> None:
        with self._db.write() as w:
            w.execute(
                "INSERT OR IGNORE INTO favourite VALUES (?,?)" if on else "DELETE FROM favourite WHERE engine=? AND voice_id=?", v
            )

    def facts(self) -> dict[str, VoiceFacts]:
        return {
            r["voice_key"]: VoiceFacts(r["hz"], json.loads(r["print_json"])) for r in self._db.rows("SELECT * FROM voice_fact")
        }

    def save_facts(self, key: str, f: VoiceFacts) -> None:
        with self._db.write() as w:
            w.execute("INSERT OR REPLACE INTO voice_fact VALUES (?,?,?)", (key, f.hz, json.dumps(f.print)))
