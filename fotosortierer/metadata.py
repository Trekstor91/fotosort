"""Metadaten lesen: bevorzugt per ExifTool, sonst eingebauter Fallback (Pillow, MP4-Atom).

ExifTool wird in dieser Reihenfolge gesucht:
1. neben der App mitgeliefert (``<App>/exiftool/…``),
2. Umgebungsvariable ``FOTOSORTIERER_EXIFTOOL``,
3. im ``PATH``.
Fehlt ExifTool, liest der Fallback EXIF aus JPG/HEIC/PNG/WebP über Pillow und das
Aufnahmedatum von MP4/MOV aus dem ``mvhd``-Atom. RAW-Dateien (RW2 …) haben ohne
ExifTool keine Metadaten.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

from .config import IMAGE_EXT, VIDEO_EXT


@dataclass
class Meta:
    make: str = ""
    model: str = ""
    date_original: Optional[datetime] = None   # EXIF DateTimeOriginal
    date_create: Optional[datetime] = None     # EXIF CreateDate / QuickTime CreationDate
    width: int = 0
    height: int = 0
    exposure: Optional[float] = None           # Sekunden
    iso: Optional[float] = None
    mime: str = ""

    @property
    def has_camera(self) -> bool:
        return bool(self.make.strip() or self.model.strip())

    @property
    def camera_key(self) -> str:
        """Schlüssel für Kalibrierprofile, z. B. „Apple iPhone 15 Pro“."""
        make = self.make.strip()
        model = self.model.strip()
        if make and model.lower().startswith(make.lower()):
            return model
        return f"{make} {model}".strip() or "Unbekannte Kamera"

    def to_dict(self) -> dict:
        return {
            "make": self.make, "model": self.model,
            "date_original": self.date_original.isoformat() if self.date_original else None,
            "date_create": self.date_create.isoformat() if self.date_create else None,
            "width": self.width, "height": self.height,
            "exposure": self.exposure, "iso": self.iso, "mime": self.mime,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Meta":
        m = cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})
        m.date_original = datetime.fromisoformat(d["date_original"]) if d.get("date_original") else None
        m.date_create = datetime.fromisoformat(d["date_create"]) if d.get("date_create") else None
        return m


# --------------------------------------------------------------------------- Datum

_EXIF_DATE = re.compile(
    r"^(\d{4})[:\-](\d{2})[:\-](\d{2})[ T](\d{2}):(\d{2}):(\d{2})(?:\.\d+)?\s*(Z|[+\-]\d{2}:?\d{2})?"
)


def parse_exif_date(value) -> Optional[datetime]:
    """Parst „2025:07:14 18:30:12(+02:00)“. Zeitzone wird verworfen (Ortszeit)."""
    if not value or not isinstance(value, str):
        return None
    m = _EXIF_DATE.match(value.strip())
    if not m:
        return None
    try:
        dt = datetime(*(int(x) for x in m.groups()[:6]))
    except ValueError:
        return None
    if dt.year < 1980 or dt.year > datetime.now().year + 1:
        return None
    return dt


_NAME_DATE = re.compile(
    r"(?<!\d)((?:19|20)\d{2})[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])"
    r"(?:[ _T\-]*(?:at |um |à )?([01]\d|2[0-3])[-_.:h]?([0-5]\d)[-_.:m]?([0-5]\d))?(?!\d)"
)


def date_from_filename(name: str) -> Optional[datetime]:
    """Datum aus Dateinamen wie IMG_20250714_183012.jpg oder „Screenshot 2025-07-14 …“."""
    for m in _NAME_DATE.finditer(name):
        y, mo, d, h, mi, s = m.groups()
        try:
            dt = datetime(int(y), int(mo), int(d), int(h or 0), int(mi or 0), int(s or 0))
        except ValueError:
            continue
        if 1980 <= dt.year <= datetime.now().year + 1:
            return dt
    return None


# ------------------------------------------------------------------------ ExifTool

def _bundle_dirs() -> list[Path]:
    """Orte, an denen ein mitgeliefertes ExifTool liegen kann.

    PyInstaller legt Daten je nach System verschieden ab: Windows/Linux unter ``_internal`` (= ``_MEIPASS``),
    in einer macOS-.app teils unter ``Contents/Frameworks`` (= ``_MEIPASS``), teils unter ``Contents/Resources``.
    """
    if not getattr(sys, "frozen", False):
        return [Path(__file__).resolve().parent.parent / "packaging"]
    exe_dir = Path(sys.executable).resolve().parent
    dirs = [Path(getattr(sys, "_MEIPASS", exe_dir)), exe_dir, exe_dir / "_internal",
            exe_dir.parent / "Resources", exe_dir.parent / "Frameworks"]
    out: list[Path] = []
    for d in dirs:
        if d not in out:
            out.append(d)
    return out


def exiftool_candidates() -> list[list[str]]:
    candidates: list[list[str]] = []
    env = os.environ.get("FOTOSORTIERER_EXIFTOOL")
    if env:
        candidates.append([env])
    for d in _bundle_dirs():
        base = d / "exiftool"
        if sys.platform == "win32":
            candidates += [[str(base / "exiftool.exe")], [str(base / "exiftool(-k).exe")]]
        else:
            perl = shutil.which("perl") or "/usr/bin/perl"
            candidates.append([perl, str(base / "exiftool")])
    which = shutil.which("exiftool")
    if which:
        candidates.append([which])
    return candidates


def _usable(cmd: list[str]) -> bool:
    exe = Path(cmd[-1])
    if not exe.is_file():
        return False
    if len(cmd) > 1:          # [perl, skript]
        return Path(cmd[0]).exists()
    return sys.platform == "win32" or os.access(exe, os.X_OK)


def find_exiftool() -> Optional[list[str]]:
    """Gibt den Aufruf für ExifTool als Liste zurück (z. B. [perl, exiftool]) oder None."""
    for cmd in exiftool_candidates():
        if _usable(cmd):
            return cmd
    return None


def diagnose() -> str:
    """Bericht für Fehlersuche: wo gesucht wurde und ob ExifTool startet."""
    lines = [f"frozen={getattr(sys, 'frozen', False)}", f"executable={sys.executable}",
             f"_MEIPASS={getattr(sys, '_MEIPASS', '-')}"]
    for cmd in exiftool_candidates():
        lines.append(f"Kandidat {' '.join(cmd)} -> {'ok' if _usable(cmd) else 'fehlt'}")
    cmd = find_exiftool()
    if cmd:
        try:
            kwargs = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
            out = subprocess.run(cmd + ["-ver"], capture_output=True, timeout=60, **kwargs)
            lines.append(f"ExifTool {out.stdout.decode(errors='replace').strip()} (Exit {out.returncode})")
            if out.returncode != 0:
                lines.append(out.stderr.decode(errors="replace").strip()[:500])
        except (OSError, subprocess.TimeoutExpired) as e:
            lines.append(f"ExifTool startet nicht: {e}")
    else:
        lines.append("ExifTool: nicht gefunden")
    return "\n".join(lines)


_EXIFTOOL_TAGS = [
    "-Make", "-Model", "-DateTimeOriginal", "-CreateDate", "-CreationDate",
    "-ImageWidth", "-ImageHeight", "-ExposureTime#", "-ISO#", "-MIMEType",
]


def _run_exiftool(cmd: list[str], files: list[Path]) -> dict[str, dict]:
    result: dict[str, dict] = {}
    with tempfile.NamedTemporaryFile("w", suffix=".args", delete=False, encoding="utf-8") as fh:
        for f in files:
            fh.write(str(f) + "\n")
        argfile = fh.name
    try:
        args = cmd + ["-json", "-charset", "filename=utf8", "-api", "QuickTimeUTC=1",
                      "-api", "LargeFileSupport=1", *_EXIFTOOL_TAGS, "-@", argfile]
        kwargs = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        proc = subprocess.run(args, capture_output=True, timeout=600, **kwargs)
        out = proc.stdout.decode("utf-8", errors="replace").strip()
        if out:
            for entry in json.loads(out):
                result[os.path.normcase(os.path.normpath(entry.get("SourceFile", "")))] = entry
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    finally:
        try:
            os.unlink(argfile)
        except OSError:
            pass
    return result


def _num(v) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _meta_from_exiftool(e: dict) -> Meta:
    m = Meta(
        make=str(e.get("Make", "") or ""),
        model=str(e.get("Model", "") or ""),
        date_original=parse_exif_date(e.get("DateTimeOriginal")),
        width=int(_num(e.get("ImageWidth")) or 0),
        height=int(_num(e.get("ImageHeight")) or 0),
        exposure=_num(e.get("ExposureTime")),
        iso=_num(e.get("ISO")),
        mime=str(e.get("MIMEType", "") or ""),
    )
    # Apple-Videos: Keys:CreationDate ist Ortszeit inkl. Zone; CreateDate wird über
    # QuickTimeUTC=1 von UTC in Ortszeit umgerechnet.
    m.date_create = parse_exif_date(e.get("CreationDate")) or parse_exif_date(e.get("CreateDate"))
    return m


# ------------------------------------------------------------------------ Fallback

_pillow_ready = False


def ensure_pillow_plugins() -> None:
    global _pillow_ready
    if _pillow_ready:
        return
    try:
        import pillow_heif  # type: ignore
        pillow_heif.register_heif_opener()
    except Exception:  # pragma: no cover - optional
        pass
    _pillow_ready = True


def _meta_pillow(path: Path) -> Meta:
    from PIL import Image
    ensure_pillow_plugins()
    m = Meta()
    try:
        with Image.open(path) as im:
            m.width, m.height = im.size
            m.mime = Image.MIME.get(im.format or "", "")
            exif = im.getexif()
            m.make = str(exif.get(0x010F, "") or "").strip("\x00 ")
            m.model = str(exif.get(0x0110, "") or "").strip("\x00 ")
            sub = exif.get_ifd(0x8769)
            m.date_original = parse_exif_date(sub.get(0x9003))
            m.date_create = parse_exif_date(sub.get(0x9004)) or parse_exif_date(exif.get(0x0132))
            m.exposure = _num(sub.get(0x829A))
            iso = sub.get(0x8827)
            if isinstance(iso, (tuple, list)):
                iso = iso[0] if iso else None
            m.iso = _num(iso)
    except Exception:
        pass
    return m


_EPOCH_1904 = datetime(1904, 1, 1, tzinfo=timezone.utc)


def mp4_creation_time(path: Path) -> Optional[datetime]:
    """Liest creation_time aus moov/mvhd (UTC) und rechnet in Ortszeit um."""
    try:
        with open(path, "rb") as fh:
            size = os.fstat(fh.fileno()).st_size

            def walk(start: int, end: int, want: list[bytes]) -> Optional[int]:
                pos = start
                while pos + 8 <= end:
                    fh.seek(pos)
                    hdr = fh.read(8)
                    if len(hdr) < 8:
                        return None
                    sz, typ = struct.unpack(">I4s", hdr)
                    hlen = 8
                    if sz == 1:
                        sz = struct.unpack(">Q", fh.read(8))[0]
                        hlen = 16
                    elif sz == 0:
                        sz = end - pos
                    if sz < hlen:
                        return None
                    if typ == want[0]:
                        if len(want) == 1:
                            return pos + hlen
                        return walk(pos + hlen, pos + sz, want[1:])
                    pos += sz
                return None

            off = walk(0, size, [b"moov", b"mvhd"])
            if off is None:
                return None
            fh.seek(off)
            version = fh.read(1)[0]
            fh.read(3)
            secs = struct.unpack(">Q", fh.read(8))[0] if version == 1 else struct.unpack(">I", fh.read(4))[0]
            if secs <= 0:
                return None
            dt = datetime.fromtimestamp(_EPOCH_1904.timestamp() + secs).replace(microsecond=0)
            if dt.year < 1980:
                return None
            return dt
    except (OSError, struct.error, IndexError, OverflowError, ValueError):
        return None


def _meta_fallback(path: Path) -> Meta:
    ext = path.suffix.lower()
    if ext in VIDEO_EXT:
        m = Meta(mime="video/" + ext.lstrip("."))
        if ext in {".mp4", ".mov", ".m4v", ".3gp"}:
            m.date_create = mp4_creation_time(path)
        return m
    if ext in IMAGE_EXT:
        return _meta_pillow(path)
    return Meta()


# ------------------------------------------------------------------------ Öffentlich

class MetadataReader:
    def __init__(self, use_exiftool: bool = True):
        self.exiftool = find_exiftool() if use_exiftool else None

    @property
    def backend(self) -> str:
        return "ExifTool" if self.exiftool else "eingebaut (Pillow)"

    def read_many(self, paths: Iterable[Path], chunk: int = 400, progress=None) -> dict[Path, Meta]:
        paths = list(paths)
        out: dict[Path, Meta] = {}
        if self.exiftool:
            for i in range(0, len(paths), chunk):
                part = paths[i:i + chunk]
                found = _run_exiftool(self.exiftool, part)
                for p in part:
                    e = found.get(os.path.normcase(os.path.normpath(str(p))))
                    if e is None:
                        out[p] = _meta_fallback(p)
                    else:
                        m = _meta_from_exiftool(e)
                        if m.date_create is None and p.suffix.lower() in VIDEO_EXT:
                            m.date_create = mp4_creation_time(p)
                        out[p] = m
                if progress:
                    progress(min(i + chunk, len(paths)), len(paths))
        else:
            for i, p in enumerate(paths, 1):
                out[p] = _meta_fallback(p)
                if progress and (i % 50 == 0 or i == len(paths)):
                    progress(i, len(paths))
        return out

    def extract_raw_preview(self, path: Path) -> Optional[bytes]:
        """Eingebettete JPG-Vorschau einer RAW-Datei (ExifTool), sonst rawpy, sonst None."""
        if self.exiftool:
            for tag in ("-JpgFromRaw", "-PreviewImage"):
                try:
                    kwargs = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
                    proc = subprocess.run(self.exiftool + ["-b", tag, str(path)],
                                          capture_output=True, timeout=60, **kwargs)
                    if proc.stdout[:2] == b"\xff\xd8":
                        return proc.stdout
                except (OSError, subprocess.TimeoutExpired):
                    pass
        return raw_preview_rawpy(path)


def raw_preview_rawpy(path: Path) -> Optional[bytes]:
    try:
        import rawpy  # type: ignore
    except ImportError:
        return None
    try:
        with rawpy.imread(str(path)) as raw:
            thumb = raw.extract_thumb()
            if thumb.format == rawpy.ThumbFormat.JPEG:
                return bytes(thumb.data)
    except Exception:
        return None
    return None
