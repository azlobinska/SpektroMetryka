"""Archiwum od strony okna: zapisz, wczytaj, wyślij dalej.

Testy obok tego pliku sprawdzają bazę (`test_archive.py`) i układ okna
(`test_archive_window.py`). Tutaj chodzi o drogę, którą przechodzi człowiek:
wczytuje pomiary, zapisuje je do archiwum, wraca do nich innego dnia i wysyła
komuś plik ZIP. To ta droga decyduje, czy archiwum jest do czegokolwiek — a nie
była sprawdzana w całości.

Okna dialogowe podstawiam, bo pytają o nazwę, komentarz i miejsce zapisu.

Uruchomienie samodzielne:
    python tests/test_archive_roundtrip.py
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka.archive import ArchiveStore  # noqa: E402
from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402
from spektrometryka.i18n import set_language  # noqa: E402

_DANE = Path(__file__).resolve().parent.parent.parent / "zestaw 1"

# Odpowiedzi okien dialogowych i zebrane komunikaty
_ODPOWIEDZI: dict[str, object] = {}
_KOMUNIKATY: list[tuple[str, str]] = []


class _Kolejno:
    """Kolejne odpowiedzi na pytania o nazwę i komentarz."""

    def __init__(self, *wartosci: object) -> None:
        self._wartosci = list(wartosci)

    def __call__(self, *_a: object, **_k: object) -> object:
        return self._wartosci.pop(0) if self._wartosci else None


def _podstaw_dialogi() -> dict[str, object]:
    prawdziwe = {
        "askstring": simpledialog.askstring,
        "asksaveasfilename": filedialog.asksaveasfilename,
        "askopenfilename": filedialog.askopenfilename,
        "showinfo": messagebox.showinfo,
        "showwarning": messagebox.showwarning,
        "showerror": messagebox.showerror,
        "askyesno": messagebox.askyesno,
    }
    simpledialog.askstring = _Kolejno()
    filedialog.asksaveasfilename = lambda *a, **k: _ODPOWIEDZI.get("save", "")
    filedialog.askopenfilename = lambda *a, **k: _ODPOWIEDZI.get("open", "")
    messagebox.showinfo = lambda tytul, tresc="", **k: _KOMUNIKATY.append(("info", str(tresc)))
    messagebox.showwarning = lambda tytul, tresc="", **k: _KOMUNIKATY.append(("uwaga", str(tresc)))
    messagebox.showerror = lambda tytul, tresc="", **k: _KOMUNIKATY.append(("blad", str(tresc)))
    messagebox.askyesno = lambda *a, **k: _ODPOWIEDZI.get("yesno", True)
    return prawdziwe


def _przywroc_dialogi(prawdziwe: dict[str, object]) -> None:
    simpledialog.askstring = prawdziwe["askstring"]
    filedialog.asksaveasfilename = prawdziwe["asksaveasfilename"]
    filedialog.askopenfilename = prawdziwe["askopenfilename"]
    messagebox.showinfo = prawdziwe["showinfo"]
    messagebox.showwarning = prawdziwe["showwarning"]
    messagebox.showerror = prawdziwe["showerror"]
    messagebox.askyesno = prawdziwe["askyesno"]


def _zbuduj(folder: Path):
    set_language("pl")
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    root.withdraw()
    app = SpektroMetrykaApp(root)
    app.archive_store = ArchiveStore(folder / "archiwum.db")
    for _ in range(3):
        root.update()
    return root, app


def _zamknij(root, app) -> None:
    try:
        app.stop_ui_queue()
        root.update()
    except tk.TclError:
        pass
    root.destroy()


def _spektra(ile: int) -> list[Path]:
    return [p for p in sorted(_DANE.glob("*.txt")) if not p.name.startswith("CK")][:ile]


def test_saving_and_loading_restores_the_whole_working_state() -> None:
    """Zapis do archiwum i powrót do niego ma odtworzyć stan pracy.

    Nie tylko listę plików: także zaznaczenie i ustawienia przetwarzania, bo bez
    nich wyniki policzone po wczytaniu byłyby inne niż te sprzed zapisu.
    """
    pliki = _spektra(4)
    if not pliki:
        print("POMINIETO - brak danych pomiarowych")
        return
    prawdziwe = _podstaw_dialogi()
    with tempfile.TemporaryDirectory() as tmp:
        zbudowane = _zbuduj(Path(tmp))
        if zbudowane is None:
            _przywroc_dialogi(prawdziwe)
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = zbudowane
        try:
            app._load_paths(pliki)
            app.select_all()
            app.processing_smooth.set(True)
            app.smooth_window_nm.set(15.0)
            app.spectral_background.set(True)
            for _ in range(3):
                root.update()

            simpledialog.askstring = _Kolejno("Mój pomiar", "komentarz")
            app.zapisz_w_archiwum()
            for _ in range(2):
                root.update()

            wpisy = app.archive_store.list_measurements()
            assert len(wpisy) == 1, f"zapis nie utworzył wpisu ({len(wpisy)})"
            config = json.loads(wpisy[0].config_json)
            assert config["processing_smooth"] is True and config["processing_operation"] == "smooth"
            assert config["smooth_window_nm"] == 15.0
            assert len(json.loads(wpisy[0].spectra_data_json)) == len(pliki), (
                "archiwum zapisało same ścieżki, bez widm"
            )

            # Czyszczę stan tak, jak wyglądałby po ponownym uruchomieniu
            app.clear_selection()
            app.selected_files.clear()
            app.records_by_path.clear()
            app._odswiez_liste_plikow()
            app.processing_smooth.set(False)
            app.smooth_window_nm.set(10.0)
            app.spectral_background.set(False)
            app.open_archive_window()
            for _ in range(4):
                root.update()

            app.archive_tree.selection_set(app.archive_tree.get_children()[0])
            app.load_from_archive()
            for _ in range(3):
                root.update()

            assert len(app.selected_files) == len(pliki), (
                f"wczytano {len(app.selected_files)} z {len(pliki)} plików"
            )
            assert len(app._selected_list_keys) == len(pliki), "zaznaczenie nie wróciło"
            assert app.processing_smooth.get() is True, "ustawienia nie wróciły"
            assert abs(app.smooth_window_nm.get() - 15.0) < 1e-9
            assert app.spectral_background.get() is True
            assert len(app.records_by_path) == len(pliki), "widma nie wróciły do pamięci"
        finally:
            _zamknij(root, app)
            _przywroc_dialogi(prawdziwe)


def test_entry_still_opens_when_the_original_files_are_gone() -> None:
    """Wpis ma się otwierać także wtedy, gdy plików już nie ma na dysku.

    Po to archiwum trzyma widma w sobie: pomiary sprzed miesięcy bywają
    przeniesione albo skasowane, a wpis ma nadal coś pokazywać.
    """
    zrodla = _spektra(3)
    if not zrodla:
        return
    prawdziwe = _podstaw_dialogi()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        zbudowane = _zbuduj(folder)
        if zbudowane is None:
            _przywroc_dialogi(prawdziwe)
            return
        root, app = zbudowane
        try:
            kopie = folder / "kopie"
            kopie.mkdir()
            pliki = []
            for path in zrodla:
                cel = kopie / path.name
                shutil.copy2(path, cel)
                pliki.append(cel)

            app._load_paths(pliki)
            app.select_all()
            for _ in range(2):
                root.update()
            simpledialog.askstring = _Kolejno("do przeniesienia", "")
            app.zapisz_w_archiwum()
            for _ in range(2):
                root.update()

            for cel in pliki:
                cel.unlink()
            assert not any(c.exists() for c in pliki)

            app.clear_selection()
            app.selected_files.clear()
            app.records_by_path.clear()
            app._odswiez_liste_plikow()
            app.open_archive_window()
            for _ in range(4):
                root.update()

            app.archive_tree.selection_set(app.archive_tree.get_children()[0])
            app.load_from_archive()
            for _ in range(3):
                root.update()

            assert len(app.records_by_path) == len(pliki), (
                f"odtworzono {len(app.records_by_path)} z {len(pliki)} widm mimo braku plików"
            )
            assert all(len(record.wavelength_nm) > 100
                       for record in app.records_by_path.values()), (
                "widma odtworzyły się puste"
            )
        finally:
            _zamknij(root, app)
            _przywroc_dialogi(prawdziwe)


def test_entry_whose_settings_lack_the_file_list_still_loads() -> None:
    """Liczba plików na liście i to, co się wczytuje, muszą się zgadzać.

    Archiwum trzyma ścieżki w dwóch miejscach: w osobnych kolumnach i wewnątrz
    zapisanych ustawień. Kolumna zasila kolumnę „Liczba plików" na liście,
    ustawienia — wczytywanie. Wpis, w którym ustawienia nie niosą listy plików
    (bo powstał inaczej niż przez przycisk „Zapisz do archiwum"), pokazywał się
    z sześcioma plikami i wczytywał zero widm, bez słowa wyjaśnienia.
    """
    pliki = _spektra(3)
    if not pliki:
        return
    prawdziwe = _podstaw_dialogi()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        zbudowane = _zbuduj(folder)
        if zbudowane is None:
            _przywroc_dialogi(prawdziwe)
            return
        root, app = zbudowane
        try:
            from spektrometryka.parser import parse_spectrosoft_txt

            widma = {str(p): parse_spectrosoft_txt(p).to_dict() for p in pliki}
            app.archive_store.save_measurement(
                name="bez listy w ustawieniach", comment="", output_dir="",
                config={"processing_operation": "none"},   # brak pola "files"
                file_paths=[str(p) for p in pliki],
                selected_paths=[str(p) for p in pliki],
                spectra_data=widma,
            )

            app.open_archive_window()
            for _ in range(4):
                root.update()
            wiersz = app.archive_tree.get_children()[0]
            zapowiedziane = int(app.archive_tree.item(wiersz)["values"][4])
            assert zapowiedziane == len(pliki), (
                f"lista zapowiada {zapowiedziane} plików zamiast {len(pliki)}"
            )

            app.archive_tree.selection_set(wiersz)
            app.load_from_archive()
            for _ in range(3):
                root.update()

            assert len(app.records_by_path) == zapowiedziane, (
                f"lista zapowiadała {zapowiedziane} plików, a wczytało się "
                f"{len(app.records_by_path)}"
            )
        finally:
            _zamknij(root, app)
            _przywroc_dialogi(prawdziwe)


def test_export_and_import_through_the_window() -> None:
    """Wyślij komuś plik ZIP i wczytaj go z powrotem."""
    pliki = _spektra(2)
    if not pliki:
        return
    prawdziwe = _podstaw_dialogi()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        zbudowane = _zbuduj(folder)
        if zbudowane is None:
            _przywroc_dialogi(prawdziwe)
            return
        root, app = zbudowane
        try:
            app._load_paths(pliki)
            app.select_all()
            simpledialog.askstring = _Kolejno("do wysłania", "dla promotora")
            app.zapisz_w_archiwum()
            app.open_archive_window()
            for _ in range(4):
                root.update()

            paczka = folder / "eksport.zip"
            _ODPOWIEDZI["save"] = str(paczka)
            app.archive_tree.selection_set(app.archive_tree.get_children()[0])
            _KOMUNIKATY.clear()
            app.eksportuj_archiwum_zip()
            for _ in range(2):
                root.update()
            assert paczka.is_file(), "eksport nie utworzył pliku"
            assert any(rodzaj == "info" for rodzaj, _ in _KOMUNIKATY), (
                "eksport nie potwierdził, że plik powstał"
            )

            przed = len(app.archive_store.list_measurements())
            _ODPOWIEDZI["open"] = str(paczka)
            app.import_archive_zip()
            for _ in range(3):
                root.update()
            assert len(app.archive_store.list_measurements()) == przed + 1, (
                "import nie dodał wpisu"
            )
            assert len(app.archive_tree.get_children()) == przed + 1, (
                "lista w oknie nie odświeżyła się po imporcie"
            )

            # Cudzy albo uszkodzony plik ma dawać komunikat, nie zrzut stosu
            zepsuty = folder / "zepsuty.zip"
            zepsuty.write_text("to nie jest ZIP", encoding="utf-8")
            _ODPOWIEDZI["open"] = str(zepsuty)
            _KOMUNIKATY.clear()
            app.import_archive_zip()
            for _ in range(2):
                root.update()
            assert any(rodzaj == "blad" for rodzaj, _ in _KOMUNIKATY), (
                "uszkodzony plik nie dał komunikatu o błędzie"
            )
            assert len(app.archive_store.list_measurements()) == przed + 1, (
                "uszkodzony plik dodał wpis do archiwum"
            )
        finally:
            _zamknij(root, app)
            _przywroc_dialogi(prawdziwe)


def test_commands_without_a_selected_entry_do_nothing_quietly() -> None:
    """Polecenia okna archiwum bez zaznaczonego wpisu nie mogą wywalać programu."""
    prawdziwe = _podstaw_dialogi()
    with tempfile.TemporaryDirectory() as tmp:
        zbudowane = _zbuduj(Path(tmp))
        if zbudowane is None:
            _przywroc_dialogi(prawdziwe)
            return
        root, app = zbudowane
        try:
            app.archive_store.save_measurement(
                name="jakiś wpis", comment="", output_dir="",
                config={}, file_paths=[], selected_paths=[])
            app.open_archive_window()
            for _ in range(4):
                root.update()
            app.archive_tree.selection_remove(*app.archive_tree.selection())

            for opis, polecenie in (
                ("wczytanie", app.load_from_archive),
                ("szczegóły", app.show_archive_details),
                ("zmiana nazwy", app.rename_archive_entry),
                ("komentarz", app.edit_archive_comment),
                ("usunięcie", app.delete_archive_entry),
                ("eksport", app.eksportuj_archiwum_zip),
                ("porównanie", app.compare_with_archive),
            ):
                try:
                    polecenie()
                except Exception as exc:  # noqa: BLE001
                    raise AssertionError(
                        f"'{opis}' bez zaznaczenia wywala program: {type(exc).__name__}: {exc}"
                    ) from exc

            assert len(app.archive_store.list_measurements()) == 1, (
                "polecenie bez zaznaczenia ruszyło archiwum"
            )
        finally:
            _zamknij(root, app)
            _przywroc_dialogi(prawdziwe)


def test_a_damaged_entry_does_not_break_the_window() -> None:
    """Wpis z uszkodzonymi ustawieniami ma dać komunikat, a nie zrzut stosu."""
    import sqlite3

    prawdziwe = _podstaw_dialogi()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        zbudowane = _zbuduj(folder)
        if zbudowane is None:
            _przywroc_dialogi(prawdziwe)
            return
        root, app = zbudowane
        try:
            numer = app.archive_store.save_measurement(
                name="uszkodzony", comment="", output_dir="",
                config={}, file_paths=[], selected_paths=[])
            polaczenie = sqlite3.connect(folder / "archiwum.db")
            polaczenie.execute("UPDATE measurements SET config_json = ? WHERE id = ?",
                               ("{to nie jest json", numer))
            polaczenie.commit()
            polaczenie.close()

            app.open_archive_window()
            for _ in range(4):
                root.update()
            assert len(app.archive_tree.get_children()) == 1, (
                "uszkodzony wpis zniknął z listy albo ją wywalił"
            )

            app.archive_tree.selection_set(app.archive_tree.get_children()[0])
            _KOMUNIKATY.clear()
            app.load_from_archive()
            for _ in range(2):
                root.update()
            assert any(rodzaj == "blad" for rodzaj, _ in _KOMUNIKATY), (
                "wczytanie uszkodzonego wpisu nie powiedziało, że coś jest nie tak"
            )
        finally:
            _zamknij(root, app)
            _przywroc_dialogi(prawdziwe)


def test_long_entry_name_gives_a_usable_file_name() -> None:
    """Nazwa wpisu nie może dać nazwy pliku, której system nie przyjmie.

    Nazwa wpisu archiwum jest dowolnym tekstem i trafia do okna zapisu jako
    proponowana nazwa pliku ZIP. Zdanie na trzysta znaków dawało nazwę dłuższą
    niż dopuszcza ścieżka Windows, a odmowa przychodziła dopiero przy zapisie,
    już po wybraniu miejsca.
    """
    from spektrometryka.gui import _MAKS_DLUGOSC_NAZWY, _nazwa_pliku

    with tempfile.TemporaryDirectory() as folder:
        for wejscie in ("a" * 300, "b" * 81, "Seria 3/4", "", "kropka."):
            nazwa = _nazwa_pliku(wejscie, "zapasowa")
            assert nazwa, f"pusta nazwa dla {wejscie[:20]!r}"
            assert len(nazwa) <= _MAKS_DLUGOSC_NAZWY, (
                f"{len(nazwa)} znakow dla wejscia o {len(wejscie)} znakach"
            )
            sciezka = Path(folder) / f"spektrometryka_{nazwa}.zip"
            sciezka.write_bytes(b"x")
            assert sciezka.exists(), f"nie udalo sie utworzyc {sciezka.name}"


if __name__ == "__main__":
    test_long_entry_name_gives_a_usable_file_name()
    test_saving_and_loading_restores_the_whole_working_state()
    test_entry_still_opens_when_the_original_files_are_gone()
    test_entry_whose_settings_lack_the_file_list_still_loads()
    test_export_and_import_through_the_window()
    test_commands_without_a_selected_entry_do_nothing_quietly()
    test_a_damaged_entry_does_not_break_the_window()
    print("OK - archiwum dziala takze od strony okna.")
