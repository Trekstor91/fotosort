"""Seiten des Assistenten (Fluent-Gestaltung, siehe docs/ui-brief.md)."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QKeyEvent, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QProgressBar, QPushButton, QScrollArea,
                               QSizePolicy, QSlider, QVBoxLayout, QWidget)

from ..config import SENSITIVITIES, Settings
from ..pipeline import Plan, PlanEntry, month_label
from ..quality import REASON_LABEL
from ..scanner import detect_cloud_folder
from ..similarity import Group
from .common import ImageViewer, ThumbLoader, fmt_eta
from .widgets import (CommandFooter, Expander, IconLabel, InfoBar, Ledger, PageHeader, SelectorBar, SettingsCard,
                      SettingsGroup, ToggleSwitch, accent_button, divider, icon_button, label)

PAGE_MARGINS = (32, 24, 32, 20)
REASON_ICON = {"dark": "warning", "bright": "warning", "blur": "warning"}


class Page(QWidget):
    """Grundgerüst: Kopf, optional scrollbarer Inhalt, Befehlsleiste unten."""

    def __init__(self, title: str, subtitle: str = "", scroll: bool = True):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(*PAGE_MARGINS)
        outer.setSpacing(12)
        self.header = PageHeader(title, subtitle)
        outer.addWidget(self.header)
        self.infobars = QVBoxLayout()
        self.infobars.setSpacing(6)
        outer.addLayout(self.infobars)
        if scroll:
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            area.setFrameShape(QFrame.Shape.NoFrame)
            body = QWidget()
            body.setObjectName("ScrollBody")
            self.body = QVBoxLayout(body)
            self.body.setContentsMargins(0, 0, 8, 0)
            self.body.setSpacing(8)
            area.setWidget(body)
            outer.addWidget(area, 1)
        else:
            self.body = QVBoxLayout()
            self.body.setSpacing(8)
            outer.addLayout(self.body, 1)
        self.footer = CommandFooter()
        outer.addWidget(self.footer)

    def add_infobar(self, bar: InfoBar) -> InfoBar:
        self.infobars.addWidget(bar)
        return bar


def _rel(p: Path, root: Path) -> str:
    try:
        return str(Path(p).relative_to(root))
    except ValueError:
        return str(p)


def _list_label(lines: list[str], limit: int = 300) -> QLabel:
    more = f"\n… und {len(lines) - limit} weitere (siehe exportierte Liste)" if len(lines) > limit else ""
    lbl = label("\n".join(lines[:limit]) + more, "body", secondary=True, wrap=True)
    lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lbl


def _clear(layout):
    while layout.count():
        it = layout.takeAt(0)
        if it.widget():
            it.widget().deleteLater()


# =========================================================================== Ordner (Start)

class StartPage(Page):
    start_requested = Signal(Path)

    def __init__(self, settings: Settings):
        super().__init__("Ordner aufräumen",
                         "Vor dem Verschieben siehst du eine Vorschau. Nichts wird gelöscht, alles ist rückgängig machbar.")
        self.settings = settings
        self.setAcceptDrops(True)
        self.cloud = self.add_infobar(InfoBar())

        # Ordnerwahl
        card = QFrame()
        card.setObjectName("CardRow")
        h = QHBoxLayout(card)
        h.setContentsMargins(16, 14, 16, 14)
        h.setSpacing(12)
        h.addWidget(IconLabel("folder", 20))
        col = QVBoxLayout()
        col.setSpacing(6)
        col.addWidget(label("Ordner", "body"))
        row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("Ordner hierher ziehen oder auswählen")
        self.path_edit.textChanged.connect(self._path_changed)
        row.addWidget(self.path_edit, 1)
        b = QPushButton("Durchsuchen …")
        b.clicked.connect(self._choose)
        row.addWidget(b)
        col.addLayout(row)
        h.addLayout(col, 1)
        self.body.addWidget(card)

        g = SettingsGroup("Phasen")
        self.t_sort = ToggleSwitch()
        self.t_quality = ToggleSwitch()
        self.t_similar = ToggleSwitch()
        g.add(SettingsCard("calendar", "Sortieren (Phase 1 + 2)",
                           "Fotos, Videos und Screenshots erkennen und in Jahr/Monat-Ordner ablegen", self.t_sort))
        g.add(SettingsCard("photo", "Qualität prüfen (Phase 3)",
                           "Zu dunkle, zu helle und unscharfe Fotos nach _Aussortiert verschieben", self.t_quality))
        g.add(SettingsCard("similar", "Ähnliche Bilder (Phase 4)",
                           "Serienbilder gruppieren – du wählst, welche bleiben", self.t_similar))
        self.body.addWidget(g)

        g = SettingsGroup("Optionen")
        self.t_sub = ToggleSwitch()
        self.t_nodate = ToggleSwitch()
        self.sens = QComboBox()
        self.sens.addItems(SENSITIVITIES)
        self.sens.setMinimumWidth(130)
        g.add(SettingsCard("open_folder", "Unterordner einbeziehen", "", self.t_sub))
        g.add(SettingsCard("history", "Ohne verlässliches Datum nach „Ohne Datum“",
                           "Aus: Änderungsdatum der Datei verwenden (im Bericht als unsicher markiert)", self.t_nodate))
        g.add(SettingsCard("tune", "Empfindlichkeit der Qualitätsprüfung",
                           "Verschiebt die kalibrierten Grenzwerte", self.sens))
        self.body.addWidget(g)
        self.body.addStretch(1)

        self.info = label("", "caption", secondary=True)
        self.footer.add_left(self.info)
        self.start_btn = self.footer.add_right(accent_button("Analyse starten"))
        self.start_btn.clicked.connect(self._start)
        self.load_settings()

    def load_settings(self):
        s = self.settings
        self.t_sort.setChecked(s.phase_classify)
        self.t_quality.setChecked(s.phase_quality)
        self.t_similar.setChecked(s.phase_similar)
        self.t_sub.setChecked(s.include_subfolders)
        self.t_nodate.setChecked(s.uncertain_to_no_date)
        self.sens.setCurrentText(s.sensitivity)
        last = s.extra.get("last_folder")
        if last and Path(last).is_dir() and not self.path_edit.text():
            self.path_edit.setText(last)
        self._path_changed()

    def store_settings(self):
        s = self.settings
        s.phase_classify = self.t_sort.isChecked()
        s.phase_quality = self.t_quality.isChecked()
        s.phase_similar = self.t_similar.isChecked()
        s.include_subfolders = self.t_sub.isChecked()
        s.uncertain_to_no_date = self.t_nodate.isChecked()
        s.sensitivity = self.sens.currentText()
        s.extra["last_folder"] = self.path_edit.text()
        s.save()

    def folder(self) -> Optional[Path]:
        t = self.path_edit.text().strip()
        return Path(t).expanduser() if t else None

    def _choose(self):
        d = QFileDialog.getExistingDirectory(self, "Ordner wählen", self.path_edit.text() or str(Path.home()))
        if d:
            self.path_edit.setText(d)

    def _path_changed(self):
        p = self.folder()
        ok = bool(p and p.is_dir())
        self.start_btn.setEnabled(ok)
        self.cloud.hide()
        self.info.setText("" if ok else ("Dieser Ordner existiert nicht." if p else "Bitte einen Ordner wählen."))
        if not ok:
            return
        if p.name.lower().endswith(".photoslibrary"):
            self.cloud.set("error", "Fotos-Mediathek",
                           "Sie wird nicht angefasst, weil Änderungen darin die Mediathek beschädigen würden. "
                           "Fotos zuerst exportieren: Fotos-App → Exportieren → Unveränderte Originale exportieren.")
            self.start_btn.setEnabled(False)
            return
        cloud = detect_cloud_folder(p)
        if cloud:
            self.cloud.set("warning", f"Ordner liegt in {cloud}",
                           "Verschieben darin kann sich auf die Cloud (und z. B. aufs iPhone) auswirken. Empfehlung: "
                           "in einen normalen Ordner außerhalb der Synchronisierung kopieren. Nur online gespeicherte "
                           "Dateien werden übersprungen.")

    def _start(self):
        p = self.folder()
        if p and p.is_dir():
            self.store_settings()
            self.start_requested.emit(p)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for url in e.mimeData().urls():
            p = Path(url.toLocalFile())
            if p.is_dir():
                self.path_edit.setText(str(p))
                break


# =========================================================================== Fortschritt

class ProgressPage(Page):
    pause_toggled = Signal(bool)
    cancel_requested = Signal()

    def __init__(self):
        super().__init__("Bitte warten", scroll=False)
        card = QFrame()
        card.setObjectName("Card")
        v = QVBoxLayout(card)
        v.setContentsMargins(20, 18, 20, 18)
        v.setSpacing(10)
        self.phase = label("", "body_strong")
        v.addWidget(self.phase)
        self.bar = QProgressBar()
        v.addWidget(self.bar)
        row = QHBoxLayout()
        self.current = label("", "caption", secondary=True)
        self.current.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.current.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.current, 1)
        self.eta = label("", "caption", secondary=True)
        row.addWidget(self.eta)
        v.addLayout(row)
        self.body.addWidget(card)
        self.body.addStretch(1)
        self.note = label("", "caption", secondary=True, wrap=True)
        self.footer.add_left(self.note)
        self.pause_btn = self.footer.add_right(icon_button("Pausieren", "pause"))
        self.pause_btn.setCheckable(True)
        self.pause_btn.toggled.connect(self._pause)
        self.cancel_btn = self.footer.add_right(icon_button("Abbrechen", "cancel"))
        self.cancel_btn.clicked.connect(self.cancel_requested.emit)
        self._phase = ""
        self._t0 = time.time()
        self._d0 = 0

    def reset(self, heading: str, note: str = ""):
        self.header.set_title(heading)
        self.note.setText(note)
        self.phase.setText("Wird vorbereitet …")
        self.current.setText("")
        self.eta.setText("")
        self.bar.setRange(0, 0)
        self.pause_btn.blockSignals(True)
        self.pause_btn.setChecked(False)
        self.pause_btn.setText("Pausieren")
        self.pause_btn.blockSignals(False)
        self.cancel_btn.setEnabled(True)
        self._phase = ""

    def update_progress(self, phase: str, done: int, total: int, current: str):
        if phase != self._phase:
            self._phase, self._t0, self._d0 = phase, time.time(), done
        self.phase.setText(f"{phase} – {done:,} von {total:,}".replace(",", ".") if total else phase)
        if total:
            self.bar.setRange(0, total)
            self.bar.setValue(done)
            el = time.time() - self._t0
            rate = (done - self._d0) / el if el > 1 else 0
            self.eta.setText(fmt_eta((total - done) / rate) if rate > 0 else "")
        else:
            self.bar.setRange(0, 0)
        if current:
            self.current.setText(current)

    def _pause(self, on: bool):
        self.pause_btn.setText("Fortsetzen" if on else "Pausieren")
        self.pause_toggled.emit(on)


# =========================================================================== Vorschau

class PreviewPage(Page):
    execute_requested = Signal()
    export_requested = Signal()
    back_requested = Signal()

    def __init__(self):
        super().__init__("Vorschau", "Trockenlauf – es wurde noch nichts verschoben.")
        self.bars = [self.add_infobar(InfoBar()) for _ in range(3)]
        row = QHBoxLayout()
        row.setSpacing(12)
        self.ledger = Ledger()
        row.addWidget(self.ledger, 3)
        self.months = Ledger()
        row.addWidget(self.months, 2, Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(row)
        self.exp_skipped = Expander("Übersprungen", "warning")
        self.exp_unknown = Expander("Unbekannt – bleibt liegen", "info")
        self.body.addWidget(self.exp_skipped)
        self.body.addWidget(self.exp_unknown)
        self.body.addStretch(1)
        b = self.footer.add_left(QPushButton("Abbrechen"))
        b.clicked.connect(self.back_requested.emit)
        b = self.footer.add_left(icon_button("Liste exportieren …", "export"))
        b.clicked.connect(self.export_requested.emit)
        self.exec_btn = self.footer.add_right(accent_button("Ausführen"))
        self.exec_btn.clicked.connect(self.execute_requested.emit)

    def show_plan(self, plan: Plan, root: Path, backend: str, settings: Settings, uncalibrated: list[str]):
        s = plan.summary()
        self.header.set_subtitle(f"Trockenlauf für {root} – es wurde noch nichts verschoben.")
        msgs = []
        if plan.cloud_warning:
            msgs.append(("warning", f"Ordner liegt in {plan.cloud_warning}.",
                         "Verschieben kann sich auf die Cloud auswirken. Nur online gespeicherte Dateien werden übersprungen."))
        if uncalibrated and settings.phase_quality:
            msgs.append(("info", "Standardwerte aktiv.", "Noch nicht kalibriert: " + ", ".join(uncalibrated)
                         + ". Kalibrieren unter Einstellungen."))
        if "Pillow" in backend:
            msgs.append(("warning", "ExifTool nicht gefunden.",
                         "Metadaten kommen aus dem eingebauten Leser; RAW-Dateien ohne JPG haben kein Aufnahmedatum."))
        if not plan.entries:
            msgs.append(("info", "Nichts zu tun.", "Im Ordner liegen keine Dateien, die verschoben würden."))
        for bar, msg in zip(self.bars, msgs + [None] * 3):
            if msg:
                bar.set(*msg)
            else:
                bar.hide()

        lg = self.ledger
        lg.clear()
        if settings.phase_classify:
            lg.add_title("Sortieren")
            lg.add("photo", "Fotos", s["photos"], "→ Fotos / Jahr / Monat")
            lg.add("video", "Videos", s["videos"], "→ Videos / Jahr / Monat")
            lg.add("screenshot", "Screenshots", s["screenshots"], "→ Screenshots")
            lg.add("similar", "Exakte Duplikate", s["duplicates"], "→ _Aussortiert")
            lg.add("calendar", "Ohne Datum", s["no_date"], "→ Ohne Datum")
            lg.add("history", "Unsicheres Datum (Änderungsdatum)", s["uncertain"], "nur Hinweis", dim=True)
        if settings.phase_quality:
            lg.add_title("Qualität")
            for k, ic in (("dark", "warning"), ("bright", "warning"), ("blur", "warning")):
                lg.add(ic, REASON_LABEL[k].capitalize(), s["quality"].get(k, 0), "→ _Aussortiert")
            lg.add("info", "Nachtaufnahmen", s["marked"], "nur markiert", dim=True)
        lg.add_title("Nicht verarbeitet")
        lg.add("info", "Unbekannte Dateien", s["unknown"], "bleiben liegen", dim=True)
        lg.add("warning", "Übersprungen", s["skipped"], "siehe unten", dim=True)

        self.months.clear()
        self.months.add_title("Monate")
        if s["months"]:
            for k, n in s["months"].items():
                self.months.add("calendar", month_label(k), n)
        else:
            self.months.add("info", "keine", "", dim=True)

        for exp, items, header in (
                (self.exp_skipped, [f"{_rel(sk.path, root)} – {sk.reason}" for sk in plan.skipped], "Übersprungen"),
                (self.exp_unknown, [_rel(u.primary, root) for u in plan.unknown], "Unbekannt – bleibt liegen")):
            _clear(exp.body_layout)
            exp.set_header(f"{header} ({len(items)})")
            exp.body_layout.addWidget(_list_label(items))
            exp.setVisible(bool(items))
        self.exec_btn.setEnabled(bool(plan.entries))


# =========================================================================== Qualitätsprüfung (Leuchttisch)

class QualityPage(Page):
    restore_requested = Signal(list)
    sensitivity_changed = Signal(str)
    next_requested = Signal()

    def __init__(self, thumbs: ThumbLoader):
        super().__init__("Qualitätsprüfung",
                         "Fehltreffer markieren und zurückholen – sie gehen zurück in ihren Monatsordner und werden "
                         "künftig nicht erneut aussortiert.", scroll=False)
        self.thumbs = thumbs
        self.entries: list[PlanEntry] = []
        self.msg = self.add_infobar(InfoBar())

        bar = QHBoxLayout()
        self.selector = SelectorBar([("all", "Alle"), ("dark", "Zu dunkel"), ("bright", "Zu hell"),
                                     ("blur", "Unscharf"), ("marked", "Nur markiert")])
        self.selector.changed.connect(lambda _k: self.refresh())
        bar.addWidget(self.selector, 1)
        bar.addWidget(label("Empfindlichkeit", "body", secondary=True))
        bar.addWidget(label("locker", "caption", secondary=True))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 2)
        self.slider.setPageStep(1)
        self.slider.setFixedWidth(120)
        self.slider.sliderReleased.connect(self._slider)
        self.slider.valueChanged.connect(lambda _v: None if self.slider.isSliderDown() else self._slider())
        bar.addWidget(self.slider)
        bar.addWidget(label("streng", "caption", secondary=True))
        self.body.addLayout(bar)

        split = QHBoxLayout()
        split.setSpacing(12)
        self.grid = QListWidget()
        self.grid.setObjectName("Grid")
        self.grid.setViewMode(QListWidget.ViewMode.IconMode)
        self.grid.setIconSize(QSize(168, 168))
        self.grid.setGridSize(QSize(184, 214))
        self.grid.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.grid.setMovement(QListWidget.Movement.Static)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.grid.setWordWrap(True)
        self.grid.setUniformItemSizes(True)
        self.grid.itemDoubleClicked.connect(lambda it: self._open(it.data(Qt.ItemDataRole.UserRole)))
        self.grid.currentItemChanged.connect(lambda cur, _prev: self._inspect(cur))
        split.addWidget(self.grid, 1)
        split.addWidget(self._build_inspector())
        self.body.addLayout(split, 1)

        self.count = label("", "caption", secondary=True)
        self.footer.add_left(self.count)
        self.restore_btn = self.footer.add_right(icon_button("Markierte zurückholen", "undo"))
        self.restore_btn.setToolTip("Taste R")
        self.restore_btn.clicked.connect(self._restore_selected)
        self.next_btn = self.footer.add_right(accent_button("Bestätigen und weiter"))
        self.next_btn.clicked.connect(self.next_requested.emit)
        QShortcut(QKeySequence("R"), self, activated=self._restore_selected)
        self._sens = "normal"

    def _build_inspector(self) -> QFrame:
        ins = QFrame()
        ins.setObjectName("Inspector")
        ins.setFixedWidth(300)
        v = QVBoxLayout(ins)
        v.setContentsMargins(16, 16, 16, 16)
        v.setSpacing(8)
        self.i_img = QLabel("Foto auswählen")
        self.i_img.setObjectName("ImageWell")
        self.i_img.setFixedSize(268, 200)
        self.i_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.i_img)
        self.i_name = label("", "body_strong", wrap=True)
        v.addWidget(self.i_name)
        row = QHBoxLayout()
        self.i_reason_icon = IconLabel("warning", 16, "caution_icon")
        row.addWidget(self.i_reason_icon)
        self.i_reason = label("", "body")
        row.addWidget(self.i_reason, 1)
        v.addLayout(row)
        v.addWidget(divider())
        self.i_values = label("", "caption", secondary=True, wrap=True)
        self.i_values.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(self.i_values)
        v.addStretch(1)
        row = QHBoxLayout()
        self.i_restore = icon_button("Zurückholen", "undo")
        self.i_restore.clicked.connect(self._restore_current)
        row.addWidget(self.i_restore)
        self.i_zoom = icon_button("Großansicht", "zoom")
        self.i_zoom.clicked.connect(lambda: self._current() and self._open(self._current()))
        row.addWidget(self.i_zoom)
        v.addLayout(row)
        self._inspect(None)
        return ins

    def set_entries(self, entries: list[PlanEntry], sensitivity: str, message: str = ""):
        self.entries = entries
        self._sens = sensitivity
        self.slider.blockSignals(True)
        self.slider.setValue({"locker": 0, "normal": 1, "streng": 2}.get(sensitivity, 1))
        self.slider.blockSignals(False)
        if message:
            self.msg.set("info", "", message)
        else:
            self.msg.hide()
        self.refresh()

    def show_message(self, severity: str, title: str, text: str):
        self.msg.set(severity, title, text)

    def _slider(self):
        sens = ("locker", "normal", "streng")[self.slider.value()]
        if sens != self._sens:
            self._sens = sens
            self.sensitivity_changed.emit(sens)

    def _matches(self, e: PlanEntry, f: str) -> bool:
        if f == "marked":
            return bool(e.quality_reason and e.quality_mark_only)
        return e.rejected and (f == "all" or e.quality_reason == f)

    def refresh(self):
        f = self.selector.current
        for key in ("all", "dark", "bright", "blur", "marked"):
            n = sum(1 for e in self.entries if self._matches(e, key))
            base = {"all": "Alle", "dark": "Zu dunkel", "bright": "Zu hell", "blur": "Unscharf",
                    "marked": "Nur markiert"}[key]
            self.selector.set_text(key, f"{base} ({n})")
        self.grid.clear()
        for e in self.entries:
            if not self._matches(e, f):
                continue
            path = e.location[0] if e.location else e.unit.primary
            it = QListWidgetItem(f"{path.name}\n{REASON_LABEL.get(e.quality_reason or '', '')}")
            it.setData(Qt.ItemDataRole.UserRole, e)
            it.setSizeHint(QSize(184, 214))
            self.grid.addItem(it)
            self.thumbs.request(path, 256, lambda pm, item=it: _set_icon(item, pm))
        rejected = sum(1 for e in self.entries if e.rejected)
        self.count.setText(f"{rejected} Fotos in _Aussortiert · Doppelklick: Großansicht · R: zurückholen")
        if self.grid.count():
            self.grid.setCurrentRow(0)
        else:
            self._inspect(None)

    def _current(self) -> Optional[PlanEntry]:
        it = self.grid.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def _inspect(self, it: Optional[QListWidgetItem]):
        e: Optional[PlanEntry] = it.data(Qt.ItemDataRole.UserRole) if it else None
        self.i_restore.setEnabled(bool(e and e.rejected))
        self.i_zoom.setEnabled(e is not None)
        if e is None:
            self.i_img.setPixmap(QPixmap())
            self.i_img.setText("Foto auswählen")
            self.i_name.setText("")
            self.i_reason.setText("")
            self.i_reason_icon.hide()
            self.i_values.setText("")
            return
        path = e.location[0] if e.location else e.unit.primary
        self.i_name.setText(path.name)
        reason = REASON_LABEL.get(e.quality_reason or "", "")
        if e.quality_mark_only:
            reason += " – Nachtaufnahme, nur markiert"
        elif not e.rejected:
            reason += " – zurückgeholt"
        self.i_reason.setText(reason)
        self.i_reason_icon.show()
        m = e.unit.metrics or {}
        u = e.unit
        self.i_values.setText(
            f"Helligkeit {m.get('mean', 0):.0f} von 255\n"
            f"Dunkle Pixel {m.get('dark', 0) * 100:.0f} %   ·   ausgefressen {m.get('clip', 0) * 100:.0f} %\n"
            f"Schärfe (schärfste Kachel) {m.get('sharp', 0):.0f}\n"
            f"Kamera {u.meta.camera_key if u.meta.has_camera else '–'}\n"
            f"Aufnahme {u.date.strftime('%d.%m.%Y %H:%M') if u.date else '–'}\n"
            f"Ort {path.parent.name}")
        self.i_img.setText("…")
        want = id(e)
        self.thumbs.request(path, 400, lambda pm: self._set_preview(pm, want))

    def _set_preview(self, pm: QPixmap, want: int):
        cur = self._current()
        if cur is None or id(cur) != want:
            return
        if pm.isNull():
            self.i_img.setText("keine Vorschau")
            return
        self.i_img.setPixmap(pm.scaled(self.i_img.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation))

    def _restore_selected(self):
        sel = [it.data(Qt.ItemDataRole.UserRole) for it in self.grid.selectedItems()]
        sel = [e for e in sel if e.rejected]
        if sel:
            self.restore_requested.emit(sel)

    def _restore_current(self):
        e = self._current()
        if e and e.rejected:
            self.restore_requested.emit([e])

    def _open(self, e: PlanEntry):
        path = e.location[0] if e.location else e.unit.primary
        ImageViewer(path, REASON_LABEL.get(e.quality_reason or "", ""), self.thumbs.exiftool, self).exec()


def _set_icon(item: QListWidgetItem, pm: QPixmap):
    try:
        if not pm.isNull():
            ic = QIcon(pm)
            ic.addPixmap(pm, QIcon.Mode.Selected)   # keine Einfärbung bei Auswahl
            item.setIcon(ic)
    except RuntimeError:
        pass


# =========================================================================== Ähnliche Bilder

class Tile(QFrame):
    clicked = Signal(object)
    open_requested = Signal(object)

    def __init__(self, cand, best: bool, thumbs: ThumbLoader):
        super().__init__()
        self.cand = cand
        self.setObjectName("CardRow")
        self.setFixedWidth(300)
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 8, 8, 10)
        v.setSpacing(6)
        self.img = QLabel("…")
        self.img.setObjectName("ImageWell")
        self.img.setFixedSize(282, 220)
        self.img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.img)
        u = cand.payload
        self.check = QCheckBox(u.primary.name)
        self.check.setChecked(best)
        self.check.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        v.addWidget(self.check)
        if best:
            row = QHBoxLayout()
            row.addWidget(IconLabel("success", 12, "accent_text"))
            row.addWidget(label("Vorschlag: schärfstes Bild", "caption"), 1)
            v.addLayout(row)
        w, h = u.meta.width, u.meta.height
        when = u.date.strftime("%H:%M:%S") if u.date else ""
        v.addWidget(label(f"Schärfe {cand.sharp:.0f} · {w}×{h} · {when}", "caption", secondary=True))
        thumbs.request(u.primary, 600, self._pm)
        self.set_focus(False)

    def _pm(self, pm: QPixmap):
        try:
            if not pm.isNull():
                self.img.setPixmap(pm.scaled(self.img.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                             Qt.TransformationMode.SmoothTransformation))
            else:
                self.img.setText("keine Vorschau")
        except RuntimeError:
            pass

    def set_focus(self, on: bool):
        from .theme import tokens
        t = tokens()
        self.setStyleSheet(f"Tile {{ border: 2px solid {t.accent if on else t.card_stroke}; border-radius: 8px;"
                           f" background: {t.card}; }}")

    def mousePressEvent(self, e):
        self.clicked.emit(self)

    def mouseDoubleClickEvent(self, e):
        self.open_requested.emit(self)


class SimilarPage(Page):
    apply_requested = Signal(object, set)    # Group, keep_ids
    finish_requested = Signal()

    def __init__(self, thumbs: ThumbLoader):
        super().__init__("Ähnliche Bilder",
                         "Pro Gruppe ist das vermutlich beste Bild vorausgewählt. Nicht gewählte Bilder gehen nach "
                         "_Aussortiert.", scroll=False)
        self.thumbs = thumbs
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.msg = self.add_infobar(InfoBar())

        cmd = QHBoxLayout()
        cmd.setSpacing(4)
        self.b_apply = icon_button("Auswahl übernehmen", "check", subtle=True)
        self.b_apply.setToolTip("Enter")
        self.b_apply.clicked.connect(self.apply_current)
        self.b_skip = icon_button("Überspringen", "skip", subtle=True)
        self.b_skip.setToolTip("S")
        self.b_skip.clicked.connect(self.skip_current)
        self.b_zoom = icon_button("Großansicht", "zoom", subtle=True)
        self.b_zoom.setToolTip("Z")
        self.b_zoom.clicked.connect(lambda: self.tiles and self._open(self.tiles[self.tile]))
        for b in (self.b_apply, self.b_skip, self.b_zoom):
            cmd.addWidget(b)
        cmd.addStretch(1)
        cmd.addWidget(label("← → Bild · Leertaste Haken · Enter übernehmen · ↑ ↓ Gruppe", "caption", secondary=True))
        self.body.addLayout(cmd)

        split = QHBoxLayout()
        split.setSpacing(12)
        self.list = QListWidget()
        self.list.setObjectName("GroupList")
        self.list.setFixedWidth(230)
        self.list.setIconSize(QSize(16, 16))
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.currentRowChanged.connect(self._group_selected)
        split.addWidget(self.list)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        inner = QWidget()
        inner.setObjectName("ScrollBody")
        self.tile_row = QHBoxLayout(inner)
        self.tile_row.setContentsMargins(0, 0, 0, 0)
        self.tile_row.setSpacing(12)
        self.tile_row.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.area.setWidget(inner)
        split.addWidget(self.area, 1)
        self.body.addLayout(split, 1)

        self.status = label("", "caption", secondary=True)
        self.footer.add_left(self.status)
        self.finish_btn = self.footer.add_right(accent_button("Fertig"))
        self.finish_btn.clicked.connect(self.finish_requested.emit)
        self.groups: list[Group] = []
        self.states: list[str] = []
        self.tiles: list[Tile] = []
        self.cur = 0
        self.tile = 0

    def set_groups(self, groups: list[Group]):
        self.groups = groups
        self.states = ["open"] * len(groups)
        self.list.clear()
        for g in groups:
            d = g.members[0].payload.date
            it = QListWidgetItem(f"{d.strftime('%d.%m.%Y') if d else 'ohne Datum'}  ·  {len(g.members)} Bilder")
            self.list.addItem(it)
        self.msg.hide()
        self._refresh_list()
        self.cur = -1
        self.list.setCurrentRow(0)
        self.setFocus()

    def _refresh_list(self):
        from . import icons
        from .theme import tokens
        t = tokens()
        for i, st in enumerate(self.states):
            it = self.list.item(i)
            name, color = {"open": ("photo", t.text2), "applied": ("check", t.success_icon),
                           "skipped": ("skip", t.text3)}[st]
            it.setIcon(icons.icon(name, color))
        open_n = self.states.count("open")
        n = len(self.groups)
        self.status.setText(f"{n} {'Gruppe' if n == 1 else 'Gruppen'} · offen: {open_n}")
        if self.groups and open_n == 0:
            self.msg.set("success", "Alle Gruppen entschieden.", "Mit „Fertig“ geht es zum Bericht.")

    def _group_selected(self, row: int):
        if row < 0 or row == self.cur:
            return
        self.cur, self.tile = row, 0
        _clear(self.tile_row)
        g = self.groups[row]
        self.tiles = []
        for c in g.members:
            t = Tile(c, c.id == g.best, self.thumbs)
            t.clicked.connect(self._click)
            t.open_requested.connect(self._open)
            t.setEnabled(self.states[row] == "open")
            self.tile_row.addWidget(t)
            self.tiles.append(t)
        self._update_focus()
        open_ = self.states[row] == "open"
        self.b_apply.setEnabled(open_)
        self.b_skip.setEnabled(open_)

    def _update_focus(self):
        for j, t in enumerate(self.tiles):
            t.set_focus(j == self.tile and self.states[self.cur] == "open")
        if self.tiles:
            self.area.ensureWidgetVisible(self.tiles[self.tile])

    def _click(self, tile: Tile):
        if self.states[self.cur] != "open":
            return
        self.tile = self.tiles.index(tile)
        tile.check.toggle()
        self._update_focus()
        self.setFocus()

    def _open(self, tile: Tile):
        u = tile.cand.payload
        ImageViewer(u.primary, f"Schärfe {tile.cand.sharp:.0f} · {u.meta.width}×{u.meta.height}",
                    self.thumbs.exiftool, self).exec()

    def keep_ids(self) -> set[str]:
        return {t.cand.id for t in self.tiles if t.check.isChecked()}

    def apply_current(self):
        if not self.groups or self.states[self.cur] != "open":
            return
        keep = self.keep_ids()
        if not keep:
            self.msg.set("warning", "Mindestens ein Bild behalten.", "Sonst die Gruppe überspringen (S).")
            return
        self.msg.hide()
        self.apply_requested.emit(self.groups[self.cur], keep)

    def mark_applied(self):
        self.states[self.cur] = "applied"
        self._advance()

    def skip_current(self):
        if self.groups and self.states[self.cur] == "open":
            self.states[self.cur] = "skipped"
            self._advance()

    def _advance(self):
        self._refresh_list()
        nxt = next((i for i in list(range(self.cur + 1, len(self.groups))) + list(range(0, self.cur))
                    if self.states[i] == "open"), self.cur)
        old = self.cur
        self.cur = -1
        self.list.setCurrentRow(nxt)
        if nxt == old:
            self._group_selected(nxt)
        self.setFocus()

    def keyPressEvent(self, e: QKeyEvent):
        if not self.groups:
            return super().keyPressEvent(e)
        k = e.key()
        if k == Qt.Key.Key_Right and self.tiles:
            self.tile = min(self.tile + 1, len(self.tiles) - 1)
        elif k == Qt.Key.Key_Left and self.tiles:
            self.tile = max(self.tile - 1, 0)
        elif k == Qt.Key.Key_Down:
            self.list.setCurrentRow(min(self.cur + 1, len(self.groups) - 1))
            return
        elif k == Qt.Key.Key_Up:
            self.list.setCurrentRow(max(self.cur - 1, 0))
            return
        elif k == Qt.Key.Key_Space:
            if self.states[self.cur] == "open" and self.tiles:
                self.tiles[self.tile].check.toggle()
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.apply_current()
            return
        elif k == Qt.Key.Key_S:
            self.skip_current()
            return
        elif k == Qt.Key.Key_Z and self.tiles:
            self._open(self.tiles[self.tile])
            return
        else:
            return super().keyPressEvent(e)
        self._update_focus()


# =========================================================================== Bericht

class ReportPage(Page):
    undo_requested = Signal()
    open_folder_requested = Signal()
    new_requested = Signal()

    def __init__(self):
        super().__init__("Bericht")
        self.msg = self.add_infobar(InfoBar())
        self.ledger = Ledger()
        self.body.addWidget(self.ledger)
        self.exp_skipped = Expander("Übersprungen", "warning")
        self.exp_unknown = Expander("Unbekannt – liegen geblieben", "info")
        self.exp_errors = Expander("Fehler", "error")
        for e in (self.exp_skipped, self.exp_unknown, self.exp_errors):
            self.body.addWidget(e)
        self.body.addStretch(1)
        self.undo_btn = self.footer.add_left(icon_button("Alles rückgängig machen", "undo"))
        self.undo_btn.clicked.connect(self.undo_requested.emit)
        b = self.footer.add_right(icon_button("Ordner öffnen", "open_folder"))
        b.clicked.connect(self.open_folder_requested.emit)
        b = self.footer.add_right(accent_button("Neuer Lauf"))
        b.clicked.connect(self.new_requested.emit)

    def show_report(self, rep: dict, root: Path):
        self.header.set_subtitle(f"{root} · Lauf {rep['run_id']}")
        if rep["errors"]:
            self.msg.set("warning", "Mit Hinweisen abgeschlossen.",
                         f"{len(rep['errors'])} Einheiten konnten nicht verschoben werden – siehe unten.")
        elif rep["files_moved"] == 0 and rep["undone"]:
            self.msg.set("info", "Lauf zurückgespielt.", "Alle Dateien liegen wieder am ursprünglichen Ort.")
        else:
            self.msg.set("success", "Fertig. Nichts wurde gelöscht.",
                         "Alles Aussortierte liegt in _Aussortiert – ob und wann endgültig gelöscht wird, "
                         "entscheidest du selbst.")
        lg = self.ledger
        lg.clear()
        lg.add_title("Verschoben")
        lg.add("folder", "Dateien insgesamt (inkl. Begleitdateien)", rep["files_moved"])
        lg.add("calendar", "Einsortiert", rep["sorted_units"])
        icon_for = {"Fotos": "photo", "Videos": "video", "Screenshots": "screenshot", "Ohne Datum": "history"}
        for k, n in sorted(rep["by_folder"].items()):
            lg.add(icon_for.get(k, "folder"), f"davon {k}", n, dim=True)
        lg.add_title("Nach _Aussortiert")
        lg.add("similar", "Exakte Duplikate", rep["duplicates"])
        lg.add("warning", "Qualität (dunkel, hell, unscharf)", rep["quality"])
        lg.add("similar", "Ähnliche Bilder", rep["similar"])
        if rep["undone"]:
            lg.add_title("Zurückgespielt")
            lg.add("undo", "Verschiebungen", rep["undone"])
        for exp, items, header in (
                (self.exp_skipped, [f"{_rel(Path(p), root)} – {r}" for p, r in rep["skipped"]], "Übersprungen"),
                (self.exp_unknown, [_rel(Path(p), root) for p in rep["unknown"]], "Unbekannt – liegen geblieben"),
                (self.exp_errors, list(rep["errors"]), "Fehler")):
            _clear(exp.body_layout)
            exp.set_header(f"{header} ({len(items)})")
            exp.body_layout.addWidget(_list_label(items))
            exp.setVisible(bool(items))
        self.undo_btn.setEnabled(rep["files_moved"] > 0)


# =========================================================================== Einstellungen

class SettingsPage(Page):
    calibrate_requested = Signal()
    runs_requested = Signal()

    def __init__(self):
        super().__init__("Einstellungen")
        g = SettingsGroup("Qualitätsprüfung")
        b = QPushButton("Neu kalibrieren …")
        b.clicked.connect(self.calibrate_requested.emit)
        g.add(SettingsCard("tune", "Kalibrierung mit eigenen Fotos",
                           "Etwa 40 Fotos per Taste einordnen; ein Profil je Kameramodell. Gilt für den gewählten Ordner.",
                           b))
        self.body.addWidget(g)
        g = SettingsGroup("Protokoll")
        b = QPushButton("Öffnen …")
        b.clicked.connect(self.runs_requested.emit)
        g.add(SettingsCard("history", "Läufe und Rückgängig",
                           "Alle protokollierten Läufe des Ordners ansehen und einzeln zurückspielen", b))
        self.body.addWidget(g)
        g = SettingsGroup("Info")
        self.meta = label("", "body", secondary=True)
        g.add(SettingsCard("camera", "Metadaten", "Quelle für Aufnahmedatum und Kameradaten", self.meta))
        from ..config import APP_NAME, APP_VERSION
        g.add(SettingsCard("info", APP_NAME, "Läuft lokal, ohne Cloud, Konto oder Internetverbindung.",
                           label(f"Version {APP_VERSION}", "body", secondary=True)))
        self.body.addWidget(g)
        self.body.addStretch(1)
        self.footer.hide()

    def set_backend(self, text: str):
        self.meta.setText(text)


