"""Die fünf Ansichten des Assistenten (+ Bericht)."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QKeyEvent, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSlider, QTextBrowser,
                               QVBoxLayout, QWidget)

from ..config import SENSITIVITIES, Settings
from ..pipeline import Plan, PlanEntry, month_label
from ..quality import REASON_LABEL
from ..scanner import detect_cloud_folder
from ..similarity import Group
from .common import ImageViewer, ThumbLoader, fmt_eta

TITLE_CSS = "font-size: 20px; font-weight: 600; margin-bottom: 6px;"


def title(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet(TITLE_CSS)
    return lbl


def warn_label() -> QLabel:
    lbl = QLabel()
    lbl.setWordWrap(True)
    lbl.setStyleSheet("background:#fff4ce; color:#5c4400; border:1px solid #e0c97f; border-radius:4px; padding:8px;")
    lbl.hide()
    return lbl


# =========================================================================== 1. Start

class StartPage(QWidget):
    start_requested = Signal(Path)
    folder_chosen = Signal(Path)

    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setAcceptDrops(True)
        v = QVBoxLayout(self)
        v.addWidget(title("Ordner aufräumen"))
        intro = QLabel("Wähle den Ordner, der sortiert werden soll – per Knopf oder indem du ihn hierher ziehst. "
                       "Vor dem Verschieben siehst du eine Vorschau. Nichts wird gelöscht, alles ist rückgängig machbar.")
        intro.setWordWrap(True)
        v.addWidget(intro)

        row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("Ordner hierher ziehen oder auswählen …")
        self.path_edit.textChanged.connect(self._path_changed)
        row.addWidget(self.path_edit, 1)
        b = QPushButton("Ordner wählen …")
        b.clicked.connect(self._choose)
        row.addWidget(b)
        v.addLayout(row)
        self.cloud = warn_label()
        v.addWidget(self.cloud)

        box = QGroupBox("Phasen")
        g = QVBoxLayout(box)
        self.cb_sort = QCheckBox("1 + 2  Nach Art erkennen und in Monatsordner ablegen")
        self.cb_quality = QCheckBox("3  Unter-/überbelichtete und unscharfe Fotos aussortieren")
        self.cb_similar = QCheckBox("4  Ähnliche Bilder zur Auswahl vorlegen")
        for cb in (self.cb_sort, self.cb_quality, self.cb_similar):
            g.addWidget(cb)
        v.addWidget(box)

        box = QGroupBox("Optionen")
        g = QGridLayout(box)
        self.cb_sub = QCheckBox("Unterordner einbeziehen")
        self.cb_nodate = QCheckBox("Dateien ohne verlässliches Datum nach „Ohne Datum“ (statt Änderungsdatum)")
        g.addWidget(self.cb_sub, 0, 0, 1, 2)
        g.addWidget(self.cb_nodate, 1, 0, 1, 2)
        g.addWidget(QLabel("Empfindlichkeit Qualitätsprüfung:"), 2, 0)
        self.sens = QComboBox()
        self.sens.addItems(SENSITIVITIES)
        g.addWidget(self.sens, 2, 1)
        v.addWidget(box)
        v.addStretch(1)

        row = QHBoxLayout()
        self.info = QLabel()
        self.info.setStyleSheet("color:#666;")
        row.addWidget(self.info, 1)
        self.start_btn = QPushButton("Analyse starten")
        self.start_btn.setDefault(True)
        self.start_btn.setMinimumHeight(36)
        self.start_btn.clicked.connect(self._start)
        row.addWidget(self.start_btn)
        v.addLayout(row)
        self.load_settings()

    def load_settings(self):
        s = self.settings
        self.cb_sort.setChecked(s.phase_classify)
        self.cb_quality.setChecked(s.phase_quality)
        self.cb_similar.setChecked(s.phase_similar)
        self.cb_sub.setChecked(s.include_subfolders)
        self.cb_nodate.setChecked(s.uncertain_to_no_date)
        self.sens.setCurrentText(s.sensitivity)
        last = s.extra.get("last_folder")
        if last and Path(last).is_dir() and not self.path_edit.text():
            self.path_edit.setText(last)

    def store_settings(self):
        s = self.settings
        s.phase_classify = self.cb_sort.isChecked()
        s.phase_quality = self.cb_quality.isChecked()
        s.phase_similar = self.cb_similar.isChecked()
        s.include_subfolders = self.cb_sub.isChecked()
        s.uncertain_to_no_date = self.cb_nodate.isChecked()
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
        if not ok:
            self.info.setText("Bitte einen vorhandenen Ordner wählen." if p else "")
            return
        self.info.setText("")
        if p.name.lower().endswith(".photoslibrary"):
            self.cloud.setText("Das ist eine Fotos-Mediathek von macOS. Sie wird nicht angefasst, weil Änderungen "
                               "darin die Mediathek beschädigen würden. Bitte die Fotos zuerst exportieren "
                               "(Fotos-App → Exportieren → Unveränderte Originale exportieren).")
            self.cloud.show()
            self.start_btn.setEnabled(False)
            return
        cloud = detect_cloud_folder(p)
        if cloud:
            self.cloud.setText(
                f"<b>Achtung: Dieser Ordner liegt in {cloud}.</b> Verschieben darin kann sich auf die Cloud "
                "(und z. B. aufs iPhone) auswirken. Empfehlung: die Fotos in einen normalen Ordner außerhalb der "
                "Synchronisierung kopieren und dort sortieren. Dateien, die nur online liegen, werden übersprungen.")
            self.cloud.show()
        self.folder_chosen.emit(p)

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


# =========================================================================== 3. Fortschritt

class ProgressPage(QWidget):
    pause_toggled = Signal(bool)
    cancel_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        self.head = title("Bitte warten …")
        v.addWidget(self.head)
        v.addStretch(1)
        self.phase = QLabel()
        self.phase.setStyleSheet("font-size: 15px;")
        v.addWidget(self.phase)
        self.bar = QProgressBar()
        self.bar.setMinimumHeight(24)
        v.addWidget(self.bar)
        self.current = QLabel()
        self.current.setStyleSheet("color:#666;")
        self.current.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(self.current)
        self.eta = QLabel()
        v.addWidget(self.eta)
        v.addStretch(2)
        row = QHBoxLayout()
        self.note = QLabel()
        self.note.setStyleSheet("color:#666;")
        row.addWidget(self.note, 1)
        self.pause_btn = QPushButton("Pausieren")
        self.pause_btn.setCheckable(True)
        self.pause_btn.toggled.connect(self._pause)
        row.addWidget(self.pause_btn)
        self.cancel_btn = QPushButton("Abbrechen")
        self.cancel_btn.clicked.connect(self.cancel_requested.emit)
        row.addWidget(self.cancel_btn)
        v.addLayout(row)
        self._phase = ""
        self._t0 = time.time()

    def reset(self, heading: str, note: str = ""):
        self.head.setText(heading)
        self.note.setText(note)
        self.phase.setText("")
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
            self._phase = phase
            self._t0 = time.time()
            self._d0 = done
        self.phase.setText(phase)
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


# =========================================================================== 2. Vorschau

class PreviewPage(QWidget):
    execute_requested = Signal()
    export_requested = Signal()
    back_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.addWidget(title("Vorschau – das würde passieren"))
        self.warn = warn_label()
        v.addWidget(self.warn)
        self.text = QTextBrowser()
        self.text.setOpenExternalLinks(False)
        v.addWidget(self.text, 1)
        row = QHBoxLayout()
        b = QPushButton("Abbrechen")
        b.clicked.connect(self.back_requested.emit)
        row.addWidget(b)
        b = QPushButton("Liste exportieren …")
        b.clicked.connect(self.export_requested.emit)
        row.addWidget(b)
        row.addStretch(1)
        self.exec_btn = QPushButton("Ausführen")
        self.exec_btn.setDefault(True)
        self.exec_btn.setMinimumHeight(36)
        self.exec_btn.clicked.connect(self.execute_requested.emit)
        row.addWidget(self.exec_btn)
        v.addLayout(row)

    def show_plan(self, plan: Plan, root: Path, backend: str, settings: Settings, uncalibrated: list[str]):
        s = plan.summary()
        warn = []
        if plan.cloud_warning:
            warn.append(f"Der Ordner liegt in <b>{plan.cloud_warning}</b>. Verschieben kann sich auf die Cloud "
                        "auswirken. Nur online gespeicherte Dateien werden übersprungen.")
        if uncalibrated and settings.phase_quality:
            warn.append("Noch nicht kalibriert, es gelten Standardwerte: " + ", ".join(uncalibrated)
                        + ". (Einstellungen → Neu kalibrieren)")
        if "Pillow" in backend:
            warn.append("ExifTool wurde nicht gefunden – Metadaten werden mit dem eingebauten Leser gelesen. "
                        "RAW-Dateien ohne JPG haben dann kein Aufnahmedatum.")
        self.warn.setText("<br>".join(warn))
        self.warn.setVisible(bool(warn))

        def row(label, value, hint=""):
            num = f"{value:,}".replace(",", ".")
            return f"<tr><td>{label}</td><td align='right'><b>{num}</b></td><td style='color:#666'>{hint}</td></tr>"

        h = [f"<p>Ordner: <code>{root}</code></p>", "<table cellpadding='3'>"]
        if settings.phase_classify:
            h.append(row("Fotos", s["photos"], "→ Fotos/Jahr/Monat"))
            h.append(row("Videos", s["videos"], "→ Videos/Jahr/Monat"))
            h.append(row("Screenshots", s["screenshots"], "→ Screenshots"))
            h.append(row("Exakte Duplikate", s["duplicates"], "→ _Aussortiert"))
            h.append(row("Ohne Datum", s["no_date"], "→ Ohne Datum"))
            h.append(row("Unsicheres Datum (Änderungsdatum)", s["uncertain"], ""))
        h.append(row("Unbekannte Dateien", s["unknown"], "bleiben liegen"))
        h.append(row("Übersprungen", s["skipped"], "siehe unten"))
        if settings.phase_quality:
            for k in ("dark", "bright", "blur"):
                h.append(row(f"Qualität: {REASON_LABEL[k]}", s["quality"].get(k, 0), "→ _Aussortiert"))
            h.append(row("Nachtaufnahmen (nur markiert)", s["marked"], "bleiben liegen"))
        h.append("</table>")
        if s["months"]:
            h.append("<h3>Monate</h3><table cellpadding='2'>")
            for k, n in s["months"].items():
                h.append(f"<tr><td>{month_label(k)}</td><td align='right'>{n}</td></tr>")
            h.append("</table>")
        if plan.skipped:
            h.append("<h3>Übersprungen</h3><ul>")
            for sk in plan.skipped[:300]:
                h.append(f"<li>{_rel(sk.path, root)} – {sk.reason}</li>")
            if len(plan.skipped) > 300:
                h.append(f"<li>… und {len(plan.skipped) - 300} weitere (siehe exportierte Liste)</li>")
            h.append("</ul>")
        if plan.unknown:
            h.append("<h3>Unbekannt (bleiben liegen)</h3><ul>")
            for u in plan.unknown[:300]:
                h.append(f"<li>{_rel(u.primary, root)}</li>")
            if len(plan.unknown) > 300:
                h.append(f"<li>… und {len(plan.unknown) - 300} weitere</li>")
            h.append("</ul>")
        self.text.setHtml("".join(h))
        self.exec_btn.setEnabled(bool(plan.entries))


def _rel(p: Path, root: Path) -> str:
    try:
        return str(Path(p).relative_to(root))
    except ValueError:
        return str(p)


# =========================================================================== 4. Qualitätsprüfung

class QualityPage(QWidget):
    restore_requested = Signal(list)
    sensitivity_changed = Signal(str)
    next_requested = Signal()

    def __init__(self, thumbs: ThumbLoader, parent=None):
        super().__init__(parent)
        self.thumbs = thumbs
        self.entries: list[PlanEntry] = []
        v = QVBoxLayout(self)
        v.addWidget(title("Qualitätsprüfung – aussortierte Fotos"))
        hint = QLabel("Fehltreffer markieren und „Zurückholen“ – sie kommen zurück in ihren Monatsordner und werden "
                      "künftig nicht erneut aussortiert. Doppelklick öffnet die Großansicht.")
        hint.setWordWrap(True)
        v.addWidget(hint)
        row = QHBoxLayout()
        row.addWidget(QLabel("Filter:"))
        self.filter = QComboBox()
        self.filter.addItem("Alle aussortierten", "all")
        for k in ("dark", "bright", "blur"):
            self.filter.addItem(REASON_LABEL[k], k)
        self.filter.addItem("Nachtaufnahmen (nur markiert)", "marked")
        self.filter.currentIndexChanged.connect(self.refresh)
        row.addWidget(self.filter)
        row.addSpacing(30)
        row.addWidget(QLabel("Empfindlichkeit:  locker"))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 2)
        self.slider.setPageStep(1)
        self.slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.slider.setFixedWidth(140)
        self.slider.sliderReleased.connect(self._slider)
        self.slider.valueChanged.connect(lambda _v: None if self.slider.isSliderDown() else self._slider())
        row.addWidget(self.slider)
        row.addWidget(QLabel("streng"))
        row.addStretch(1)
        self.count = QLabel()
        row.addWidget(self.count)
        v.addLayout(row)

        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setIconSize(QSize(200, 200))
        self.list.setGridSize(QSize(220, 250))
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setWordWrap(True)
        self.list.itemDoubleClicked.connect(self._open)
        v.addWidget(self.list, 1)

        row = QHBoxLayout()
        b = QPushButton("Markierte zurückholen")
        b.clicked.connect(self._restore_selected)
        row.addWidget(b)
        row.addStretch(1)
        self.next_btn = QPushButton("Bestätigen und weiter")
        self.next_btn.setDefault(True)
        self.next_btn.setMinimumHeight(36)
        self.next_btn.clicked.connect(self.next_requested.emit)
        row.addWidget(self.next_btn)
        v.addLayout(row)
        self._sens = "normal"

    def set_entries(self, entries: list[PlanEntry], sensitivity: str):
        self.entries = entries
        self._sens = sensitivity
        self.slider.blockSignals(True)
        self.slider.setValue({"locker": 0, "normal": 1, "streng": 2}.get(sensitivity, 1))
        self.slider.blockSignals(False)
        self.refresh()

    def _slider(self):
        sens = ("locker", "normal", "streng")[self.slider.value()]
        if sens != self._sens:
            self._sens = sens
            self.sensitivity_changed.emit(sens)

    def refresh(self):
        f = self.filter.currentData()
        self.list.clear()
        shown = 0
        for e in self.entries:
            if f == "marked":
                if not (e.quality_reason and e.quality_mark_only):
                    continue
            else:
                if not e.rejected:
                    continue
                if f != "all" and e.quality_reason != f:
                    continue
            path = e.location[0] if e.location else e.unit.primary
            reason = REASON_LABEL.get(e.quality_reason or "", "")
            if e.quality_mark_only:
                reason += " · Nachtaufnahme (nur markiert)"
            it = QListWidgetItem(f"{path.name}\n{reason}")
            it.setData(Qt.ItemDataRole.UserRole, e)
            it.setToolTip(self._tooltip(e))
            self.list.addItem(it)
            self.thumbs.request(path, 256, lambda pm, item=it: _set_icon(item, pm))
            shown += 1
        rejected = sum(1 for e in self.entries if e.rejected)
        self.count.setText(f"{shown} angezeigt · {rejected} aussortiert")

    @staticmethod
    def _tooltip(e: PlanEntry) -> str:
        m = e.unit.metrics or {}
        return (f"Helligkeit {m.get('mean', 0):.0f} · dunkle Pixel {m.get('dark', 0) * 100:.0f} % · "
                f"ausgefressen {m.get('clip', 0) * 100:.0f} % · Schärfe {m.get('sharp', 0):.0f}")

    def _restore_selected(self):
        sel = [it.data(Qt.ItemDataRole.UserRole) for it in self.list.selectedItems()]
        sel = [e for e in sel if e.rejected]
        if sel:
            self.restore_requested.emit(sel)

    def _open(self, it: QListWidgetItem):
        e: PlanEntry = it.data(Qt.ItemDataRole.UserRole)
        path = e.location[0] if e.location else e.unit.primary
        ImageViewer(path, self._tooltip(e), self.thumbs.exiftool, self).exec()


def _set_icon(item: QListWidgetItem, pm: QPixmap):
    try:
        if not pm.isNull():
            item.setIcon(QIcon(pm))
    except RuntimeError:
        pass


# =========================================================================== 5. Ähnliche Bilder

class Tile(QFrame):
    clicked = Signal(object)
    open_requested = Signal(object)

    def __init__(self, cand, best: bool, thumbs: ThumbLoader):
        super().__init__()
        self.cand = cand
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setFixedWidth(240)
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 6)
        self.img = QLabel("…")
        self.img.setFixedSize(226, 200)
        self.img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.img)
        u = cand.payload
        self.check = QCheckBox(("★ " if best else "") + u.primary.name)
        self.check.setChecked(best)
        v.addWidget(self.check)
        w, h = u.meta.width, u.meta.height
        info = QLabel(f"Schärfe {cand.sharp:.0f} · {w}×{h}\n{u.date.strftime('%d.%m.%Y %H:%M:%S') if u.date else ''}")
        info.setStyleSheet("color:#555;")
        v.addWidget(info)
        thumbs.request(u.primary, 400, self._pm)
        self.set_focus(False)

    def _pm(self, pm: QPixmap):
        if not pm.isNull():
            self.img.setPixmap(pm.scaled(self.img.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation))
        else:
            self.img.setText("(keine Vorschau)")

    def set_focus(self, on: bool):
        self.setStyleSheet("Tile { border: 3px solid #2f6fdf; border-radius: 6px; }" if on
                           else "Tile { border: 3px solid transparent; }")

    def mousePressEvent(self, e):
        self.clicked.emit(self)

    def mouseDoubleClickEvent(self, e):
        self.open_requested.emit(self)


class GroupRow(QFrame):
    def __init__(self, idx: int, total: int, group: Group, thumbs: ThumbLoader):
        super().__init__()
        self.group = group
        self.state = "open"   # open | applied | skipped
        v = QVBoxLayout(self)
        self.head = QLabel()
        v.addWidget(self.head)
        self.idx, self.total = idx, total
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedHeight(300)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        inner = QWidget()
        h = QHBoxLayout(inner)
        h.setContentsMargins(0, 0, 0, 0)
        self.tiles = [Tile(c, c.id == group.best, thumbs) for c in group.members]
        for t in self.tiles:
            h.addWidget(t)
        h.addStretch(1)
        scroll.setWidget(inner)
        self.scroll = scroll
        v.addWidget(scroll)
        self.set_current(False)

    def keep_ids(self) -> set[str]:
        return {t.cand.id for t in self.tiles if t.check.isChecked()}

    def set_current(self, on: bool):
        status = {"open": "", "applied": " – übernommen", "skipped": " – übersprungen"}[self.state]
        day = self.group.members[0].payload.date
        d = day.strftime("%d.%m.%Y") if day else ""
        self.head.setText(f"<b>Gruppe {self.idx + 1} von {self.total}</b> · {d} · "
                          f"{len(self.tiles)} Bilder{status}")
        self.setStyleSheet("GroupRow { background: #eef3fd; border-radius: 6px; }" if on else "")
        self.setEnabled(self.state == "open")


class SimilarPage(QWidget):
    apply_requested = Signal(object, set)   # GroupRow, keep_ids
    finish_requested = Signal()

    def __init__(self, thumbs: ThumbLoader, parent=None):
        super().__init__(parent)
        self.thumbs = thumbs
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        v = QVBoxLayout(self)
        v.addWidget(title("Ähnliche Bilder – wähle, welche bleiben"))
        hint = QLabel("Das vermutlich beste Bild (★) ist vorausgewählt. Nicht gewählte Bilder gehen nach _Aussortiert. "
                      "Tastatur: ←/→ Bild wechseln · Leertaste Haken setzen · Enter Gruppe übernehmen · "
                      "↑/↓ Gruppe wechseln · S überspringen · Z Großansicht")
        hint.setWordWrap(True)
        v.addWidget(hint)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.container = QWidget()
        self.vbox = QVBoxLayout(self.container)
        self.vbox.addStretch(1)
        self.scroll.setWidget(self.container)
        v.addWidget(self.scroll, 1)
        row = QHBoxLayout()
        self.status = QLabel()
        row.addWidget(self.status, 1)
        b = QPushButton("Gruppe überspringen")
        b.clicked.connect(self.skip_current)
        row.addWidget(b)
        b = QPushButton("Auswahl übernehmen")
        b.clicked.connect(self.apply_current)
        row.addWidget(b)
        self.finish_btn = QPushButton("Fertig")
        self.finish_btn.setMinimumHeight(36)
        self.finish_btn.clicked.connect(self.finish_requested.emit)
        row.addWidget(self.finish_btn)
        v.addLayout(row)
        self.rows: list[GroupRow] = []
        self.cur = 0
        self.tile = 0

    def set_groups(self, groups: list[Group]):
        for r in self.rows:
            r.setParent(None)
            r.deleteLater()
        self.rows = []
        for i, g in enumerate(groups):
            r = GroupRow(i, len(groups), g, self.thumbs)
            for t in r.tiles:
                t.clicked.connect(lambda tile, row=r: self._click(row, tile))
                t.open_requested.connect(self._open)
            self.vbox.insertWidget(self.vbox.count() - 1, r)
            self.rows.append(r)
        self.cur, self.tile = 0, 0
        self._update()
        self.setFocus()

    def _click(self, row: GroupRow, tile: Tile):
        self.cur = self.rows.index(row)
        self.tile = row.tiles.index(tile)
        tile.check.toggle()
        self._update()
        self.setFocus()

    def _open(self, tile: Tile):
        u = tile.cand.payload
        ImageViewer(u.primary, f"Schärfe {tile.cand.sharp:.0f} · {u.meta.width}×{u.meta.height}",
                    self.thumbs.exiftool, self).exec()

    def _update(self):
        open_n = sum(1 for r in self.rows if r.state == "open")
        self.status.setText(f"{len(self.rows)} Gruppen · offen: {open_n}" if self.rows
                            else "Keine ähnlichen Bilder gefunden.")
        for i, r in enumerate(self.rows):
            r.set_current(i == self.cur)
            for j, t in enumerate(r.tiles):
                t.set_focus(i == self.cur and j == self.tile and r.state == "open")
        if self.rows and 0 <= self.cur < len(self.rows):
            self.scroll.ensureWidgetVisible(self.rows[self.cur], 0, 40)
            r = self.rows[self.cur]
            if r.tiles and self.tile < len(r.tiles):
                r.scroll.ensureWidgetVisible(r.tiles[self.tile])

    def _next_open(self, start: int) -> int:
        for i in list(range(start, len(self.rows))) + list(range(0, start)):
            if self.rows[i].state == "open":
                return i
        return self.cur

    def apply_current(self):
        if not self.rows:
            return
        r = self.rows[self.cur]
        if r.state != "open":
            return
        keep = r.keep_ids()
        if not keep:
            self.status.setText("Mindestens ein Bild muss behalten werden – sonst „überspringen“.")
            return
        self.apply_requested.emit(r, keep)

    def mark_applied(self, row: GroupRow):
        row.state = "applied"
        self.cur, self.tile = self._next_open(self.cur), 0
        self._update()

    def skip_current(self):
        if not self.rows:
            return
        r = self.rows[self.cur]
        if r.state == "open":
            r.state = "skipped"
        self.cur, self.tile = self._next_open(self.cur), 0
        self._update()

    def keyPressEvent(self, e: QKeyEvent):
        if not self.rows:
            return super().keyPressEvent(e)
        r = self.rows[self.cur]
        k = e.key()
        if k == Qt.Key.Key_Right:
            self.tile = min(self.tile + 1, len(r.tiles) - 1)
        elif k == Qt.Key.Key_Left:
            self.tile = max(self.tile - 1, 0)
        elif k == Qt.Key.Key_Down:
            self.cur, self.tile = min(self.cur + 1, len(self.rows) - 1), 0
        elif k == Qt.Key.Key_Up:
            self.cur, self.tile = max(self.cur - 1, 0), 0
        elif k == Qt.Key.Key_Space:
            if r.state == "open":
                r.tiles[self.tile].check.toggle()
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.apply_current()
            return
        elif k == Qt.Key.Key_S:
            self.skip_current()
            return
        elif k == Qt.Key.Key_Z:
            self._open(r.tiles[self.tile])
            return
        else:
            return super().keyPressEvent(e)
        self._update()


# =========================================================================== Bericht

class ReportPage(QWidget):
    undo_requested = Signal()
    open_folder_requested = Signal()
    new_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.addWidget(title("Bericht"))
        self.text = QTextBrowser()
        v.addWidget(self.text, 1)
        row = QHBoxLayout()
        self.undo_btn = QPushButton("Alles rückgängig machen")
        self.undo_btn.clicked.connect(self.undo_requested.emit)
        row.addWidget(self.undo_btn)
        row.addStretch(1)
        b = QPushButton("Ordner öffnen")
        b.clicked.connect(self.open_folder_requested.emit)
        row.addWidget(b)
        b = QPushButton("Neuer Lauf")
        b.setMinimumHeight(36)
        b.clicked.connect(self.new_requested.emit)
        row.addWidget(b)
        v.addLayout(row)

    def show_report(self, rep: dict, root: Path):
        h = [f"<p>Ordner: <code>{root}</code> · Lauf {rep['run_id']}</p><table cellpadding='3'>"]

        def row(label, val):
            h.append(f"<tr><td>{label}</td><td align='right'><b>{val}</b></td></tr>")

        row("Dateien verschoben (inkl. Begleitdateien)", rep["files_moved"])
        row("Einsortiert", rep["sorted_units"])
        for k, n in sorted(rep["by_folder"].items()):
            row(f"&nbsp;&nbsp;→ {k}", n)
        row("Exakte Duplikate → _Aussortiert", rep["duplicates"])
        row("Qualität → _Aussortiert", rep["quality"])
        row("Ähnliche → _Aussortiert", rep["similar"])
        if rep["undone"]:
            row("Zurückgespielt", rep["undone"])
        h.append("</table>")
        if rep["skipped"]:
            h.append("<h3>Übersprungen</h3><ul>")
            h += [f"<li>{_rel(Path(p), root)} – {r}</li>" for p, r in rep["skipped"][:300]]
            h.append("</ul>")
        if rep["unknown"]:
            h.append("<h3>Unbekannt (liegen geblieben)</h3><ul>")
            h += [f"<li>{_rel(Path(p), root)}</li>" for p in rep["unknown"][:300]]
            h.append("</ul>")
        if rep["errors"]:
            h.append("<h3>Fehler</h3><ul>")
            h += [f"<li>{e}</li>" for e in rep["errors"][:300]]
            h.append("</ul>")
        h.append("<p style='color:#666'>Nichts wurde gelöscht. Alles Aussortierte liegt in <code>_Aussortiert</code>; "
                 "ob und wann endgültig gelöscht wird, entscheidest du selbst.</p>")
        self.text.setHtml("".join(h))
        self.undo_btn.setEnabled(rep["files_moved"] > 0)
