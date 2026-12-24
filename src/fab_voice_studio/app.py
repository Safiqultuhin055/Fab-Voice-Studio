"""Starts Fab Voice Studio."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from PySide6.QtCore import QFile, QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox

from . import __version__, logs, paths
from .context import Context


def to_recycle_bin(path: Path) -> None:
    if not QFile.moveToTrash(str(path)):
        raise OSError(f"could not recycle {path.name}")


def _last_words(kind, value, trace) -> None:  # type: ignore[no-untyped-def]
    logging.critical("uncaught fault", exc_info=(kind, value, trace))


def main() -> int:
    from .ui.main_window import MainWindow, app_icon
    from .ui.theme import theme

    logs.start(paths.folder("logs"))
    sys.excepthook = _last_words
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DBLDigital.FabVoiceStudio")
    app = QApplication(sys.argv)
    app.setApplicationName("Fab Voice Studio")
    app.setApplicationVersion(__version__)
    app.setWindowIcon(app_icon())
    if "--check" in sys.argv:
        from . import selfcheck

        theme.start(app, "light")
        ctx = Context(to_recycle_bin)
        code = selfcheck.run(ctx, Path(sys.argv[sys.argv.index("--check") + 1]))
        ctx.close()
        return code
    lock = QLockFile(str(paths.home() / "studio.lock"))
    if not lock.tryLock(200):
        QMessageBox.information(None, "Fab Voice Studio", "Fab Voice Studio is already open.")
        return 0
    logging.info("started, version %s", __version__)
    ctx = Context(to_recycle_bin)
    theme.start(app, ctx.settings.theme)
    window = MainWindow(ctx)
    window.show()
    window.begin()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
