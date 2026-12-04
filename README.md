# FotoSortierer

Desktop-App für Windows und macOS, die einen gewählten Ordner in vier Phasen aufräumt – lokal, ohne Cloud,
Konto oder Internetverbindung. Umsetzung des Konzepts „FotoSortierer für Windows & macOS“ (Stand 2. Dezember 2026).

1. **Klassifizieren** – Foto, Video, Screenshot oder Unbekannt (Unbekanntes bleibt liegen)
2. **Nach Monat ablegen** – `Fotos/2025/07 Juli`, `Videos/2025/07 Juli`, `Screenshots/`
3. **Qualität prüfen** – zu dunkel, zu hell, unscharf → `_Aussortiert` (mit Prüfansicht und „Zurückholen“)
4. **Ähnliche Bilder** – Gruppen vorlegen, du wählst, was bleibt; der Rest → `_Aussortiert`

Grundprinzipien: **Nichts wird gelöscht** (auch nicht in den Papierkorb), **erst Vorschau, dann Ausführung**,
**alles rückgängig machbar** (Protokoll in SQLite), **der Mensch entscheidet bei Ähnlichkeit**.

## Ordnerstruktur nach dem Lauf

```
Meine Fotos/
├── Fotos/2025/06 Juni/ …
├── Videos/2025/07 Juli/ …
├── Screenshots/              (alle in einem Ordner)
├── Ohne Datum/               (nur wenn die Option aktiv ist)
├── _Aussortiert/             (dunkel, hell, unscharf, ähnlich, Duplikate, beim Sichten aussortiert – ohne Unterordner)
└── .fotosortierer/           (Protokoll journal.db, Cache cache.db, Kalibrierprofile profiles.json)
```

## Starten (aus dem Quellcode)

```bash
python3 -m venv .venv
. .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m fotosortierer           # Oberfläche
```

Kommandozeile (Schritt 1 des Umsetzungsplans, „Kern ohne Oberfläche“):

```bash
python -m fotosortierer analyse   "PFAD" [--csv liste.csv]   # Trockenlauf, verschiebt nichts
python -m fotosortierer sortieren "PFAD"                     # Phase 1–3 nach Rückfrage
python -m fotosortierer aehnliche "PFAD"                     # Gruppen ähnlicher Fotos auflisten
python -m fotosortierer laeufe    "PFAD"
python -m fotosortierer rueckgaengig "PFAD" [--lauf N]
```

Optionen: `--ohne-sortieren`, `--ohne-qualitaet`, `--keine-unterordner`, `--ohne-datum-ordner`,
`--empfindlichkeit streng|normal|locker`, `--ohne-exiftool`.

## Oberfläche

Gestaltet nach dem Skill `windows-design` (installiert unter `.claude/skills/windows-design/`, Herkunft und
Lizenz in `SOURCE.md`). Gewählt wurde PySide6 mit übertragenen Fluent-Regeln, damit Windows und macOS eine
Codebasis behalten; Entscheidungen, Layout-Skizze und Zustände stehen in `docs/ui-brief.md`.

- Navigationsleiste links (Ordner · Vorschau · Qualitätsprüfung · Ähnliche Bilder · Fotos sichten · Bericht,
  unten Einstellungen),
  Schritte werden freigeschaltet, sobald sie erreichbar sind.
- Einstellungskarten mit Ein/Aus-Schaltern, InfoBars für Hinweise, Ledger-Zeilen für Zahlen,
  Bildraster mit Prüfleiste für Qualitätsprüfung und ähnliche Bilder.
- **Ähnliche Bilder** auch einzeln: „Nur ähnliche Bilder suchen“ auf der Startseite findet fast gleiche Fotos
  (gleicher Aufnahmetag) direkt im gewählten Ordner – ohne Sortieren und Qualitätsprüfung. Pro Gruppe ist das
  schärfste Bild vorausgewählt; Haken = behalten, der Rest geht nach `_Aussortiert` (nichts wird gelöscht).
  Ähnlichkeit wählbar („fast identisch“ / „sehr ähnlich“ / „ähnlich“, pHash-Abstand 4 / 8 / 12), auch während
  der Auswahl. Schnellwahl „Alle behalten“ / „Nur Vorschlag“, Vergleichsansicht mit ← → durch die Gruppe,
  Tasten 1–9 für die Haken.
