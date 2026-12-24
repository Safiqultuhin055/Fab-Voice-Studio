"""Playback and the bar at the bottom of the window."""

from __future__ import annotations

import io
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QPointF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import QSizePolicy, QSlider, QWidget

from ..audio import voiceprint
from ..audio.ffmpeg import RATE
from ..audio.process import Track
from ..context import Context
from ..domain.models import Voice
from ..i18n import clock, tr
from . import bridge
from .theme import theme
from .widgets import button, dress, frame, label, row, tool

State = QMediaPlayer.PlaybackState


def _wav(pcm: np.ndarray) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(pcm, -1, 1) * 32767).astype("<i2").tobytes())
    return out.getvalue()


class Player(QObject):
    """One track, plus voice previews. Only one of them sounds at a time."""

    changed = Signal()
    ticked = Signal(float)
    preview_changed = Signal()
    problem = Signal(str)

    def __init__(self, ctx: Context) -> None:
        super().__init__()
        self._ctx = ctx
        self.track: Track | None = None
        self.position = 0.0
        self.playing = False
        self.preview: Voice | None = None
        self.preview_waiting = False
        self._queue: list[Voice] = []
        self._task: bridge.Task | None = None
        self._outputs = [QAudioOutput(self), QAudioOutput(self)]
        self._main, self._side = QMediaPlayer(self), QMediaPlayer(self)
        self._main.setAudioOutput(self._outputs[0])
        self._side.setAudioOutput(self._outputs[1])
        self._main.mediaStatusChanged.connect(self._main_status)
        self._side.mediaStatusChanged.connect(self._side_status)
        self._main.errorOccurred.connect(lambda *_: self._failed())
        self._buffer: QBuffer | None = None
        self._clock = QTimer(self, interval=25, timerType=Qt.TimerType.PreciseTimer)
        self._clock.timeout.connect(self._tick)
        self.set_volume(ctx.settings.volume)

    def set_volume(self, v: float) -> None:
        self._ctx.settings.volume = v
        for o in self._outputs:
            o.setVolume(v * v)  # closer to how loudness is heard

    def mute(self) -> None:
        for o in self._outputs:
            o.setMuted(True)

    def load(self, track: Track | None, keep_position: bool = False) -> None:
        was = self.position if keep_position else 0.0
        self.pause()
        self.track = track
        self._main.setSource(QUrl())
        if self._buffer:
            self._buffer.close()
        self._buffer = None
        if track:
            self._buffer = QBuffer(self)
            self._buffer.setData(QByteArray(_wav(track.pcm)))
            self._buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            self._main.setSourceDevice(self._buffer, QUrl("track.wav"))
        self.position = min(was, track.duration) if track else 0.0
        self.changed.emit()
        self.ticked.emit(self.position)

    def play(self) -> None:
        if not self.track:
            return
        self.stop_preview()
        if self.position >= self.track.duration - 0.05:
            self.position = 0.0
        self._main.setPosition(round(self.position * 1000))
        self._main.play()
        self.playing = True
        self._clock.start()
        self.changed.emit()

    def pause(self) -> None:
        if self.playing:
            self.position = self._now()
            self.playing = False
            self._clock.stop()
            self._main.pause()
            self.changed.emit()
            self.ticked.emit(self.position)

    def toggle(self) -> None:
        self.pause() if self.playing else self.play()

    def seek(self, seconds: float) -> None:
        if self.track:
            self.position = max(0.0, min(self.track.duration, seconds))
            self._main.setPosition(round(self.position * 1000))
            self.ticked.emit(self.position)

    def hop(self, step: int) -> None:
        """Previous or next paragraph."""
        if not self.track or not self.track.segments:
            return
        segs, t = self.track.segments, self.position
        i = max((n for n, s in enumerate(segs) if t >= s.start - 0.01), default=0)
        if step < 0:
            self.seek(segs[i].start if t - segs[i].start > 1.5 else segs[max(0, i - 1)].start)
        else:
            self.seek(segs[min(len(segs) - 1, i + 1)].start)

    def _now(self) -> float:
        return min(self.track.duration if self.track else 0.0, self._main.position() / 1000)

    def _tick(self) -> None:
        self.position = self._now()
        self.ticked.emit(self.position)

    def _main_status(self, status: QMediaPlayer.MediaStatus) -> None:
        if status == QMediaPlayer.MediaStatus.EndOfMedia and self.playing:
            self.playing = False
            self._clock.stop()
            self.position = 0.0
            self._main.setPosition(0)
            self.changed.emit()
            self.ticked.emit(0.0)

    def _failed(self) -> None:
        if self.playing:
            self.playing = False
            self._clock.stop()
            self.changed.emit()
        self.problem.emit(tr("Windows could not play the audio. Check the output device."))

    # voice previews
    def play_previews(self, voices: list[Voice]) -> None:
        """The same line in each voice, one after another."""
        self.pause()
        self.stop_preview()
        self._queue = list(voices)
        self._next_preview()

    def _next_preview(self) -> None:
        if not self._queue:
            self.preview = None
            self.preview_changed.emit()
            return
        voice = self._queue.pop(0)
        self.preview, self.preview_waiting = voice, True
        self.preview_changed.emit()

        def ready(path: Path) -> None:
            if self.preview == voice and self.preview_waiting:
                self.preview_waiting = False
                self._side.setSource(QUrl.fromLocalFile(str(path)))
                self._side.play()
                self.preview_changed.emit()

        def failed(message: str) -> None:
            if message and self.preview == voice:
                self.problem.emit(f"{voice.name}: {message}")
                self._next_preview()

        self._task = bridge.run(self, lambda t: self._ctx.book.preview(voice, t.cancel, None), ready, failed)

    def stop_preview(self) -> None:
        if self.preview is None:
            return
        if self._task:
            self._task.cancel.cancel()
        self._queue.clear()
        self.preview, self.preview_waiting = None, False
        self._side.stop()
        self.preview_changed.emit()

    def _side_status(self, status: QMediaPlayer.MediaStatus) -> None:
        if (
            self.preview
            and not self.preview_waiting
            and status in (QMediaPlayer.MediaStatus.EndOfMedia, QMediaPlayer.MediaStatus.InvalidMedia)
        ):
            self._next_preview()

    def close(self) -> None:
        self.stop_preview()
        self.load(None)
        self._side.setSource(QUrl())


