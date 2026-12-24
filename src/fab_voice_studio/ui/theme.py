"""Colours, fonts, icons and the style sheet. Cobalt is the app; coral is what is speaking now, and warnings."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from .. import paths

LIGHT = {"bg": "#FFFFFF", "ink": "#13151D", "mute": "#585D6B", "line": "#E2E3E8", "soft": "#F4F4F5", "raise": "#FFFFFF", "brand": "#1B3FE0", "brandhi": "#2F52F0", "brandink": "#1B3FE0", "tint": "#E9EDFF", "rail": "#1B3FE0", "hot": "#E2401C", "ok": "#0C7A54", "edge": "#8A8F9E"}  # fmt: skip
DARK = {"bg": "#111319", "ink": "#F0F1F5", "mute": "#A5AABB", "line": "#2B2F3B", "soft": "#1A1D26", "raise": "#1F232E", "brand": "#3D5CF5", "brandhi": "#5673FF", "brandink": "#9DB0FF", "tint": "#1F2A5C", "rail": "#101F70", "hot": "#FF7A5A", "ok": "#58C99B", "edge": "#6B7184"}  # fmt: skip
PITCH = {"low": "#1A2F9E", "mid": "#0B7D86", "high": "#C8432A", "unknown": "#6B7184"}
FAMILIES = ["Anek Bangla", "Nirmala UI", "Segoe UI"]

ICONS = {
    "studio": "M5 4h9l5 5v11H5zM9 12h7M9 16h5", "voices": "M4 10v4M8 6v12M12 9v6M16 4v16M20 10v4", "library": "M4 5h16M4 12h16M4 19h10", "words": "M5 4h12a2 2 0 0 1 2 2v14H7a2 2 0 0 1-2-2zM9 9h6M9 13h4",
    "settings": "M4 7h10M18 7h2M4 17h2M10 17h10M16 5v4M8 15v4", "play": "M8 5v14l11-7z", "pause": "M7.5 5.5h2.5v13H7.5zM14 5.5h2.5v13H14z", "prev": "M18 6l-8 6 8 6zM6 6v12", "next": "M6 6l8 6-8 6zM18 6v12",
    "vol": "M4 9.5v5h3.5L12 18V6L7.5 9.5zM16 9a4 4 0 0 1 0 6", "again": "M19 12a7 7 0 1 1-2.2-5.1M19 4v4h-4", "bin": "M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13", "heart": "M12 20C5 15 3 12 3 8.8A4.3 4.3 0 0 1 12 7a4.3 4.3 0 0 1 9 1.8C21 12 19 15 12 20z",
    "left": "M14 6l-6 6 6 6", "right": "M10 6l6 6-6 6", "x": "M6 6l12 12M18 6L6 18", "plus": "M12 5v14M5 12h14", "minus": "M5 12h14", "stop": "M7 7h10v10H7z", "save": "M12 4v11M7 11l5 5 5-5M5 20h14", "more": "M6 12h.01M12 12h.01M18 12h.01",
    "folder": "M4 6h6l2 2h8v11H4z", "down": "M6 9l6 6 6-6", "file": "M6 4h8l4 4v12H6zM12 11v6M9 14h6", "check": "M5 12l5 5 9-10",
}  # fmt: skip
FILLED = {"play", "pause", "stop"}


class Theme(QObject):
    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.choice = "system"
        self.colours = LIGHT

    @property
    def dark(self) -> bool:
        return self.colours is DARK

    def start(self, app: QApplication, choice: str) -> None:
        for name in ("Regular", "Medium", "SemiBold", "Bold"):
            QFontDatabase.addApplicationFont(str(paths.assets() / "fonts" / f"AnekBangla-{name}.ttf"))
        app.setStyle("Fusion")
        app.setFont(font(16))
        app.styleHints().colorSchemeChanged.connect(lambda _: self.apply())
        self.apply(choice)

    def apply(self, choice: str | None = None) -> None:
        self.choice = choice or self.choice
        app = QApplication.instance()
        assert isinstance(app, QApplication)
        dark = self.choice == "dark" or (self.choice == "system" and app.styleHints().colorScheme() == Qt.ColorScheme.Dark)
        self.colours = DARK if dark else LIGHT
        c, p = self.colours, QPalette()
        for role, name in {
            QPalette.ColorRole.Window: "bg", QPalette.ColorRole.Base: "raise", QPalette.ColorRole.Text: "ink", QPalette.ColorRole.WindowText: "ink", QPalette.ColorRole.Button: "raise", QPalette.ColorRole.ButtonText: "ink",
            QPalette.ColorRole.Highlight: "brand", QPalette.ColorRole.PlaceholderText: "mute", QPalette.ColorRole.ToolTipBase: "ink", QPalette.ColorRole.ToolTipText: "bg", QPalette.ColorRole.Link: "brandink",
        }.items():  # fmt: skip
            p.setColor(role, QColor(c[name]))
        p.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
        app.setPalette(p)
        app.setStyleSheet(sheet(c))
        self.changed.emit()

    def colour(self, name: str) -> QColor:
        return QColor(self.colours.get(name) or PITCH.get(name) or name)


theme = Theme()


def font(px: float, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    f = QFont()
    f.setFamilies(FAMILIES)
    f.setPixelSize(round(px))
    f.setWeight(weight)
    return f


@lru_cache(maxsize=512)
def pixmap(name: str, colour: str, size: int = 20, scale: float = 2.0, filled: bool = False) -> QPixmap:
    fill = colour if filled or name in FILLED else "none"
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{ICONS[name]}" fill="{fill}" stroke="{colour}" stroke-width="{3 if name == "more" else 1.8}" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    pm = QPixmap(round(size * scale), round(size * scale))
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(pm.rect()))
    painter.end()
    pm.setDevicePixelRatio(scale)
    return pm


def icon(name: str, colour: str = "mute", size: int = 20, filled: bool = False) -> QIcon:
    i = QIcon(pixmap(name, theme.colour(colour).name(), size, filled=filled))
    i.addPixmap(pixmap(name, theme.colour("edge").name(), size, filled=filled), QIcon.Mode.Disabled)
    return i


def _arrow(colour: str) -> str:
    """Qt style sheets can only take an arrow from a file."""
    path = paths.folder("cache") / f"arrow-{colour.strip('#')}.png"
    if not path.exists():
        pixmap("down", colour, 16, 1).save(str(path))
    return path.as_posix()


def _tick() -> str:
    path = paths.folder("cache") / "tick.png"
    if not path.exists():
        pixmap("check", "#FFFFFF", 18, 1).save(str(path))
    return path.as_posix()


def sheet(c: dict[str, str]) -> str:
    return f"""
