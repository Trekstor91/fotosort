"""Datei-Schicht: sicheres Verschieben, Namenskonflikte, Protokoll, Rückgängig.

Es wird nie gelöscht und nie überschrieben.
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .config import APP_OWNED_DIRS, DIR_APP
from .quality import sha256_file
from .store import Journal


class MoveError(Exception):
    pass


def safe_move(src: Path, dst: Path) -> None:
    """Gleiches Laufwerk: umbenennen. Anderes Laufwerk: kopieren, Prüfsumme vergleichen,
    erst dann das Original entfernen."""
    if dst.exists():
        raise MoveError(f"Ziel existiert bereits: {dst}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        same_device = src.stat().st_dev == dst.parent.stat().st_dev
    except OSError:
        same_device = False
    if same_device:
        try:
            os.rename(src, dst)
            return
        except OSError as e:
            if getattr(e, "errno", None) != 18:  # EXDEV → doch kopieren
                raise MoveError(f"{src} → {dst}: {e}") from e
    tmp = dst.with_name(dst.name + ".fotosortierer-tmp")
    try:
        shutil.copy2(src, tmp)
        if sha256_file(src) != sha256_file(tmp):
            raise MoveError(f"Prüfsumme nach dem Kopieren abweichend: {src}")
        os.rename(tmp, dst)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    os.remove(src)


def split_name(name: str) -> tuple[str, str]:
    p = Path(name)
    return p.stem, p.suffix


class NameReservations:
    """Merkt sich belegte Namen pro Zielordner – für Trockenlauf und Ausführung gleichermaßen.

    Vergleich ohne Groß-/Kleinschreibung, weil Windows und macOS das standardmäßig so behandeln.
    """

    def __init__(self, sha_of: Callable[[Path], Optional[str]] = None):
        self.reserved: dict[str, Optional[str]] = {}   # lower(path) -> sha der Hauptdatei
        self._sha_of = sha_of or (lambda p: sha256_file(p))

    def _existing_sha(self, p: Path) -> Optional[str]:
        k = str(p).lower()
        if k in self.reserved:
            return self.reserved[k]
        if p.exists():
            try:
                return self._sha_of(p)
            except OSError:
                return None
        return None

    def occupied(self, p: Path) -> bool:
        return str(p).lower() in self.reserved or p.exists()

    def resolve(self, target_dir: Path, names: list[str], primary_sha: str) -> tuple[list[Path], bool]:
        """Freie Zielnamen für alle Dateien einer Einheit (gleicher Zusatz _1, _2 …).

        Rückgabe: (Zielpfade, ist_duplikat). Duplikat = gleichnamige Hauptdatei mit gleichem Inhalt.
        """
        n = 0
        while True:
            paths = []
            for name in names:
                stem, ext = split_name(name)
                paths.append(target_dir / (f"{stem}_{n}{ext}" if n else name))
            if not any(self.occupied(p) for p in paths):
                for i, p in enumerate(paths):
                    self.reserved[str(p).lower()] = primary_sha if i == 0 else None
                return paths, False
            if primary_sha and self.occupied(paths[0]) and self._existing_sha(paths[0]) == primary_sha:
                return paths, True
            n += 1

    def release(self, paths: list[Path]) -> None:
        for p in paths:
            self.reserved.pop(str(p).lower(), None)


@dataclass
class MoveResult:
    ok: bool
    targets: list[Path]
    error: str = ""


class Mover:
    def __init__(self, root: Path, journal: Journal):
        self.root = root
        self.journal = journal

    def move_unit(self, run_id: int, unit_id: str, phase: str, reason: str,
                  pairs: list[tuple[Path, Path]], shas: dict) -> MoveResult:
        """Verschiebt alle Dateien einer Einheit; schlägt eine fehl, werden die anderen
        zurückgeschoben (die Einheit bleibt beisammen)."""
        done: list[tuple[int, Path, Path]] = []
        try:
            for src, dst in pairs:
                mid = self.journal.plan_move(run_id, unit_id, phase, reason, src, dst, shas.get(str(src), ""))
                try:
                    safe_move(src, dst)
                except Exception:
                    self.journal.set_state(mid, "failed")
                    raise
                self.journal.set_state(mid, "done")
                done.append((mid, src, dst))
            return MoveResult(True, [d for _s, d in pairs])
        except Exception as e:
            for mid, src, dst in reversed(done):
                try:
                    safe_move(dst, src)
                    self.journal.set_state(mid, "undone")
                except Exception:
                    pass
            return MoveResult(False, [], str(e))

    def undo_moves(self, moves: list[dict], progress: Optional[Callable[[int, int], None]] = None) -> tuple[int, list[str]]:
        """Spielt Verschiebungen in umgekehrter Reihenfolge zurück."""
        errors: list[str] = []
        count = 0
        todo = [m for m in moves if m["state"] in ("done", "planned")]
        todo.sort(key=lambda m: m["id"], reverse=True)
        touched_dirs: set[Path] = set()
        for i, m in enumerate(todo, 1):
            src, dst = self.journal.abs(m["src"]), self.journal.abs(m["dst"])
            if m["state"] == "planned":
                # Absturz zwischen Protokoll und Ausführung: prüfen, was tatsächlich passiert ist
                if not (dst.exists() and not src.exists()):
                    self.journal.set_state(m["id"], "failed")
                    continue
            if not dst.exists():
                errors.append(f"nicht mehr vorhanden: {m['dst']}")
                continue
            if src.exists():
                errors.append(f"Ursprungsort belegt: {m['src']}")
                continue
            try:
                safe_move(dst, src)
                self.journal.set_state(m["id"], "undone")
                touched_dirs.add(dst.parent)
                count += 1
            except Exception as e:
                errors.append(str(e))
            if progress:
                progress(i, len(todo))
        self.cleanup_empty_dirs(touched_dirs)
        return count, errors

    def cleanup_empty_dirs(self, dirs: set[Path]) -> None:
        """Leere Ordner entfernen, die die App angelegt hat (nur innerhalb ihrer eigenen Ordner)."""
        root = self.root.resolve()
        for d in sorted(dirs, key=lambda p: len(p.parts), reverse=True):
            cur = d.resolve()
            while cur != root and root in cur.parents:
                top = cur.relative_to(root).parts[0]
                if top not in APP_OWNED_DIRS or top == DIR_APP:
                    break
                try:
                    cur.rmdir()  # nur wenn leer
                except OSError:
                    break
                cur = cur.parent
