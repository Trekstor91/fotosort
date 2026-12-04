"""Dateien einsammeln und zusammengehörige Dateien zu Einheiten bündeln.

Eine Einheit (``Unit``) wandert immer gemeinsam:
* Live Photo: HEIC/JPG + MOV gleichen Namens
* RAW + JPG (z. B. P1000123.JPG + P1000123.RW2)
* Begleitdateien .xmp / .aae gleichen Namens
"""
from __future__ import annotations

import os
import stat
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from .config import APP_OWNED_DIRS, IMAGE_EXT, RAW_EXT, SIDECAR_EXT, VIDEO_EXT
from .metadata import Meta

PRIMARY_IMAGE_ORDER = [".heic", ".heif", ".jpg", ".jpeg", ".png", ".webp"]
LIVE_VIDEO_EXT = {".mov", ".mp4"}

CLOUD_MARKERS = (
    "icloud drive", "icloud photos", "icloud fotos", "icloudphotos", "mobile documents",
    "onedrive", "google drive", "googledrive", "my drive", "meine ablage", "cloudstorage",
)


@dataclass
class Unit:
    primary: Path
    companions: list[Path] = field(default_factory=list)
    kind: str = "unknown"            # photo | video | screenshot | unknown
    meta: Meta = field(default_factory=Meta)
    date: Optional[datetime] = None
    date_source: str = ""            # exif | video | filename | mtime | ""
    sha: str = ""                    # SHA-256 der Hauptdatei
    shas: dict = field(default_factory=dict)  # Pfad -> SHA-256 aller Dateien
    metrics: Optional[dict] = None   # Qualitätswerte + pHash (nur Fotos)
    id: str = ""                     # eindeutige Kennung (Prüfsumme + Pfad beim Einlesen)

    @property
    def files(self) -> list[Path]:
        return [self.primary, *self.companions]

    @property
    def uncertain_date(self) -> bool:
        return self.date_source in ("mtime", "")

    @property
    def analysis_path(self) -> Path:
        """Datei, auf der Qualität/Ähnlichkeit berechnet wird (JPG vor RAW)."""
        return self.primary

    @property
    def is_raw_only(self) -> bool:
        return self.primary.suffix.lower() in RAW_EXT

    @property
    def size(self) -> int:
        total = 0
        for f in self.files:
            try:
                total += f.stat().st_size
            except OSError:
                pass
        return total


@dataclass
class Skipped:
    path: Path
    reason: str


@dataclass
class ScanResult:
    units: list[Unit]
    skipped: list[Skipped]
    cloud_warning: str = ""


# ------------------------------------------------------------------ Cloud / Sperren

def detect_cloud_folder(root: Path) -> str:
    low = str(root.resolve()).lower().replace("\\", "/")
    for marker in CLOUD_MARKERS:
        if marker in low:
            if "icloud" in marker or "mobile documents" in marker:
                return "iCloud"
            if "onedrive" in marker:
                return "OneDrive"
            if "cloudstorage" in marker:
                return "Cloud-Speicher (CloudStorage)"
            return "Google Drive"
    return ""


# Windows-Dateiattribute für „nur online verfügbar“
_FILE_ATTRIBUTE_OFFLINE = 0x1000
_FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x40000
_FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x400000
# macOS: SF_DATALESS kennzeichnet Dateien ohne lokalen Inhalt (iCloud/File Provider).
_SF_DATALESS = 0x40000000


def is_online_only(path: Path, st: os.stat_result) -> bool:
    if path.name.startswith(".") and path.name.endswith(".icloud"):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    if attrs & (_FILE_ATTRIBUTE_OFFLINE | _FILE_ATTRIBUTE_RECALL_ON_OPEN | _FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS):
        return True
    flags = getattr(st, "st_flags", 0)
    if sys.platform == "darwin" and flags & _SF_DATALESS:
        return True
    return False


def is_locked(path: Path, st: os.stat_result) -> bool:
    if not os.access(path, os.W_OK) or not os.access(path.parent, os.W_OK):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    if attrs & getattr(stat, "FILE_ATTRIBUTE_READONLY", 0x1):
        return True
    flags = getattr(st, "st_flags", 0)
    uchg = getattr(stat, "UF_IMMUTABLE", 0x2) | getattr(stat, "SF_IMMUTABLE", 0x20000)
    if sys.platform == "darwin" and flags & uchg:
        return True
    return False


