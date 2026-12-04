"""Fluent-Theme für PySide6: Tokens (hell/dunkel), Schrift, Stylesheet, Mica.

Farbwerte nur hier – entspricht den ThemeResource-Pinseln von WinUI. Die Werte folgen den
WinUI-3-Theme-Ressourcen (z. B. TextFillColorPrimary, CardBackgroundFillColorDefault); sie sind aus der
Dokumentation übernommen und sollten auf einem Windows-11-Rechner gegen WinUI Gallery verglichen werden.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication, QStyleFactory, QWidget


@dataclass(frozen=True)
class Tokens:
    dark: bool
    window: str                 # SolidBackgroundFillColorBase (Mica-Ersatz)
    layer: str                  # LayerFillColorDefault (Inhaltsebene)
    layer_stroke: str
    card: str                   # CardBackgroundFillColorDefault
    card_secondary: str
    card_stroke: str
    text: str                   # TextFillColorPrimary
    text2: str                  # TextFillColorSecondary
    text3: str                  # TextFillColorTertiary
    text_disabled: str
    control: str                # ControlFillColorDefault
    control_hover: str          # ControlFillColorSecondary
    control_pressed: str        # ControlFillColorTertiary
    control_disabled: str
    control_stroke: str
    control_stroke_bottom: str  # ControlStrokeColorSecondary (Unterkante)
    strong_stroke: str          # ControlStrongStrokeColorDefault
    subtle_hover: str           # SubtleFillColorSecondary
    subtle_pressed: str         # SubtleFillColorTertiary
    divider: str
    accent: str                 # AccentFillColorDefault
    accent_hover: str
    accent_pressed: str
    on_accent: str
    accent_text: str            # AccentTextFillColorPrimary
    info_bg: str
    success_bg: str
    caution_bg: str
    critical_bg: str
    info_icon: str
    success_icon: str
    caution_icon: str
    critical_icon: str
    image_bg: str               # Hintergrund hinter Bildern


def _accent_from_system(dark: bool) -> tuple[str, str, str, str]:
    """Systemakzent (Qt ≥ 6.6: QPalette.Accent), abgestuft wie AccentFillColorDefault."""
    pal = QGuiApplication.palette()
    role = getattr(QPalette.ColorRole, "Accent", None)
    base = pal.color(role) if role is not None else QColor("#0078D4")
    if not base.isValid() or base.saturation() < 30:
        base = QColor("#0078D4")
    if dark:
        a = base.lighter(150) if base.lightness() < 150 else base
        return a.name(), a.darker(108).name(), a.darker(118).name(), "#000000"
    a = base.darker(125) if base.lightness() > 110 else base
    return a.name(), a.lighter(112).name(), a.lighter(125).name(), "#FFFFFF"


def make_tokens(dark: bool) -> Tokens:
    acc, acc_h, acc_p, on_acc = _accent_from_system(dark)
    if dark:
        return Tokens(
            dark=True, window="#202020", layer="rgba(58,58,58,0.30)", layer_stroke="rgba(0,0,0,0.10)",
            card="rgba(255,255,255,0.0512)", card_secondary="rgba(255,255,255,0.0326)",
            card_stroke="rgba(0,0,0,0.10)",
            text="#FFFFFF", text2="rgba(255,255,255,0.786)", text3="rgba(255,255,255,0.544)",
            text_disabled="rgba(255,255,255,0.363)",
            control="rgba(255,255,255,0.0605)", control_hover="rgba(255,255,255,0.0837)",
            control_pressed="rgba(255,255,255,0.0326)", control_disabled="rgba(255,255,255,0.0419)",
            control_stroke="rgba(255,255,255,0.0698)", control_stroke_bottom="rgba(255,255,255,0.0930)",
            strong_stroke="rgba(255,255,255,0.544)",
            subtle_hover="rgba(255,255,255,0.0605)", subtle_pressed="rgba(255,255,255,0.0419)",
            divider="rgba(255,255,255,0.0837)",
            accent=acc, accent_hover=acc_h, accent_pressed=acc_p, on_accent=on_acc, accent_text=acc,
            info_bg="rgba(255,255,255,0.0326)", success_bg="#393D1B", caution_bg="#433519",
            critical_bg="#442726", info_icon=acc, success_icon="#6CCB5F", caution_icon="#FCE100",
            critical_icon="#FF99A4", image_bg="#1A1A1A",
        )
    return Tokens(
        dark=False, window="#F3F3F3", layer="rgba(255,255,255,0.50)", layer_stroke="rgba(0,0,0,0.0578)",
        card="rgba(255,255,255,0.70)", card_secondary="rgba(246,246,246,0.50)",
        card_stroke="rgba(0,0,0,0.0578)",
        text="rgba(0,0,0,0.896)", text2="rgba(0,0,0,0.606)", text3="rgba(0,0,0,0.446)",
        text_disabled="rgba(0,0,0,0.361)",
        control="rgba(255,255,255,0.70)", control_hover="rgba(249,249,249,0.50)",
        control_pressed="rgba(249,249,249,0.30)", control_disabled="rgba(249,249,249,0.30)",
        control_stroke="rgba(0,0,0,0.0578)", control_stroke_bottom="rgba(0,0,0,0.1622)",
        strong_stroke="rgba(0,0,0,0.446)",
        subtle_hover="rgba(0,0,0,0.0373)", subtle_pressed="rgba(0,0,0,0.0241)",
        divider="rgba(0,0,0,0.0803)",
        accent=acc, accent_hover=acc_h, accent_pressed=acc_p, on_accent=on_acc, accent_text=acc,
        info_bg="rgba(246,246,246,0.50)", success_bg="#DFF6DD", caution_bg="#FFF4CE",
        critical_bg="#FDE7E9", info_icon=acc, success_icon="#0F7B0F", caution_icon="#9D5D00",
        critical_icon="#C42B1C", image_bg="#E9E9E9",
    )


# --------------------------------------------------------------------- Systemzustand

def system_is_dark() -> bool:
    forced = os.environ.get("FOTOSORTIERER_THEME", "").lower()   # "dark" / "light" erzwingen
    if forced in ("dark", "light"):
        return forced == "dark"
    app = QGuiApplication.instance()
    if app is not None:
        scheme = app.styleHints().colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return True
        if scheme == Qt.ColorScheme.Light:
            return False
    return QGuiApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128


def high_contrast_active() -> bool:
    """Windows-Kontrastmodus (SPI_GETHIGHCONTRAST). Dann keine eigenen Farben."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        class HIGHCONTRASTW(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwFlags", wintypes.DWORD),
                        ("lpszDefaultScheme", wintypes.LPWSTR)]

        hc = HIGHCONTRASTW()
        hc.cbSize = ctypes.sizeof(HIGHCONTRASTW)
        ok = ctypes.windll.user32.SystemParametersInfoW(0x0042, hc.cbSize, ctypes.byref(hc), 0)
        return bool(ok) and bool(hc.dwFlags & 0x1)
    except Exception:  # noqa: BLE001
        return False