class Waveform(QWidget):
    """Each paragraph is one word on the line, with a gap after it."""

    wanted = Signal(float)

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(52)
        self.setMinimumWidth(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Position in audio"))
        self._track: Track | None = None
        self._at, self._playing = 0.0, False
        self._bars: np.ndarray | None = None
        theme.changed.connect(self.update)

    def show_track(self, track: Track | None) -> None:
        self._track, self._bars = track, None
        self.update()

    def show_time(self, at: float, playing: bool) -> None:
        self._at, self._playing = at, playing
        self.update()

    def resizeEvent(self, _) -> None:  # type: ignore[no-untyped-def]
        self._bars = None

    def _x(self, t: float) -> float:
        assert self._track
        return 3 + t / max(0.01, self._track.duration) * (self.width() - 6)

    def paintEvent(self, _) -> None:  # type: ignore[no-untyped-def]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c, t, h = theme.colour, self._track, self.height()

        def line(x1: float, y1: float, x2: float, y2: float, name: str, w: float) -> None:
            p.setPen(QPen(c(name), w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        if self.hasFocus():
            p.setPen(QPen(c("hot"), 1.5))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 5, 5)
        if not t:
            line(3, 8, self.width() - 3, 8, "line", 3)
            return
        n = max(8, self.width() // 5)
        if self._bars is None:
            self._bars = voiceprint.peaks(t.envelope, n)
        now = self._at
        for s in t.segments:
            live = self._playing and s.start <= now < s.end
            line(
                self._x(s.start) + 2,
                7,
                max(self._x(s.start) + 3, self._x(s.end) - 2),
                7,
                "hot" if live else "brandink" if now >= s.end else "mute",
                3.4,
            )
            for i in range(int(s.start / t.duration * n), min(n, int(s.end / t.duration * n) + 1)):
                at = (i + 0.5) / n * t.duration
                if s.start <= at <= s.end and self._bars[i] > 0.04:
                    line(
                        self._x(at), 7, self._x(at), 9 + float(self._bars[i]) * (h - 15), "brandink" if at < now else "mute", 2.4
                    )
        if now > 0:
            line(self._x(now), 3, self._x(now), h - 4, "hot", 2.4)

    def _go(self, e) -> None:  # type: ignore[no-untyped-def]
        if self._track:
            self.wanted.emit((e.position().x() - 3) / max(1, self.width() - 6) * self._track.duration)

    def mousePressEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        self._go(e)

    def mouseMoveEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        if e.buttons() & Qt.MouseButton.LeftButton:
            self._go(e)

    def keyPressEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        step = {Qt.Key.Key_Left: -2, Qt.Key.Key_Right: 2}.get(e.key())
        if step:
            self.wanted.emit(self._at + step)
        else:
            super().keyPressEvent(e)


class Dock(QWidget):
    """Transport, hanging waveform, volume, export."""

    def __init__(self, player: Player, on_export: Callable[[], object]) -> None:
        super().__init__()
        self._player = player
        self.prev = tool("prev", tr("Previous paragraph"), lambda: player.hop(-1))
        self.play = tool("play", tr("Play"), player.toggle)
        self.play.setObjectName("play")
        self.next = tool("next", tr("Next paragraph"), lambda: player.hop(1))
        self.name, self.voice, self.time = label(kind="label"), label(kind="quiet"), label(kind="quiet")
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.wave = Waveform()
        self.wave.wanted.connect(player.seek)
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(round(player._ctx.settings.volume * 100))
        self.volume.setFixedWidth(92)
        self.volume.setAccessibleName(tr("Volume"))
        self.volume.valueChanged.connect(lambda v: player.set_volume(v / 100))
        speaker = tool("vol", tr("Mute or unmute"), lambda: self.volume.setValue(0 if self.volume.value() else 90))
        self.export = button(tr("Export"), on_export)
        middle = QWidget()
        head = row(self.name, self.voice, self.time, gap=10)
        head.setStretch(0, 1)
        from .widgets import column

        middle.setLayout(column(head, self.wave, gap=2))
        bar = frame(
            "dock",
            row(
                self.prev,
                self.play,
                self.next,
                8,
                middle,
                8,
                speaker,
                self.volume,
                6,
                self.export,
                gap=4,
                margins=(20, 8, 24, 10),
            ),
        )
        bar.layout().setStretchFactor(middle, 1)  # type: ignore[union-attr]
        self.setLayout(row(bar))
        player.changed.connect(self.sync)
        player.ticked.connect(self._tick)
        self.sync()

    def sync(self) -> None:
        t, on = self._player.track, self._player.playing
        dress(self.play, "pause" if on else "play", "#FFFFFF" if t else "mute", 24)
        self.play.setToolTip(tr("Pause") if on else tr("Play"))
        self.play.setAccessibleName(self.play.toolTip())
        for b in (self.prev, self.play, self.next, self.export):
            b.setEnabled(t is not None)
        self.name.setText(t.title if t else tr("Nothing generated yet"))
        self.wave.show_track(t)
        self._tick(self._player.position)

    def _tick(self, at: float) -> None:
        t = self._player.track
        self.time.setText(f"{clock(at)} / {clock(t.duration if t else 0)}")
        self.voice.setText(next((s.voice for s in reversed(t.segments) if at >= s.start), "") if t else "")
        self.wave.show_time(at, self._player.playing)
