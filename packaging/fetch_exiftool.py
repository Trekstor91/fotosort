"""Lädt ExifTool von exiftool.org nach packaging/exiftool/ (für das gepackte Programm).

Windows: das Windows-Paket (ZIP mit „exiftool(-k).exe“ + „exiftool_files“), umbenannt zu exiftool.exe.
macOS/Linux: die Perl-Distribution „Image-ExifTool-<ver>.tar.gz“ (Skript + lib/), läuft mit dem System-Perl.

Die Dateinamen werden aus den Download-Links der Startseite https://exiftool.org/ gelesen, nicht geraten.
Der Zielordner wird erst nach erfolgreichem Download angelegt – schlägt etwas fehl, bleibt kein halber
Ordner zurück, und die App nutzt ihren eingebauten Metadaten-Leser.
"""
from __future__ import annotations

import io
import re
import shutil
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

BASE = "https://exiftool.org/"
DEST = Path(__file__).resolve().parent / "exiftool"


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "fotosortierer-build"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return r.read()


def find_link(html: str, pattern: str) -> str:
    links = re.findall(r'href="([^"]*?' + pattern + r')"', html)
    if not links:
        raise RuntimeError(f"Kein Download-Link für {pattern} auf {BASE} gefunden")
    link = links[0]
    return link if link.startswith("http") else BASE + link.lstrip("/")


def main() -> int:
    html = fetch(BASE).decode("utf-8", errors="replace")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        if sys.platform == "win32":
            url = find_link(html, r"exiftool-[\d.]+_64\.zip")
            print("Lade", url)
            with zipfile.ZipFile(io.BytesIO(fetch(url))) as z:
                z.extractall(tmp)
            exe = next(tmp.rglob("exiftool(-k).exe"))
            root = exe.parent
            stage = tmp / "_stage"
            stage.mkdir()
            for item in root.iterdir():
                if item == stage:
                    continue
                target = stage / ("exiftool.exe" if item.name.lower() == "exiftool(-k).exe" else item.name)
                shutil.move(str(item), target)
        else:
            url = find_link(html, r"Image-ExifTool-[\d.]+\.tar\.gz")
            print("Lade", url)
            with tarfile.open(fileobj=io.BytesIO(fetch(url))) as t:
                if hasattr(tarfile, "data_filter"):
                    t.extractall(tmp, filter="data")
                else:
                    t.extractall(tmp)
            script = next(p for p in tmp.rglob("exiftool") if p.is_file() and (p.parent / "lib").is_dir())
            stage = tmp / "_stage"
            stage.mkdir()
            shutil.move(str(script), stage / "exiftool")
            shutil.move(str(script.parent / "lib"), stage / "lib")
            (stage / "exiftool").chmod(0o755)
        shutil.rmtree(DEST, ignore_errors=True)
        shutil.move(str(stage), DEST)
    print("ExifTool liegt in", DEST)
    return 0


if __name__ == "__main__":
    sys.exit(main())
