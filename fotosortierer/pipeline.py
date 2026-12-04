"""Ablaufsteuerung: Analyse → Trockenlauf (Plan) → Ausführung → Prüfung → Ähnliche Bilder."""
from __future__ import annotations

import csv
import os
import threading
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import classify as cls
from .calibration import Profiles
from .config import DIR_APP, DIR_PHOTOS, DIR_REJECTED, IMAGE_EXT, MONTH_NAMES, Settings, Thresholds
from .fileops import Mover, NameReservations
from .metadata import Meta, MetadataReader
from .quality import REASON_LABEL, analyze_worker, judge
from .scanner import ScanResult, Skipped, Unit, scan
from .similarity import Candidate, Group, find_groups
from .store import Cache, Journal, file_key

MIN_PHOTOS_FOR_CALIBRATION = 15
REVIEW_KINDS = ("photo", "screenshot")   # „Fotos sichten“: alle Bilder, keine Videos …


def is_review_image(u: Unit) -> bool:
    """… auch unbekannte Bilder (z. B. ohne Kameradaten und Datum)."""
    return u.kind in REVIEW_KINDS or (u.kind == "unknown" and u.primary.suffix.lower() in IMAGE_EXT)


class Cancelled(Exception):
    pass


class Control:
    """Pausieren/Abbrechen aus der Oberfläche heraus."""

    def __init__(self):
        self._cancel = threading.Event()
        self._run = threading.Event()
        self._run.set()

    def cancel(self):
        self._cancel.set()
        self._run.set()

    def pause(self):
        self._run.clear()

    def resume(self):
        self._run.set()

    @property
    def paused(self) -> bool:
        return not self._run.is_set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def check(self):
        self._run.wait()
        if self._cancel.is_set():
            raise Cancelled()


ProgressFn = Callable[[str, int, int, str], None]


@dataclass
class PlanEntry:
    unit: Unit
    action: str                       # sort | duplicate | stay
    sort_dir: Optional[Path] = None
    quality_reason: Optional[str] = None
    quality_mark_only: bool = False   # Nachtaufnahme: nur markieren
    # nach der Ausführung:
    status: str = "planned"           # planned | done | failed | skipped
    error: str = ""
    location: list[Path] = field(default_factory=list)   # aktuelle Pfade der Einheit
    rejected: bool = False            # liegt in _Aussortiert (Qualität)


@dataclass
class Plan:
    entries: list[PlanEntry]
    unknown: list[Unit]
    skipped: list[Skipped]
    cloud_warning: str = ""

    def summary(self) -> dict:
        kinds = Counter(e.unit.kind for e in self.entries)
        months = Counter()
        for e in self.entries:
            if e.action == "sort" and e.unit.kind in ("photo", "video") and e.sort_dir is not None:
                if e.sort_dir.parent.name.isdigit():
                    months[f"{e.sort_dir.parent.name}/{e.sort_dir.name}"] += 1
        return {
            "photos": kinds.get("photo", 0),
            "videos": kinds.get("video", 0),
            "screenshots": kinds.get("screenshot", 0),
            "unknown": len(self.unknown),
            "skipped": len(self.skipped),
            "duplicates": sum(1 for e in self.entries if e.action == "duplicate"),
            "no_date": sum(1 for e in self.entries if e.sort_dir is not None and e.sort_dir.name == "Ohne Datum"),
            "uncertain": sum(1 for e in self.entries if e.unit.kind in ("photo", "video") and e.unit.uncertain_date),
            "months": dict(sorted(months.items())),
            "quality": dict(Counter(e.quality_reason for e in self.entries
                                    if e.quality_reason and not e.quality_mark_only)),
            "marked": sum(1 for e in self.entries if e.quality_reason and e.quality_mark_only),
        }

    def export_csv(self, path: Path, root: Path) -> None:
        def rel(p: Optional[Path]) -> str:
            if p is None:
                return ""
            try:
                return str(Path(p).relative_to(root))
            except ValueError:
                return str(p)

        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh, delimiter=";")
            w.writerow(["Datei", "Begleitdateien", "Art", "Kamera", "Datum", "Datumsquelle",
                        "Aktion", "Ziel", "Qualität"])
            for e in self.entries:
                u = e.unit
                action = {"sort": "ablegen", "duplicate": "Duplikat → _Aussortiert", "stay": "bleibt"}[e.action]
                q = ""
                if e.quality_reason:
                    q = REASON_LABEL.get(e.quality_reason, e.quality_reason)
                    q += " (nur markiert)" if e.quality_mark_only else " → _Aussortiert"
                w.writerow([rel(u.primary), ", ".join(c.name for c in u.companions),
                            cls.KIND_LABEL[u.kind], u.meta.camera_key if u.meta.has_camera else "",
                            u.date.isoformat(sep=" ") if u.date else "", u.date_source,
                            action, rel(e.sort_dir), q])
            for u in self.unknown:
                w.writerow([rel(u.primary), "", "Unbekannt", "", "", "", "bleibt liegen", "", ""])
            for s in self.skipped:
                w.writerow([rel(s.path), "", "", "", "", "", "übersprungen: " + s.reason, "", ""])


