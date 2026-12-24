"""Builds the release: app folder, Piper worker, LGPL FFmpeg, licences and the installer.

.venv\\Scripts\\python.exe packaging\\build.py            everything
.venv\\Scripts\\python.exe packaging\\build.py --no-setup  stop before the installer
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
HERE, WORK, DIST = ROOT / "packaging", ROOT / "build", ROOT / "dist"
APP = DIST / "Fab Voice Studio"
VERSION = re.search(r'__version__ = "(.+)"', (ROOT / "src/fab_voice_studio/__init__.py").read_text("utf8")).group(1)  # type: ignore[union-attr]
# The address ffmpeg.org links to. The LGPL build, because the GPL one would put its terms on the whole app.
FFMPEG = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"
FFMPEG_ZIP = "ffmpeg-n8.1-latest-win64-lgpl-shared-8.1.zip"
NSIS = [Path(os.environ.get(v, "C:/")) / "NSIS/makensis.exe" for v in ("ProgramFiles(x86)", "ProgramFiles")]


def icon() -> None:
    """The logo at seven sizes in one .ico."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    sys.path.insert(0, str(ROOT / "src"))
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtWidgets import QApplication

    from fab_voice_studio.ui.main_window import mark

    app = QApplication.instance() or QApplication([])
    sizes, images = (16, 24, 32, 48, 64, 128, 256), []
    for s in sizes:
        b = QBuffer()
        b.open(QIODevice.OpenModeFlag.WriteOnly)
        mark(s, tile=True).save(b, "PNG")
        images.append(bytes(b.data().data()))
    out, at = io.BytesIO(), 6 + 16 * len(sizes)
    out.write(struct.pack("<HHH", 0, 1, len(sizes)))
    for s, png in zip(sizes, images, strict=True):
        out.write(struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(png), at))
        at += len(png)
    (ROOT / "assets/icons/app.ico").write_bytes(out.getvalue() + b"".join(images))
    del app


def ffmpeg() -> None:
    """Downloads once, checks the published SHA-256, unpacks only what the app runs."""
    keep = HERE / "downloads"
    keep.mkdir(exist_ok=True)
    pack = keep / FFMPEG_ZIP
    if not pack.exists():
        with httpx.Client(follow_redirects=True, timeout=60) as web:
            sums = web.get(FFMPEG + "checksums.sha256").raise_for_status().text
            want = next(line.split()[0] for line in sums.splitlines() if line.split()[-1].lstrip("*") == FFMPEG_ZIP)
            digest, part = hashlib.sha256(), pack.with_suffix(".part")
            with web.stream("GET", FFMPEG + FFMPEG_ZIP) as r, part.open("wb") as f:
                r.raise_for_status()
                for chunk in r.iter_bytes(1 << 20):
                    digest.update(chunk)
                    f.write(chunk)
        if digest.hexdigest() != want:
            part.unlink()
            raise SystemExit("FFmpeg download does not match its published checksum")
        part.rename(pack)
        print("ffmpeg", FFMPEG_ZIP, want)
    target = APP / "ffmpeg"
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(pack) as z:
        for name in z.namelist():
            leaf = name.rsplit("/", 1)[-1]
            if ("/bin/" in name and (leaf.endswith(".dll") or leaf in ("ffmpeg.exe", "ffprobe.exe"))) or leaf == "LICENSE.txt":
                (target / leaf).write_bytes(z.read(name))


def version_file() -> Path:
    numbers = ", ".join([*VERSION.split("."), "0"][:4])
    strings = {
        "CompanyName": "DBL Digital",
        "FileDescription": "Fab Voice Studio",
        "FileVersion": VERSION,
        "ProductName": "Fab Voice Studio",
        "ProductVersion": VERSION,
        "OriginalFilename": "Fab Voice Studio.exe",
    }
    body = ", ".join(f"StringStruct({k!r}, {v!r})" for k, v in strings.items())
    path = WORK / "version.txt"
    path.write_text(
        f"VSVersionInfo(ffi=FixedFileInfo(filevers=({numbers}), prodvers=({numbers}), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)), kids=[StringFileInfo([StringTable('040904B0', [{body}])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])",
        "utf8",
    )
    return path


