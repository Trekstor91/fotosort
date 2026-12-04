"""Hauptfenster: Navigationsleiste links (Schritte), Inhaltsebene rechts. Siehe docs/ui-brief.md."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QMainWindow,
                               QMessageBox, QPushButton, QStackedWidget, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ..config import APP_NAME, APP_VERSION, Settings
from ..metadata import find_exiftool
from ..pipeline import Control, Session
from . import theme
from .calibration_dialog import CalibrationDialog
from .common import ThumbLoader, Worker
from .pages import (PreviewPage, ProgressPage, QualityPage, ReportPage, ReviewPage, SettingsPage, SimilarPage,
                    StartPage)
from .widgets import NavView, accent_button, label

STEPS = ["start", "preview", "quality", "similar", "review", "report"]


class MainWindow(QMainWindow):
    def __init__(self, folder: Optional[str] = None):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1200, 820)
        self.setMinimumSize(960, 640)
        self.settings = Settings.load()
        self.session: Optional[Session] = None
        self.control = Control()
        self.worker: Optional[Worker] = None
        self.thumbs = ThumbLoader(None, self)

        root = QWidget()
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.nav = NavView()
        self.nav.add("start", "Ordner", "folder")
        self.nav.add("preview", "Vorschau", "preview")
        self.nav.add("quality", "Qualitätsprüfung", "photo")
        self.nav.add("similar", "Ähnliche Bilder", "similar")
        self.nav.add("review", "Fotos sichten", "check")
        self.nav.add("report", "Bericht", "report")
        self.nav.add("settings", "Einstellungen", "settings", bottom=True)
        self.nav.selected.connect(self._nav)
        h.addWidget(self.nav)
        layer = QWidget()
        layer.setObjectName("ContentLayer")
        layer.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lv = QVBoxLayout(layer)
        lv.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        lv.addWidget(self.stack)
        h.addWidget(layer, 1)
        self.setCentralWidget(root)

        self.start = StartPage(self.settings)
        self.progress = ProgressPage()
        self.preview = PreviewPage()
        self.quality = QualityPage(self.thumbs)
        self.similar = SimilarPage(self.thumbs)
        self.review = ReviewPage()
        self.report = ReportPage()
        self.settings_page = SettingsPage()
        self.pages = {"start": self.start, "progress": self.progress, "preview": self.preview,
                      "quality": self.quality, "similar": self.similar, "review": self.review, "report": self.report,
                      "settings": self.settings_page}
        for w in self.pages.values():
            self.stack.addWidget(w)

        self.start.start_requested.connect(self.begin)
        self.start.similar_only_requested.connect(self.begin_similar_only)
        self.start.review_requested.connect(self.begin_review)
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
        self.similar.threshold_changed.connect(self._regroup_similar)
        self.review.decision_requested.connect(self._review_decide)
        self.review.finish_requested.connect(self._show_report)
        self.report.undo_requested.connect(self._undo)
        self.report.open_folder_requested.connect(
            lambda: self.session and QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.session.root))))
        self.report.new_requested.connect(self._new_run)
        self.settings_page.calibrate_requested.connect(self._recalibrate)
        self.settings_page.runs_requested.connect(self._runs_dialog)
        self.settings_page.set_backend("ExifTool" if find_exiftool() else
                                       "eingebauter Leser (ExifTool nicht gefunden)")
        self._reset_steps()
        self.show_page("start")
        if folder:
            self.start.path_edit.setText(folder)

    # ------------------------------------------------------------------ Navigation
    def show_page(self, key: str):
        self.stack.setCurrentWidget(self.pages[key])
        if key != "progress":
            self.nav.select(key)
            self._last_page = key

    def _nav(self, key: str):
        if self.worker and self.worker.isRunning():
            return
        self.show_page(key)

    def _reset_steps(self):
        for k in STEPS[1:]:
            self.nav.set_enabled(k, False)

    def _new_run(self):
        self._reset_steps()
        self._to_start()

    def _to_start(self):
        self.show_page("start")

    # ------------------------------------------------------------------ Hilfen
    def _run(self, heading: str, fn: Callable, on_done: Callable, note: str = "",
             on_cancel: Optional[Callable] = None, step: str = ""):
        if self.worker and self.worker.isRunning():
            return
        self.control = Control()
        if self.session:
            self.session.control = self.control
        self.progress.reset(heading, note)
        self.show_page("progress")
        if step:
            self.nav.select(step)
        self.nav.lock(True)
        w = Worker(fn, self)
        w.progress.connect(self.progress.update_progress)
        w.done.connect(lambda res: (self.nav.lock(False), on_done(res)))
        w.failed.connect(lambda msg: (self.nav.lock(False), self._failed(msg)))
        w.cancelled.connect(lambda: (self.nav.lock(False), (on_cancel or self._to_start)()))
        self.worker = w
        w.start()

    def _failed(self, msg: str):
        QMessageBox.critical(self, "Fehler", msg[:3000])
        self._to_start()

    def _cancel(self):
        self.progress.cancel_btn.setEnabled(False)
        self.progress.note.setText("Wird abgebrochen …")
        self.control.cancel()

    def _new_session(self, folder: Path) -> Session:
        if self.session:
            self.session.close()
        self.session = Session(folder, self.settings, control=self.control)
        self.thumbs.exiftool = self.session.reader.exiftool
        self.settings_page.set_backend(self.session.reader.backend)
        return self.session

    def _with_progress(self, fn: Callable) -> Callable:
        def wrapped(progress):
            self.session.progress = progress
            return fn()
        return wrapped

    # ------------------------------------------------------------------ Ablauf
    def _resolve_interrupted(self, s: Session) -> bool:
        """Nicht abgeschlossene Läufe klären. True = weitermachen."""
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
                self._run("Lauf wird zurückgespielt",
                          lambda progress: s.undo_run(rid, lambda d, t: progress("Zurückspielen", d, t, "")),
                          lambda res: (QMessageBox.information(
                              self, APP_NAME, f"{res[0]} Dateien zurückverschoben."), self._to_start()),
                          step="start")
                return False
            else:
                return False
        return True

    def begin(self, folder: Path):
        self._reset_steps()
        s = self._new_session(folder)
        if not self._resolve_interrupted(s):
            return
        self._run("Analyse", self._with_progress(lambda: (s.analyze(), s.cameras_needing_calibration())[1]),
                  self._analysis_done, note="Es wird noch nichts verschoben.", step="start")

    def begin_similar_only(self, folder: Path):
        """Nur „Ähnliche Bilder“: ohne Sortieren und Qualitätsprüfung direkt im gewählten Ordner."""
        self._reset_steps()
        s = self._new_session(folder)
        if not self._resolve_interrupted(s):
            return

        def done(groups):
            if not groups:
                QMessageBox.information(
                    self, APP_NAME,
                    "Keine ähnlichen Bilder gefunden.\n\nVerglichen werden nur Fotos vom selben Aufnahmetag. "
                    "Unter „Optionen“ kannst du eine großzügigere Ähnlichkeit wählen.")
                return self._to_start()
            self._show_similar(groups)

        self._run("Ähnliche Bilder suchen",
                  self._with_progress(lambda: s.similar_groups(standalone=True)), done,
                  note="Es wird noch nichts verschoben – du entscheidest pro Gruppe.", step="similar")

    def begin_review(self, folder: Path, include_reviewed: bool = False):
        """„Fotos sichten“: jedes Foto einzeln behalten oder aussortieren – ohne Sortieren."""
        self._reset_steps()
        s = self._new_session(folder)
        if not self._resolve_interrupted(s):
            return

        def done(entries):
            if entries:
                return self._show_review(entries)
            if s.journal.reviewed():
                r = QMessageBox.question(
                    self, APP_NAME, "Alle Fotos in diesem Ordner sind schon gesichtet.\n\n"
                                    "Noch einmal von vorn beginnen? Deine bisherigen Entscheidungen werden dafür "
                                    "vergessen; Aussortiertes bleibt in _Aussortiert.")
                if r == QMessageBox.StandardButton.Yes:
                    s.journal.clear_reviewed()
                    return self.begin_review(folder)
            else:
                QMessageBox.information(self, APP_NAME, "Keine Fotos zum Sichten gefunden.")
            self._to_start()

        self._run("Fotos zum Sichten einlesen",
                  self._with_progress(lambda: s.review_entries(include_reviewed)), done,
                  note="Es wird noch nichts verschoben. Bereits gesichtete Fotos werden übersprungen.",
                  step="review")

    def _show_review(self, entries):
        s = self.session
        self.nav.set_enabled("review", True)
        self.nav.set_enabled("report", True)
        self.review.set_entries(entries, s.root, s.reader.exiftool)
        self.show_page("review")
        self.review.setFocus()

    def _review_decide(self, entry, verdict: str):
        s = self.session
        n_err = len(s.errors)
        ok = s.review_reject(entry) if verdict == "reject" else s.review_keep(entry)
        self.review.decided(ok, "; ".join(s.errors[n_err:][-3:]) or entry.error)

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
        self._run("Vorschau wird berechnet", self._with_progress(s.build_plan), self._show_preview, step="preview")

    def _show_preview(self, plan):
        s = self.session
        uncal = [c for c, n in s.cameras().items() if not s.profiles.has(c)]
        self.preview.show_plan(plan, s.root, s.reader.backend, s.settings, uncal)
        self.nav.set_enabled("preview", True)
        self.show_page("preview")

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Liste exportieren",
                                              str(Path.home() / "FotoSortierer-Vorschau.csv"), "CSV (*.csv)")
        if path:
            self.session.plan.export_csv(Path(path), self.session.root)

    def _execute(self):
        s = self.session
        self._run("Dateien werden verschoben", self._with_progress(s.execute), self._executed,
                  note="Abbrechen ist jederzeit möglich – bereits Verschobenes bleibt protokolliert.",
                  on_cancel=self._show_report, step="preview")

    def _executed(self, _plan):
        s = self.session
        self.nav.set_enabled("preview", False)   # Plan ist ausgeführt
        self.nav.set_enabled("report", True)
        if s.settings.phase_quality and s.quality_entries():
            self.nav.set_enabled("quality", True)
            self.quality.set_entries(s.quality_entries(), s.settings.sensitivity)
            self.show_page("quality")
        else:
            self._after_quality()

    def _restore(self, entries):
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            n = self.session.restore_quality(entries)
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.quality.refresh()
        if n < len(entries):
            self.quality.show_message("error", "Nicht alles zurückgeholt.",
                                      "; ".join(self.session.errors[-3:]))
        else:
            self.quality.show_message("success", f"{n} zurückgeholt.",
                                      "Diese Fotos werden künftig nicht erneut aussortiert.")

    def _resensitize(self, sens: str):
        s = self.session

        def done(res):
            added, restored = res
            self.quality.set_entries(s.quality_entries(), sens,
                                     f"Empfindlichkeit „{sens}“: {added} zusätzlich aussortiert, "
                                     f"{restored} zurückgeholt.")
            self.show_page("quality")

        self._run("Neu bewerten", self._with_progress(lambda: s.reapply_sensitivity(sens)), done,
                  on_cancel=lambda: self.show_page("quality"), step="quality")

    def _after_quality(self):
        s = self.session
        if not s.settings.phase_similar:
            return self._show_report()

        def done(groups):
            if not groups:
                return self._show_report()
            self._show_similar(groups)

        self._run("Ähnliche Bilder suchen", self._with_progress(s.similar_groups), done,
                  on_cancel=self._show_report, step="similar")

    def _show_similar(self, groups):
        self.nav.set_enabled("similar", True)
        self.nav.set_enabled("report", True)
        self.similar.set_threshold(self.session.settings.similar_threshold)
        self.similar.set_groups(groups)
        self.show_page("similar")
        self.similar.setFocus()

    def _regroup_similar(self, threshold: int):
        if not self.session:
            return
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            groups = self.session.regroup_similar(threshold)
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.settings.similar_threshold = threshold
        self.settings.save()
        self.start.set_similar_threshold(threshold)
        self.similar.set_groups(groups, f"Gruppen neu gebildet: {len(groups)}. Bereits übernommene Gruppen "
                                        f"bleiben erledigt, übersprungene sind wieder offen.")

    def _apply_similar(self, group, keep: set):
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.session.apply_similar(group, keep)
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.similar.mark_applied()

    def _show_report(self):
        s = self.session
        self.report.show_report(s.report(), s.root)
        self.nav.set_enabled("report", True)
        self.show_page("report")

    def _undo(self):
        s = self.session
        if QMessageBox.question(self, "Rückgängig", "Alle Verschiebungen dieses Laufs zurückspielen?") \
                != QMessageBox.StandardButton.Yes:
            return

        def done(res):
            for k in ("quality", "similar", "review"):
                self.nav.set_enabled(k, False)
            self._show_report()

        self._run("Lauf wird zurückgespielt",
                  lambda progress: s.undo_run(None, lambda d, t: progress("Zurückspielen", d, t, "")), done,
                  step="report")

    # ------------------------------------------------------------------ Einstellungen
    def _current_folder(self) -> Optional[Path]:
        if self.session:
            return self.session.root
        p = self.start.folder()
        return p if p and p.is_dir() else None

    def _recalibrate(self):
        folder = self._current_folder()
        if not folder:
            QMessageBox.information(self, APP_NAME, "Bitte zuerst unter „Ordner“ einen Ordner wählen.")
            return
        if not self.session or self.session.root != folder.resolve():
            self.start.store_settings()
            self._new_session(folder)
        s = self.session

        def done(units):
            self.show_page("settings")
            if not units:
                QMessageBox.information(self, APP_NAME, "Keine Fotos zum Kalibrieren gefunden.")
                return
            CalibrationDialog(s.profiles, units, s.reader.exiftool, "", self).exec()

        self._run("Fotos für die Kalibrierung analysieren", self._with_progress(s.load_calibration_units),
                  done, note="Es wird nichts verschoben.", on_cancel=lambda: self.show_page("settings"),
                  step="settings")

    def _runs_dialog(self):
        folder = self._current_folder()
        if not folder:
            QMessageBox.information(self, APP_NAME, "Bitte zuerst unter „Ordner“ einen Ordner wählen.")
            return
        if not self.session or self.session.root != folder.resolve():
            self._new_session(folder)
        s = self.session
        dlg = QDialog(self)
        dlg.setWindowTitle("Läufe und Rückgängig")
        dlg.resize(680, 420)
        v = QVBoxLayout(dlg)
        v.setContentsMargins(24, 20, 24, 20)
        v.addWidget(label("Läufe", "subtitle"))
        v.addWidget(label(str(folder), "caption", secondary=True))
        table = QTableWidget(0, 4)
        table.setHorizontalHeaderLabels(["Lauf", "Gestartet", "Status", "Verschoben"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().hide()
        table.setShowGrid(False)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        status_de = {"running": "unterbrochen", "done": "fertig", "aborted": "abgebrochen",
                     "undone": "zurückgespielt"}

        def fill():
            runs = s.journal.runs()
            table.setRowCount(len(runs))
            for i, r in enumerate(runs):
                for j, val in enumerate((r["id"], r["started"], status_de.get(r["status"], r["status"]), r["moves"])):
                    table.setItem(i, j, QTableWidgetItem(str(val)))

        fill()
        v.addWidget(table, 1)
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
        c = accent_button("Schließen")
        c.clicked.connect(dlg.accept)
        row.addWidget(c)
        v.addLayout(row)
        dlg.exec()

    def showEvent(self, e):
        super().showEvent(e)
        if not getattr(self, "_backdrop_done", False):
            self._backdrop_done = True
            theme.manager().enable_mica(self)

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
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName(APP_NAME)
    theme.manager().install()
    w = MainWindow(folder)
    w.show()
    return app.exec()