- **Fotos sichten** (von Hand): „Fotos sichten“ auf der Startseite zeigt jedes Bild (Fotos, Screenshots und auch unbekannte Bilder, z. B. ohne Kameradaten oder Datum; keine Videos)
  im gewählten Ordner einzeln und groß, nach Aufnahmedatum sortiert (Bilder ohne Datum am Ende) – ohne Sortieren und Qualitätsprüfung.
  Tasten: **1** oder **→** = *Behalten* (bleibt, wo es ist), **2** oder **Entf** = *Aussortieren* (sofort nach
  `_Aussortiert`), **Rücktaste** oder **←** = voriges Foto (Entscheidung lässt sich dort ändern, Aussortiertes wird
  zurückgeholt), **Z** = Großansicht, **Enter** nach dem letzten Foto = Bericht. Das nächste Foto erscheint sofort
  (die folgenden werden vorgeladen). Gesichtete Fotos werden beim nächsten Mal übersprungen; sind alle gesichtet,
  fragt die App, ob von vorn begonnen werden soll. Alles steht im Protokoll und ist rückgängig machbar.
- Segoe UI Variable und Segoe Fluent Icons unter Windows; auf dem Mac Systemschrift und eigene Strichsymbole.
- Hell/dunkel folgt dem System, Akzentfarbe vom System, im Windows-Kontrastmodus Systemfarben.
  Erzwingen zum Testen: Umgebungsvariable `FOTOSORTIERER_THEME=dark` bzw. `light`.
- Einfarbiger, deckender Fensterhintergrund (Mica-Ersatzfarben). Echtes Mica unter Windows 11 nur experimentell mit
  `FOTOSORTIERER_MICA=1` – das durchsichtige Fenster führte dazu, dass sich Seiten beim Wechseln überlagerten.

## Installer bauen

| | Windows | macOS |
|---|---|---|
| Skript | `packaging\windows\build.ps1` | `packaging/macos/build_dmg.sh` |
| Ergebnis | `dist\FotoSortierer-Setup.exe` (Inno Setup, Startmenü, Deinstallation) | `dist/FotoSortierer.dmg` mit `FotoSortierer.app` |
| Voraussetzung | Python 3.12, Inno Setup 6 | Python 3.12 |

Der GitHub-Actions-Workflow `.github/workflows/build.yml` baut beide Pakete bei jedem Pull Request und jedem
Push auf `main` (die Pakete liegen dann unter „Artifacts“ des Laufs).

**Releases laufen automatisch:** Nach einem erfolgreichen Build auf `main` legt der Workflow das Release
`v<APP_VERSION>` an (Version aus `fotosortierer/config.py`) und hängt `FotoSortierer-Setup.exe` und
`FotoSortierer.dmg` an. Gibt es das Release zu dieser Version schon, passiert nichts. Für eine neue Version
`APP_VERSION` in `fotosortierer/config.py` **und** `version` in `pyproject.toml` erhöhen – der Test-Job prüft,
dass beide übereinstimmen.
Releases werden nur signiert veröffentlicht (siehe „Signatur“); fehlen die Secrets, schlägt der Release-Schritt fehl.

## Signatur (selbstsigniertes Zertifikat, Eigengebrauch)

Windows-Programm, Installer und Deinstallationsprogramm (Authenticode, SHA-256, mit Zeitstempel) sowie die
macOS-App und das DMG (`codesign`) werden mit dem Zertifikat **„FotoSortierer (Eigengebrauch)“** signiert
(RSA 3072, gültig bis 1. Dezember 2036, SHA-1-Fingerabdruck `57A36B4EF39649DF51EF7B2439AB965A9BDABBA5`).
Der öffentliche Teil liegt unter `packaging/signing/FotoSortierer.cer` und hängt an jedem Release.
Das Zertifikat ist auf Codesignierung beschränkt und kein CA-Zertifikat (kann keine weiteren Zertifikate ausstellen).

**GitHub-Secrets** (Repository → Settings → Secrets and variables → Actions):

| Secret | Inhalt |
|---|---|
| `FOTOSORT_SIGN_PFX` | PFX-Datei (privater Schlüssel + Zertifikat) als Base64-Text |
| `FOTOSORT_SIGN_PASSWORD` | Passwort der PFX-Datei |

Fehlen sie, baut der Workflow unsigniert (Warnung) und legt kein Release an. Passt das Secret nicht zu
`FotoSortierer.cer`, bricht der Windows-Build ab.

**Zertifikat einspielen – Windows** (PowerShell als Administrator, im Ordner mit `FotoSortierer.cer`):

