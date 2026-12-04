"""Konstanten, Ordnernamen und Einstellungen."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_NAME = "FotoSortierer"
APP_VERSION = "1.1.0"

# Ordner im gewählten Wurzelordner (siehe Konzept „Ordnerstruktur nach dem Lauf“)
DIR_PHOTOS = "Fotos"
DIR_VIDEOS = "Videos"
DIR_SCREENSHOTS = "Screenshots"
DIR_NO_DATE = "Ohne Datum"
DIR_REJECTED = "_Aussortiert"
DIR_APP = ".fotosortierer"

APP_OWNED_DIRS = {DIR_PHOTOS, DIR_VIDEOS, DIR_SCREENSHOTS, DIR_NO_DATE, DIR_REJECTED, DIR_APP}

MONTH_NAMES = [
    "Januar", "Februar", "März", "April", "Mai", "Juni",
    "Juli", "August", "September", "Oktober", "November", "Dezember",
]

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".3gp"}
RAW_EXT = {".rw2", ".dng", ".cr2", ".cr3", ".nef", ".arw", ".orf", ".raf"}
IMAGE_EXT = {".jpg", ".jpeg", ".heic", ".heif", ".png", ".webp"} | RAW_EXT
SIDECAR_EXT = {".xmp", ".aae"}

SCREENSHOT_NAME_HINTS = ("screenshot", "bildschirmfoto", "screen shot")

# Gängige Bildschirmauflösungen (Breite x Höhe, beide Ausrichtungen werden geprüft).
SCREEN_RESOLUTIONS = {
    (640, 1136), (750, 1334), (828, 1792), (1080, 1920), (1125, 2436), (1170, 2532),
    (1179, 2556), (1206, 2622), (1242, 2208), (1242, 2688), (1284, 2778), (1290, 2796),
    (1320, 2868), (1080, 2340), (1440, 3200), (1440, 3120), (1080, 2400),
    (1280, 720), (1366, 768), (1440, 900), (1536, 864), (1600, 900), (1680, 1050),
    (1920, 1080), (1920, 1200), (2560, 1440), (2560, 1600), (2880, 1800), (2940, 1912),
    (3024, 1964), (3456, 2234), (3840, 2160), (2048, 1536), (2224, 1668), (2388, 1668),
    (2732, 2048), (2360, 1640), (2266, 1488), (2752, 2064), (2420, 1668), (2064, 2752),
    (1470, 956), (1512, 982), (1728, 1117), (2560, 1664),
}

SENSITIVITIES = ("streng", "normal", "locker")
# Ähnliche Bilder: höchster erlaubter pHash-Abstand (von 64 Bit) je Stufe
SIMILAR_LEVELS = (("fast identisch", 4), ("sehr ähnlich", 8), ("ähnlich", 12))


def similar_level_index(threshold: int) -> int:
    """Stufe, die dem gespeicherten Schwellwert am nächsten liegt."""
    return min(range(len(SIMILAR_LEVELS)), key=lambda i: abs(SIMILAR_LEVELS[i][1] - threshold))


@dataclass
class Thresholds:
    """Grenzwerte für Phase 3. Startwerte laut Konzept – keine gesicherten Werte."""
    dark_mean: float = 40.0        # Mittelwert < dark_mean …
    dark_frac: float = 0.50        # … und Anteil Pixel < 30 > dark_frac
    bright_clip: float = 0.25      # Anteil Pixel >= 250 > bright_clip …
    bright_mean: float = 215.0     # … oder Mittelwert > bright_mean
    blur_sharp: float = 100.0      # schärfste Kachel < blur_sharp

    def adjusted(self, sensitivity: str) -> "Thresholds":
        """Schieberegler streng/normal/locker verschiebt die (gelernten) Werte."""
        f = {"streng": 1.0, "normal": 0.0, "locker": -1.0}.get(sensitivity, 0.0)
        if f == 0:
            return Thresholds(**asdict(self))
        # streng: mehr Fotos gelten als auffällig
        return Thresholds(
            dark_mean=self.dark_mean * (1 + 0.25 * f),
            dark_frac=max(0.05, self.dark_frac * (1 - 0.2 * f)),
            bright_clip=max(0.02, self.bright_clip * (1 - 0.25 * f)),
            bright_mean=min(254.0, self.bright_mean - 10 * f),
            blur_sharp=self.blur_sharp * (1.5 if f > 0 else 0.6),
        )


@dataclass
class Settings:
    phase_classify: bool = True      # Phase 1 (+2) – Sortieren
    phase_quality: bool = True       # Phase 3
    phase_similar: bool = True       # Phase 4
    include_subfolders: bool = True
    uncertain_to_no_date: bool = False  # Fotos ohne verlässliches Datum nach „Ohne Datum“
    sensitivity: str = "normal"
    similar_threshold: int = 8       # pHash-Abstand
    workers: int = 0                 # 0 = automatisch
    extra: dict = field(default_factory=dict)

    @staticmethod
    def path() -> Path:
        return user_config_dir() / "settings.json"

    @classmethod
    def load(cls) -> "Settings":
        p = cls.path()
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
            return cls(**known)
        except (OSError, ValueError, TypeError):
            return cls()

    def save(self) -> None:
        p = self.path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")


def user_config_dir() -> Path:
    import os
    import sys
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / APP_NAME


def month_folder(year: int, month: int) -> str:
    return f"{month:02d} {MONTH_NAMES[month - 1]}"
