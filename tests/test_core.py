from datetime import datetime
from pathlib import Path

import pytest

from fotosortierer.calibration import Profiles, agreement, fit, select_samples
from fotosortierer.classify import classify
from fotosortierer.config import SIMILAR_LEVELS, Settings, Thresholds, similar_level_index
from fotosortierer.fileops import NameReservations, safe_move
from fotosortierer.metadata import Meta, date_from_filename, mp4_creation_time, parse_exif_date
from fotosortierer.pipeline import Session
from fotosortierer.scanner import group_units
from fotosortierer.similarity import Candidate, find_groups

from conftest import make_mp4


def tree(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*")
            if p.is_file() and ".fotosortierer" not in p.parts}


# ---------------------------------------------------------------- Datum

def test_parse_exif_date():
    assert parse_exif_date("2025:07:14 18:30:12") == datetime(2025, 7, 14, 18, 30, 12)
    assert parse_exif_date("2025:07:14 18:30:12+02:00") == datetime(2025, 7, 14, 18, 30, 12)
    assert parse_exif_date("0000:00:00 00:00:00") is None
    assert parse_exif_date(None) is None


@pytest.mark.parametrize("name,expected", [
    ("IMG_20250714_183012.jpg", datetime(2025, 7, 14, 18, 30, 12)),
    ("Screenshot 2025-07-14 at 18.30.12.png", datetime(2025, 7, 14, 18, 30, 12)),
    ("Bildschirmfoto 2025-07-14 um 18.30.12.png", datetime(2025, 7, 14, 18, 30, 12)),
    ("VID-20250714-WA0001.mp4", datetime(2025, 7, 14)),
    ("IMG_0001.JPG", None),
    ("P1000123.JPG", None),
])
def test_date_from_filename(name, expected):
    assert date_from_filename(name) == expected


def test_mp4_creation_time(tmp_path):
    p = tmp_path / "a.mp4"
    make_mp4(p, datetime(2025, 8, 1, 10, 0, 0))
    dt = mp4_creation_time(p)
    assert dt is not None and dt.date() == datetime(2025, 8, 1).date()


# ---------------------------------------------------------------- Klassifizieren

def test_classify_rules():
    cam = Meta(make="Apple", model="iPhone 15", date_original=datetime(2025, 1, 1))
    assert classify(Path("a.MOV"), Meta()) == "video"
    assert classify(Path("Screenshot 1.jpg"), cam) == "screenshot"
    assert classify(Path("IMG_1.PNG"), Meta(width=1170, height=2532)) == "screenshot"
    assert classify(Path("x.jpg"), Meta(width=1920, height=1080)) == "screenshot"
    assert classify(Path("IMG_1.HEIC"), cam) == "photo"
    assert classify(Path("P1.RW2"), Meta(make="Panasonic", model="DC-S5M2")) == "photo"
    assert classify(Path("x.jpg"), Meta(width=500, height=500)) == "unknown"
    assert classify(Path("notes.txt"), Meta()) == "unknown"


def test_grouping(tmp_path):
    names = ["IMG_1.HEIC", "IMG_1.MOV", "IMG_1.AAE", "P1.JPG", "P1.RW2", "P2.RW2", "P2.xmp",
             "VID.mov", "a.txt", "lonely.aae"]
    paths = [tmp_path / n for n in names]
    units = {u.primary.name: sorted(c.name for c in u.companions) for u in group_units(paths)}
    assert units["IMG_1.HEIC"] == ["IMG_1.AAE", "IMG_1.MOV"]
    assert units["P1.JPG"] == ["P1.RW2"]
    assert units["P2.RW2"] == ["P2.xmp"]
    assert units["VID.mov"] == []
    assert "a.txt" in units and "lonely.aae" in units


# ---------------------------------------------------------------- Dateien

