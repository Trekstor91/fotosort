"""Fluent-Bausteine in Qt: NavigationView, InfoBar, SettingsCard, ToggleSwitch, Expander, SelectorBar, Ledger."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Property, QPropertyAnimation, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QAbstractButton, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPushButton, QSizePolicy, QStyle, QStyledItemDelegate, QToolButton,
                               QVBoxLayout, QWidget)

from . import icons
from .icons import _qcolor
from .theme import Tokens, font, manager, set_font


def label(text: str = "", role: str = "body", secondary: bool = False, tertiary: bool = False,
          wrap: bool = False) -> QLabel:
    lbl = QLabel(text)
    set_font(lbl, role)
    if secondary:
        lbl.setProperty("secondary", True)
    if tertiary:
        lbl.setProperty("tertiary", True)
    lbl.setWordWrap(wrap)
    return lbl


def accent_button(text: str) -> QPushButton:
    b = QPushButton(text)
    b.setProperty("accent", True)
    b.setDefault(True)
    b.setMinimumWidth(120)
    return b


def icon_button(text: str, icon_name: str, subtle: bool = False, color_key: str = "text") -> QToolButton:
    b = QToolButton()
    b.setText(text)
    b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon if text else
                         Qt.ToolButtonStyle.ToolButtonIconOnly)
    if subtle:
        b.setProperty("subtle", True)
    b.setIconSize(QSize(16, 16))
    manager().watch(lambda t, b=b: b.setIcon(icons.icon(icon_name, getattr(t, color_key))))
    return b


class IconLabel(QLabel):
    """Symbol als Label, färbt sich beim Themenwechsel neu."""

    def __init__(self, name: str, size: int = 16, color_key: str = "text"):
        super().__init__()
        self.name, self.size_, self.color_key = name, size, color_key
        self.setFixedSize(size, size)
        manager().watch(self._paint)

    def set_icon(self, name: str, color_key: Optional[str] = None):
        self.name = name
        if color_key:
            self.color_key = color_key
        self._paint(manager().tokens)

    def _paint(self, t: Tokens):
        self.setPixmap(icons.pixmap(self.name, getattr(t, self.color_key), self.size_))


def divider() -> QFrame:
    f = QFrame()
    f.setObjectName("Divider")
    return f


# =========================================================================== NavigationView

class NavView(QWidget):
    """NavigationView im Modus „Left“: Einträge oben, Einstellungen unten, Auswahl-Indikator links."""
    selected = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("NavPane")
        self.setFixedWidth(240)
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 8, 4, 8)
        self.top = self._list()
        self.bottom = self._list()
        self.bottom.setFixedHeight(44)
        v.addWidget(self.top, 1)
        v.addWidget(self.bottom)
        self.keys: dict[str, QListWidgetItem] = {}
        self.icons: dict[str, str] = {}
        self._current = ""
        manager().watch(self._recolor)

    def _list(self) -> QListWidget:
        lst = QListWidget()
        lst.setObjectName("Nav")
        lst.setIconSize(QSize(16, 16))
        lst.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lst.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        lst.itemClicked.connect(self._clicked)
        lst.setFont(font("body"))
        lst.setItemDelegate(_NavDelegate(lst))
        return lst

    def add(self, key: str, text: str, icon_name: str, bottom: bool = False):
        lst = self.bottom if bottom else self.top
        it = QListWidgetItem(text)
        it.setData(Qt.ItemDataRole.UserRole, key)
        it.setSizeHint(QSize(200, 40))
        lst.addItem(it)
        self.keys[key] = it
        self.icons[key] = icon_name
        self._recolor(manager().tokens)

    def _recolor(self, t: Tokens):
        for key, it in self.keys.items():
            enabled = bool(it.flags() & Qt.ItemFlag.ItemIsEnabled)
            it.setIcon(icons.icon(self.icons[key], t.text if enabled else t.text_disabled))

    def set_enabled(self, key: str, on: bool):
        it = self.keys[key]
        flags = it.flags()
        it.setFlags(flags | Qt.ItemFlag.ItemIsEnabled if on else flags & ~Qt.ItemFlag.ItemIsEnabled)
        self._recolor(manager().tokens)

    def lock(self, locked: bool):
        """Während eine Aktion läuft, ist die Navigation gesperrt."""
        self.top.setEnabled(not locked)
        self.bottom.setEnabled(not locked)

    def select(self, key: str):
        self._current = key
        for lst in (self.top, self.bottom):
            lst.blockSignals(True)
            lst.clearSelection()
            lst.blockSignals(False)
        it = self.keys.get(key)
        if it:
            it.listWidget().setCurrentItem(it)
            it.setSelected(True)
        self.top.viewport().update()
        self.bottom.viewport().update()

    def _clicked(self, it: QListWidgetItem):
        key = it.data(Qt.ItemDataRole.UserRole)
        if it.flags() & Qt.ItemFlag.ItemIsEnabled:
            self.selected.emit(key)
        self.select(self._current if key != self._current else key)


class _NavDelegate(QStyledItemDelegate):
    """Zeichnet zusätzlich den Auswahl-Indikator (3 × 16 px, Akzent) links am gewählten Eintrag."""

    def paint(self, painter: QPainter, option, index):
        super().paint(painter, option, index)
        if option.state & QStyle.StateFlag.State_Selected:
            t = manager().tokens
            r = option.rect
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.accent))
            painter.drawRoundedRect(QRectF(r.left() + 4, r.center().y() - 7, 3, 16), 1.5, 1.5)
            painter.restore()


# =========================================================================== Seitenkopf / Befehle

class PageHeader(QWidget):
    def __init__(self, title: str, subtitle: str = ""):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 4)
        v.setSpacing(4)
        self.title = label(title, "title")
        v.addWidget(self.title)
        self.subtitle = label(subtitle, "body", secondary=True, wrap=True)
        self.subtitle.setVisible(bool(subtitle))
        v.addWidget(self.subtitle)

    def set_title(self, text: str):
        self.title.setText(text)

    def set_subtitle(self, text: str):
        self.subtitle.setText(text)
        self.subtitle.setVisible(bool(text))


class CommandFooter(QWidget):
    """Befehle rechts unten: Sekundäraktionen links davon, genau eine Primäraktion ganz rechts."""

    def __init__(self):
        super().__init__()
        self.h = QHBoxLayout(self)
        self.h.setContentsMargins(0, 8, 0, 0)
        self.h.setSpacing(8)
        self.left = QHBoxLayout()
        self.left.setSpacing(8)
        self.h.addLayout(self.left)
        self.h.addStretch(1)

    def add_left(self, w: QWidget):
        self.left.addWidget(w)
        return w

    def add_right(self, w: QWidget):
        self.h.addWidget(w)
        return w


# =========================================================================== InfoBar

class InfoBar(QFrame):
    """InfoBar mit Schweregrad: info | success | warning | error."""
    closed = Signal()
    BG = {"info": "info_bg", "success": "success_bg", "warning": "caution_bg", "error": "critical_bg"}
    ICON = {"info": ("info", "info_icon"), "success": ("success", "success_icon"),
            "warning": ("warning", "caution_icon"), "error": ("error", "critical_icon")}

    def __init__(self, severity: str = "info", title: str = "", message: str = "", closable: bool = False):
        super().__init__()
        self.severity = severity
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 10, 8, 10)
        h.setSpacing(12)
        name, key = self.ICON[severity]
        self.icon = IconLabel(name, 16, key)
        h.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.text.setFont(font("body"))
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        h.addWidget(self.text, 1)
        self.close_btn = icon_button("", "cancel", subtle=True)
        self.close_btn.setToolTip("Schließen")
        self.close_btn.clicked.connect(self._close)
        self.close_btn.setVisible(closable)
        h.addWidget(self.close_btn, 0, Qt.AlignmentFlag.AlignTop)
        manager().watch(self._style)
        self.set(severity, title, message)

    def _style(self, t: Tokens):
        self.setStyleSheet(f"InfoBar {{ background: {getattr(t, self.BG[self.severity])}; "
                           f"border: 1px solid {t.card_stroke}; border-radius: 4px; }}")

    def set(self, severity: str, title: str = "", message: str = ""):
        self.severity = severity
        name, key = self.ICON[severity]
        self.icon.set_icon(name, key)
        self._style(manager().tokens)
        html = f"<b>{title}</b>&nbsp;&nbsp;{message}" if title else message
        self.text.setText(html)
        self.setVisible(bool(title or message))

    def _close(self):
        self.hide()
        self.closed.emit()


# =========================================================================== ToggleSwitch

class ToggleSwitch(QAbstractButton):
    """ToggleSwitch (40 × 20) mit „Ein/Aus“-Beschriftung wie in WinUI."""

    def __init__(self, checked: bool = False):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._pos = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(120)
        self.toggled.connect(self._animate)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(84, 24)

    def _get(self):
        return self._pos

    def _set(self, v):
        self._pos = v
        self.update()

    knob = Property(float, _get, _set)

    def _animate(self, on: bool):
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def paintEvent(self, _e):
        t = manager().tokens
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(0.5, 2.5, 40, 19)
        on = self.isChecked()
        enabled = self.isEnabled()
        if on:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.accent) if enabled else _qcolor(t.text_disabled))
        else:
            p.setPen(_qcolor(t.strong_stroke))
            p.setBrush(_qcolor(t.control))
        p.drawRoundedRect(track, 9.5, 9.5)
        knob_d = 12 if not self.underMouse() else 14
        x = 5 + self._pos * (40 - 10 - 12)
        cy = track.center().y()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.on_accent) if on else _qcolor(t.text2))
        p.drawEllipse(QRectF(x + (12 - knob_d) / 2, cy - knob_d / 2, knob_d, knob_d))
        p.setPen(_qcolor(t.text if enabled else t.text_disabled))
        p.setFont(font("body"))
        p.drawText(QRectF(50, 0, 40, 24), Qt.AlignmentFlag.AlignVCenter, "Ein" if on else "Aus")
        if self.hasFocus():
            p.setPen(_qcolor(t.text))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(-0.5, 1, 42, 22), 11, 11)
        p.end()

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)


# =========================================================================== SettingsCard / Gruppen

class SettingsCard(QFrame):
    """SettingsCard: Symbol, Überschrift, Beschreibung, Steuerelement rechts."""

    def __init__(self, icon_name: str, header: str, description: str = "", control: Optional[QWidget] = None):
        super().__init__()
        self.setObjectName("CardRow")
        self.setMinimumHeight(68)
        h = QHBoxLayout(self)
        h.setContentsMargins(16, 12, 16, 12)
        h.setSpacing(16)
        h.addWidget(IconLabel(icon_name, 20), 0, Qt.AlignmentFlag.AlignVCenter)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.header = label(header, "body")
        col.addWidget(self.header)
        self.description = label(description, "caption", secondary=True, wrap=True)
        self.description.setVisible(bool(description))
        col.addWidget(self.description)
        h.addLayout(col, 1)
        self.control = control
        if control is not None:
            h.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)


class SettingsGroup(QWidget):
    """Abschnitt mit Überschrift (Body Strong) und eng gestapelten Karten (4 px Abstand)."""

    def __init__(self, title: str):
        super().__init__()
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(0, 0, 0, 0)
        self.v.setSpacing(4)
        h = label(title, "body_strong")
        h.setContentsMargins(0, 12, 0, 4)
        self.v.addWidget(h)

    def add(self, w: QWidget) -> QWidget:
        self.v.addWidget(w)
        return w


# =========================================================================== Expander

class Expander(QFrame):
    def __init__(self, header: str, icon_name: str = "info"):
        super().__init__()
        self.setObjectName("CardRow")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.btn = QToolButton()
        self.btn.setProperty("subtle", True)
        self.btn.setCheckable(True)
        self.btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn.setMinimumHeight(44)
        self.btn.setStyleSheet("QToolButton { text-align: left; padding-left: 14px; }")
        self.btn.setText(header)
        self.icon_name = icon_name
        v.addWidget(self.btn)
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(46, 4, 16, 12)
        self.body.hide()
        v.addWidget(self.body)
        self.btn.toggled.connect(self._toggle)
        manager().watch(lambda t: self.btn.setIcon(icons.icon(self.icon_name, t.text)))

    def set_header(self, text: str):
        self.btn.setText(text)

    def _toggle(self, on: bool):
        self.body.setVisible(on)


# =========================================================================== SelectorBar

class SelectorBar(QWidget):
    """SelectorBar: Textreiter mit Akzentstrich unter dem gewählten Eintrag (statt Segment-Pille)."""
    changed = Signal(str)

    def __init__(self, items: list[tuple[str, str]]):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(2)
        self.buttons: dict[str, QToolButton] = {}
        for key, text in items:
            b = QToolButton()
            b.setText(text)
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setProperty("subtle", True)
            b.clicked.connect(lambda _=False, k=key: self._select(k))
            h.addWidget(b)
            self.buttons[key] = b
        h.addStretch(1)
        self.current = items[0][0]
        self.buttons[self.current].setChecked(True)
        manager().watch(self._style)

    def _style(self, t: Tokens):
        for b in self.buttons.values():
            b.setStyleSheet(
                f"QToolButton {{ background: transparent; border: none; border-bottom: 3px solid transparent;"
                f" border-radius: 0; padding: 6px 10px; color: {t.text2}; }}"
                f"QToolButton:hover {{ color: {t.text}; }}"
                f"QToolButton:checked {{ color: {t.text}; border-bottom: 3px solid {t.accent}; }}")

    def _select(self, key: str):
        if key != self.current:
            self.current = key
            self.changed.emit(key)

    def set_text(self, key: str, text: str):
        self.buttons[key].setText(text)


# =========================================================================== Ledger

class Ledger(QFrame):
    """Kassenbuch-Zeilen: Symbol · Bezeichnung · Zahl · Ziel. Eine Karte, dünne Trennlinien."""

    def __init__(self, title: str = ""):
        super().__init__()
        self.setObjectName("Card")
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(16, 12, 16, 12)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(0)
        self.grid.setColumnStretch(1, 1)
        self.row = 0
        if title:
            self.grid.addWidget(label(title, "body_strong"), 0, 0, 1, 4)
            self.row = 1

    def clear(self):
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.row = 0

    def add_title(self, text: str):
        lbl = label(text, "body_strong")
        lbl.setContentsMargins(0, 10 if self.row else 0, 0, 6)
        self.grid.addWidget(lbl, self.row, 0, 1, 4)
        self.row += 1

    def add(self, icon_name: str, text: str, value, target: str = "", dim: bool = False):
        ic = IconLabel(icon_name, 16, "text3" if dim else "text2")
        self.grid.addWidget(ic, self.row, 0)
        t = label(text, "body", tertiary=dim)
        t.setMinimumHeight(34)
        self.grid.addWidget(t, self.row, 1)
        num = f"{value:,}".replace(",", ".") if isinstance(value, int) else str(value)
        v = label(num, "body_strong")
        v.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        v.setMinimumWidth(60)
        self.grid.addWidget(v, self.row, 2)
        if target:
            self.grid.addWidget(label(target, "body", secondary=True), self.row, 3)
        self.row += 1
