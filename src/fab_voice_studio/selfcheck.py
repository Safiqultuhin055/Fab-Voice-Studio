"""`"Fab Voice Studio.exe" --check report.json` proves an installed copy works, without opening a window.

It speaks one line with each engine that is ready and free, and exports it.
"""

from __future__ import annotations

import json
import logging
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import keyring
from PySide6.QtGui import QFontDatabase
from PySide6.QtMultimedia import QMediaFormat

from . import __version__, paths
from .audio import ffmpeg
from .context import Context
from .domain.documents import Block, Script, new_id
from .domain.models import CancelToken
from .services.export import export

LINES = {"bn": "এটি ১টি পরীক্ষা।", "en": "This is a test."}


def run(ctx: Context, report: Path) -> int:
    found: dict[str, Any] = {
        "version": __version__, "packaged": paths.frozen(), "python": sys.version.split()[0], "ffmpeg": ffmpeg.program("ffmpeg"), "key storage": type(keyring.get_keyring()).__module__,
        "font": "Anek Bangla" in QFontDatabase.families(), "playback formats": len(QMediaFormat().supportedFileFormats(QMediaFormat.ConversionMode.Decode)), "engines": {}, "speech": {},
    }  # fmt: skip
    ok = found["font"] and found["playback formats"] > 0
    for key, engine in ctx.engines.items():
        try:
            status = engine.status()
            found["engines"][key] = f"{status.state}: {status.message}"
            if status.state != "ready" or engine.capabilities(None).paid:
                continue
            for lang, line in LINES.items():
                voice = next((v for v in ctx.book.all(lang) if v.engine == key), None)
                if voice is None:
                    continue
                start = time.perf_counter()
                script = Script(new_id(), "check", lang, voice.ref, [Block(new_id(), line)])  # never saved
                with tempfile.TemporaryDirectory() as d:
                    take, _ = ctx.generator.make(ctx.generator.job(script, script.blocks[0], {}), CancelToken(), True)
                    track = ctx.build_track(script, {script.blocks[0].id: take})
                    assert track
                    saved = export(track, Path(d), "mp3")[0]
                    found["speech"][f"{key} {lang}"] = (
                        f"{track.duration:.2f} s, {saved.stat().st_size} byte MP3, {time.perf_counter() - start:.1f} s to make"
                    )
        except Exception as e:
            logging.exception("check failed")
            ok, found["speech"][key] = False, f"FAILED {type(e).__name__}: {e}"
    found["ok"] = bool(ok and found["speech"])
    report.write_text(json.dumps(found, ensure_ascii=False, indent=1), "utf8")
    return 0 if found["ok"] else 1
