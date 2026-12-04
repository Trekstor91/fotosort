# UI-Entscheidungspapier – FotoSortierer (Skill `windows-design`)

## Variante

**Gewählt: PySide6 + Fluent-Regeln** (keine der vier Skill-Varianten). Grund: Das Konzept verlangt *eine*
Codebasis für den Windows-11-PC und das MacBook Air. WinUI 3 wäre nur für Windows, Tauri/Electron hätte einen
vollständigen Neubau der Oberfläche bedeutet.

**Was dabei verloren geht (Skill, Schritt 9):** keine echten WinUI-Steuerelemente; NavigationView, InfoBar,
SettingsCard, ToggleSwitch, SelectorBar und Expander werden in Qt nachgebaut. Standardmäßig eine deckende,
einfarbige Fläche mit den Mica-Ersatzfarben; echtes Mica (DWM) nur experimentell mit `FOTOSORTIERER_MICA=1`, weil
Qt im durchsichtigen Fenster alte Seiteninhalte nicht zuverlässig löscht. Auf dem Mac sieht die
App Windows-artig aus, nutzt dort aber die Systemschrift statt Segoe UI Variable (die es auf macOS nicht gibt).

## App-Form und Komposition

- **App-Form:** Einrichtung + Werkbank (Setup → Prüfen → Entscheiden), kein Dashboard.
- **Komposition:** *Leuchttisch* (light table) für Qualitätsprüfung und Ähnliche – Bilder liegen groß nebeneinander,
  rechts eine Prüfleiste (Inspector) mit Messwerten. *Kassenbuch* (ledger) für Vorschau und Bericht – Zahlen
  zeilenweise mit Ziel, keine Deko-Karten.
- Anti-Default: Statt „Seitenleiste + Karten + Tabelle“ für alles → Einstellungskarten nur auf Start/Einstellungen,
  Raster + Prüfleiste für Bilder, Ledger-Zeilen für Zahlen.

## Fensterschema und Navigation

```
┌ native Titelleiste (Snap Layouts bleiben erhalten) ─────────────────────────┐
│ Navigation (Mica)     │ Inhaltsebene (Layer-Fläche, Ecke oben links 8 px)   │
│ 📁 Ordner             │ Titel 28 px                                          │
│ 👁 Vorschau           │ InfoBar(s)                                            │
│ 🖼 Qualitätsprüfung   │ Seiteninhalt                                          │
│ ⧉ Ähnliche Bilder     │                                                       │
│ ✓ Fotos sichten       │                                                       │
│ 📄 Bericht            │                                                       │
│ ───────────────       │                        Befehle rechts: [Sekundär] [Primär]│
│ ⚙ Einstellungen       │                                                       │
└──────────────────────────────────────────────────────────────────────────────┘
```

- Navigation links = Schrittanzeige (NavigationView-Modus „Left“). Schritte werden freigeschaltet, sobald sie
  erreichbar sind; während eine Aktion läuft, ist die Navigation gesperrt. Fortschritt ist ein Zustand im
  Inhaltsbereich, kein eigener Navigationspunkt.
- Einstellungen unten in der Navigation: Kalibrierung, Läufe & Rückgängig, Metadaten-Quelle, Info. Kein Menüband.
- Titelleiste bleibt nativ: Eine selbst gezeichnete Titelleiste würde Snap Layouts brechen (Bannliste).

## Befehle und Tastatur

- Pro Seite genau eine Primäraktion (Akzentknopf, rechts unten); Enter löst sie aus.
- Ähnliche Bilder: ←/→ Bild, Leertaste Haken, Enter übernehmen, S überspringen, Z Großansicht, ↑/↓ Gruppe.
- Qualitätsprüfung: Mehrfachauswahl im Raster, Entf/Z zurückholen (Taste R), Doppelklick Großansicht.
- Kalibrierung: 1–4 einordnen, Rücktaste zurück.
- Fotos sichten: 1/→ Behalten, 2/Entf Aussortieren, Rücktaste/← voriges Foto, Z Großansicht, Enter (am Ende) Bericht.
  Primäraktion „Behalten“; das nächste Foto erscheint sofort, die zwei folgenden werden vorgeladen.

## Zustände

| Seite | leer | lädt | Fehler | fertig |
|---|---|---|---|---|
| Ordner | kein Ordner → Primärknopf aus, Hinweis | – | Ordner fehlt / Mediathek → InfoBar Fehler | Cloud-Ordner → InfoBar Warnung |
| Vorschau | nichts zu tun → InfoBar Info, Ausführen aus | Fortschritt | ExifTool fehlt → InfoBar Warnung | Ledger |
| Qualität | nichts aussortiert → wird übersprungen | Neubewertung → Fortschritt | Zurückholen fehlgeschlagen → InfoBar Fehler | Zähler aktualisiert |
| Ähnliche | keine Gruppen → wird übersprungen | Suche → Fortschritt | Verschieben fehlgeschlagen → InfoBar | alle entschieden → InfoBar Erfolg |
| Fotos sichten | keine Fotos → Hinweis; alle gesichtet → Rückfrage „von vorn?“ | Einlesen → Fortschritt, Bild → „Lade …“ | Verschieben fehlgeschlagen → InfoBar Fehler | alle gesichtet → InfoBar Erfolg |
| Bericht | – | Rückgängig → Fortschritt | Hinweise → InfoBar Warnung | InfoBar Erfolg „nichts gelöscht“ |

## Visuelle Regeln (aus dem Skill übertragen)

- Schrift: Segoe UI Variable (Text 14/20, Body Strong 14 semibold, Subtitle 20, Title 28, Caption 12); Mac:
  Systemschrift. Nie Inter/Roboto.
- Symbole: Segoe Fluent Icons (Windows 11), Segoe MDL2 Assets (Windows 10), sonst eigene 1-px-Strichsymbole.
- Farben nur über Theme-Tokens (`gui/theme.py`), hell/dunkel folgt dem System, Kontrastmodus von Windows →
  Systemfarben ohne eigenes Stylesheet. Akzentfarbe vom System.
- Ecken: 8 px Flächen/Karten, 4 px Steuerelemente, 0 px im dichten Raster. Keine Schatten, Ebenen nur über
  Flächenfarben. Bildlaufleisten bleiben systemeigen. Keine Animationen außer Fortschritt.
