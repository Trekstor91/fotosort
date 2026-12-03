"""Kalibrierung der Grenzwerte mit eigenen Fotos – ein Profil je Kameramodell.

Ablauf (siehe Konzept, Phase 3):
1. Werte für alle Fotos berechnen (ohne zu verschieben)
2. ca. 40 Fotos aus den Grenzbereichen + Mittelfeld auswählen
3. Nutzer ordnet ein: gut / dunkel / hell / unscharf
4. Grenzwerte so legen, dass möglichst viele Einordnungen getroffen werden
5. Profil je Kamera speichern; unbekannte Kameras nutzen Standardwerte
"""
from __future__ import annotations

import json
import random
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

import numpy as np

from .config import Thresholds
from .quality import verdict
from .store import app_dir

LABELS = ("good", "dark", "bright", "blur")
LABEL_TEXT = {"good": "gut", "dark": "zu dunkel", "bright": "zu hell", "blur": "unscharf"}


class Profiles:
    def __init__(self, root: Path):
        self.path = app_dir(root) / "profiles.json"
        try:
            self.data: dict = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}

    def save(self) -> None:
        self.path.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")

    def cameras(self) -> list[str]:
        return sorted(self.data)

    def has(self, camera: str) -> bool:
        return camera in self.data

    def thresholds(self, camera: str) -> Thresholds:
        p = self.data.get(camera)
        if not p:
            return Thresholds()
        return Thresholds(**{k: v for k, v in p["thresholds"].items() if k in Thresholds.__dataclass_fields__})

    def samples(self, camera: str) -> list[dict]:
        return list(self.data.get(camera, {}).get("samples", []))

    def store(self, camera: str, th: Thresholds, samples: list[dict], hits: int) -> None:
        self.data[camera] = {
            "thresholds": asdict(th),
            "samples": samples,
            "agreement": [hits, len(samples)],
            "updated": datetime.now().isoformat(timespec="seconds"),
        }
        self.save()

    def remove(self, camera: str) -> None:
        self.data.pop(camera, None)
        self.save()


def select_samples(items: list[dict], n: int = 40, exclude: Iterable[str] = (), seed: int = 0) -> list[dict]:
    """items: [{"id":…, "mean":…, "dark":…, "clip":…, "sharp":…}] – gezielt aus den Grenzbereichen."""
    excl = set(exclude)
    pool = [i for i in items if i["id"] not in excl]
    if len(pool) <= n:
        return pool
    chosen: dict[str, dict] = {}

    def add(seq, k):
        for it in seq:
            if k <= 0:
                break
            if it["id"] not in chosen:
                chosen[it["id"]] = it
                k -= 1

    n_dark, n_bright, n_blur = round(n * 0.25), round(n * 0.2), round(n * 0.3)
    add(sorted(pool, key=lambda i: i["mean"]), n_dark)
    add(sorted(pool, key=lambda i: (-i["clip"], -i["mean"])), n_bright)
    add(sorted(pool, key=lambda i: i["sharp"]), n_blur)
    rest = [i for i in pool if i["id"] not in chosen]
    rng = random.Random(seed)
    rng.shuffle(rest)
    add(rest, n - len(chosen))
    out = list(chosen.values())
    rng.shuffle(out)
    return out


def _predict(s: dict, th: Thresholds) -> str:
    return verdict(s, th) or "good"


def agreement(samples: list[dict], th: Thresholds) -> int:
    return sum(1 for s in samples if _predict(s, th) == s["label"])


def _best(cands: list[tuple], score, default: tuple, scale: tuple) -> tuple:
    best, best_key = default, None
    for c in cands:
        dist = sum(abs(a - b) / sc for a, b, sc in zip(c, default, scale))
        key = (score(c), -dist)
        if best_key is None or key > best_key:
            best, best_key = c, key
    return best


def fit(samples: list[dict], base: Optional[Thresholds] = None) -> tuple[Thresholds, int]:
    """Grenzwerte per Rastersuche anpassen. Rückgabe: (Grenzwerte, Treffer)."""
    base = base or Thresholds()
    if not samples:
        return base, 0
    S = samples
    mean = np.array([s["mean"] for s in S])
    dark = np.array([s["dark"] for s in S])
    clip = np.array([s["clip"] for s in S])
    sharp = np.array([s["sharp"] for s in S])
    lab = np.array([s["label"] for s in S])

    # 1) dunkel
    is_dark = lab == "dark"
    cands = [(m, f) for m in np.arange(10, 121, 5) for f in np.arange(0.05, 0.96, 0.05)]
    dm, df = _best(cands, lambda c: int(((mean < c[0]) & (dark > c[1]) == is_dark).sum()),
                   (base.dark_mean, base.dark_frac), (40, 0.5))
    pred_dark = (mean < dm) & (dark > df)

    # 2) hell – nur auf Fotos, die nicht schon als dunkel gelten
    rest = ~pred_dark
    is_bright = lab == "bright"
    cands = [(c, m) for c in np.arange(0.02, 0.62, 0.02) for m in np.arange(150, 255, 5)]
    bc, bm = _best(cands, lambda c: int((((clip > c[0]) | (mean > c[1])) == is_bright)[rest].sum()),
                   (base.bright_clip, base.bright_mean), (0.25, 40))
    pred_bright = rest & ((clip > bc) | (mean > bm))

    # 3) unscharf – auf dem Rest
    rest2 = rest & ~pred_bright
    is_blur = lab == "blur"
    vals = sorted(set(np.round(sharp, 2).tolist()))
    mids = [(a + b) / 2 for a, b in zip(vals, vals[1:])]
    grid = list(np.geomspace(2, 5000, 60)) + mids + [base.blur_sharp]
    bs = _best([(g,) for g in grid], lambda c: int(((sharp < c[0]) == is_blur)[rest2].sum()),
               (base.blur_sharp,), (max(base.blur_sharp, 1),))[0]

    th = Thresholds(dark_mean=float(round(dm, 1)), dark_frac=float(round(df, 3)),
                    bright_clip=float(round(bc, 3)), bright_mean=float(round(bm, 1)),
                    blur_sharp=float(round(bs, 1)))
    return th, agreement(S, th)
