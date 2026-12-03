"""Gemeinsame GUI-Bausteine: Hintergrund-Worker, Vorschaubilder, Großansicht."""
from __future__ import annotations

import traceback
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QObject, QRunnable, Qt, QThread, QThreadPool, Signal
from PySide6.QtGui import QImage, QPainter, QPixmap, QWheelEvent
from PySide6.QtWidgets import (QDialog, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView, QHBoxLayout,
                               QLabel, QPushButton, QVBoxLayout)

from ..pipeline import Cancelled


class Worker(QThread):
    """Führt eine Funktion im Hintergrund-Thread aus. Die Funktion bekommt ``progress`` übergeben."""
    progress = Signal(str, int, int, str)
    done = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, fn: Callable, parent=None):
        super().__init__(parent)
        self.fn = fn

    def emit_progress(self, phase: str, done: int, total: int, current: str) -> None:
        self.progress.emit(phase, done, total, current)

    def run(self):
        try:
            result = self.fn(self.emit_progress)
        except Cancelled:
            self.cancelled.emit()
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}\n\n{traceback.format_exc()}")
        else:
            self.done.emit(result)


def pil_to_qimage(im) -> QImage:
    im = im.convert("RGB")
    data = im.tobytes("raw", "RGB")
    return QImage(data, im.width, im.height, 3 * im.width, QImage.Format.Format_RGB888).copy()


class _ThumbSignals(QObject):
    loaded = Signal(str, QImage)


class _ThumbTask(QRunnable):
    def __init__(self, path: Path, edge: int, exiftool, signals: _ThumbSignals):
        super().__init__()
        self.path, self.edge, self.exiftool, self.signals = path, edge, exiftool, signals

    def run(self):
        from ..quality import load_image
        img = QImage()
        try:
            im = load_image(self.path, self.exiftool, edge=self.edge)
            if im is not None:
                img = pil_to_qimage(im)
        except Exception:  # noqa: BLE001
            pass
        try:
            self.signals.loaded.emit(f"{self.path}|{self.edge}", img)
        except RuntimeError:  # Fenster inzwischen geschlossen
            pass


class ThumbLoader(QObject):
    """Lädt Vorschaubilder parallel; ruft Callbacks im GUI-Thread auf."""

    def __init__(self, exiftool=None, parent=None):
        super().__init__(parent)
        self.exiftool = exiftool
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(4)
        self.cache: dict[str, QPixmap] = {}
        self.waiting: dict[str, list[Callable[[QPixmap], None]]] = {}
        self.signals = _ThumbSignals()
        self.signals.loaded.connect(self._on_loaded)

    def request(self, path: Path, edge: int, cb: Callable[[QPixmap], None]) -> None:
        key = f"{path}|{edge}"
        if key in self.cache:
            cb(self.cache[key])
            return
        first = key not in self.waiting
        self.waiting.setdefault(key, []).append(cb)
        if first:
            self.pool.start(_ThumbTask(Path(path), edge, self.exiftool, self.signals))

    def _on_loaded(self, key: str, img: QImage):
        pm = QPixmap.fromImage(img) if not img.isNull() else QPixmap()
        if len(self.cache) > 600:
            self.cache.clear()
        self.cache[key] = pm
        for cb in self.waiting.pop(key, []):
            try:
                cb(pm)
            except RuntimeError:  # Widget bereits gelöscht
                pass


class ZoomView(QGraphicsView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.item = QGraphicsPixmapItem()
        self.item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.scene().addItem(self.item)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)

    def set_pixmap(self, pm: QPixmap):
        self.item.setPixmap(pm)
        self.scene().setSceneRect(self.item.boundingRect())
        self.fit()

    def fit(self):
        self.resetTransform()
        if not self.item.pixmap().isNull():
            self.fitInView(self.item, Qt.AspectRatioMode.KeepAspectRatio)

    def actual(self):
        self.resetTransform()

    def wheelEvent(self, e: QWheelEvent):
        f = 1.25 if e.angleDelta().y() > 0 else 0.8
        self.scale(f, f)


class ImageViewer(QDialog):
    """Großansicht mit Zoom (Mausrad, 100 %, Einpassen) – zum Schärfevergleich."""

    def __init__(self, path: Path, info: str = "", exiftool=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(Path(path).name)
        self.resize(1100, 800)
        lay = QVBoxLayout(self)
        self.view = ZoomView()
        lay.addWidget(self.view, 1)
        row = QHBoxLayout()
        lbl = QLabel(info)
        row.addWidget(lbl, 1)
        for text, fn in (("Einpassen", self.view.fit), ("100 %", self.view.actual), ("Schließen", self.accept)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        from ..quality import load_image
        try:
            im = load_image(Path(path), exiftool, edge=4096)
            if im is not None:
                self.view.set_pixmap(QPixmap.fromImage(pil_to_qimage(im)))
        except Exception:  # noqa: BLE001
            lbl.setText(info + "  (Bild konnte nicht geladen werden)")

    def showEvent(self, e):
        super().showEvent(e)
        self.view.fit()


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def fmt_eta(seconds: Optional[float]) -> str:
    if seconds is None or seconds < 0:
        return ""
    seconds = int(seconds)
    if seconds < 60:
        return f"noch ca. {seconds} s"
    if seconds < 3600:
        return f"noch ca. {seconds // 60} min"
    return f"noch ca. {seconds // 3600} h {seconds % 3600 // 60} min"
