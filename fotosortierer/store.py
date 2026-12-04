"""SQLite-Ablage im Ordner ``.fotosortierer``: Analyse-Cache und Verschiebe-Protokoll."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Optional

from .config import DIR_APP


def app_dir(root: Path) -> Path:
    d = root / DIR_APP
    d.mkdir(parents=True, exist_ok=True)
    return d


def file_key(path: Path, st=None) -> str:
    """Cache-Schlüssel: Name + Größe + Änderungszeit.

    Der Name (statt des vollen Pfads) sorgt dafür, dass der Cache nach dem Verschieben
    in die Monatsordner weiter trifft – ein zweiter Lauf rechnet so nur neue Dateien.
    """
    st = st or path.stat()
    return f"{path.name.lower()}|{st.st_size}|{int(st.st_mtime)}"


class Cache:
    def __init__(self, root: Path):
        self.path = app_dir(root) / "cache.db"
        self._lock = threading.Lock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS analysis (key TEXT PRIMARY KEY, meta TEXT, sha TEXT, metrics TEXT)"
        )
        self.db.commit()

    def get(self, key: str) -> dict:
        with self._lock:
            row = self.db.execute("SELECT meta, sha, metrics FROM analysis WHERE key=?", (key,)).fetchone()
        if not row:
            return {}
        return {
            "meta": json.loads(row[0]) if row[0] else None,
            "sha": row[1],
            "metrics": json.loads(row[2]) if row[2] else None,
        }

    def put(self, key: str, meta: Optional[dict] = None, sha: Optional[str] = None,
            metrics: Optional[dict] = None) -> None:
        with self._lock:
            cur = self.db.execute("SELECT meta, sha, metrics FROM analysis WHERE key=?", (key,)).fetchone()
            old_meta, old_sha, old_metrics = cur if cur else (None, None, None)
            self.db.execute(
                "INSERT OR REPLACE INTO analysis (key, meta, sha, metrics) VALUES (?,?,?,?)",
                (key,
                 json.dumps(meta) if meta is not None else old_meta,
                 sha if sha is not None else old_sha,
                 json.dumps(metrics) if metrics is not None else old_metrics),
            )

    def commit(self) -> None:
        with self._lock:
            self.db.commit()

    def close(self) -> None:
        with self._lock:
            self.db.commit()
            self.db.close()


class Journal:
    """Protokoll jeder Verschiebung. Pfade relativ zum gewählten Ordner (POSIX-Schreibweise)."""

    def __init__(self, root: Path):
        self.root = root
        self.path = app_dir(root) / "journal.db"
        self._lock = threading.RLock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.executescript(
            """
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started TEXT, finished TEXT, status TEXT, note TEXT
            );
            CREATE TABLE IF NOT EXISTS moves (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER, unit TEXT, phase TEXT, reason TEXT,
                src TEXT, dst TEXT, sha TEXT, ts TEXT, state TEXT
            );
            CREATE INDEX IF NOT EXISTS moves_run ON moves(run_id);
            CREATE INDEX IF NOT EXISTS moves_unit ON moves(unit);
            CREATE TABLE IF NOT EXISTS keep_quality (sha TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS similar_seen (sha TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS reviewed (sha TEXT PRIMARY KEY, verdict TEXT, ts TEXT);
            """
        )
        self.db.commit()

    # --- Pfade
    def rel(self, p: Path) -> str:
        return Path(p).resolve().relative_to(self.root.resolve()).as_posix()

    def abs(self, rel: str) -> Path:
        return self.root / Path(rel)

    # --- Läufe
    def start_run(self, note: str = "") -> int:
        with self._lock:
            cur = self.db.execute(
                "INSERT INTO runs (started, status, note) VALUES (?,?,?)",
                (datetime.now().isoformat(timespec="seconds"), "running", note),
            )
            self.db.commit()
            return int(cur.lastrowid)

    def finish_run(self, run_id: int, status: str) -> None:
        with self._lock:
            self.db.execute("UPDATE runs SET finished=?, status=? WHERE id=?",
                            (datetime.now().isoformat(timespec="seconds"), status, run_id))
            self.db.commit()

    def runs(self) -> list[dict]:
        with self._lock:
            rows = self.db.execute(
                "SELECT r.id, r.started, r.finished, r.status, r.note, "
                "(SELECT COUNT(*) FROM moves m WHERE m.run_id=r.id AND m.state='done') "
                "FROM runs r ORDER BY r.id DESC").fetchall()
        return [dict(id=r[0], started=r[1], finished=r[2], status=r[3], note=r[4], moves=r[5]) for r in rows]

    def interrupted_runs(self) -> list[dict]:
        return [r for r in self.runs() if r["status"] == "running"]

    # --- Verschiebungen
    def plan_move(self, run_id: int, unit: str, phase: str, reason: str, src: Path, dst: Path, sha: str) -> int:
        """Wird VOR der Ausführung geschrieben (Konzept: Protokoll vor der Ausführung)."""
        with self._lock:
            cur = self.db.execute(
                "INSERT INTO moves (run_id, unit, phase, reason, src, dst, sha, ts, state) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (run_id, unit, phase, reason, self.rel(src), self.rel(dst), sha,
                 datetime.now().isoformat(timespec="seconds"), "planned"),
            )
            self.db.commit()
            return int(cur.lastrowid)

    def set_state(self, move_id: int, state: str) -> None:
        with self._lock:
            self.db.execute("UPDATE moves SET state=? WHERE id=?", (state, move_id))
            self.db.commit()

    def moves(self, run_id: Optional[int] = None, unit: Optional[str] = None,
              phase: Optional[str] = None, state: Optional[str] = None) -> list[dict]:
        q = "SELECT id, run_id, unit, phase, reason, src, dst, sha, ts, state FROM moves WHERE 1=1"
        args: list = []
        for col, val in (("run_id", run_id), ("unit", unit), ("phase", phase), ("state", state)):
            if val is not None:
                q += f" AND {col}=?"
                args.append(val)
        q += " ORDER BY id"
        with self._lock:
            rows = self.db.execute(q, args).fetchall()
        keys = ("id", "run_id", "unit", "phase", "reason", "src", "dst", "sha", "ts", "state")
        return [dict(zip(keys, r)) for r in rows]

    # --- Merklisten
    def add_keep_quality(self, sha: str) -> None:
        with self._lock:
            self.db.execute("INSERT OR IGNORE INTO keep_quality (sha) VALUES (?)", (sha,))
            self.db.commit()

    def keep_quality(self) -> set[str]:
        with self._lock:
            return {r[0] for r in self.db.execute("SELECT sha FROM keep_quality")}

    def add_similar_seen(self, shas: list[str]) -> None:
        with self._lock:
            self.db.executemany("INSERT OR IGNORE INTO similar_seen (sha) VALUES (?)", [(s,) for s in shas])
            self.db.commit()

    def similar_seen(self) -> set[str]:
        with self._lock:
            return {r[0] for r in self.db.execute("SELECT sha FROM similar_seen")}

    def set_reviewed(self, sha: str, verdict: Optional[str]) -> None:
        """Sichten: Entscheidung merken (keep | reject); None vergisst sie wieder."""
        with self._lock:
            if verdict is None:
                self.db.execute("DELETE FROM reviewed WHERE sha=?", (sha,))
            else:
                self.db.execute("INSERT OR REPLACE INTO reviewed (sha, verdict, ts) VALUES (?,?,?)",
                                (sha, verdict, datetime.now().isoformat(timespec="seconds")))
            self.db.commit()

    def reviewed(self) -> dict[str, str]:
        with self._lock:
            return {r[0]: r[1] for r in self.db.execute("SELECT sha, verdict FROM reviewed")}

    def clear_reviewed(self) -> None:
        with self._lock:
            self.db.execute("DELETE FROM reviewed")
            self.db.commit()

    @contextmanager
    def batch(self):
        with self._lock:
            yield

    def close(self) -> None:
        with self._lock:
            self.db.commit()
            self.db.close()