def programs() -> None:
    """App and worker are separate programs, so they can be built at the same time."""
    common = ["--noconfirm", "--clean", "--onedir", "--log-level", "WARN"]
    app = [
        str(ROOT / ".venv/Scripts/python.exe"), "-m", "PyInstaller", *common, "--windowed", "--name", "Fab Voice Studio", "--icon", str(ROOT / "assets/icons/app.ico"), "--version-file", str(version_file()),
        "--paths", str(ROOT / "src"), "--add-data", f"{ROOT / 'assets'}{os.pathsep}assets", "--collect-submodules", "keyring.backends", "--copy-metadata", "keyring",
        *[x for m in ("tkinter", "PySide6.QtWebEngineCore", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf", "PIL", "pytest", "mypy") for x in ("--exclude-module", m)],
        "--distpath", str(DIST), "--workpath", str(WORK / "app"), "--specpath", str(WORK / "app"), str(HERE / "entry.py"),
    ]  # fmt: skip
    worker = [
        str(ROOT / ".venv-piper/Scripts/python.exe"), "-m", "PyInstaller", *common, "--console", "--name", "piper_worker", "--collect-data", "piper_tts", "--collect-data", "piper",
        "--distpath", str(WORK / "worker-dist"), "--workpath", str(WORK / "worker"), "--specpath", str(WORK / "worker"), str(ROOT / "workers/piper_worker/worker.py"),
    ]  # fmt: skip
    for path in (WORK / "app", WORK / "worker"):
        path.mkdir(parents=True, exist_ok=True)
    jobs = [subprocess.Popen(c, cwd=ROOT) for c in (app, worker)]
    if any([j.wait() for j in jobs]):
        raise SystemExit("PyInstaller failed")
    shutil.copytree(WORK / "worker-dist/piper_worker", APP / "piper_worker", dirs_exist_ok=True)


def licences() -> None:
    target = APP / "licenses"
    target.mkdir(exist_ok=True)
    skip = {
        "pip",
        "setuptools",
        "pytest",
        "pytest-qt",
        "ruff",
        "mypy",
        "mypy_extensions",
        "pyinstaller",
        "pyinstaller-hooks-contrib",
        "fonttools",
        "pluggy",
        "iniconfig",
        "altgraph",
        "pefile",
        "librt",
        "pathspec",
    }
    parts = [f"Fab Voice Studio {VERSION} includes the software below. FFmpeg's licence is in the ffmpeg folder.\n"]
    for venv in (".venv", ".venv-piper"):
        for info in sorted((ROOT / venv / "Lib/site-packages").glob("*.dist-info")):
            meta = (info / "METADATA").read_text("utf8", "replace").split("\n\n")[0]
            fields = dict(reversed([(k, v.strip()) for k, _, v in (x.partition(":") for x in meta.splitlines())]))
            name = fields.get("Name", "")
            if name.lower() in skip:
                continue
            files = [p for p in info.rglob("*") if p.is_file() and re.search(r"licen[cs]e|copying|notice", p.name, re.I)]
            texts = "\n\n".join(p.read_text("utf8", "replace") for p in files)
            parts.append(
                f"{'=' * 78}\n{name} {fields.get('Version', '')}\n{fields.get('License-Expression', '') or fields.get('License', '')[:120]}\n{fields.get('Home-page', '') or fields.get('Project-URL', '')}\n\n{texts}"
            )
    (target / "THIRD-PARTY.txt").write_text("\n\n".join(parts), "utf8")
    shutil.copy2(ROOT / "assets/fonts/OFL.txt", target / "AnekBangla-OFL.txt")
    source = target / "piper_worker_source"
    source.mkdir(exist_ok=True)
    shutil.copy2(ROOT / "workers/piper_worker/worker.py", source)
    (source / "README.txt").write_text(
        "piper_worker.exe is a separate program under GPL-3.0-or-later. worker.py is its complete source.\nIt runs on piper-tts, whose source is at https://github.com/OHF-Voice/piper1-gpl\n",
        "utf8",
    )


def setup() -> None:
    tool = next((p for p in NSIS if p.exists()), None)
    if tool is None:
        raise SystemExit("NSIS is not installed. Get it from https://nsis.sourceforge.io, or zip the dist folder instead.")
    subprocess.run([str(tool), "/V2", "/INPUTCHARSET", "UTF8", f"/DVERSION={VERSION}", str(HERE / "installer.nsi")], check=True)


def main() -> None:
    WORK.mkdir(exist_ok=True)
    icon()
    programs()
    ffmpeg()
    licences()
    if "--no-setup" not in sys.argv:
        setup()
    print("done:", APP)


if __name__ == "__main__":
    main()
