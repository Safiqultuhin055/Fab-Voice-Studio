"""Log file without scripts or keys."""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

_SECRET = re.compile(
    r"((?:xi-api-key|ocp-apim-subscription-key|authorization|api[_-]?key)[\"']?\s*[:=,]\s*b?[\"']?)([^\s\"',}]+(?: [^\s\"',}]{12,})?)|\bsk_[A-Za-z0-9]{8,}",
    re.I,
)


def clean(text: str) -> str:
    return _SECRET.sub(lambda m: (m[1] or "") + "[removed]", text)


class _Clean(logging.Formatter):
    """Cleans the finished line, traceback included, so nothing slips past through another handler's cached text."""

    def format(self, record: logging.LogRecord) -> str:
        return clean(super().format(record))


def start(folder: Path) -> Path:
    path = folder / "studio.log"
    h = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf8")
    h.setFormatter(_Clean("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(h)
    for noisy in ("httpx", "httpcore", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return path
