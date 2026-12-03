"""Lädt ExifTool von exiftool.org nach packaging/exiftool/ (für das gepackte Programm).

Windows: Paket „exiftool-<ver>_64.zip“ (enthält exiftool(-k).exe + exiftool_files/), umbenannt zu exiftool.exe.
macOS:   Perl-Distribution „Image-ExifTool-<ver>.tar.gz“ (Skript + lib/). Läuft mit dem Perl des Systems.

Hinweis: Die Dateinamen auf exiftool.org entsprechen dem Stand bei Erstellung dieses Skripts und sind
nicht dauerhaft garantiert. Schlägt der Download fehl, läuft die App trotzdem – dann mit dem eingebauten
Metadaten-Leser (ohne RAW-Metadaten).
"""
from __future__ import annotations

import io
import shutil
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

BASE = "https://exiftool.org/"
DEST = Path(__file__).resolve().parent / "exiftool"


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "fotosortierer-build"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def main() -> int:
    ver = fetch(BASE + "ver.txt").decode().strip()
    print("ExifTool-Version:", ver)
    shutil.rmtree(DEST, ignore_errors=True)
    DEST.mkdir(parents=True)
    if sys.platform == "win32":
        data = fetch(f"{BASE}exiftool-{ver}_64.zip")
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            z.extractall(DEST / "_tmp")
        inner = next((DEST / "_tmp").iterdir())
        for item in inner.iterdir():
            target = DEST / ("exiftool.exe" if item.name.lower().startswith("exiftool(") else item.name)
            shutil.move(str(item), target)
        shutil.rmtree(DEST / "_tmp")
    else:
        data = fetch(f"{BASE}Image-ExifTool-{ver}.tar.gz")
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            t.extractall(DEST / "_tmp")
        inner = next((DEST / "_tmp").iterdir())
        shutil.move(str(inner / "exiftool"), DEST / "exiftool")
        shutil.move(str(inner / "lib"), DEST / "lib")
        shutil.rmtree(DEST / "_tmp")
        (DEST / "exiftool").chmod(0o755)
    print("ExifTool liegt in", DEST)
    return 0


if __name__ == "__main__":
    sys.exit(main())