def windows_build() -> int:
    if sys.platform != "win32":
        return 0
    try:
        return sys.getwindowsversion().build
    except Exception:  # noqa: BLE001
        return 0


# --------------------------------------------------------------------- Schrift

TYPE_RAMP = {               # Größe px, Gewicht, optische Variante
    "caption": (12, QFont.Weight.Normal, "Small"),
    "body": (14, QFont.Weight.Normal, "Text"),
    "body_strong": (14, QFont.Weight.DemiBold, "Text"),
    "subtitle": (20, QFont.Weight.DemiBold, "Display"),
    "title": (28, QFont.Weight.DemiBold, "Display"),
}


def _families(optical: str) -> list[str]:
    fams = [f"Segoe UI Variable {optical}", "Segoe UI Variable"]
    if sys.platform == "win32":
        fams.append("Segoe UI")  # nur Windows 10 ohne Segoe UI Variable
    fams.append(QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont).family())
    return fams


def font(role: str = "body") -> QFont:
    size, weight, optical = TYPE_RAMP[role]
    f = QFont()
    f.setFamilies(_families(optical))
    f.setPixelSize(size)
    f.setWeight(weight)
    return f


def set_font(widget: QWidget, role: str) -> QWidget:
    widget.setFont(font(role))
    widget.setProperty("typeRole", role)
    return widget


