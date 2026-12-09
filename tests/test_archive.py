"""Archiwum pomiarów — zapis, wyszukiwanie i wierność odtworzenia danych.

Uruchomienie samodzielne:
    python tests/test_archive.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spektrometryka.archive import ArchiveStore  # noqa: E402
from spektrometryka.models import SpectrumRecord  # noqa: E402


def _store(folder: Path) -> ArchiveStore:
    return ArchiveStore(folder / "archiwum.db")


def _sample_record() -> SpectrumRecord:
    wavelength = np.arange(380.0, 781.0, 2.5)
    return SpectrumRecord(
        file_path=Path("/dane/próbka-żółć.txt"),
        sample_name="próbka-żółć",
        unit="mW/m^2/nm",
        metadata={"klucz": "wartość z ogonkami ąęś"},
        status={"device type": "GL SPECTIS 1.0", "integration time": "2316811"},
        wavelength_nm=wavelength,
        value=np.exp(-((wavelength - 550.0) ** 2) / (2 * 40.0 ** 2)),
    )


def test_record_survives_serialisation_roundtrip() -> None:
    """Widmo zapisane w archiwum musi wrócić bez zmiany wartości.

    Archiwum osadza widma jako JSON, więc tablice przechodzą przez listy. Utrata
    precyzji albo pól opisowych ujawniłaby się dopiero przy odtwarzaniu sesji.
    """
    original = _sample_record()
    restored = SpectrumRecord.from_dict(original.to_dict())

    assert restored.sample_name == original.sample_name
    assert restored.unit == original.unit
    assert restored.metadata == original.metadata
    assert restored.status == original.status
    assert np.array_equal(restored.wavelength_nm, original.wavelength_nm)
    assert np.array_equal(restored.value, original.value)
    assert str(restored.file_path) == str(original.file_path)


def test_saved_measurement_is_returned_unchanged() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        store = _store(folder)

        identifier = store.save_measurement(
            name="pomiar ąęś", comment="uwagi żółć", output_dir=str(folder),
            config={"operation": "smooth", "smooth_window_nm": 12.5},
            file_paths=["/dane/a.txt", "/dane/b.txt"],
            selected_paths=["/dane/a.txt"],
        )

        entry = store.get_measurement(identifier)
        assert entry is not None
        assert entry.name == "pomiar ąęś"
        assert entry.comment == "uwagi żółć"

        import json
        assert json.loads(entry.config_json)["smooth_window_nm"] == 12.5
        assert json.loads(entry.file_paths_json) == ["/dane/a.txt", "/dane/b.txt"]


def test_search_matches_name_and_comment() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        store = _store(Path(tmp))
        store.save_measurement(name="partia alfa", comment="pierwsza", output_dir="",
                               config={}, file_paths=[], selected_paths=[])
        store.save_measurement(name="partia beta", comment="druga", output_dir="",
                               config={}, file_paths=[], selected_paths=[])

        assert len(store.list_measurements(search="alfa")) == 1
        assert len(store.list_measurements(search="partia")) == 2
        assert len(store.list_measurements(search="druga")) == 1
        assert len(store.list_measurements(search="ALFA")) == 1, "Szukanie ma ignorować wielkość liter"
        assert len(store.list_measurements(search="nie ma")) == 0


def test_search_treats_wildcards_as_literal_text() -> None:
    """Znaki % i _ w zapytaniu to zwykłe znaki, a nie wzorce dopasowania.

    W składni SQL LIKE mają one znaczenie specjalne, więc bez zabezpieczenia
    wpisanie '%' wyświetliłoby wszystkie wpisy zamiast żadnego.
    """
    with tempfile.TemporaryDirectory() as tmp:
        store = _store(Path(tmp))
        store.save_measurement(name="pomiar 50%", comment="", output_dir="",
                               config={}, file_paths=[], selected_paths=[])
        store.save_measurement(name="pomiar zwykly", comment="", output_dir="",
                               config={}, file_paths=[], selected_paths=[])

        assert len(store.list_measurements(search="50%")) == 1
        assert len(store.list_measurements(search="%")) == 1, (
            "Sam znak % dopasował wszystko — jest traktowany jako wzorzec"
        )
        assert len(store.list_measurements(search="_")) == 0, (
            "Znak _ dopasował dowolny znak — jest traktowany jako wzorzec"
        )


def test_rename_and_comment_are_persisted() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        store = _store(Path(tmp))
        identifier = store.save_measurement(name="stara", comment="stary", output_dir="",
                                            config={}, file_paths=[], selected_paths=[])

        store.rename_measurement(identifier, "nowa nazwa")
        store.update_comment(identifier, "nowy komentarz")

        entry = store.get_measurement(identifier)
        assert entry is not None
        assert entry.name == "nowa nazwa"
        assert entry.comment == "nowy komentarz"


def test_delete_removes_only_the_selected_entry() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        store = _store(Path(tmp))
        first = store.save_measurement(name="pierwsza", comment="", output_dir="",
                                       config={}, file_paths=[], selected_paths=[])
        second = store.save_measurement(name="druga", comment="", output_dir="",
                                        config={}, file_paths=[], selected_paths=[])

        store.delete_measurement(first)

        assert store.get_measurement(first) is None
        assert store.get_measurement(second) is not None
        assert len(store.list_measurements()) == 1


def test_embedded_spectra_survive_export_and_import() -> None:
    """Widma osadzone w archiwum muszą przetrwać eksport do ZIP i powrót."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        store = _store(folder)
        original = _sample_record()

        identifier = store.save_measurement(
            name="z widmami", comment="", output_dir=str(folder),
            config={}, file_paths=[str(original.file_path)],
            selected_paths=[str(original.file_path)],
            spectra_data={str(original.file_path): original.to_dict()},
        )

        archive_path = folder / "eksport.zip"
        store.export_to_zip(identifier, archive_path)
        imported = store.import_from_zip(archive_path)

        entry = store.get_measurement(imported)
        assert entry is not None

        import json
        payload = json.loads(entry.spectra_data_json)
        restored = SpectrumRecord.from_dict(payload[str(original.file_path)])

        assert np.allclose(restored.value, original.value)
        assert restored.status == original.status


