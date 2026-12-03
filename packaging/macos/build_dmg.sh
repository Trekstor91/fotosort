#!/usr/bin/env bash
# Baut FotoSortierer.app und FotoSortierer.dmg auf einem Mac.
# Voraussetzung: Python 3.12 (python.org oder Homebrew). Gebaut wird für die Architektur des Macs
# (Apple Silicon oder Intel).
set -euo pipefail
cd "$(dirname "$0")/../.."
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python packaging/fetch_exiftool.py || echo "WARNUNG: ExifTool nicht geladen – App nutzt eingebauten Leser."
.venv/bin/pyinstaller packaging/FotoSortierer.spec --noconfirm
STAGE=$(mktemp -d)
cp -R dist/FotoSortierer.app "$STAGE/"
ln -s /Applications "$STAGE/Programme"
rm -f dist/FotoSortierer.dmg
hdiutil create -volname "FotoSortierer" -srcfolder "$STAGE" -ov -format UDZO dist/FotoSortierer.dmg
rm -rf "$STAGE"
echo "Fertig: dist/FotoSortierer.dmg"
echo "Hinweis: Die App ist nicht signiert. Beim ersten Start ggf. in Systemeinstellungen →"
echo "Datenschutz & Sicherheit → „Dennoch öffnen“ freigeben (nur nötig, wenn die App heruntergeladen wurde)."
