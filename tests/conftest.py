"""Testdaten: synthetische Fotos mit EXIF, Screenshot, Video, Live Photo, RAW-Paar."""
from __future__ import annotations

import struct
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
from PIL import Image


def make_exif(make="Apple", model="iPhone 15", dt: datetime | None = None, exposure=None, iso=None):
    ex = Image.Exif()
    if make:
        ex[0x010F] = make
    if model:
        ex[0x0110] = model
    sub = ex.get_ifd(0x8769)
    if dt:
        sub[0x9003] = dt.strftime("%Y:%m:%d %H:%M:%S")
    if exposure is not None:
        sub[0x829A] = exposure
    if iso is not None:
        sub[0x8827] = iso
    return ex


def textured(seed=0, size=(800, 600), brightness=128, blur=False):
    rng = np.random.default_rng(seed)
    w, h = size
    yy, xx = np.mgrid[0:h, 0:w]
    base = (np.sin(xx / 17.0 + seed) + np.cos(yy / 23.0 - seed)) * 40
    img = base + rng.normal(0, 25, (h, w)) + brightness
    # harte Kanten (Rechtecke)
    for _ in range(12):
        x0, y0 = rng.integers(0, w - 80), rng.integers(0, h - 80)
        img[y0:y0 + 60, x0:x0 + 60] += rng.choice([-80, 80])
    img = np.clip(img, 0, 255).astype(np.uint8)
    im = Image.fromarray(np.stack([img] * 3, axis=-1))
    if blur:
        from PIL import ImageFilter
        im = im.filter(ImageFilter.GaussianBlur(12))
    return im


def save_jpg(path: Path, im: Image.Image, **exif_kw):
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, "JPEG", quality=92, exif=make_exif(**exif_kw).tobytes() if exif_kw is not None else None)


def make_mp4(path: Path, created: datetime):
    """Minimale MP4-Datei mit moov/mvhd (UTC-Zeitstempel seit 1904)."""
    from datetime import timezone
    secs = int(created.replace(tzinfo=timezone.utc).timestamp()
               - datetime(1904, 1, 1, tzinfo=timezone.utc).timestamp())
    mvhd_body = b"\x00\x00\x00\x00" + struct.pack(">II", secs, secs) + b"\x00" * 88
    mvhd = struct.pack(">I4s", 8 + len(mvhd_body), b"mvhd") + mvhd_body
    moov = struct.pack(">I4s", 8 + len(mvhd), b"moov") + mvhd
    ftyp = struct.pack(">I4s", 16, b"ftyp") + b"isom\x00\x00\x02\x00"
    path.write_bytes(ftyp + moov)


@pytest.fixture
def sample_dir(tmp_path: Path) -> Path:
    d = tmp_path / "Meine Fotos"
    d.mkdir()
    jul = datetime(2025, 7, 14, 18, 30, 12)
    save_jpg(d / "IMG_0001.JPG", textured(1), dt=jul)
    # fast identisch (ähnlich)
    im2 = textured(1)
    im2 = im2.point(lambda v: min(255, v + 3))
    save_jpg(d / "IMG_0002.JPG", im2, dt=jul.replace(second=14))
    save_jpg(d / "IMG_0003.JPG", textured(2, brightness=8), dt=datetime(2025, 6, 2, 12))       # dunkel
    save_jpg(d / "IMG_0004.JPG", textured(3, brightness=250), dt=datetime(2025, 6, 3, 12))     # hell
    save_jpg(d / "IMG_0005.JPG", textured(4, blur=True), dt=datetime(2025, 6, 4, 12))          # unscharf
    # Nachtaufnahme: dunkel, aber lange Belichtung → nur markieren
    save_jpg(d / "IMG_0006.JPG", textured(5, brightness=8), dt=datetime(2025, 6, 5, 23), exposure=2.0, iso=3200)
    # Screenshot (PNG ohne Kameradaten)
    sub = d / "Unterordner"
    sub.mkdir()
    textured(6, size=(1170, 2532)).save(sub / "IMG_0100.PNG")
    textured(7, size=(400, 300)).save(d / "Screenshot 2025-07-20 at 10.00.00.png")
    # Video
    make_mp4(d / "VID_20250801_120000.mp4", datetime(2025, 8, 1, 10, 0, 0))
    # Live Photo (JPG statt HEIC) + MOV + AAE
    save_jpg(d / "IMG_0200.JPG", textured(8), dt=datetime(2025, 7, 1, 9))
    make_mp4(d / "IMG_0200.MOV", datetime(2025, 7, 1, 7))
    (d / "IMG_0200.AAE").write_text("<plist/>")
    # Panasonic JPG + RW2
    save_jpg(d / "P1000123.JPG", textured(9), make="Panasonic", model="DC-S5M2", dt=datetime(2024, 12, 24, 17))
    (d / "P1000123.RW2").write_bytes(b"IIU\x00fake-raw")
    # Duplikat-Situation: gleicher Name, gleicher Inhalt wie IMG_0001 in Unterordner
    (sub / "IMG_0001.JPG").write_bytes((d / "IMG_0001.JPG").read_bytes())
    # gleicher Name, anderer Inhalt
    sub2 = d / "Anderer"
    sub2.mkdir()
    save_jpg(sub2 / "IMG_0001.JPG", textured(11), dt=datetime(2025, 7, 15, 8))
    # Unbekannt
    (d / "notizen.txt").write_text("hallo")
    # JPG ohne Kameradaten und ohne Datum → Unbekannt
    textured(12, size=(500, 500)).save(d / "bild_ohne_alles.jpg")
    return d
