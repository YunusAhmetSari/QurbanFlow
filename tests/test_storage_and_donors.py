"""Tests für Aufräumen (Speicherplatz) und Spender-Ordner."""

import os
import time

import core.donor_manager as dm
from core.storage import cleanup_storage, free_space_gb

OLD = time.time() - 40 * 86400


def make(base, rel, age=OLD):
    path = base / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * 1000)
    os.utime(path, (age, age))
    return path


def test_cleanup_without_retention_keeps_raw_videos(isolated_paths):
    d = isolated_paths.donors
    temp_old = make(d, "_temp/42/flyer_1.jpg")
    temp_new = make(d, "_temp/42/flyer_2.jpg", age=time.time())
    fixed = make(d, "Ali 1/slaughter_1_fixed.mp4")
    render_rest = make(d, "Ali 1/.render_Ali_1/10_slaughter_01.mp4")
    raw = make(d, "Ali 1/slaughter_1.mp4")
    make(d, "Ali 1/Ali_1.mp4")

    result = cleanup_storage(d, retention_days=0)

    assert not temp_old.exists() and temp_new.exists()
    assert not fixed.exists()
    assert not render_rest.parent.exists(), "abgebrochener Render-Ordner wird entfernt"
    assert raw.exists()
    assert len(result.deleted) == 3 and result.freed_bytes == 3000


def test_cleanup_with_retention_deletes_only_old_raw_videos(isolated_paths):
    d = isolated_paths.donors
    raw = make(d, "Ali 1/slaughter_1.mp4")
    raw_old_name = make(d, "Archiv/Veli 1/slaughter.mp4")
    raw_dist = make(d, "Ali 1/distribution_2.mov")
    raw_recent = make(d, "Neu 1/slaughter_1.mp4", age=time.time())
    raw_no_final = make(d, "Ohne 1/slaughter_1.mp4")
    keep = [
        make(d, "Ali 1/Ali_1.mp4"),
        make(d, "Ali 1/flyer_1.jpg"),
        make(d, "Ali 1/Ali_1.jpg"),
        make(d, "Archiv/Veli 1/Veli_1.mp4"),
        make(d, "Neu 1/Neu_1.mp4"),
    ]

    cleanup_storage(d, retention_days=30)

    assert not raw.exists() and not raw_old_name.exists() and not raw_dist.exists()
    assert raw_recent.exists(), "jüngere Rohvideos bleiben"
    assert raw_no_final.exists(), "ohne fertiges Video wird nichts gelöscht"
    assert all(p.exists() for p in keep), "fertige Videos und Bilder bleiben immer"


def test_free_space_is_positive(isolated_paths):
    assert free_space_gb(isolated_paths.donors) > 0


def test_normalize_name():
    assert dm.normalize_name("  max   mustermann ") == "Max Mustermann"
    assert dm.normalize_name("***") == ""


def test_donor_folders_are_numbered(isolated_paths):
    p1, name, c1 = dm.create_donor_folder("max mustermann")
    p2, _, c2 = dm.create_donor_folder("Max Mustermann")
    assert name == "Max Mustermann"
    assert (p1.name, c1) == ("Max Mustermann 1", 1)
    assert (p2.name, c2) == ("Max Mustermann 2", 2)
