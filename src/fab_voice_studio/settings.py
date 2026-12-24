"""User preferences in one JSON file. No secrets here, ever."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

log = logging.getLogger(__name__)


@dataclass
class Settings:
    language: str = "bn"
    mode: str = "hybrid"
    when_unreachable: str = "ask"  # or "never"
    theme: str = "system"
    output_dir: str = ""
    export_format: str = "mp3"
    mp3_kbps: int = 192
    wav_rate: int = 48000
    loudness: str = "podcast"
    show_readings: bool = True
    confirm_chars: int = 2000
    azure_region: str = ""
    volume: float = 0.9
    open_scripts: dict[str, str] = field(default_factory=dict)
    told_about: list[str] = field(default_factory=list)  # online engines whose privacy note was accepted
    window: str = ""


class SettingsStore:
    def __init__(self, path: Path) -> None:
        self._path = path
        self.now = self._load()

    def _load(self) -> Settings:
        try:
            raw = json.loads(self._path.read_text("utf8"))
            known = {f.name: type(getattr(Settings(), f.name)) for f in fields(Settings)}
            return Settings(**{k: v for k, v in raw.items() if k in known and isinstance(v, known[k])})
        except FileNotFoundError:
            return Settings()
        except (ValueError, TypeError, AttributeError):
            log.warning("settings file was unreadable; starting from defaults")
            return Settings()

    def save(self) -> None:
        part = self._path.with_suffix(".part")
        part.write_text(json.dumps(asdict(self.now), ensure_ascii=False, indent=1), "utf8")
        part.replace(self._path)