# ------------------------------------------------------------------ Einsammeln

def iter_files(root: Path, include_subfolders: bool, skipped: list[Skipped],
               skip_app_dirs=True):
    """skip_app_dirs: True = alle App-Ordner im Wurzelordner auslassen, oder eine Menge von Ordnernamen."""
    root = root.resolve()
    skip_names = APP_OWNED_DIRS if skip_app_dirs is True else set(skip_app_dirs or ())
    for dirpath, dirnames, filenames in os.walk(root):
        dp = Path(dirpath)
        keep = []
        for d in sorted(dirnames):
            full = dp / d
            if d.startswith("."):
                continue
            if d.lower().endswith(".photoslibrary"):
                skipped.append(Skipped(full, "Fotos-Mediathek – wird nicht angefasst"))
                continue
            if dp == root and d in skip_names:
                continue  # bereits sortierte Ordner der App
            if full.is_symlink():
                continue
            keep.append(d)
        dirnames[:] = keep if include_subfolders else []
        for name in sorted(filenames):
            p = dp / name
            if name.startswith(".") and not name.endswith(".icloud"):
                continue
            if name.lower() in ("desktop.ini", "thumbs.db"):
                continue
            yield p


def group_units(paths: list[Path]) -> list[Unit]:
    by_stem: dict[tuple[Path, str], list[Path]] = {}
    for p in paths:
        by_stem.setdefault((p.parent, p.stem.lower()), []).append(p)

    units: list[Unit] = []
    for (_parent, _stem), files in sorted(by_stem.items(), key=lambda kv: str(kv[0])):
        by_ext: dict[str, list[Path]] = {}
        for f in files:
            by_ext.setdefault(f.suffix.lower(), []).append(f)
        used: set[Path] = set()

        def take(exts) -> list[Path]:
            out = []
            for e in exts:
                for f in by_ext.get(e, []):
                    if f not in used:
                        used.add(f)
                        out.append(f)
            return out

        images = take(PRIMARY_IMAGE_ORDER)
        raws = take(sorted(RAW_EXT))
        sidecars = take(sorted(SIDECAR_EXT))
        if images:
            primary = images[0]
            comps = list(raws)
            if primary.suffix.lower() in (".heic", ".heif", ".jpg", ".jpeg"):
                comps += take(sorted(LIVE_VIDEO_EXT))  # Live Photo
            comps += sidecars
            units.append(Unit(primary, comps))
            for extra in images[1:]:   # z. B. gleichnamiges PNG neben HEIC: eigene Einheit
                units.append(Unit(extra))
        elif raws:
            units.append(Unit(raws[0], raws[1:] + sidecars))
        else:
            videos = take(sorted(VIDEO_EXT))
            if videos:
                units.append(Unit(videos[0], sidecars))
                for extra in videos[1:]:
                    units.append(Unit(extra))
            else:
                for s in sidecars:      # Begleitdatei ohne Hauptdatei bleibt liegen
                    units.append(Unit(s))
        for f in files:
            if f not in used:
                units.append(Unit(f))
    return units


def scan(root: Path, include_subfolders: bool = True, skip_app_dirs=True) -> ScanResult:
    root = root.resolve()
    skipped: list[Skipped] = []
    if root.name.lower().endswith(".photoslibrary") or any(
            p.name.lower().endswith(".photoslibrary") for p in root.parents):
        return ScanResult([], [Skipped(root, "Fotos-Mediathek – wird nicht angefasst")])
    ok: list[Path] = []
    for p in iter_files(root, include_subfolders, skipped, skip_app_dirs):
        try:
            st = p.stat()
        except OSError as e:
            skipped.append(Skipped(p, f"nicht lesbar ({e.strerror})"))
            continue
        if is_online_only(p, st):
            skipped.append(Skipped(p, "nur online gespeichert – übersprungen"))
            continue
        if is_locked(p, st):
            skipped.append(Skipped(p, "schreibgeschützt oder gesperrt"))
            continue
        ok.append(p)
    return ScanResult(group_units(ok), skipped, detect_cloud_folder(root))


def is_known_media(path: Path) -> bool:
    e = path.suffix.lower()
    return e in IMAGE_EXT or e in VIDEO_EXT
