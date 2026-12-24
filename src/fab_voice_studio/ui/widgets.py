"""Small building blocks shared by every page."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..domain.models import Control, VoiceFacts
from ..i18n import tr
from .theme import icon, theme


def label(text: str = "", kind: str = "", wrap: bool = False, select: bool = False) -> QLabel:
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    if kind:
        w.setProperty("kind", kind)
    if kind.startswith("badge"):
        w.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    if wrap:
        w.setWordWrap(True)
        w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
    if select:
        w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return w


def reveal(w: QWidget, on: bool) -> None:
    """setVisible, only when it changes something. Each needless call makes Qt restyle the widget."""
    if on == (w.isHidden() and w.testAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide)):
        w.setVisible(on)


def restyle(w: QWidget, **properties: object) -> None:
    if all(w.property(k) == v for k, v in properties.items()):
        return
    for k, v in properties.items():
        w.setProperty(k, v)
    w.style().unpolish(w)
    w.style().polish(w)


def button(
    text: str, on_click: Callable[[], object] | None = None, kind: str = "", size: str = "", icon_name: str = ""
) -> QPushButton:
    b = QPushButton(text)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if kind:
        b.setProperty("kind", kind)
    if size:
        b.setProperty("size", size)
    if icon_name:
        dress(b, icon_name, "ink" if kind != "go" else "#FFFFFF")
    if on_click:
        b.clicked.connect(lambda: on_click())
    return b


def dress(b: QAbstractButton, name: str, colour: str = "mute", size: int = 20, filled: bool = False) -> None:
    """Give a button an icon that follows the theme."""
    old = getattr(b, "_dress", None)
    b._dress = (name, colour, size, filled)  # type: ignore[attr-defined]
    b.setIconSize(QSize(size, size))
    b.setIcon(icon(name, colour, size, filled))
    if old is None:

        def again() -> None:
            b.setIcon(icon(*b._dress))  # type: ignore[attr-defined]

        theme.changed.connect(again)
        b.destroyed.connect(lambda: _quietly(theme.changed.disconnect, again))


def _quietly(work: Callable[..., object], *args: object) -> None:
    try:
        work(*args)
    except (RuntimeError, TypeError):
        pass


def tool(name: str, tip: str, on_click: Callable[[], object] | None = None, size: str = "", colour: str = "mute") -> QToolButton:
    b = QToolButton()
    b.setToolTip(tip)
    b.setAccessibleName(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if size:
        b.setProperty("size", size)
    dress(b, name, colour)
    if on_click:
        b.clicked.connect(lambda: on_click())
    return b


def row(*items: QWidget | QLayout | int | None, gap: int = 8, margins: tuple[int, int, int, int] = (0, 0, 0, 0)) -> QHBoxLayout:
    return _fill(QHBoxLayout(), items, gap, margins)  # type: ignore[return-value]


def column(
    *items: QWidget | QLayout | int | None, gap: int = 8, margins: tuple[int, int, int, int] = (0, 0, 0, 0)
) -> QVBoxLayout:
    return _fill(QVBoxLayout(), items, gap, margins)  # type: ignore[return-value]


def _fill(
    box: QHBoxLayout | QVBoxLayout, items: Sequence[QWidget | QLayout | int | None], gap: int, margins: tuple[int, int, int, int]
) -> QHBoxLayout | QVBoxLayout:
    """None is a stretch, a number is a fixed space."""
    box.setSpacing(gap)
    box.setContentsMargins(*margins)
    for i in items:
        if i is None:
            box.addStretch(1)
        elif isinstance(i, int):
            box.addSpacing(i)
        elif isinstance(i, QLayout):
            box.addLayout(i)
        else:
            box.addWidget(i)
    return box


def frame(name: str, layout: QLayout | None = None) -> QFrame:
    f = QFrame()
    f.setObjectName(name)
    if layout:
        f.setLayout(layout)
    return f


def rule() -> QFrame:
    return frame("rule")


def scroller(inside: QWidget) -> QScrollArea:
    s = QScrollArea()
    s.setWidgetResizable(True)
    s.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    s.setWidget(inside)
    s.setFrameShape(QFrame.Shape.NoFrame)
    return s


def clear(layout: QLayout) -> None:
    while item := layout.takeAt(0):
        if w := item.widget():
            w.setParent(None)
            w.deleteLater()
        elif inner := item.layout():
            clear(inner)


class Centred(QWidget):
    """Page column with a comfortable maximum width."""

    def __init__(self, limit: int, margins: tuple[int, int, int, int] = (28, 26, 28, 40), gap: int = 20) -> None:
        super().__init__()
        self.setObjectName("plain")
        self.body = QVBoxLayout()
        self.body.setSpacing(gap)
        self.body.setContentsMargins(*margins)
        inner = QWidget()
        inner.setObjectName("plain")
        inner.setMaximumWidth(limit)
        inner.setLayout(self.body)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(inner)


class VoicePicture(QWidget):
    """Bars from the voice's own preview clip hang from a line, as Bangla letters do. Colour is measured pitch."""

    clicked = Signal()

    def __init__(self, facts: VoiceFacts | None = None, size: int = 44, clickable: bool = False) -> None:
        super().__init__()
        self._facts, self._clickable, self.fade = facts or VoiceFacts(), clickable, 1.0
        self.setFixedSize(size, size)
        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def show_facts(self, facts: VoiceFacts) -> None:
        self._facts = facts
        self.update()

    def paintEvent(self, _: QEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        k, hz = self.width() / 44, self._facts.hz
        p.scale(k, k)
        p.setOpacity(self.fade)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.colour("unknown" if not hz else "low" if hz < 145 else "mid" if hz < 200 else "high"))
        p.drawRoundedRect(QRectF(0, 0, 44, 44), 11, 11)
        p.setPen(QPen(QColor("#FFFFFF"), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(6, 10, 38, 10)
        for i, v in enumerate(self._facts.print or [20] * 9):
            x = 8 + i * 3.5
            p.drawLine(round(x * 2) / 2, 10, round(x * 2) / 2, 12 + v * 0.24)  # type: ignore[call-overload]
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(theme.colour("hot"), 3))
            p.drawRoundedRect(QRectF(1.5, 1.5, 41, 41), 10, 10)

    def mouseReleaseEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        if self._clickable and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def keyPressEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        if self._clickable and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(e)


class Segmented(QFrame):
    picked = Signal(str)

    def __init__(self, options: list[tuple[str, str]], current: str = "") -> None:
        super().__init__()
        self.setObjectName("seg")
        self._group = QButtonGroup(self)
        self.buttons: dict[str, QPushButton] = {}
        box = row(gap=0, margins=(3, 3, 3, 3))
        for key, text in options:
            b = QPushButton(text)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self.picked.emit(k))
            self._group.addButton(b)
            self.buttons[key] = b
            box.addWidget(b, 1)
        self.setLayout(box)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.select(current)

    def select(self, key: str) -> None:
        if b := self.buttons.get(key):
            b.setChecked(True)