# --------------------------------------------------------------------- Stylesheet

def check_path(t: Tokens) -> str:
    from .icons import checkmark_file
    return checkmark_file(t.on_accent)


def stylesheet(t: Tokens) -> str:
    return f"""
* {{ color: {t.text}; }}
QMainWindow, QDialog {{ background: {t.window}; }}
QWidget#NavPane {{ background: transparent; }}
QWidget#ContentLayer {{ background: {t.layer}; border-top: 1px solid {t.layer_stroke};
    border-left: 1px solid {t.layer_stroke}; border-top-left-radius: 8px; }}
QStackedWidget, QScrollArea, QScrollArea > QWidget > QWidget#ScrollBody {{ background: transparent; }}
QScrollArea {{ border: none; }}
QLabel[secondary="true"] {{ color: {t.text2}; }}
QLabel[tertiary="true"] {{ color: {t.text3}; }}
QLabel:disabled {{ color: {t.text_disabled}; }}

/* Karten (SettingsCard, Ledger) – 8 px, keine Schatten */
QFrame#Card {{ background: {t.card}; border: 1px solid {t.card_stroke}; border-radius: 8px; }}
QFrame#CardRow {{ background: {t.card}; border: 1px solid {t.card_stroke}; border-radius: 4px; }}
QFrame#Divider {{ background: {t.divider}; max-height: 1px; min-height: 1px; border: none; }}
QFrame#Inspector {{ background: {t.card_secondary}; border: 1px solid {t.card_stroke}; border-radius: 8px; }}
QLabel#ImageWell {{ background: {t.image_bg}; border-radius: 4px; color: {t.text3}; }}

/* Navigation */
QListWidget#Nav {{ background: transparent; border: none; outline: 0; }}
QListWidget#Nav::item {{ height: 36px; padding-left: 12px; border-radius: 4px; margin: 2px 4px; color: {t.text}; }}
QListWidget#Nav::item:hover {{ background: {t.subtle_hover}; }}
QListWidget#Nav::item:selected {{ background: {t.subtle_hover}; color: {t.text}; }}
QListWidget#Nav::item:disabled {{ color: {t.text_disabled}; }}

/* Schaltflächen – 4 px */
QPushButton, QToolButton {{ background: {t.control}; border: 1px solid {t.control_stroke};
    border-bottom: 1px solid {t.control_stroke_bottom}; border-radius: 4px; padding: 5px 12px; min-height: 22px; }}
QPushButton:hover, QToolButton:hover {{ background: {t.control_hover}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {t.control_pressed}; color: {t.text2}; }}
QPushButton:disabled, QToolButton:disabled {{ background: {t.control_disabled}; color: {t.text_disabled}; }}
QPushButton:focus, QToolButton:focus {{ outline: none; }}
QPushButton[accent="true"] {{ background: {t.accent}; color: {t.on_accent}; border: 1px solid {t.accent}; }}
QPushButton[accent="true"]:hover {{ background: {t.accent_hover}; border-color: {t.accent_hover}; }}
QPushButton[accent="true"]:pressed {{ background: {t.accent_pressed}; border-color: {t.accent_pressed}; }}
QPushButton[accent="true"]:disabled {{ background: {t.control_disabled}; color: {t.text_disabled};
    border-color: {t.control_stroke}; }}
QToolButton[subtle="true"] {{ background: transparent; border: none; padding: 5px 8px; }}
QToolButton[subtle="true"]:hover {{ background: {t.subtle_hover}; }}
QToolButton[subtle="true"]:pressed {{ background: {t.subtle_pressed}; }}
QToolButton[subtle="true"]:checked {{ background: {t.subtle_hover}; }}

/* Eingabe */
QLineEdit, QComboBox {{ background: {t.control}; border: 1px solid {t.control_stroke};
    border-bottom: 1px solid {t.strong_stroke}; border-radius: 4px; padding: 5px 10px; min-height: 22px;
    selection-background-color: {t.accent}; selection-color: {t.on_accent}; }}
QLineEdit:hover, QComboBox:hover {{ background: {t.control_hover}; }}
QLineEdit:focus {{ border-bottom: 2px solid {t.accent}; padding-bottom: 4px; }}
QComboBox::drop-down {{ border: none; width: 28px; }}
QComboBox QAbstractItemView {{ background: {t.window}; border: 1px solid {t.card_stroke}; border-radius: 8px;
    padding: 4px; outline: 0; selection-background-color: {t.subtle_hover}; selection-color: {t.text}; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 4px; border: 1px solid {t.strong_stroke};
    background: {t.control}; }}
QCheckBox::indicator:checked {{ background: {t.accent}; border-color: {t.accent};
    image: url({check_path(t)}); }}

/* Fortschritt – schlank wie WinUI ProgressBar */
QProgressBar {{ background: {t.strong_stroke}; border: none; border-radius: 1px; max-height: 3px;
    min-height: 3px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {t.accent}; border-radius: 1px; }}

/* Schieberegler */
QSlider::groove:horizontal {{ height: 4px; background: {t.strong_stroke}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {t.accent}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 10px; height: 10px; margin: -8px 0; border-radius: 10px;
    background: {t.window}; border: 5px solid {t.accent}; }}

/* Raster (GridView) – dicht, 0 px im Raster laut Skill, Auswahl über Akzentrahmen */
QListWidget#Grid, QListWidget#GroupList {{ background: transparent; border: none; outline: 0; }}
QListWidget#Grid::item {{ border: 2px solid transparent; border-radius: 0px; padding: 4px; color: {t.text}; }}
QListWidget#Grid::item:hover {{ background: {t.subtle_hover}; }}
QListWidget#Grid::item:selected {{ border: 2px solid {t.accent}; background: {t.subtle_hover}; color: {t.text}; }}
QListWidget#GroupList::item {{ padding: 8px 10px; border-radius: 4px; margin: 1px 0; color: {t.text}; }}
QListWidget#GroupList::item:hover {{ background: {t.subtle_hover}; }}
QListWidget#GroupList::item:selected {{ background: {t.subtle_hover}; color: {t.text};
    border-left: 3px solid {t.accent}; }}

QTableWidget {{ background: {t.card}; border: 1px solid {t.card_stroke}; border-radius: 8px;
    gridline-color: {t.divider}; selection-background-color: {t.subtle_hover}; selection-color: {t.text}; }}
QHeaderView::section {{ background: transparent; border: none; border-bottom: 1px solid {t.divider};
    padding: 6px 8px; color: {t.text2}; }}
QMenu {{ background: {t.window}; border: 1px solid {t.card_stroke}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 24px 6px 12px; border-radius: 4px; }}
QMenu::item:selected {{ background: {t.subtle_hover}; }}
QToolTip {{ background: {t.window}; color: {t.text}; border: 1px solid {t.card_stroke}; padding: 6px 8px; }}
"""