class Session:
    def __init__(self, root: Path, settings: Optional[Settings] = None,
                 progress: Optional[ProgressFn] = None, control: Optional[Control] = None,
                 use_exiftool: bool = True):
        self.root = Path(root).resolve()
        self.settings = settings or Settings()
        self.progress = progress or (lambda *a: None)
        self.control = control or Control()
        self.reader = MetadataReader(use_exiftool=use_exiftool)
        self.cache = Cache(self.root)
        self.journal = Journal(self.root)
        self.mover = Mover(self.root, self.journal)
        self.profiles = Profiles(self.root)
        self.scan_result: Optional[ScanResult] = None
        self.units: list[Unit] = []
        self.plan: Optional[Plan] = None
        self.run_id: Optional[int] = None
        self.errors: list[str] = []
        self._similar_cands: list[Candidate] = []

    def close(self):
        self.cache.close()
        self.journal.close()

    # ------------------------------------------------------------------ Analyse

    def _workers(self) -> int:
        return self.settings.workers or max(1, (os.cpu_count() or 2) - 1)

    def _load_units(self, units: list[Unit], need_img_for: Callable[[Unit], bool],
                    sha_for_unknown: Callable[[Unit], bool] = lambda u: False) -> None:
        """Metadaten, Prüfsummen und Bildwerte (aus Cache oder neu berechnet)."""
        # Metadaten
        missing: list[Path] = []
        for u in units:
            try:
                key = file_key(u.primary)
            except OSError:
                continue
            c = self.cache.get(key)
            if c.get("meta") is not None:
                u.meta = Meta.from_dict(c["meta"])
            else:
                missing.append(u.primary)
        if missing:
            metas = self.reader.read_many(
                missing, progress=lambda d, t: (self.control.check(), self.progress("Metadaten lesen", d, t, "")))
            by_path = {u.primary: u for u in units}
            for p, m in metas.items():
                by_path[p].meta = m
                try:
                    self.cache.put(file_key(p), meta=m.to_dict())
                except OSError:
                    pass
            self.cache.commit()
        for u in units:
            cls.apply(u)

        # Prüfsummen + Bildanalyse
        jobs = []
        for u in units:
            if u.kind == "unknown" and not sha_for_unknown(u):
                continue
            need_img = need_img_for(u)
            need_sha = False
            for f in u.files:
                c = self.cache.get(file_key(f))
                if c.get("sha"):
                    u.shas[str(f)] = c["sha"]
                else:
                    need_sha = True
            pc = self.cache.get(file_key(u.primary))
            if need_img and pc.get("metrics"):
                u.metrics = pc["metrics"]
                need_img = False
            if need_sha or need_img:
                jobs.append((u, need_sha, need_img))
        total = len(jobs)
        if total:
            by_id = {}
            args = []
            for i, (u, need_sha, need_img) in enumerate(jobs):
                by_id[str(i)] = u
                args.append((str(i), str(u.primary), [str(f) for f in u.files], need_sha, need_img,
                             self.reader.exiftool))
            done = 0

            def handle(res):
                nonlocal done
                key, shas, metrics, err = res
                u = by_id[key]
                for f, s in shas.items():
                    u.shas[f] = s
                    try:
                        self.cache.put(file_key(Path(f)), sha=s)
                    except OSError:
                        pass
                if metrics:
                    u.metrics = metrics
                    self.cache.put(file_key(u.primary), metrics=metrics)
                if err:
                    self.errors.append(f"{u.primary.name}: {err}")
                done += 1
                if done % 25 == 0:
                    self.cache.commit()
                self.progress("Bilder analysieren", done, total, u.primary.name)

            workers = self._workers()
            if workers <= 1 or total < 8:
                for a in args:
                    self.control.check()
                    handle(analyze_worker(a))
            else:
                with ProcessPoolExecutor(max_workers=workers) as pool:
                    futs = [pool.submit(analyze_worker, a) for a in args]
                    try:
                        for fut in as_completed(futs):
                            self.control.check()
                            handle(fut.result())
                    except Cancelled:
                        pool.shutdown(wait=False, cancel_futures=True)
                        raise
            self.cache.commit()
        for u in units:
            u.sha = u.shas.get(str(u.primary), "")
            rel = u.primary.relative_to(self.root).as_posix() if self.root in u.primary.parents else u.primary.name
            u.id = f"{u.sha[:16]}:{rel}"

    def analyze(self) -> list[Unit]:
        self.progress("Ordner durchsuchen", 0, 0, str(self.root))
        self.scan_result = scan(self.root, self.settings.include_subfolders)
        self.units = self.scan_result.units
        self.control.check()
        need_img = self.settings.phase_quality or self.settings.phase_similar
        self._load_units(self.units, lambda u: need_img and u.kind == "photo")
        return self.units

    # ------------------------------------------------------------------ Kalibrierung

    def photo_units(self) -> list[Unit]:
        return [u for u in self.units if u.kind == "photo" and u.metrics]

    def cameras(self) -> Counter:
        return Counter(u.meta.camera_key for u in self.photo_units())

    def load_calibration_units(self) -> list[Unit]:
        """Alle Fotos im gewählten Ordner – auch bereits einsortierte und aussortierte."""
        units = scan(self.root, include_subfolders=True, skip_app_dirs=False).units
        self._load_units(units, lambda u: u.kind == "photo")
        return [u for u in units if u.kind == "photo" and u.metrics]

    def cameras_needing_calibration(self) -> list[str]:
        return [cam for cam, n in self.cameras().most_common()
                if n >= MIN_PHOTOS_FOR_CALIBRATION and not self.profiles.has(cam)]

    def thresholds_for(self, unit: Unit, sensitivity: Optional[str] = None) -> Thresholds:
        th = self.profiles.thresholds(unit.meta.camera_key)
        return th.adjusted(sensitivity or self.settings.sensitivity)

    # ------------------------------------------------------------------ Trockenlauf

    def _cached_sha(self, p: Path) -> Optional[str]:
        try:
            c = self.cache.get(file_key(p))
        except OSError:
            return None
        if c.get("sha"):
            return c["sha"]
        from .quality import sha256_file
        s = sha256_file(p)
        self.cache.put(file_key(p), sha=s)
        return s

    def build_plan(self) -> Plan:
        st = self.settings
        res = NameReservations(sha_of=self._cached_sha)
        keep = self.journal.keep_quality()
        entries: list[PlanEntry] = []
        unknown: list[Unit] = []
        rej_dir = self.root / DIR_REJECTED
        ordered = sorted(self.units, key=lambda u: (u.date is None, u.date or 0, str(u.primary)))
        for u in ordered:
            if u.kind == "unknown":
                unknown.append(u)
                continue
            names = [f.name for f in u.files]
            e = PlanEntry(u, "stay")
            slot: list[Path] = []
            if st.phase_classify:
                tdir = cls.target_dir(self.root, u, st.uncertain_to_no_date)
                slot, dup = res.resolve(tdir, names, u.sha)
                if dup:
                    e.action, e.sort_dir = "duplicate", rej_dir
                    res.resolve(rej_dir, names, "")
                else:
                    e.action, e.sort_dir = "sort", tdir
            if (u.kind == "photo" and st.phase_quality and e.action != "duplicate"
                    and u.sha not in keep and u.metrics):
                reason, mark = judge(u.metrics, self.thresholds_for(u), u.meta)
                e.quality_reason, e.quality_mark_only = reason, mark
                if reason and not mark:
                    res.resolve(rej_dir, names, "")
                    res.release(slot)
            entries.append(e)
        self.plan = Plan(entries, unknown, self.scan_result.skipped if self.scan_result else [],
                         self.scan_result.cloud_warning if self.scan_result else "")
        return self.plan

    # ------------------------------------------------------------------ Ausführung

    def ensure_run(self) -> int:
        if self.run_id is None:
            self.run_id = self.journal.start_run(str(self.root))
        return self.run_id

    def _move(self, e: PlanEntry, target_dir: Path, phase: str, reason: str, dup_check: bool) -> bool:
        u = e.unit
        res = NameReservations(sha_of=self._cached_sha)
        names = [p.name for p in e.location]
        targets, dup = res.resolve(target_dir, names, u.sha if dup_check else "")
        if dup:
            return False
        r = self.mover.move_unit(self.ensure_run(), u.id, phase, reason, list(zip(e.location, targets)), u.shas)
        if not r.ok:
            e.status, e.error = "failed", r.error
            self.errors.append(f"{u.primary.name}: {r.error}")
            return False
        # Prüfsummen unter neuen Pfaden merken
        for old, new in zip(e.location, targets):
            if str(old) in u.shas:
                u.shas[str(new)] = u.shas[str(old)]
        e.location = list(targets)
        return True

    def execute(self, plan: Optional[Plan] = None) -> Plan:
        plan = plan or self.plan
        assert plan is not None
        self.ensure_run()
        rej_dir = self.root / DIR_REJECTED
        total = len(plan.entries)
        status = "done"
        try:
            for i, e in enumerate(plan.entries, 1):
                self.control.check()
                u = e.unit
                e.location = list(u.files)
                self.progress("Dateien verschieben", i, total, u.primary.name)
                if e.action in ("sort", "duplicate"):
                    tdir = cls.target_dir(self.root, u, self.settings.uncertain_to_no_date)
                    if not self._move(e, tdir, "sort", "", dup_check=True):
                        if e.status == "failed":
                            continue
                        # Duplikat (ggf. erst bei der Ausführung erkannt)
                        e.action = "duplicate"
                        if not self._move(e, rej_dir, "duplicate", "duplicate", dup_check=False):
                            continue
                if e.quality_reason and not e.quality_mark_only and e.action != "duplicate":
                    if self._move(e, rej_dir, "quality", e.quality_reason, dup_check=False):
                        e.rejected = True
                e.status = "done" if e.status != "failed" else e.status
        except BaseException:   # Abbruch, Strg+C, Fehler
            status = "aborted"
            raise
        finally:
            self.journal.finish_run(self.run_id, status)
        return plan

    # ------------------------------------------------------------------ Qualitätsprüfung

    def quality_entries(self) -> list[PlanEntry]:
        if not self.plan:
            return []
        return [e for e in self.plan.entries if e.unit.kind == "photo" and e.quality_reason]

    def restore_quality(self, entries: list[PlanEntry]) -> int:
        """Fehltreffer zurückholen – und künftig nicht erneut aussortieren."""
        n = 0
        for e in entries:
            if not e.rejected:
                continue
            moves = [m for m in self.journal.moves(unit=e.unit.id, phase="quality") if m["state"] == "done"]
            count, errs = self.mover.undo_moves(moves)
            self.errors.extend(errs)
            if count:
                e.location = [self.journal.abs(m["src"]) for m in moves]
                e.rejected = False
                n += 1
            if e.unit.sha:
                self.journal.add_keep_quality(e.unit.sha)
        return n

    def reapply_sensitivity(self, sensitivity: str) -> tuple[int, int]:
        """Schieberegler in der Prüfansicht: neu bewerten, zusätzlich aussortieren bzw. zurückholen."""
        self.settings.sensitivity = sensitivity
        if not self.plan:
            return 0, 0
        keep = self.journal.keep_quality()
        added = restored = 0
        rej_dir = self.root / DIR_REJECTED
        for e in self.plan.entries:
            u = e.unit
            if u.kind != "photo" or e.status != "done" or e.action == "duplicate" or u.sha in keep:
                continue
            reason, mark = judge(u.metrics, self.thresholds_for(u, sensitivity), u.meta)
            should_reject = bool(reason) and not mark
            if should_reject and not e.rejected:
                if self._move(e, rej_dir, "quality", reason, dup_check=False):
                    e.rejected = True
                    added += 1
            elif not should_reject and e.rejected:
                moves = [m for m in self.journal.moves(unit=u.id, phase="quality") if m["state"] == "done"]
                count, errs = self.mover.undo_moves(moves)
                self.errors.extend(errs)
                if count:
                    e.location = [self.journal.abs(m["src"]) for m in moves]
                    e.rejected = False
                    restored += 1
            e.quality_reason, e.quality_mark_only = reason, mark
        return added, restored

    # ------------------------------------------------------------------ Ähnliche Bilder

    def similar_groups(self, standalone: bool = False) -> list[Group]:
        """Gruppen ähnlicher Fotos.

        standalone=True: nur diese Funktion, direkt im gewählten Ordner (auch in bereits sortierten
        Unterordnern, nicht in _Aussortiert). Sonst bei aktivem Sortieren im Ordner „Fotos“, ohne Sortieren
        im Wurzelordner.
        """
        if standalone:
            units = scan(self.root, self.settings.include_subfolders,
                         skip_app_dirs={DIR_REJECTED, DIR_APP}).units
        elif self.settings.phase_classify:
            base = self.root / DIR_PHOTOS
            if not base.exists():
                self._similar_cands = []
                return []
            units = scan(base, include_subfolders=True, skip_app_dirs=False).units
        else:
            units = scan(self.root, self.settings.include_subfolders).units
        self._load_units(units, lambda u: u.kind == "photo")
        photos = [u for u in units if u.kind == "photo" and u.metrics and u.metrics.get("phash")]
        cands = []
        for u in photos:
            w, h = u.meta.width, u.meta.height
            cands.append(Candidate(
                id=u.id, day=u.date.date() if u.date else None, phash=int(u.metrics["phash"], 16),
                sharp=u.metrics["sharp"], pixels=(w * h) if w and h else 0, metrics=u.metrics,
                order=u.date.isoformat() if u.date else "", payload=u))
        self._similar_cands = cands
        return self.regroup_similar(self.settings.similar_threshold)

    def regroup_similar(self, threshold: int) -> list[Group]:
        """Gruppen mit anderem Schwellwert neu bilden – ohne erneutes Einlesen.

        Bereits nach _Aussortiert verschobene Fotos fallen heraus; vollständig entschiedene Gruppen kommen
        nicht wieder.
        """
        self.settings.similar_threshold = threshold
        seen = self.journal.similar_seen()
        cands = [c for c in self._similar_cands if c.payload.primary.exists()]
        groups = find_groups(cands, threshold)
        return [g for g in groups if not all(c.payload.sha in seen for c in g.members)]

    def apply_similar(self, group: Group, keep_ids: set[str]) -> int:
        """Nicht gewählte Bilder nach _Aussortiert. Gibt Anzahl verschobener Einheiten zurück."""
        rej_dir = self.root / DIR_REJECTED
        n = 0
        for c in group.members:
            if c.id in keep_ids:
                continue
            u: Unit = c.payload
            e = PlanEntry(u, "stay", location=list(u.files))
            if self._move(e, rej_dir, "similar", "similar", dup_check=False):
                n += 1
        self.journal.add_similar_seen([c.payload.sha for c in group.members if c.payload.sha])
        if self.run_id is not None:
            self.journal.finish_run(self.run_id, "done")
        return n

    def skip_similar(self, group: Group) -> None:
        """Gruppe überspringen: wird beim nächsten Lauf erneut vorgelegt."""

    # ------------------------------------------------------------------ Fotos sichten (von Hand)

    def review_entries(self, include_reviewed: bool = False) -> list[PlanEntry]:
        """Alle Bilder zum Sichten (Fotos, Screenshots, unbekannte Bilder), nach Aufnahmedatum sortiert.

        Direkt im gewählten Ordner (auch in bereits sortierten Unterordnern, nicht in _Aussortiert).
        Bereits gesichtete Fotos fallen heraus, außer include_reviewed=True.
        """
        units = scan(self.root, self.settings.include_subfolders,
                     skip_app_dirs={DIR_REJECTED, DIR_APP}).units
        self._load_units(units, lambda u: False, sha_for_unknown=is_review_image)
        done = {} if include_reviewed else self.journal.reviewed()
        units = [u for u in units if is_review_image(u) and not (u.sha and u.sha in done)]
        units.sort(key=lambda u: (u.date is None, u.date or 0, str(u.primary)))
        return [PlanEntry(u, "stay", location=list(u.files)) for u in units]

    def review_reject(self, e: PlanEntry) -> bool:
        """„Aussortieren“: sofort nach _Aussortiert (protokolliert, rückgängig machbar)."""
        if not e.rejected:
            if not self._move(e, self.root / DIR_REJECTED, "review", "manual", dup_check=False):
                return False
            e.rejected = True
        e.status, e.quality_reason = "done", "manual"
        if e.unit.sha:
            self.journal.set_reviewed(e.unit.sha, "reject")
        self.journal.finish_run(self.run_id, "done")
        return True

    def review_keep(self, e: PlanEntry) -> bool:
        """„Behalten“: bleibt liegen; war es schon aussortiert, wird es zurückgeholt."""
        if e.rejected:
            moves = [m for m in self.journal.moves(unit=e.unit.id, phase="review") if m["state"] == "done"]
            count, errs = self.mover.undo_moves(moves)
            self.errors.extend(errs)
            if not count:
                return False
            e.location = [self.journal.abs(m["src"]) for m in moves]
            e.rejected = False
        e.status, e.quality_reason = "done", None
        if e.unit.sha:
            self.journal.set_reviewed(e.unit.sha, "keep")
        return True

    # ------------------------------------------------------------------ Rückgängig / Bericht

    def undo_run(self, run_id: Optional[int] = None, progress=None) -> tuple[int, list[str]]:
        rid = run_id if run_id is not None else self.run_id
        if rid is None:
            return 0, []
        moves = self.journal.moves(run_id=rid)
        count, errs = self.mover.undo_moves(moves, progress)
        self.journal.finish_run(rid, "undone")
        # beim Sichten Aussortiertes, das wieder zurückliegt, beim nächsten Sichten erneut vorlegen
        undone = {m["id"] for m in self.journal.moves(run_id=rid, phase="review", state="undone")}
        for m in moves:
            if m["phase"] == "review" and m["id"] in undone and m["sha"]:
                self.journal.set_reviewed(m["sha"], None)
        if self.plan and rid == self.run_id:
            for e in self.plan.entries:
                e.location = list(e.unit.files)
                e.rejected = False
        return count, errs

    def report(self, run_id: Optional[int] = None) -> dict:
        rid = run_id if run_id is not None else self.run_id
        moves = self.journal.moves(run_id=rid) if rid is not None else []
        done = [m for m in moves if m["state"] == "done"]
        units_by_phase: dict[str, set] = {}
        for m in done:
            units_by_phase.setdefault(m["phase"], set()).add(m["unit"])
        dest_units: dict[str, set] = {}
        for m in done:
            if m["phase"] == "sort":
                dest_units.setdefault(m["dst"].split("/")[0], set()).add(m["unit"])
        dest = {k: len(v) for k, v in dest_units.items()}  # Einheiten je Zielordner
        return {
            "run_id": rid,
            "files_moved": len(done),
            "sorted_units": len(units_by_phase.get("sort", ())),
            "duplicates": len(units_by_phase.get("duplicate", ())),
            "quality": len(units_by_phase.get("quality", ())),
            "similar": len(units_by_phase.get("similar", ())),
            "review": len(units_by_phase.get("review", ())),
            "by_folder": dict(dest),
            "unknown": [str(u.primary) for u in (self.plan.unknown if self.plan else [])],
            "skipped": [(str(s.path), s.reason) for s in (self.plan.skipped if self.plan else [])],
            "errors": list(self.errors),
            "undone": sum(1 for m in moves if m["state"] == "undone"),
        }


def month_label(key: str) -> str:
    """„2025/07 Juli“ → „Juli 2025“."""
    try:
        year, rest = key.split("/", 1)
        return f"{MONTH_NAMES[int(rest[:2]) - 1]} {year}"
    except (ValueError, IndexError):
        return key

