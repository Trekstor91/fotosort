#!/usr/bin/env bash
# Baut FotoSortierer.app und FotoSortierer.dmg auf einem Mac.
# Voraussetzung: Python 3.12 (python.org oder Homebrew). Gebaut wird für die Architektur des Macs
# (Apple Silicon oder Intel).
# Signieren (optional): FOTOSORT_SIGN_ID auf den Namen oder SHA-1-Fingerabdruck des Zertifikats im
# Schlüsselbund setzen, z. B. FOTOSORT_SIGN_ID="FotoSortierer (Eigengebrauch)". Sonst unsigniert.
set -euo pipefail
cd "$(dirname "$0")/../.."
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python packaging/fetch_exiftool.py || echo "WARNUNG: ExifTool nicht geladen – App nutzt eingebauten Leser."
.venv/bin/pyinstaller packaging/FotoSortierer.spec --noconfirm
if [ -n "${FOTOSORT_SIGN_ID:-}" ]; then
  codesign --force --deep --timestamp=none --sign "$FOTOSORT_SIGN_ID" dist/FotoSortierer.app
  codesign --verify --deep --strict dist/FotoSortierer.app
fi
STAGE=$(mktemp -d)
cp -R dist/FotoSortierer.app "$STAGE/"
ln -s /Applications "$STAGE/Programme"
rm -f dist/FotoSortierer.dmg
hdiutil create -volname "FotoSortierer" -srcfolder "$STAGE" -ov -format UDZO dist/FotoSortierer.dmg
rm -rf "$STAGE"
if [ -n "${FOTOSORT_SIGN_ID:-}" ]; then
  codesign --force --timestamp=none --sign "$FOTOSORT_SIGN_ID" dist/FotoSortierer.dmg
fi
echo "Fertig: dist/FotoSortierer.dmg"
if [ -z "${FOTOSORT_SIGN_ID:-}" ]; then
  echo "Hinweis: Die App ist nicht signiert. Beim ersten Start ggf. in Systemeinstellungen →"
  echo "Datenschutz & Sicherheit → „Dennoch öffnen“ freigeben (nur nötig, wenn die App heruntergeladen wurde)."
fi