# --------------------------------------------------------------------- Mica (Windows 11)

def mica_requested() -> bool:
    """Mica im Inhaltsbereich nur auf ausdrücklichen Wunsch (FOTOSORTIERER_MICA=1).

    Hintergrund: Für Mica muss das Qt-Fenster durchsichtig sein (WA_TranslucentBackground plus
    DwmExtendFrameIntoClientArea). Unter Windows 11 löscht Qt dann beim Seitenwechsel und beim Scrollen
    die alten Inhalte nicht zuverlässig – vorige Seiten scheinen durch und überlagern die neue Seite.
    Deshalb bleibt das Fenster standardmäßig deckend (einfarbige Mica-Ersatzfarbe).
    """
    return os.environ.get("FOTOSORTIERER_MICA", "") == "1"


def apply_window_backdrop(widget: QWidget, dark: bool) -> bool:
    """Dunkle Titelleiste und runde Ecken über die DWM-Schnittstelle; Mica nur mit mica_requested().

    Nur Windows 11 (Build ≥ 22621 für DWMWA_SYSTEMBACKDROP_TYPE).
    Rückgabe: True, wenn Mica im Inhaltsbereich aktiv ist (dann müssen Fensterflächen durchsichtig bleiben).
    """
    build = windows_build()
    if build < 22000:
        return False
    try:
        import ctypes
        hwnd = int(widget.winId())
        dwm = ctypes.windll.dwmapi

        def set_attr(attr: int, value: int) -> int:
            v = ctypes.c_int(value)
            return dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))

        set_attr(20, 1 if dark else 0)        # DWMWA_USE_IMMERSIVE_DARK_MODE
        set_attr(33, 2)                       # DWMWA_WINDOW_CORNER_PREFERENCE = ROUND
        if build < 22621 or not mica_requested():
            return False
        if set_attr(38, 2) != 0:              # DWMWA_SYSTEMBACKDROP_TYPE = DWMSBT_MAINWINDOW (Mica)
            return False

        class MARGINS(ctypes.Structure):
            _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int), ("t", ctypes.c_int), ("b", ctypes.c_int)]

        dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(MARGINS(-1, -1, -1, -1)))
        return True
    except Exception:  # noqa: BLE001
        return False


