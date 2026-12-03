"""Phase 1 (Klassifizieren) und Phase 2 (Aufnahmedatum, Zielordner)."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from .config import (DIR_NO_DATE, DIR_PHOTOS, DIR_SCREENSHOTS, DIR_VIDEOS, IMAGE_EXT,
                     SCREEN_RESOLUTIONS, SCREENSHOT_NAME_HINTS, VIDEO_EXT, month_folder)
from .metadata import Meta, date_from_filename
from .scanner import Unit

KIND_LABEL = {"photo": "Foto", "video": "Video", "screenshot": "Screenshot", "unknown": "Unbekannt"}


def is_screen_size(w: int, h: int) -> bool:
    return (w, h) in SCREEN_RESOLUTIONS or (h, w) in SCREEN_RESOLUTIONS


def classify(path: Path, meta: Meta) -> str:
    """Erste greifende Regel entscheidet: Video → Screenshot → Foto → Unbekannt."""
    ext = path.suffix.lower()
    if ext in VIDEO_EXT or meta.mime.startswith("video/"):
        return "video"
    if ext not in IMAGE_EXT:
        return "unknown"
    name = path.name.lower()
    if any(h in name for h in SCREENSHOT_NAME_HINTS):
        return "screenshot"
    if ext == ".png" and not meta.has_camera:
        return "screenshot"
    if not meta.has_camera and is_screen_size(meta.width, meta.height):
        return "screenshot"
    if meta.has_camera or meta.date_original or meta.date_create:
        return "photo"
    return "unknown"


def capture_date(path: Path, meta: Meta, kind: str) -> tuple[Optional[datetime], str]:
    """Rangfolge: DateTimeOriginal → CreateDate/CreationDate → Dateiname → Änderungsdatum."""
    if meta.date_original:
        return meta.date_original, "exif"
    if meta.date_create:
        return meta.date_create, "video" if kind == "video" else "exif"
    d = date_from_filename(path.name)
    if d:
        return d, "filename"
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).replace(microsecond=0), "mtime"
    except OSError:
        return None, ""


def apply(unit: Unit) -> None:
    unit.kind = classify(unit.primary, unit.meta)
    if unit.kind in ("photo", "video", "screenshot"):
        unit.date, unit.date_source = capture_date(unit.primary, unit.meta, unit.kind)


def target_dir(root: Path, unit: Unit, uncertain_to_no_date: bool) -> Optional[Path]:
    """Zielordner nach Phase 2 – None bedeutet: bleibt liegen."""
    if unit.kind == "screenshot":
        return root / DIR_SCREENSHOTS
    if unit.kind not in ("photo", "video"):
        return None
    if unit.date is None or (unit.uncertain_date and uncertain_to_no_date):
        return root / DIR_NO_DATE
    base = DIR_PHOTOS if unit.kind == "photo" else DIR_VIDEOS
    return root / base / f"{unit.date.year:04d}" / month_folder(unit.date.year, unit.date.month)
