"""Phase 3 – Belichtung und Schärfe messen, pHash für Phase 4 berechnen.

Alle Prüfungen laufen auf einer verkleinerten Graustufen-Kopie (lange Kante 1024 px).
"""
from __future__ import annotations

import hashlib
import io
from pathlib import Path
from typing import Optional

import numpy as np

from .config import RAW_EXT, Thresholds
from .metadata import Meta, ensure_pillow_plugins

ANALYSIS_EDGE = 1024
TILES = 4

REASON_LABEL = {"dark": "zu dunkel", "bright": "zu hell", "blur": "unscharf", "similar": "ähnlich",
                "duplicate": "Duplikat", "manual": "von Hand aussortiert"}


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            b = fh.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def load_image(path: Path, exiftool_cmd: Optional[list[str]] = None, edge: int = ANALYSIS_EDGE):
    """Lädt ein Bild verkleinert als PIL-Image (RGB). RAW: eingebettete Vorschau."""
    from PIL import Image, ImageOps
    ensure_pillow_plugins()
    if path.suffix.lower() in RAW_EXT:
        from .metadata import MetadataReader, raw_preview_rawpy
        data = None
        if exiftool_cmd:
            r = MetadataReader(use_exiftool=False)
            r.exiftool = exiftool_cmd
            data = r.extract_raw_preview(path)
        else:
            data = raw_preview_rawpy(path)
        if not data:
            return None
        im = Image.open(io.BytesIO(data))
    else:
        im = Image.open(path)
    try:
        im.draft("RGB", (edge, edge))  # beschleunigt JPEG-Dekodierung
    except Exception:
        pass
    im = ImageOps.exif_transpose(im)
    im = im.convert("RGB")
    im.thumbnail((edge, edge))
    return im


def measure(gray: np.ndarray) -> dict:
    """Helligkeit, Anteil dunkler/ausgefressener Pixel, Schärfe der schärfsten Kachel."""
    g = gray.astype(np.uint8)
    mean = float(g.mean())
    dark = float((g < 30).mean())
    clip = float((g >= 250).mean())
    try:
        import cv2
        lap = cv2.Laplacian(g, cv2.CV_64F)
    except ImportError:  # pragma: no cover - Fallback ohne OpenCV
        f = g.astype(np.float64)
        lap = np.zeros_like(f)
        lap[1:-1, 1:-1] = f[:-2, 1:-1] + f[2:, 1:-1] + f[1:-1, :-2] + f[1:-1, 2:] - 4 * f[1:-1, 1:-1]
    h, w = g.shape
    tiles = []
    for ty in range(TILES):
        for tx in range(TILES):
            t = lap[ty * h // TILES:(ty + 1) * h // TILES, tx * w // TILES:(tx + 1) * w // TILES]
            if t.size:
                tiles.append(float(t.var()))
    sharp = max(tiles) if tiles else 0.0
    return {"mean": round(mean, 2), "dark": round(dark, 4), "clip": round(clip, 4), "sharp": round(sharp, 2)}


def analyze_image(path: Path, exiftool_cmd: Optional[list[str]] = None) -> Optional[dict]:
    """Qualitätswerte + pHash + Auflösung des Originals."""
    import imagehash
    im = load_image(path, exiftool_cmd)
    if im is None:
        return None
    gray = np.asarray(im.convert("L"))
    m = measure(gray)
    m["phash"] = str(imagehash.phash(im, hash_size=8))
    return m


def analyze_worker(args: tuple) -> tuple:
    """Für den Prozess-Pool: (key, Pfade, need_sha, need_img, exiftool_cmd)."""
    key, primary, files, need_sha, need_img, exiftool_cmd = args
    shas: dict[str, str] = {}
    metrics = None
    err = ""
    try:
        if need_sha:
            for f in files:
                shas[f] = sha256_file(Path(f))
        if need_img:
            metrics = analyze_image(Path(primary), exiftool_cmd)
    except Exception as e:  # Datei defekt o. ä. – Einheit wird nicht bewertet
        err = f"{type(e).__name__}: {e}"
    return key, shas, metrics, err


def is_night_shot(meta: Meta) -> bool:
    """EXIF deutet auf Nachtaufnahme: lange Belichtung oder hohe ISO."""
    return (meta.exposure is not None and meta.exposure >= 0.25) or (meta.iso is not None and meta.iso >= 1600)


def verdict(metrics: Optional[dict], th: Thresholds) -> Optional[str]:
    """Grund für „auffällig“ (dark/bright/blur) oder None. Reihenfolge: dunkel, hell, unscharf."""
    if not metrics:
        return None
    if metrics["mean"] < th.dark_mean and metrics["dark"] > th.dark_frac:
        return "dark"
    if metrics["clip"] > th.bright_clip or metrics["mean"] > th.bright_mean:
        return "bright"
    if metrics["sharp"] < th.blur_sharp:
        return "blur"
    return None


def judge(metrics: Optional[dict], th: Thresholds, meta: Meta) -> tuple[Optional[str], bool]:
    """(Grund, nur_markieren). Nachtaufnahmen werden bei dunkel/unscharf nur markiert."""
    reason = verdict(metrics, th)
    if reason in ("dark", "blur") and is_night_shot(meta):
        return reason, True
    return reason, False


def exposure_balance(metrics: dict) -> float:
    """Kleiner = ausgewogener (für die Bestwahl bei ähnlichen Bildern)."""
    return abs(metrics.get("mean", 128) - 128) + 255 * (metrics.get("clip", 0) + metrics.get("dark", 0))