* {{ outline: 0; }}
QMainWindow, QDialog, #page, #studio {{ background: {c["bg"]}; }}
QToolTip {{ background: {c["ink"]}; color: {c["bg"]}; border: 0; padding: 5px 8px; font-size: 14px; }}
QLabel {{ background: transparent; color: {c["ink"]}; }}
QLabel[kind="h1"] {{ font-size: 34px; font-weight: 700; }}
QLabel[kind="h2"] {{ font-size: 19px; font-weight: 600; }}
QLabel[kind="name"] {{ font-size: 18px; font-weight: 600; }}
QLabel[kind="label"] {{ font-weight: 500; }}
QLabel[kind="quiet"] {{ color: {c["mute"]}; font-size: 15px; }}
QLabel[kind="ok"] {{ color: {c["ok"]}; font-size: 15px; }}
QLabel[kind="warn"] {{ color: {c["hot"]}; font-size: 15px; }}
QLabel[kind="badge"] {{ color: {c["mute"]}; font-size: 13px; font-weight: 500; border: 1px solid {c["line"]}; border-radius: 10px; padding: 1px 8px; }}
QLabel[kind="badgein"] {{ color: {c["brandink"]}; background: {c["tint"]}; font-size: 13px; font-weight: 500; border-radius: 10px; padding: 2px 8px; }}
QLabel[kind="warnname"] {{ font-size: 18px; font-weight: 600; color: {c["hot"]}; }}
#script {{ background: transparent; border: 0; color: {c["ink"]}; selection-background-color: {c["brand"]}; selection-color: #FFFFFF; }}
QSpinBox {{ background: {c["raise"]}; color: {c["ink"]}; border: 1px solid {c["line"]}; border-radius: 9px; padding: 0 12px; }}
QScrollArea, #plain {{ background: transparent; border: 0; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {c["line"]}; border-radius: 4px; min-height: 36px; margin: 2px; }}
QScrollBar::handle:vertical:hover {{ background: {c["edge"]}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; width: 0; }}
QPushButton {{ background: {c["raise"]}; color: {c["ink"]}; border: 1px solid {c["line"]}; border-radius: 9px; padding: 0 16px; min-height: 42px; font-weight: 500; }}
QPushButton:hover {{ border-color: {c["brandink"]}; }}
QPushButton:focus {{ border: 2px solid {c["hot"]}; padding: 0 15px; min-height: 40px; }}
QPushButton:disabled {{ color: {c["edge"]}; border-color: {c["line"]}; }}
QPushButton[size="sm"] {{ min-height: 34px; padding: 0 12px; font-size: 15px; }}
QPushButton[size="sm"]:focus {{ min-height: 32px; padding: 0 11px; }}
QPushButton[kind="go"] {{ background: {c["brand"]}; color: #FFFFFF; border-color: {c["brand"]}; font-weight: 600; }}
QPushButton[kind="go"]:hover {{ background: {c["brandhi"]}; }}
QPushButton[kind="go"]:focus {{ border: 2px solid {c["hot"]}; }}
QPushButton[kind="go"]:disabled {{ background: {c["soft"]}; color: {c["mute"]}; border-color: {c["line"]}; }}
QToolButton {{ background: transparent; border: 0; border-radius: 9px; min-width: 38px; min-height: 38px; color: {c["mute"]}; }}
QToolButton:hover {{ background: {c["soft"]}; }}
QToolButton:focus {{ border: 2px solid {c["hot"]}; }}
QToolButton::menu-indicator {{ image: none; }}
QToolButton[size="sm"] {{ min-width: 28px; min-height: 30px; }}
QToolButton#play {{ background: {c["brand"]}; border-radius: 26px; min-width: 52px; min-height: 52px; max-width: 52px; max-height: 52px; }}
QToolButton#play:hover {{ background: {c["brandhi"]}; }}
QToolButton#play:disabled {{ background: {c["soft"]}; }}
QToolButton#play:focus {{ border: 3px solid {c["hot"]}; min-width: 46px; min-height: 46px; }}
QLineEdit, QComboBox, QPlainTextEdit {{ background: {c["raise"]}; color: {c["ink"]}; border: 1px solid {c["line"]}; border-radius: 9px; padding: 0 12px; min-height: 42px; selection-background-color: {c["brand"]}; selection-color: #FFFFFF; }}
QPlainTextEdit {{ padding: 8px; font-size: 18px; }}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{ border: 2px solid {c["brandink"]}; }}
QLineEdit[kind="title"] {{ border-color: transparent; background: transparent; font-weight: 600; padding: 0 6px; }}
QLineEdit[kind="title"]:hover {{ border-color: {c["line"]}; }}
QLineEdit#title {{ font-size: 22px; }}
QComboBox::drop-down {{ border: 0; width: 30px; }}
QComboBox::down-arrow {{ image: url("{_arrow(c["mute"])}"); width: 16px; height: 16px; }}
QComboBox QAbstractItemView {{ background: {c["raise"]}; color: {c["ink"]}; border: 1px solid {c["line"]}; selection-background-color: {c["tint"]}; selection-color: {c["ink"]}; padding: 4px; }}
QComboBox QAbstractItemView::item {{ min-height: 34px; padding: 0 8px; }}
QMenu {{ background: {c["raise"]}; color: {c["ink"]}; border: 1px solid {c["line"]}; padding: 6px; }}
QMenu::item {{ padding: 8px 22px; border-radius: 6px; }}
QMenu::item:selected {{ background: {c["tint"]}; }}
QMenu::item:disabled {{ color: {c["edge"]}; }}
QMenu::separator {{ height: 1px; background: {c["line"]}; margin: 6px; }}
QCheckBox, QRadioButton {{ spacing: 9px; color: {c["ink"]}; min-height: 30px; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 18px; height: 18px; border: 1.5px solid {c["edge"]}; background: {c["raise"]}; }}
QCheckBox::indicator {{ border-radius: 5px; }}
QRadioButton::indicator {{ border-radius: 10px; }}
QCheckBox::indicator:checked {{ background: {c["brand"]}; border-color: {c["brand"]}; image: url("{_tick()}"); }}
QRadioButton::indicator:checked {{ background: {c["raise"]}; border: 6px solid {c["brand"]}; width: 9px; height: 9px; }}
QCheckBox:focus, QRadioButton:focus {{ color: {c["brandink"]}; }}
QSlider {{ min-height: 28px; }}
QSlider::groove:horizontal {{ height: 6px; border-radius: 3px; background: {c["line"]}; }}
QSlider::sub-page:horizontal {{ background: {c["brand"]}; border-radius: 3px; }}
QSlider::handle:horizontal {{ background: {c["brand"]}; width: 18px; height: 18px; margin: -6px 0; border-radius: 9px; }}
QSlider::handle:horizontal:focus {{ background: {c["hot"]}; }}
QProgressBar {{ background: {c["soft"]}; border: 0; border-radius: 4px; max-height: 8px; }}
QProgressBar::chunk {{ background: {c["brand"]}; border-radius: 4px; }}
#seg {{ background: {c["soft"]}; border: 1px solid {c["line"]}; border-radius: 10px; }}
#seg QPushButton {{ background: transparent; border: 0; border-radius: 7px; min-height: 36px; padding: 0 12px; color: {c["mute"]}; }}
#seg QPushButton:hover {{ color: {c["ink"]}; }}
#seg QPushButton:checked {{ background: {c["raise"]}; color: {c["ink"]}; border: 1px solid {c["line"]}; }}
#seg QPushButton:focus {{ border: 2px solid {c["hot"]}; padding: 0 10px; min-height: 32px; }}
#rail {{ background: {c["rail"]}; }}
#rail QLabel {{ color: #FFFFFF; }}
#rail QLabel#version {{ color: #DFE5FF; font-size: 13px; }}
#rail QLabel#brand {{ font-size: 18px; font-weight: 700; }}
#rail QPushButton {{ background: transparent; border: 0; color: #FFFFFF; text-align: left; padding: 0 12px; min-height: 44px; }}
#rail QPushButton:hover {{ background: rgba(255,255,255,31); }}
#rail QPushButton:checked {{ background: #FFFFFF; color: #1B3FE0; }}
#rail QPushButton:focus {{ border: 2px solid #FFB9A6; padding: 0 10px; min-height: 40px; }}
#topbar {{ background: {c["bg"]}; border: 0; border-bottom: 1px solid {c["line"]}; }}
QProgressBar#run {{ min-height: 4px; max-height: 4px; border-radius: 0; background: {c["line"]}; }}
QProgressBar#run::chunk {{ border-radius: 0; }}
QFrame#run {{ background: {c["bg"]}; border: 0; }}
QLabel[kind="percent"] {{ font-size: 18px; font-weight: 700; color: {c["brandink"]}; }}
#footbar, #dock {{ background: {c["bg"]}; border: 0; border-top: 1px solid {c["line"]}; }}
#side {{ background: {c["bg"]}; border: 0; border-left: 1px solid {c["line"]}; }}
#card {{ background: {c["raise"]}; border: 1px solid {c["line"]}; border-radius: 12px; }}
#card:hover {{ border-color: {c["brandink"]}; }}
#note {{ background: {c["tint"]}; border: 0; border-radius: 10px; }}
#row {{ background: transparent; border: 0; border-bottom: 1px solid {c["line"]}; }}
#rule {{ background: {c["line"]}; border: 0; max-height: 1px; min-height: 1px; }}
#tray, #toast {{ background: {c["ink"]}; border-radius: 12px; }}
#tray QLabel, #toast QLabel {{ color: {c["bg"]}; }}
#toast QPushButton {{ background: transparent; border: 0; color: {c["bg"]}; font-weight: 700; text-decoration: underline; min-height: 28px; padding: 0 6px; }}
"""
