"""Hauptfenster: führt wie ein Assistent durch Start → Vorschau → Fortschritt → Prüfung → Ähnliche → Bericht."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QMainWindow,
                               QMessageBox, QPushButton, QStackedWidget, QTableWidget, QTableWidgetItem,
                               QVBoxLayout)

from ..config import APP_NAME, APP_VERSION, Settings
from ..pipeline import Control, Session
from .calibration_dialog import CalibrationDialog
from .common import ThumbLoader, Worker
from .pages import PreviewPage, ProgressPage, QualityPage, ReportPage, SimilarPage, StartPage

P_START, P_PROGRESS, P_PREVIEW, P_QUALITY, P_SIMILAR, P_REPORT = range(6)


class MainWindow(QMainWindow):
    def __init__(self, folder: Optional[str] = None):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {APP_VERSION}")
        self.resize(1150, 800)
        self.settings = Settings.load()
        self.session: Optional[Session] = None
        self.control = Control()
        self.worker: Optional[Worker] = None
        self.thumbs = ThumbLoader(None, self)

        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self.start = StartPage(self.settings)
        self.progress = ProgressPage()
        self.preview = PreviewPage()
        self.quality = QualityPage(self.thumbs)
        self.similar = SimilarPage(self.thumbs)
        self.report = ReportPage()
        for w in (self.start, self.progress, self.preview, self.quality, self.similar, self.report):
            self.stack.addWidget(w)

        self.start.start_requested.connect(self.begin)
        self.progress.pause_toggled.connect(lambda on: self.control.pause() if on else self.control.resume())
        self.progress.cancel_requested.connect(self._cancel)
        self.preview.back_requested.connect(self._to_start)
        self.preview.export_requested.connect(self._export)
        self.preview.execute_requested.connect(self._execute)
        self.quality.restore_requested.connect(self._restore)
        self.quality.sensitivity_changed.connect(self._resensitize)
        self.quality.next_requested.connect(self._after_quality)
        self.similar.apply_requested.connect(self._apply_similar)
        self.similar.finish_requested.connect(self._show_report)
        self.report.undo_requested.connect(self._undo)
        self.report.open_folder_requested.connect(
            lambda: self.session and QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.session.root))))
        self.report.new_requested.connect(self._to_start)
        self._menus()
        if folder:
            self.start.path_edit.setText(folder)

    # ------------------------------------------------------------------ Menüs
    def _menus(self):
        m = self.menuBar().addMenu("&Datei")
        a = QAction("Ordner wählen …", self)
        a.triggered.connect(lambda: (self._to_start(), self.start._choose()))
        m.addAction(a)
        a = QAction("Beenden", self)
        a.triggered.connect(self.close)
        m.addAction(a)
        m = self.menuBar().addMenu("&Einstellungen")
        a = QAction("Neu kalibrieren …", self)
        a.triggered.connect(self._recalibrate)
        m.addAction(a)
        a = QAction("Läufe und Rückgängig …", self)
        a.triggered.connect(self._runs_dialog)
        m.addAction(a)
        m = self.menuBar().addMenu("&Hilfe")
        a = QAction(f"Über {APP_NAME}", self)
        a.triggered.connect(self._about)
        m.addAction(a)

    def _about(self):
        backend = "ExifTool" if (self.session and self.session.reader.exiftool) else ""
        if not backend:
            from ..metadata import find_exiftool
            backend = "ExifTool" if find_exiftool() else "eingebauter Leser (ExifTool nicht gefunden)"
        QMessageBox.about(self, APP_NAME,
                          f"<b>{APP_NAME} {APP_VERSION}</b><br>Sortiert Fotos, Videos und Screenshots lokal – "
                          f"ohne Cloud, Konto oder Internetverbindung.<br><br>Metadaten: {backend}")

    # ------------------------------------------------------------------ Hilfen
    def _run(self, heading: str, fn: Callable, on_done: Callable, note: str = "",
             on_cancel: Optional[Callable] = None, show_progress: bool = True):
        if self.worker and self.worker.isRunning():
            return
        self.control = Control()
        if self.session:
            self.session.control = self.control
        if show_progress:
            self.progress.reset(heading, note)
            self.stack.setCurrentIndex(P_PROGRESS)
        w = Worker(fn, self)
        w.progress.connect(self.progress.update_progress)
        w.done.connect(on_done)
        w.failed.connect(self._failed)
        w.cancelled.connect(on_cancel or self._to_start)
        self.worker = w
        w.start()

    def _failed(self, msg: str):
        QMessageBox.critical(self, "Fehler", msg[:3000])
        self._to_start()

    def _cancel(self):
        self.progress.cancel_btn.setEnabled(False)
        self.progress.note.setText("Wird abgebrochen …")
        self.control.cancel()

    def _to_start(self):
        self.stack.setCurrentIndex(P_START)

    def _new_session(self, folder: Path) -> Session:
        if self.session:
            self.session.close()
        self.session = Session(folder, self.settings, control=self.control)
        self.thumbs.exiftool = self.session.reader.exiftool
        return self.session

    def _with_progress(self, fn: Callable) -> Callable:
        def wrapped(progress):
            self.session.progress = progress
            return fn()
        return wrapped

    # ------------------------------------------------------------------ Ablauf
    def begin(self, folder: Path):
        s = self._new_session(folder)
        for r in s.journal.interrupted_runs():
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("Unterbrochener Lauf")
            box.setText(f"Lauf {r['id']} vom {r['started']} wurde nicht abgeschlossen "
                        f"({r['moves']} Dateien bereits verschoben).")
            cont = box.addButton("Fortsetzen", QMessageBox.ButtonRole.AcceptRole)
            back = box.addButton("Zurückspielen", QMessageBox.ButtonRole.DestructiveRole)
            box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() == cont:
                s.journal.finish_run(r["id"], "aborted")
            elif box.clickedButton() == back:
                rid = r["id"]
                self._run("Lauf wird zurückgespielt …",
                          lambda progress: s.undo_run(rid, lambda d, t: progress("Zurückspielen", d, t, "")),
                          lambda res: (QMessageBox.information(
                              self, APP_NAME, f"{res[0]} Dateien zurückverschoben."), self._to_start()))
                return
            else:
                return
        self._run("Analyse", self._with_progress(lambda: (s.analyze(), s.cameras_needing_calibration())[1]),
                  self._analysis_done, note="Es wird noch nichts verschoben.")

    def _analysis_done(self, need: list[str]):
        s = self.session
        if need and s.settings.phase_quality:
            r = QMessageBox.question(
                self, "Kalibrierung",
                "Für diese Kameras gibt es noch keine Grenzwerte:\n\n  " + "\n  ".join(need) +
                "\n\nJetzt kalibrieren? Du ordnest dazu etwa 40 Fotos per Taste ein (empfohlen). "
                "Ohne Kalibrierung gelten die Standardwerte.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if r == QMessageBox.StandardButton.Yes:
                CalibrationDialog(s.profiles, s.photo_units(), s.reader.exiftool, need[0], self).exec()
        self._run("Vorschau wird berechnet", self._with_progress(s.build_plan), self._show_preview)

    def _show_preview(self, plan):
        s = self.session
        uncal = [c for c, n in s.cameras().items() if not s.profiles.has(c)]
        self.preview.show_plan(plan, s.root, s.reader.backend, s.settings, uncal)
        self.stack.setCurrentIndex(P_PREVIEW)

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Liste exportieren",
                                              str(Path.home() / "FotoSortierer-Vorschau.csv"), "CSV (*.csv)")
        if path:
            self.session.plan.export_csv(Path(path), self.session.root)

    def _execute(self):
        s = self.session
        self._run("Dateien werden verschoben", self._with_progress(s.execute), self._executed,
                  note="Abbrechen ist jederzeit möglich – bereits Verschobenes bleibt protokolliert.",
                  on_cancel=self._show_report)

    def _executed(self, _plan):
        s = self.session
        if s.settings.phase_quality and s.quality_entries():
            self.quality.set_entries(s.quality_entries(), s.settings.sensitivity)
            self.stack.setCurrentIndex(P_QUALITY)
        else:
            self._after_quality()

    def _restore(self, entries):
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.session.restore_quality(entries)
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.quality.refresh()

    def _resensitize(self, sens: str):
        s = self.session

        def done(res):
            added, restored = res
            self.quality.set_entries(s.quality_entries(), sens)
            self.stack.setCurrentIndex(P_QUALITY)
            self.statusBar().showMessage(f"Empfindlichkeit „{sens}“: {added} zusätzlich aussortiert, "
                                         f"{restored} zurückgeholt.", 8000)

        self._run("Neu bewerten", self._with_progress(lambda: s.reapply_sensitivity(sens)), done,
                  on_cancel=lambda: self.stack.setCurrentIndex(P_QUALITY))

    def _after_quality(self):
        s = self.session
        if not s.settings.phase_similar:
            return self._show_report()

        def done(groups):
            if not groups:
                return self._show_report()
            self.similar.set_groups(groups)
            self.stack.setCurrentIndex(P_SIMILAR)
            self.similar.setFocus()

        self._run("Ähnliche Bilder suchen", self._with_progress(s.similar_groups), done,
                  on_cancel=self._show_report)

    def _apply_similar(self, row, keep: set):
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.session.apply_similar(row.group, keep)
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.similar.mark_applied(row)
        self.similar.setFocus()

    def _show_report(self):
        s = self.session
        self.report.show_report(s.report(), s.root)
        self.stack.setCurrentIndex(P_REPORT)

    def _undo(self):
        s = self.session
        if QMessageBox.question(self, "Rückgängig", "Alle Verschiebungen dieses Laufs zurückspielen?") \
                != QMessageBox.StandardButton.Yes:
            return
        self._run("Lauf wird zurückgespielt",
                  lambda progress: s.undo_run(None, lambda d, t: progress("Zurückspielen", d, t, "")),
                  lambda res: (self._show_report(), res[1] and QMessageBox.warning(
                      self, "Hinweise", "\n".join(res[1][:50]))))

    # ------------------------------------------------------------------ Einstellungen
    def _current_folder(self) -> Optional[Path]:
        if self.session:
            return self.session.root
        p = self.start.folder()
        return p if p and p.is_dir() else None

    def _recalibrate(self):
        folder = self._current_folder()
        if not folder:
            QMessageBox.information(self, APP_NAME, "Bitte zuerst auf der Startseite einen Ordner wählen.")
            return
        if not self.session or self.session.root != folder.resolve():
            self.start.store_settings()
            self._new_session(folder)
        s = self.session
        back = self.stack.currentIndex()

        def done(units):
            self.stack.setCurrentIndex(back if back != P_PROGRESS else P_START)
            if not units:
                QMessageBox.information(self, APP_NAME, "Keine Fotos zum Kalibrieren gefunden.")
                return
            CalibrationDialog(s.profiles, units, s.reader.exiftool, "", self).exec()

        self._run("Fotos für die Kalibrierung analysieren", self._with_progress(s.load_calibration_units),
                  done, note="Es wird nichts verschoben.")

    def _runs_dialog(self):
        folder = self._current_folder()
        if not folder:
            QMessageBox.information(self, APP_NAME, "Bitte zuerst auf der Startseite einen Ordner wählen.")
            return
        if not self.session or self.session.root != folder.resolve():
            self._new_session(folder)
        s = self.session
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Läufe – {folder}")
        dlg.resize(640, 400)
        v = QVBoxLayout(dlg)
        table = QTableWidget(0, 4)
        table.setHorizontalHeaderLabels(["Lauf", "Gestartet", "Status", "Verschoben"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        status_de = {"running": "läuft/unterbrochen", "done": "fertig", "aborted": "abgebrochen",
                     "undone": "zurückgespielt"}

        def fill():
            runs = s.journal.runs()
            table.setRowCount(len(runs))
            for i, r in enumerate(runs):
                for j, val in enumerate((r["id"], r["started"], status_de.get(r["status"], r["status"]), r["moves"])):
                    table.setItem(i, j, QTableWidgetItem(str(val)))

        fill()
        v.addWidget(table)
        row = QHBoxLayout()
        row.addStretch(1)
        b = QPushButton("Ausgewählten Lauf zurückspielen")

        def undo():
            items = table.selectedItems()
            if not items:
                return
            rid = int(table.item(items[0].row(), 0).text())
            if QMessageBox.question(dlg, "Rückgängig", f"Lauf {rid} zurückspielen?") != QMessageBox.StandardButton.Yes:
                return
            QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                count, errs = s.undo_run(rid)
            finally:
                QGuiApplication.restoreOverrideCursor()
            QMessageBox.information(dlg, APP_NAME, f"{count} Dateien zurückverschoben."
                                    + ("\n\n" + "\n".join(errs[:30]) if errs else ""))
            fill()

        b.clicked.connect(undo)
        row.addWidget(b)
        c = QPushButton("Schließen")
        c.clicked.connect(dlg.accept)
        row.addWidget(c)
        v.addLayout(row)
        dlg.exec()

    def closeEvent(self, e):
        if self.worker and self.worker.isRunning():
            if QMessageBox.question(self, APP_NAME, "Es läuft noch eine Aktion. Abbrechen und beenden?") \
                    != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
            self.control.cancel()
            self.worker.wait(15000)
        if self.session:
            self.session.close()
        self.start.store_settings()
        e.accept()


def run_gui(folder: Optional[str] = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    w = MainWindow(folder)
    w.show()
    return app.exec()