def test_name_reservations(tmp_path):
    d = tmp_path / "ziel"
    d.mkdir()
    (d / "A.JPG").write_bytes(b"x")
    res = NameReservations(sha_of=lambda p: "sha-existing")
    paths, dup = res.resolve(d, ["A.JPG", "A.RW2"], "other")
    assert not dup and [p.name for p in paths] == ["A_1.JPG", "A_1.RW2"]
    paths, dup = res.resolve(d, ["A.JPG"], "sha-existing")
    assert dup


def test_safe_move_never_overwrites(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_text("1")
    b.write_text("2")
    with pytest.raises(Exception):
        safe_move(a, b)
    assert a.read_text() == "1" and b.read_text() == "2"


def test_safe_move_cross_device(tmp_path, monkeypatch):
    import os
    a = tmp_path / "a.jpg"
    a.write_bytes(b"data" * 1000)
    dst = tmp_path / "sub" / "a.jpg"

    def fake_rename(src, dst_):
        if str(src).endswith("a.jpg") and not str(src).endswith("tmp"):
            raise OSError(18, "Invalid cross-device link")
        return real_rename(src, dst_)

    real_rename = os.rename
    monkeypatch.setattr(os, "rename", fake_rename)
    safe_move(a, dst)
    assert not a.exists() and dst.read_bytes() == b"data" * 1000


# ---------------------------------------------------------------- Gesamtablauf

@pytest.mark.parametrize("use_exiftool", [True, False])
def test_full_run_and_undo(sample_dir, use_exiftool):
    before = tree(sample_dir)
    s = Session(sample_dir, Settings(workers=1), use_exiftool=use_exiftool)
    s.analyze()
    plan = s.build_plan()
    summ = plan.summary()
    assert tree(sample_dir) == before, "Trockenlauf darf nichts verschieben"
    assert summ["videos"] == 1 and summ["screenshots"] == 2 and summ["duplicates"] == 1
    s.execute()
    after = tree(sample_dir)
    assert "Fotos/2025/07 Juli/IMG_0001.JPG" in after
    assert "Fotos/2025/07 Juli/IMG_0001_1.JPG" in after          # Namenskonflikt, anderer Inhalt
    assert "_Aussortiert/IMG_0001.JPG" in after                   # exaktes Duplikat
    assert {"Fotos/2025/07 Juli/IMG_0200.JPG", "Fotos/2025/07 Juli/IMG_0200.MOV",
            "Fotos/2025/07 Juli/IMG_0200.AAE"} <= after           # Live Photo beisammen
    assert "Videos/2025/08 August/VID_20250801_120000.mp4" in after
    assert "Screenshots/IMG_0100.PNG" in after
    assert {"notizen.txt", "bild_ohne_alles.jpg"} <= after        # Unbekannt bleibt liegen
    assert {"_Aussortiert/IMG_0003.JPG", "_Aussortiert/IMG_0004.JPG", "_Aussortiert/IMG_0005.JPG"} <= after
    assert "Fotos/2025/06 Juni/IMG_0006.JPG" in after             # Nachtaufnahme nur markiert
    if use_exiftool and s.reader.exiftool:
        assert {"Fotos/2024/12 Dezember/P1000123.JPG", "Fotos/2024/12 Dezember/P1000123.RW2"} <= after

    # Fehltreffer zurückholen
    e = next(e for e in s.quality_entries() if e.rejected and e.unit.primary.name == "IMG_0005.JPG")
    assert s.restore_quality([e]) == 1
    assert "Fotos/2025/06 Juni/IMG_0005.JPG" in tree(sample_dir)

    # Ähnliche Bilder
    groups = s.similar_groups()
    assert len(groups) == 1
    g = groups[0]
    names = {c.payload.primary.name for c in g.members}
    assert names == {"IMG_0001.JPG", "IMG_0002.JPG"}
    s.apply_similar(g, {g.best})
    assert len([p for p in tree(sample_dir) if p.startswith("_Aussortiert/IMG_000")]) >= 4
    assert s.similar_groups() == []       # entschiedene Gruppe kommt nicht wieder

    count, errs = s.undo_run()
    assert not errs
    assert tree(sample_dir) == before
    assert not (sample_dir / "Fotos").exists()
    s.close()


def test_second_run_uses_cache_and_skips_sorted(sample_dir):
    s = Session(sample_dir, Settings(workers=1, phase_quality=False))
    s.analyze()
    s.build_plan()
    s.execute()
    s.close()
    s2 = Session(sample_dir, Settings(workers=1, phase_quality=False))
    s2.analyze()
    plan = s2.build_plan()
    # nur die liegen gebliebenen unbekannten Dateien
    assert plan.entries == [] and len(plan.unknown) == 2
    s2.close()


def test_interrupted_run_rollback(sample_dir):
    s = Session(sample_dir, Settings(workers=1))
    s.analyze()
    s.build_plan()
    before = tree(sample_dir)
    # Absturz simulieren: nach 3 Einheiten Abbruch
    calls = {"n": 0}

    def progress(phase, done, total, cur):
        if phase == "Dateien verschieben":
            calls["n"] += 1
            if calls["n"] > 3:
                s.control.cancel()

    s.progress = progress
    from fotosortierer.pipeline import Cancelled
    with pytest.raises(Cancelled):
        s.execute()
    assert s.journal.runs()[0]["status"] == "aborted"
    s.undo_run()
    assert tree(sample_dir) == before
    s.close()


# ---------------------------------------------------------------- Kalibrierung / Ähnlichkeit

def test_calibration_fit_learns():
    samples = []
    for i in range(10):
        samples.append({"id": f"d{i}", "mean": 50 + i, "dark": 0.6, "clip": 0.0, "sharp": 300, "label": "dark"})
        samples.append({"id": f"g{i}", "mean": 120, "dark": 0.1, "clip": 0.01, "sharp": 300 + i, "label": "good"})
        samples.append({"id": f"b{i}", "mean": 120, "dark": 0.1, "clip": 0.01, "sharp": 150 + i, "label": "blur"})
    default_hits = agreement(samples, Thresholds())
    th, hits = fit(samples)
    assert hits == len(samples) > default_hits
    assert th.dark_mean > 59 and 159 < th.blur_sharp <= 300


def test_select_samples_and_profiles(tmp_path):
    items = [{"id": str(i), "mean": i, "dark": 0.0, "clip": 0.0, "sharp": 1000 - i} for i in range(200)]
    sel = select_samples(items, 40)
    assert len(sel) == 40 and len({s["id"] for s in sel}) == 40
    assert any(s["mean"] < 10 for s in sel)
    p = Profiles(tmp_path)
    p.store("Apple iPhone 15", Thresholds(dark_mean=55), [], 0)
    assert Profiles(tmp_path).thresholds("Apple iPhone 15").dark_mean == 55
    assert Profiles(tmp_path).thresholds("Unbekannt").dark_mean == Thresholds().dark_mean


def test_similarity_only_same_day():
    d1, d2 = datetime(2025, 1, 1).date(), datetime(2025, 1, 2).date()
    m = {"mean": 128, "clip": 0, "dark": 0}
    cands = [Candidate("a", d1, 0b1111, 100, 10, m), Candidate("b", d1, 0b1110, 200, 10, m),
             Candidate("c", d2, 0b1111, 100, 10, m), Candidate("d", d1, (1 << 63) - 1, 100, 10, m)]
    groups = find_groups(cands, 8)
    assert len(groups) == 1
    assert {c.id for c in groups[0].members} == {"a", "b"} and groups[0].best == "b"


def test_sensitivity_direction():
    base = Thresholds()
    strict, lenient = base.adjusted("streng"), base.adjusted("locker")
    assert strict.dark_mean > base.dark_mean > lenient.dark_mean
    assert strict.blur_sharp > base.blur_sharp > lenient.blur_sharp
    assert strict.bright_mean < base.bright_mean < lenient.bright_mean


def test_similar_standalone_and_regroup(sample_dir):
    """Nur „Ähnliche Bilder“: ohne Sortieren direkt im Ordner, Ähnlichkeit nachträglich änderbar."""
    before = tree(sample_dir)
    s = Session(sample_dir, Settings(workers=1))
    groups = s.similar_groups(standalone=True)
    assert tree(sample_dir) == before, "Suchen allein darf nichts verschieben"
    names = [{c.payload.primary.name for c in g.members} for g in groups]
    assert {"IMG_0001.JPG", "IMG_0002.JPG"} in names
    # strengste Stufe findet nicht mehr als die großzügigste
    strict = s.regroup_similar(SIMILAR_LEVELS[0][1])
    loose = s.regroup_similar(SIMILAR_LEVELS[-1][1])
    assert sum(len(g.members) for g in strict) <= sum(len(g.members) for g in loose)
    assert s.settings.similar_threshold == SIMILAR_LEVELS[-1][1]
    g = next(g for g in s.regroup_similar(8)
             if {"IMG_0001.JPG", "IMG_0002.JPG"} <= {c.payload.primary.name for c in g.members})
    s.apply_similar(g, {g.best})
    assert any(p.startswith("_Aussortiert/IMG_000") for p in tree(sample_dir))
    # Verschobenes und Entschiedenes taucht beim Neu-Gruppieren nicht wieder auf
    for g2 in s.regroup_similar(SIMILAR_LEVELS[-1][1]):
        assert all(c.payload.primary.exists() for c in g2.members)
        assert {c.id for c in g2.members} != {c.id for c in g.members}
    count, errs = s.undo_run()
    assert not errs and tree(sample_dir) == before
    s.close()


def test_similar_level_index():
    assert [similar_level_index(t) for t in (0, 4, 7, 8, 10, 12, 30)] == [0, 0, 1, 1, 1, 2, 2]


def test_review_keep_reject_and_undo(sample_dir):
    """„Fotos sichten“: Aussortieren verschiebt sofort, Behalten holt zurück, Gesichtetes wird übersprungen."""
    before = tree(sample_dir)
    s = Session(sample_dir, Settings(workers=1))
    entries = s.review_entries()
    assert tree(sample_dir) == before, "Einlesen allein darf nichts verschieben"
    names = [e.unit.primary.name for e in entries]
    assert "IMG_0001.JPG" in names and "VID_20250801_120000.mp4" not in names
    assert "bild_ohne_alles.jpg" in names, "auch unbekannte Bilder werden vorgelegt"
    assert "notizen.txt" not in names
    assert all(e.unit.sha for e in entries)
    dates = [e.unit.date for e in entries if e.unit.date]
    assert dates == sorted(dates)

    unknown = next(e for e in entries if e.unit.primary.name == "bild_ohne_alles.jpg")
    assert entries[-1] is unknown, "ohne Datum ans Ende"
    first, second, third = entries[0], entries[1], entries[2]
    assert s.review_reject(first) and first.rejected
    assert first.location[0].parent == sample_dir / "_Aussortiert"
    assert not first.unit.primary.exists()
    assert s.review_keep(second) and not second.rejected
    assert s.review_reject(third)
    # Meinung geändert: zurückholen
    assert s.review_keep(third) and not third.rejected and third.unit.primary.exists()
    assert s.report()["review"] == 1

    # erneutes Sichten: Entschiedenes kommt nicht wieder, Aussortiertes liegt nicht mehr im Ordner
    rest = {e.unit.primary for e in s.review_entries()}
    assert not rest & {first.unit.primary, second.unit.primary, third.unit.primary}
    assert len(rest) == len(entries) - 3
    # unbekanntes Bild aussortieren und zurückholen
    assert s.review_reject(unknown) and (sample_dir / "_Aussortiert" / "bild_ohne_alles.jpg").exists()
    assert s.review_keep(unknown) and unknown.unit.primary.exists()

    count, errs = s.undo_run()
    assert not errs and tree(sample_dir) == before
    # nach dem Rückgängigmachen wird das zurückgeholte Foto wieder vorgelegt
    assert first.unit.primary in {e.unit.primary for e in s.review_entries()}
    s.journal.clear_reviewed()
    assert len(s.review_entries()) == len(entries)
    s.close()