def test_store_reopens_existing_database() -> None:
    """Ponowne otwarcie bazy nie może gubić ani duplikować wpisów."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)

        first_session = _store(folder)
        first_session.save_measurement(name="zapis", comment="", output_dir="",
                                       config={}, file_paths=[], selected_paths=[])

        second_session = _store(folder)
        assert len(second_session.list_measurements()) == 1


def test_newest_entry_comes_first_even_within_one_second() -> None:
    """Lista archiwum ma zaczynać się od najnowszego wpisu.

    Data zapisu ma dokładność jednej sekundy, więc dwa pomiary zapisane szybko
    po sobie mają ją identyczną. Samo sortowanie po dacie ustawiało je wtedy
    w kolejności przypadkowej — w praktyce od najstarszego, czyli odwrotnie niż
    obiecuje lista.
    """
    with tempfile.TemporaryDirectory() as tmp:
        store = _store(Path(tmp))
        for numer in range(4):
            store.save_measurement(name=f"pomiar {numer}", comment="", output_dir="",
                                   config={}, file_paths=[], selected_paths=[])

        nazwy = [entry.name for entry in store.list_measurements()]
        assert nazwy == [f"pomiar {n}" for n in (3, 2, 1, 0)], (
            f"najnowszy wpis nie jest pierwszy: {nazwy}"
        )


def test_broken_files_are_rejected_with_a_readable_reason() -> None:
    """Import cudzego albo uszkodzonego pliku ma mówić, co jest nie tak.

    Okno pokazuje użytkownikowi treść błędu, więc musi ona wskazywać przyczynę,
    a nie kończyć się zrzutem stosu.
    """
    import json
    import zipfile

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        store = _store(folder)

        przypadki = []

        nie_zip = folder / "nie_zip.zip"
        nie_zip.write_text("to nie jest archiwum", encoding="utf-8")
        przypadki.append((nie_zip, "not a valid ZIP"))

        bez_wpisu = folder / "bez_wpisu.zip"
        with zipfile.ZipFile(bez_wpisu, "w") as zf:
            zf.writestr("cokolwiek.txt", "abc")
        przypadki.append((bez_wpisu, "does not contain"))

        zly_json = folder / "zly_json.zip"
        with zipfile.ZipFile(zly_json, "w") as zf:
            zf.writestr("measurement.json", "{to nie jest json")
        przypadki.append((zly_json, "malformed"))

        obcy_format = folder / "obcy_format.zip"
        with zipfile.ZipFile(obcy_format, "w") as zf:
            zf.writestr("measurement.json", json.dumps({"format": "spectrosoft-archive/9"}))
        przypadki.append((obcy_format, "Unsupported archive format"))

        bez_nazwy = folder / "bez_nazwy.zip"
        with zipfile.ZipFile(bez_nazwy, "w") as zf:
            zf.writestr("measurement.json", json.dumps({
                "format": "spectrosoft-archive-v1",
                "metadata": {"comment": "bez nazwy"},
            }))
        przypadki.append((bez_nazwy, "missing measurement metadata"))

        from spektrometryka import i18n

        poprzedni = i18n.get_language()
        try:
            # Fragmenty z wersji angielskiej komunikatów
            i18n.set_language("en")
            for plik, oczekiwany_fragment in przypadki:
                try:
                    store.import_from_zip(plik)
                except ValueError as exc:
                    assert oczekiwany_fragment in str(exc), (
                        f"{plik.name}: komunikat nie mówi, co jest nie tak: {exc}"
                    )
                else:
                    raise AssertionError(f"{plik.name}: import przeszedł, a nie powinien")

            # Okno pokazuje ten komunikat wprost — musi być w języku okna, a nie
            # zawsze po angielsku
            i18n.set_language("pl")
            try:
                store.import_from_zip(nie_zip)
            except ValueError as exc:
                assert "nie jest poprawnym archiwum ZIP" in str(exc), exc
        finally:
            i18n.set_language(poprzedni)

        assert store.list_measurements() == [], "uszkodzony plik zostawił wpis w archiwum"


def test_database_from_an_older_version_still_opens() -> None:
    """Baza sprzed dołożenia kolumny na widma ma się otwierać i przyjmować zapisy.

    Kto używał programu wcześniej, ma na dysku bazę bez tej kolumny. Program
    dokłada ją przy otwarciu, a stare wpisy mają po prostu puste widma.
    """
    import sqlite3

    with tempfile.TemporaryDirectory() as tmp:
        sciezka = Path(tmp) / "archiwum.db"
        polaczenie = sqlite3.connect(sciezka)
        polaczenie.execute(
            """CREATE TABLE measurements (
                id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
                comment TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
                output_dir TEXT NOT NULL, config_json TEXT NOT NULL,
                file_paths_json TEXT NOT NULL, selected_paths_json TEXT NOT NULL)"""
        )
        polaczenie.execute(
            "INSERT INTO measurements (name, comment, created_at, output_dir, "
            "config_json, file_paths_json, selected_paths_json) VALUES (?,?,?,?,?,?,?)",
            ("sprzed aktualizacji", "", "2026-06-01T10:00:00", "", "{}", "[]", "[]"),
        )
        polaczenie.commit()
        polaczenie.close()

        store = ArchiveStore(sciezka)
        wpisy = store.list_measurements()
        assert len(wpisy) == 1, f"stara baza zgubiła wpisy: {len(wpisy)}"
        assert wpisy[0].name == "sprzed aktualizacji"
        assert wpisy[0].spectra_data_json == "{}", (
            f"stary wpis powinien mieć puste widma, ma {wpisy[0].spectra_data_json[:40]!r}"
        )
        assert store.save_measurement(name="po aktualizacji", comment="", output_dir="",
                                      config={}, file_paths=[], selected_paths=[]) > 0


def test_unusual_names_survive_and_do_not_break_the_database() -> None:
    """Nazwa pomiaru pochodzi od użytkownika, więc może zawierać cokolwiek."""
    dziwne = [
        ("cudzysłowy \"i\" 'apostrofy'", "komentarz z 'apostrofem'"),
        ("ukośniki \\ i / oraz %_", "znaki wieloznaczne: % _ \\"),
        ("emoji 🔬📈", "ogonki ąćęłńóśźż i ÄÖÜ"),
        ("bardzo długa " + "a" * 500, "b" * 2000),
        ("nazwa\nw dwóch wierszach", "komentarz\nwielowierszowy"),
        ("'; DROP TABLE measurements; --", "próba wstrzyknięcia"),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        store = _store(Path(tmp))
        numery = [
            store.save_measurement(name=nazwa, comment=komentarz, output_dir="",
                                   config={}, file_paths=[], selected_paths=[])
            for nazwa, komentarz in dziwne
        ]

        assert len(store.list_measurements()) == len(dziwne), (
            "tabela ucierpiała na nietypowych nazwach"
        )
        for numer, (nazwa, komentarz) in zip(numery, dziwne):
            wpis = store.get_measurement(numer)
            assert wpis.name == nazwa, f"nazwa zmieniona: {wpis.name[:30]!r}"
            assert wpis.comment == komentarz, f"komentarz zmieniony: {wpis.comment[:30]!r}"

        assert len(store.list_measurements(search="🔬")) == 1, "szukanie po emoji zawodzi"


def test_missing_entries_are_handled_without_crashing() -> None:
    """Operacje na wpisie, którego już nie ma — usuniętym w innym oknie."""
    with tempfile.TemporaryDirectory() as tmp:
        store = _store(Path(tmp))
        assert store.get_measurement(99999) is None
        store.delete_measurement(99999)
        store.rename_measurement(99999, "cokolwiek")
        store.update_comment(99999, "cokolwiek")

        try:
            store.export_to_zip(99999, Path(tmp) / "x.zip")
        except ValueError:
            pass
        else:
            raise AssertionError("eksport nieistniejącego wpisu powinien zgłosić błąd")


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - archiwum zachowuje dane bez zmian.")
