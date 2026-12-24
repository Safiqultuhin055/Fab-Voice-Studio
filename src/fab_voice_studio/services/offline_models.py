"""Downloads and removes Piper voices from a fixed list, checked by size and SHA-256."""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from .. import paths
from ..domain.models import CancelToken, EngineUnavailable, StudioError
from ..engines.base import NetworkGate


def catalog() -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = json.loads((paths.assets() / "offline_models.json").read_text("utf8"))["models"]
    return found


class OfflineModels:
    def __init__(self, folder: Path, gate: NetworkGate, transport: httpx.BaseTransport | None = None) -> None:
        self.catalog, self._folder, self._gate, self._transport = catalog(), folder, gate, transport

    def installed(self, model: str) -> bool:
        return all((self._folder / f["name"]).exists() for f in self.catalog[model]["files"])

    def size(self, model: str) -> int:
        return sum(f["size"] for f in self.catalog[model]["files"])

    def download(self, model: str, progress: Callable[[int, int], None], cancel: CancelToken) -> None:
        self._gate.check()
        total, done = self.size(model), 0
        if shutil.disk_usage(self._folder).free < total * 1.2:
            raise StudioError("There is not enough free disk space for this voice.")
        for f in self.catalog[model]["files"]:
            target = self._folder / f["name"]
            part = target.with_name(target.name + ".part")
            if not f["url"].startswith("https://"):
                raise StudioError("This voice has an unsafe download address.")
            digest = hashlib.sha256()
            try:
                with (
                    httpx.Client(follow_redirects=True, timeout=30, transport=self._transport) as c,
                    c.stream("GET", f["url"]) as r,
                    part.open("wb") as out,
                ):
                    if r.status_code != 200:
                        raise EngineUnavailable(f"The voice download failed ({r.status_code}). Try again later.")
                    for piece in r.iter_bytes(1 << 17):
                        cancel.check()
                        out.write(piece)
                        digest.update(piece)
                        done += len(piece)
                        progress(done, total)
                if part.stat().st_size != f["size"] or digest.hexdigest() != f["sha256"]:
                    raise StudioError("The downloaded voice does not match its published checksum, so it was not installed.")
                part.replace(target)
            except httpx.HTTPError:
                raise EngineUnavailable(
                    "The voice download was interrupted. Check the internet connection and try again."
                ) from None
            finally:
                part.unlink(missing_ok=True)

    def remove(self, model: str) -> None:
        for f in self.catalog[model]["files"]:
            (self._folder / f["name"]).unlink(missing_ok=True)
