"""Phase 4 – Gruppen sehr ähnlicher Fotos bilden (pHash, nur innerhalb desselben Tages)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from .quality import exposure_balance


@dataclass
class Candidate:
    id: str
    day: Optional[date]
    phash: int
    sharp: float
    pixels: int
    metrics: dict
    order: str = ""          # z. B. Aufnahmezeit, für die Anzeige-Reihenfolge
    payload: object = None


@dataclass
class Group:
    members: list[Candidate]
    best: str = ""


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def best_of(members: list[Candidate]) -> str:
    """Höchster Schärfewert, dann höhere Auflösung, dann ausgewogenere Belichtung."""
    return max(members, key=lambda c: (round(c.sharp, 1), c.pixels, -exposure_balance(c.metrics))).id


def find_groups(cands: list[Candidate], threshold: int = 8) -> list[Group]:
    by_day: dict[Optional[date], list[Candidate]] = {}
    for c in cands:
        if c.day is not None:
            by_day.setdefault(c.day, []).append(c)
    groups: list[Group] = []
    for day in sorted(by_day):
        items = by_day[day]
        parent = list(range(len(items)))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                if hamming(items[i].phash, items[j].phash) <= threshold:
                    ri, rj = find(i), find(j)
                    if ri != rj:
                        parent[rj] = ri
        clusters: dict[int, list[Candidate]] = {}
        for i, c in enumerate(items):
            clusters.setdefault(find(i), []).append(c)
        for members in clusters.values():
            if len(members) > 1:
                members.sort(key=lambda c: (c.order, c.id))
                groups.append(Group(members, best_of(members)))
    return groups
