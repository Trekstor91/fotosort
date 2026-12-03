"""Kommandozeile (Umsetzungsschritt 1: „Kern ohne Oberfläche“).

Beispiele:
    python -m fotosortierer analyse  "~/Bilder/Export"           # Trockenlauf
    python -m fotosortierer sortieren "~/Bilder/Export"          # Phase 1–3 ausführen
    python -m fotosortierer aehnliche "~/Bilder/Export"          # Gruppen ähnlicher Fotos anzeigen
    python -m fotosortierer laeufe "~/Bilder/Export"
    python -m fotosortierer rueckgaengig "~/Bilder/Export" --lauf 3
    python -m fotosortierer                                       # startet die Oberfläche
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import APP_NAME, APP_VERSION, SENSITIVITIES, Settings
from .pipeline import Cancelled, Session, month_label
from .quality import REASON_LABEL


def _progress(phase: str, done: int, total: int, current: str) -> None:
    if total:
        print(f"\r{phase}: {done}/{total}   ", end="", file=sys.stderr, flush=True)
        if done >= total:
            print(file=sys.stderr)


def _settings(args) -> Settings:
    s = Settings.load()
    s.phase_classify = not args.ohne_sortieren
    s.phase_quality = not args.ohne_qualitaet
    s.include_subfolders = not args.keine_unterordner
    s.uncertain_to_no_date = args.ohne_datum_ordner
    if args.empfindlichkeit:
        s.sensitivity = args.empfindlichkeit
    return s


def print_summary(session: Session) -> None:
    plan = session.plan
    s = plan.summary()
    print(f"\nOrdner: {session.root}")
    print(f"Metadaten über: {session.reader.backend}")
    if plan.cloud_warning:
        print(f"WARNUNG: Der Ordner liegt in {plan.cloud_warning}. Verschieben kann sich auf die "
              "Cloud-Mediathek auswirken. Empfehlung: in einen normalen Ordner kopieren.")
    print(f"  Fotos:        {s['photos']}")
    print(f"  Videos:       {s['videos']}")
    print(f"  Screenshots:  {s['screenshots']}")
    print(f"  Unbekannt:    {s['unknown']} (bleiben liegen)")
    print(f"  Übersprungen: {s['skipped']}")
    print(f"  Duplikate:    {s['duplicates']}")
    print(f"  Ohne Datum:   {s['no_date']}   unsicheres Datum: {s['uncertain']}")
    if s["months"]:
        print("  Monate:")
        for k, v in s["months"].items():
            print(f"    {month_label(k):<16} {v}")
    if s["quality"] or s["marked"]:
        q = ", ".join(f"{REASON_LABEL[k]}: {v}" for k, v in s["quality"].items())
        print(f"  Qualität → _Aussortiert: {q or '0'}; nur markiert (Nachtaufnahme): {s['marked']}")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] == "gui":
        from .gui.app import run_gui
        return run_gui(argv[1] if len(argv) > 1 else None)

    ap = argparse.ArgumentParser(prog="fotosortierer", description=f"{APP_NAME} {APP_VERSION}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("ordner", type=Path)
        p.add_argument("--ohne-sortieren", action="store_true", help="Phase 1+2 abschalten")
        p.add_argument("--ohne-qualitaet", action="store_true", help="Phase 3 abschalten")
        p.add_argument("--keine-unterordner", action="store_true")
        p.add_argument("--ohne-datum-ordner", action="store_true",
                       help="Dateien ohne verlässliches Datum nach „Ohne Datum“ statt Änderungsdatum")
        p.add_argument("--empfindlichkeit", choices=SENSITIVITIES)
        p.add_argument("--ohne-exiftool", action="store_true", help="nur eingebauten Metadaten-Leser nutzen")

    p = sub.add_parser("analyse", help="Trockenlauf: zeigt, was passieren würde")
    common(p)
    p.add_argument("--csv", type=Path, help="Liste als CSV exportieren")
    p = sub.add_parser("sortieren", help="Phase 1–3 ausführen")
    common(p)
    p.add_argument("--ja", action="store_true", help="ohne Rückfrage ausführen")
    p = sub.add_parser("aehnliche", help="Gruppen ähnlicher Fotos auflisten (Auswahl in der Oberfläche)")
    common(p)
    p = sub.add_parser("diagnose", help="Prüft, ob ExifTool gefunden wird und startet")
    p.add_argument("--ausgabe", type=Path, help="Bericht zusätzlich in diese Datei schreiben")
    p = sub.add_parser("laeufe", help="Protokollierte Läufe anzeigen")
    p.add_argument("ordner", type=Path)
    p = sub.add_parser("rueckgaengig", help="Lauf zurückspielen")
    p.add_argument("ordner", type=Path)
    p.add_argument("--lauf", type=int, help="Lauf-Nr. (Standard: letzter)")
    args = ap.parse_args(argv)

    if args.cmd == "diagnose":
        from .metadata import diagnose
        text = f"{APP_NAME} {APP_VERSION}\n" + diagnose()
        print(text)
        if args.ausgabe:
            args.ausgabe.write_text(text + "\n", encoding="utf-8")
        return 0 if "ExifTool: nicht gefunden" not in text and "startet nicht" not in text else 3

    root = args.ordner.expanduser()
    if not root.is_dir():
        print(f"Ordner nicht gefunden: {root}", file=sys.stderr)
        return 2

    if args.cmd in ("laeufe", "rueckgaengig"):
        session = Session(root, progress=_progress)
        try:
            runs = session.journal.runs()
            if args.cmd == "laeufe":
                for r in runs:
                    print(f"Lauf {r['id']:>3}  {r['started']}  {r['status']:<9} {r['moves']} Verschiebungen")
                return 0
            if not runs:
                print("Keine Läufe protokolliert.")
                return 0
            rid = args.lauf or runs[0]["id"]
            count, errs = session.undo_run(rid)
            print(f"Lauf {rid}: {count} Dateien zurückverschoben.")
            for e in errs:
                print("  Hinweis:", e)
            return 0
        finally:
            session.close()

    session = Session(root, _settings(args), progress=_progress, use_exiftool=not args.ohne_exiftool)
    try:
        for r in session.journal.interrupted_runs():
            print(f"Hinweis: Lauf {r['id']} wurde unterbrochen. Zurückspielen mit "
                  f"„rueckgaengig --lauf {r['id']}“; ein neuer Lauf setzt die Sortierung fort.")
            session.journal.finish_run(r["id"], "aborted")
        session.analyze()
        if args.cmd == "aehnliche":
            groups = session.similar_groups()
            for i, g in enumerate(groups, 1):
                print(f"Gruppe {i}:")
                for c in g.members:
                    mark = "★" if c.id == g.best else " "
                    print(f"  {mark} {c.payload.primary.relative_to(session.root)}  Schärfe {c.sharp:.0f}")
            print(f"{len(groups)} Gruppen. Auswahl der zu behaltenden Bilder in der Oberfläche.")
            return 0
        need = session.cameras_needing_calibration() if session.settings.phase_quality else []
        if need:
            print("Hinweis: noch nicht kalibriert (Standardwerte): " + ", ".join(need)
                  + ". Kalibrieren in der Oberfläche unter Einstellungen → Neu kalibrieren.")
        session.build_plan()
        print_summary(session)
        if args.cmd == "analyse":
            if args.csv:
                session.plan.export_csv(args.csv, session.root)
                print(f"Liste gespeichert: {args.csv}")
            return 0
        if not args.ja:
            if input("\nAusführen? [j/N] ").strip().lower() not in ("j", "ja", "y", "yes"):
                print("Abgebrochen – nichts verschoben.")
                return 0
        session.execute()
        rep = session.report()
        print(f"\nLauf {rep['run_id']}: {rep['files_moved']} Dateien verschoben "
              f"({rep['sorted_units']} einsortiert, {rep['duplicates']} Duplikate, "
              f"{rep['quality']} aussortiert).")
        for e in rep["errors"]:
            print("  Fehler:", e)
        print(f"Rückgängig: fotosortierer rueckgaengig \"{session.root}\" --lauf {rep['run_id']}")
        return 0
    except Cancelled:
        print("Abgebrochen.")
        return 1
    except KeyboardInterrupt:
        print("\nAbgebrochen – bereits Verschobenes bleibt protokolliert.")
        return 1
    finally:
        session.close()