# --------------------------------------------------------------------- Manager

class ThemeManager(QObject):
    """Hält die aktuellen Tokens und meldet Wechsel (System hell/dunkel, Kontrastmodus)."""
    changed = Signal()

    def __init__(self, app: QApplication):
        super().__init__(app)
        self.app = app
        self.mica = False
        self.high_contrast = high_contrast_active()
        self.tokens = make_tokens(system_is_dark())
        self._watchers: list[Callable[[Tokens], None]] = []
        app.styleHints().colorSchemeChanged.connect(lambda *_: self.refresh())

    def install(self) -> None:
        if not self.high_contrast:
            self.app.setStyle(QStyleFactory.create("Fusion"))
        self.app.setFont(font("body"))
        self.apply()

    def apply(self) -> None:
        if self.high_contrast:
            self.app.setStyleSheet("")      # Systemfarben des Kontrastmodus
        else:
            css = stylesheet(self.tokens)
            if self.mica:
                css += "QMainWindow { background: transparent; }"
            self.app.setStyleSheet(css)
        for w in list(self._watchers):
            try:
                w(self.tokens)
            except RuntimeError:
                self._watchers.remove(w)
        self.changed.emit()

    def refresh(self) -> None:
        self.high_contrast = high_contrast_active()
        self.tokens = make_tokens(system_is_dark())
        self.apply()

    def watch(self, fn: Callable[[Tokens], None]) -> None:
        self._watchers.append(fn)
        fn(self.tokens)

    def enable_mica(self, window: QWidget) -> None:
        if self.high_contrast:
            return
        if apply_window_backdrop(window, self.tokens.dark):
            window.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.mica = True
            self.apply()


_manager: ThemeManager | None = None


def manager() -> ThemeManager:
    global _manager
    if _manager is None:
        app = QApplication.instance()
        _manager = ThemeManager(app)
    return _manager


def tokens() -> Tokens:
    return manager().tokens
