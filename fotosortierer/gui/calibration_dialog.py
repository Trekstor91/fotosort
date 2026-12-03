"""Kalibrier-Assistent: ca. 40 Fotos einordnen, Grenzwerte je Kamera lernen."""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton,
                               QRadioButton, QStackedWidget, QVBoxLayout, QWidget)

from ..calibration import LABEL_TEXT, Profiles, fit, select_samples
from ..config import Thresholds
from ..scanner import Unit
from .common import ThumbLoader

BUTTONS = [("good", "Gut", "1"), ("dark", "Zu dunkel", "2"), ("bright", "Zu hell", "3"), ("blur", "Unscharf", "4")]


class CalibrationDialog(QDialog):
    def __init__(self, profiles: Profiles, units: list[Unit], exiftool=None, preselect: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Kalibrierung mit deinen eigenen Fotos")
        self.resize(1000, 780)
        self.profiles = profiles
        self.units = units
        self.thumbs = ThumbLoader(exiftool, self)
        self.counts = Counter(u.meta.camera_key for u in units)
        self.samples: list[dict] = []
        self.labels: list[str] = []
        self.idx = 0
        self.saved_cameras: list[str] = []

        self.stack = QStackedWidget()
        lay = QVBoxLayout(self)
        lay.addWidget(self.stack)
        self._build_intro()
        self._build_label()
        self._build_result()
        if preselect:
            i = self.cam.findData(preselect)
            if i >= 0:
                self.cam.setCurrentIndex(i)
        self._cam_changed()

    # ---------------------------------------------------------------- Seite 1
    def _build_intro(self):
        w = QWidget()
        v = QVBoxLayout(w)
        t = QLabel(
            "<h2>Kalibrierung</h2>"
            "<p>Die App wählt etwa 40 Fotos aus – vor allem aus den Grenzbereichen (dunkelste, hellste, "
            "unschärfste) und einige aus dem Mittelfeld. Du ordnest jedes Foto per Taste ein:</p>"
            "<p><b>1</b> gut &nbsp; <b>2</b> zu dunkel &nbsp; <b>3</b> zu hell &nbsp; <b>4</b> unscharf "
            "&nbsp; <b>Rücktaste</b> zurück</p>"
            "<p>Danach legt die App die Grenzwerte so, dass sie deine Einordnung möglichst oft trifft. "
            "Gespeichert wird ein Profil je Kameramodell.</p>")
        t.setWordWrap(True)
        v.addWidget(t)
        row = QHBoxLayout()
        row.addWidget(QLabel("Kamera:"))
        self.cam = QComboBox()
        for cam, n in self.counts.most_common():
            mark = " – kalibriert" if self.profiles.has(cam) else ""
            self.cam.addItem(f"{cam} ({n} Fotos){mark}", cam)
        self.cam.currentIndexChanged.connect(self._cam_changed)
        row.addWidget(self.cam, 1)
        v.addLayout(row)
        self.mode_new = QRadioButton("Neu kalibrieren")
        self.mode_add = QRadioButton("Ergänzen (weitere Fotos einordnen, Werte nachschärfen)")
        self.mode_new.setChecked(True)
        grp = QButtonGroup(self)
        grp.addButton(self.mode_new)
        grp.addButton(self.mode_add)
        v.addWidget(self.mode_new)
        v.addWidget(self.mode_add)
        self.intro_info = QLabel()
        self.intro_info.setWordWrap(True)
        v.addWidget(self.intro_info)
        v.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        b = QPushButton("Schließen")
        b.clicked.connect(self.accept)
        row.addWidget(b)
        self.start_btn = QPushButton("Einordnen starten")
        self.start_btn.setDefault(True)
        self.start_btn.clicked.connect(self._start)
        row.addWidget(self.start_btn)
        v.addLayout(row)
        self.stack.addWidget(w)

    def _cam_changed(self):
        cam = self.cam.currentData()
        has = bool(cam) and self.profiles.has(cam)
        self.mode_add.setEnabled(has)
        if not has:
            self.mode_new.setChecked(True)
        self.start_btn.setEnabled(bool(cam))
        if not cam:
            self.intro_info.setText("Keine analysierten Fotos gefunden.")
        elif has:
            p = self.profiles.data[cam]
            hits, n = p.get("agreement", [0, 0])
            self.intro_info.setText(f"Vorhandenes Profil: {len(p.get('samples', []))} eingeordnete Fotos, "
                                    f"Übereinstimmung {hits} von {n} (Stand {p.get('updated', '?')}).")
        else:
            self.intro_info.setText("Für diese Kamera gelten bisher die Standardwerte.")

    def _start(self):
        cam = self.cam.currentData()
        self.camera = cam
        self.previous = self.profiles.samples(cam) if self.mode_add.isChecked() else []
        items = []
        self.path_of = {}
        for u in self.units:
            if u.meta.camera_key != cam or not u.metrics:
                continue
            sid = u.sha or str(u.primary)
            items.append({"id": sid, **{k: u.metrics[k] for k in ("mean", "dark", "clip", "sharp")}})
            self.path_of[sid] = u.primary
        exclude = {s["id"] for s in self.previous}
        self.samples = select_samples(items, 40, exclude=exclude, seed=len(exclude))
        if not self.samples:
            self.intro_info.setText("Keine weiteren Fotos zum Einordnen vorhanden.")
            return
        self.labels = [""] * len(self.samples)
        self.idx = 0
        self.stack.setCurrentIndex(1)
        self._show()
        self.setFocus()

    # ---------------------------------------------------------------- Seite 2
    def _build_label(self):
        w = QWidget()
        v = QVBoxLayout(w)
        self.pos_lbl = QLabel()
        self.pos_lbl.setStyleSheet("font-size: 15px; font-weight: 600;")
        v.addWidget(self.pos_lbl)
        self.img = QLabel("Lade …")
        self.img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img.setMinimumSize(640, 480)
        self.img.setStyleSheet("background: #202020; color: #ccc;")
        v.addWidget(self.img, 1)
        self.val_lbl = QLabel()
        self.val_lbl.setStyleSheet("color: #666;")
        v.addWidget(self.val_lbl)
        row = QHBoxLayout()
        back = QPushButton("← Zurück (Rücktaste)")
        back.clicked.connect(self._back)
        row.addWidget(back)
        row.addStretch(1)
        for label, text, key in BUTTONS:
            b = QPushButton(f"{text}  [{key}]")
            b.setMinimumHeight(40)
            b.clicked.connect(lambda _=False, lb=label: self._set(lb))
            row.addWidget(b)
            QShortcut(QKeySequence(key), w, activated=lambda lb=label: self._set(lb))
        QShortcut(QKeySequence(Qt.Key.Key_Backspace), w, activated=self._back)
        v.addLayout(row)
        self.stack.addWidget(w)

    def _show(self):
        s = self.samples[self.idx]
        done = sum(1 for lb in self.labels if lb)
        cur = LABEL_TEXT.get(self.labels[self.idx], "–")
        self.pos_lbl.setText(f"Foto {self.idx + 1} von {len(self.samples)}  ·  eingeordnet: {done}  ·  "
                             f"aktuell: {cur}")
        self.val_lbl.setText(f"{self.path_of[s['id']].name}  ·  Helligkeit {s['mean']:.0f}  ·  "
                             f"dunkle Pixel {s['dark'] * 100:.0f} %  ·  ausgefressen {s['clip'] * 100:.0f} %  ·  "
                             f"Schärfe {s['sharp']:.0f}")
        self.img.setText("Lade …")
        self.img.setPixmap(QPixmap())
        want = self.idx
        self.thumbs.request(self.path_of[s["id"]], 1024, lambda pm: self._set_pm(pm, want))

    def _set_pm(self, pm: QPixmap, idx: int):
        if idx != self.idx or self.stack.currentIndex() != 1:
            return
        if pm.isNull():
            self.img.setText("(Bild konnte nicht geladen werden)")
            return
        self.img.setPixmap(pm.scaled(self.img.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation))

    def _set(self, label: str):
        if self.stack.currentIndex() != 1:
            return
        self.labels[self.idx] = label
        if self.idx + 1 < len(self.samples):
            self.idx += 1
            self._show()
        elif all(self.labels):
            self._finish()
        else:
            self.idx = self.labels.index("")
            self._show()

    def _back(self):
        if self.stack.currentIndex() == 1 and self.idx > 0:
            self.idx -= 1
            self._show()

    # ---------------------------------------------------------------- Seite 3
    def _build_result(self):
        w = QWidget()
        v = QVBoxLayout(w)
        self.res_lbl = QLabel()
        self.res_lbl.setWordWrap(True)
        self.res_lbl.setTextFormat(Qt.TextFormat.RichText)
        v.addWidget(self.res_lbl)
        v.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        b = QPushButton("Verwerfen")
        b.clicked.connect(lambda: self.stack.setCurrentIndex(0))
        row.addWidget(b)
        b = QPushButton("Weitere Kamera kalibrieren")
        b.clicked.connect(self._save_and_back)
        row.addWidget(b)
        b = QPushButton("Speichern und schließen")
        b.setDefault(True)
        b.clicked.connect(self._save_and_close)
        row.addWidget(b)
        v.addLayout(row)
        self.stack.addWidget(w)

    def _finish(self):
        new = [dict(s, label=lb) for s, lb in zip(self.samples, self.labels)]
        self.all_samples = self.previous + new
        self.fitted, hits = fit(self.all_samples, Thresholds())
        self.hits = hits
        d, t = asdict(Thresholds()), asdict(self.fitted)
        names = {"dark_mean": "Dunkel: Mittelwert unter", "dark_frac": "Dunkel: Anteil dunkler Pixel über",
                 "bright_clip": "Hell: Anteil ausgefressener Pixel über", "bright_mean": "Hell: Mittelwert über",
                 "blur_sharp": "Unscharf: schärfste Kachel unter"}
        rows = "".join(f"<tr><td>{names[k]}</td><td align='right'>{d[k]:g}</td>"
                       f"<td align='right'><b>{t[k]:g}</b></td></tr>" for k in names)
        self.res_lbl.setText(
            f"<h2>Ergebnis für {self.camera}</h2>"
            f"<p style='font-size:15px'>Mit diesen Werten wären <b>{hits} von {len(self.all_samples)}</b> "
            f"Fotos so eingeordnet wie von dir.</p>"
            f"<table cellpadding='4'><tr><th align='left'>Grenzwert</th><th>Standard</th><th>Gelernt</th></tr>"
            f"{rows}</table>"
            "<p>Der Schieberegler streng / normal / locker verschiebt danach nur noch diese gelernten Werte.</p>")
        self.stack.setCurrentIndex(2)

    def _save(self):
        self.profiles.store(self.camera, self.fitted, self.all_samples, self.hits)
        self.saved_cameras.append(self.camera)
        i = self.cam.currentIndex()
        self.cam.setItemText(i, f"{self.camera} ({self.counts[self.camera]} Fotos) – kalibriert")

    def _save_and_back(self):
        self._save()
        self.stack.setCurrentIndex(0)
        self._cam_changed()

    def _save_and_close(self):
        self._save()
        self.accept()