class WheelProofSlider(QSlider):
    """Scrolling the panel must not change a setting by accident."""

    def wheelEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        e.ignore()


class QuietCombo(QComboBox):
    """Scrolling the page must not change a setting under the mouse."""

    def wheelEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        e.ignore()


class ControlSlider(QWidget):
    changed = Signal(float)

    def __init__(self, control: Control, value: float) -> None:
        super().__init__()
        self.control = control
        self._steps = round((control.maximum - control.minimum) / control.step)
        self._shown = label(kind="quiet")
        self.slider = WheelProofSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, self._steps)
        self.slider.setAccessibleName(tr(control.label))
        self.slider.setPageStep(max(1, self._steps // 10))
        name = label(tr(control.label), "label")
        self.setLayout(
            column(
                row(name, None, self._shown),
                self.slider,
                *([label(tr(control.note), "quiet", wrap=True)] if control.note else []),
                gap=2,
            )
        )
        self.set(value)
        self.slider.valueChanged.connect(self._moved)

    def value(self) -> float:
        return round(self.control.minimum + self.slider.value() * self.control.step, 4)

    def set(self, value: float) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(round((self.control.clamp(value) - self.control.minimum) / self.control.step))
        self.slider.blockSignals(False)
        self._shown.setText(self.control.show(self.value()))

    def _moved(self) -> None:
        self._shown.setText(self.control.show(self.value()))
        self.changed.emit(self.value())


class ControlChoice(QWidget):
    """A control with named options. Its value is the position in the list."""

    changed = Signal(float)

    def __init__(self, control: Control, value: float) -> None:
        super().__init__()
        self.control = control
        self.box = QuietCombo()
        self.box.setAccessibleName(tr(control.label))
        for name in control.choices:
            self.box.addItem(tr(name))
        self.box.activated.connect(lambda i: self.changed.emit(float(i)))
        note = [label(tr(control.note), "quiet", wrap=True)] if control.note else []
        self.setLayout(column(label(tr(control.label), "label"), self.box, *note, gap=4))
        self.set(value)

    def value(self) -> float:
        return float(self.box.currentIndex())

    def set(self, value: float) -> None:
        self.box.setCurrentIndex(round(self.control.clamp(value)))


class Toast(QFrame):
    """Short message at the bottom of the window, with one optional action such as Undo."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("toast")
        self._text, self._button = label(), QPushButton()
        self._action: Callable[[], object] | None = None
        self._late: Callable[[], object] | None = None
        self._button.clicked.connect(self._act)
        self.setLayout(row(self._text, self._button, gap=12, margins=(16, 9, 14, 9)))
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self._expire)
        parent.installEventFilter(self)
        self.hide()

    def say(
        self,
        text: str,
        action: str = "",
        on_action: Callable[[], object] | None = None,
        on_expire: Callable[[], object] | None = None,
    ) -> None:
        self._expire()
        self._text.setText(text)
        self._button.setText(action)
        self._button.setVisible(bool(action))
        self._action, self._late = on_action, on_expire
        self._place()
        self.show()
        self.raise_()
        self._timer.start(8000 if action else 4500)

    @property
    def text(self) -> str:
        return self._text.text() if self.isVisible() else ""

    def _act(self) -> None:
        work, self._action, self._late = self._action, None, None
        self._timer.stop()
        self.hide()
        if work:
            work()

    def _expire(self) -> None:
        self._timer.stop()
        self.hide()
        late, self._late, self._action = self._late, None, None
        if late:
            late()

    def _place(self) -> None:
        host = self.parentWidget()
        self._text.setWordWrap(False)
        self.adjustSize()
        if self.width() > host.width() - 60:
            self._text.setWordWrap(True)
            self.setFixedWidth(host.width() - 60)
            self.adjustSize()
        self.move(
            (host.width() - self.width()) // 2, host.height() - self.height() - 172
        )  # clear of the player and the Generate button

    def eventFilter(self, _: object, e: QEvent) -> bool:
        if e.type() == QEvent.Type.Resize and self.isVisible():
            self._place()
        return False
