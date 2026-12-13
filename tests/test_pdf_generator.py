"""Tests für PDF-Erzeugung, fortlaufenden Zähler, Statistik und Verlauf."""

import json

import pytest

import core.pdf_generator as pg


def test_counter_starts_at_one_without_file():
    assert pg.get_last_number() == 0
    assert pg.get_next_number() == 1


def test_counter_reads_existing_value(isolated_paths):
    pg.KURBAN_COUNTER_FILE.write_text('{"counter": 3}', encoding="utf-8")
    assert pg.get_next_number() == 4


def test_counter_never_goes_backwards():
    pg.save_last_number(38)
    pg.save_last_number(5)
    assert pg.get_last_number() == 38


def test_broken_counter_file_does_not_crash():
    pg.KURBAN_COUNTER_FILE.write_text("{kaputt", encoding="utf-8")
    assert pg.get_last_number() == 0


def test_generate_pdf_with_start_number():
    path = pg.generate_kurban_pdf([("Ali_Kaya *Test*", "ADAK"), ("Zeynep", "VACİP")], start_number=37)

    assert path.exists() and path.stat().st_size > 0
    assert path.parent == pg.PDFS_DIR
    assert path.name.startswith("Kurban_Liste_037-038_")

    history = json.loads(pg.KURBAN_HISTORY_FILE.read_text(encoding="utf-8"))
    assert history[-1]["start_number"] == 37
    assert history[-1]["end_number"] == 38
    assert [e["number"] for e in history[-1]["entries"]] == [37, 38]

    stats = pg.get_statistics()
    assert stats["total_pdfs"] == 1
    assert stats["total_entries"] == 2
    assert stats["per_type"] == {"ADAK": 1, "VACİP": 1}


def test_stats_text_shows_last_number():
    pg.generate_kurban_pdf([("A", "ADAK")])
    pg.save_last_number(12)
    assert "Letzte vergebene Nummer: 12" in pg.get_stats_text()


@pytest.mark.parametrize(
    "entries, start, message",
    [
        ([], 1, "Mindestens ein Eintrag"),
        ([("A", "ADAK")] * 8, 1, "Maximal 7"),
        ([("A", "FALSCH")], 1, "Ungültiger Kurban-Typ"),
        ([("A", "ADAK")], 0, "Startnummer"),
    ],
)
def test_invalid_input_is_rejected(entries, start, message):
    with pytest.raises(ValueError, match=message):
        pg.generate_kurban_pdf(entries, start_number=start)
    assert not pg.KURBAN_STATS_FILE.exists(), "Statistik darf bei Fehlern nicht hochzählen"


def test_json_is_written_atomically(isolated_paths):
    pg.save_last_number(7)
    assert not list(isolated_paths.pdfs.glob("*.tmp")), "keine Temp-Dateien übrig"
    assert json.loads(pg.KURBAN_COUNTER_FILE.read_text(encoding="utf-8"))["counter"] == 7