```powershell
Import-Certificate -FilePath .\FotoSortierer.cer -CertStoreLocation Cert:\LocalMachine\Root
Import-Certificate -FilePath .\FotoSortierer.cer -CertStoreLocation Cert:\LocalMachine\TrustedPublisher
```

Prüfen: `Get-AuthenticodeSignature .\FotoSortierer-Setup.exe` → Status `Valid`.

**Zertifikat einspielen – macOS** (Terminal, im Ordner mit `FotoSortierer.cer`):

```bash
sudo security add-trusted-cert -d -r trustRoot -p codeSign -k /Library/Keychains/System.keychain FotoSortierer.cer
```

Prüfen: `codesign --verify --deep --strict --verbose=2 /Applications/FotoSortierer.app`.

Hinweise: Windows SmartScreen und macOS Gatekeeper bewerten selbstsignierte Pakete anders als gekaufte bzw.
Apple-Developer-ID-Zertifikate; eine einmalige Rückfrage beim ersten Start kann weiterhin kommen
(„Trotzdem ausführen“ bzw. *Systemeinstellungen → Datenschutz & Sicherheit*).
Der private Schlüssel gehört nur in die GitHub-Secrets (und ggf. eine sichere Ablage) – nie ins Repository.

`packaging/fetch_exiftool.py` lädt ExifTool in das Paket. Fehlt ExifTool, arbeitet die App mit einem eingebauten
Leser (Pillow für JPG/HEIC/PNG/WebP, MP4/MOV-Zeitstempel aus dem `mvhd`-Atom) – RAW-Dateien ohne JPG haben dann
keine Metadaten.

## Wie es funktioniert

| Baustein | Datei |
|---|---|
| Einsammeln, Live Photos / RAW+JPG / .aae / .xmp bündeln, Cloud- und Sperr-Erkennung | `fotosortierer/scanner.py` |
| Metadaten (ExifTool, Fallback) und Datum aus Dateinamen | `fotosortierer/metadata.py` |
| Art erkennen, Aufnahmedatum (EXIF → CreateDate → Dateiname → Änderungsdatum), Zielordner | `fotosortierer/classify.py` |
| Helligkeit, Schärfe (Laplace-Varianz je Kachel 4×4, schärfste zählt), pHash | `fotosortierer/quality.py` |
| Kalibrierung je Kamera (≈40 Fotos einordnen, Rastersuche) | `fotosortierer/calibration.py` |
| Ähnliche Bilder (pHash-Abstand ≤ 8, nur gleicher Tag, Bestwahl) | `fotosortierer/similarity.py` |
| Sicheres Verschieben, Namenskonflikte (SHA-256), Rückgängig | `fotosortierer/fileops.py` |
| Protokoll und Analyse-Cache (SQLite) | `fotosortierer/store.py` |
| Ablaufsteuerung (Analyse → Plan → Ausführung → Prüfung → Ähnliche; Fotos sichten) | `fotosortierer/pipeline.py` |
| Oberfläche (PySide6) | `fotosortierer/gui/` |

Startwerte der Grenzwerte (laut Konzept **keine gesicherten Werte** – per Kalibrierung anpassen):
dunkel = Mittelwert < 40 **und** > 50 % Pixel < 30 · hell = > 25 % Pixel ≥ 250 **oder** Mittelwert > 215 ·
unscharf = schärfste Kachel < 100. Nachtaufnahmen (Belichtung ≥ 1/4 s oder ISO ≥ 1600) werden bei
„dunkel“/„unscharf“ nur markiert, nicht verschoben.

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

## Bekannte Grenzen / ungeprüft

- **iCloud für Windows:** Ob Verschieben im Ordner „iCloud Fotos“ auf die iCloud-Mediathek durchschlägt, ist
  nicht geprüft (Vermutung aus dem Konzept). Die App warnt bei Cloud-Ordnern; empfohlen ist eine Kopie außerhalb.
- **Nur-online-Dateien** werden über Windows-Dateiattribute bzw. das macOS-Flag `SF_DATALESS` und
  `.icloud`-Platzhalter erkannt; auf echten Rechnern noch nicht getestet.
- **ExifTool auf macOS** braucht Perl; ob künftige macOS-Versionen Perl weiter mitliefern, ist offen.
- Bildschirmauflösungen für die Screenshot-Erkennung sind eine Auswahl gängiger Werte.
- Oberfläche nur unter Linux (ohne Segoe-Schriften, ohne Mica) getestet. Die Zeichen-Codes der Fluent-Symbole und
  die Farbwerte der Theme-Tokens sind aus der Microsoft-Dokumentation übernommen, aber auf Windows nicht verglichen.
