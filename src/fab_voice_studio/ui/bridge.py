"""The one place where worker threads meet Qt. Results always arrive on the interface thread."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

import shiboken6
from PySide6.QtCore import QObject, Qt, Signal, Slot

from ..domain.documents import Take
from ..domain.models import Cancelled, CancelToken, StudioError
from ..i18n import tr
from ..services.generation import Generator, Job, Outcome

log = logging.getLogger(__name__)
_alive: set[Task] = set()


class Task(QObject):
    """Runs one function on a worker thread and calls back on the interface thread."""

    _end = Signal(object, object)
    _step = Signal(object)

    def __init__(
        self,
        owner: QObject,
        work: Callable[[Task], Any],
        done: Callable[[Any], object] | None,
        failed: Callable[[str], object] | None,
        step: Callable[[Any], object] | None,
    ) -> None:
        super().__init__()
        self._owner, self._work, self._done, self._failed, self._on_step = owner, work, done, failed, step
        self.cancel = CancelToken()
        self._end.connect(self._deliver, Qt.ConnectionType.QueuedConnection)
        self._step.connect(self._progress, Qt.ConnectionType.QueuedConnection)
        _alive.add(self)
        self._thread = threading.Thread(target=self._run, daemon=True, name="task")
        self._thread.start()

    def report(self, value: object) -> None:
        self._step.emit(value)

    def _run(self) -> None:
        try:
            result, error = self._work(self), None
        except Cancelled:
            result, error = None, ""
        except StudioError as e:
            result, error = None, str(e)
        except Exception:
            log.exception("background work failed")
            result, error = None, tr("Something went wrong inside the app. Details are in the log file.")
        if shiboken6.isValid(self):
            self._end.emit(result, error)

    @Slot(object)
    def _progress(self, value: object) -> None:
        if self._on_step and shiboken6.isValid(self._owner):
            self._on_step(value)

    @Slot(object, object)
    def _deliver(self, result: object, error: str | None) -> None:
        _alive.discard(self)
        if not shiboken6.isValid(self._owner):
            return
        if error is None:
            if self._done:
                self._done(result)
        elif self._failed:
            self._failed(error)


def run(
    owner: QObject,
    work: Callable[[Task], Any],
    done: Callable[[Any], object] | None = None,
    failed: Callable[[str], object] | None = None,
    step: Callable[[Any], object] | None = None,
) -> Task:
    return Task(owner, work, done, failed, step)


def wait_all(seconds: float = 3) -> None:
    """Used on closing: stops what can be stopped and drops results nobody will see."""
    for t in list(_alive):
        t._done = t._failed = t._on_step = None
        t.cancel.cancel()
        t._thread.join(seconds)


class GenerationBridge(QObject):
    started = Signal(str)
    finished = Signal(str, object)
    failed = Signal(str, str)
    progress = Signal(str, float)
    retrying = Signal(str, int, int)
    done = Signal(object)

    def __init__(self, generator: Generator) -> None:
        super().__init__()
        self._generator, self._cancel, self._thread = generator, CancelToken(), None
        self.busy = False  # changed only on the interface thread; the session clears it when it handles `done`

    def start(self, jobs: list[Job], fresh: bool = False) -> None:
        self.busy, self._cancel = True, CancelToken()
        cancel, listener = self._cancel, _Listener(self)

        def work() -> None:
            try:
                out = self._generator.run(jobs, listener, cancel, fresh)
            except Exception:
                log.exception("generation failed")
                out = Outcome(
                    failed={j.block_id: tr("Something went wrong inside the app. Details are in the log file.") for j in jobs}
                )
            self.done.emit(out)

        self._thread = threading.Thread(target=work, daemon=True, name="generation")
        self._thread.start()

    def stop(self) -> None:
        self._cancel.cancel()

    def close(self) -> None:
        self.stop()
        if self._thread:
            self._thread.join(3)


class _Listener:
    def __init__(self, b: GenerationBridge) -> None:
        self._b = b

    def started(self, block_id: str) -> None:
        self._b.started.emit(block_id)

    def finished(self, block_id: str, take: Take) -> None:
        self._b.finished.emit(block_id, take)

    def failed(self, block_id: str, message: str) -> None:
        self._b.failed.emit(block_id, message)

    def progress(self, block_id: str, part: float) -> None:
        self._b.progress.emit(block_id, part)

    def retrying(self, block_id: str, attempt: int, most: int) -> None:
        self._b.retrying.emit(block_id, attempt, most)
