"""Program uruchomiony z folderu, w którym nie wolno pisać.

Zainstalowany program startuje z katalogiem roboczym ustawionym na folder
instalacji. Ten leży w „Program Files", gdzie zwykły użytkownik nie ma prawa
zapisu, a aplikacja zakładała tam folder `archive` na bazę pomiarów. Kończyło
się to odmową dostępu, zanim okno w ogóle się pojawiło — program po instalacji
nie dawał się uruchomić inaczej niż z podniesionymi uprawnieniami.

Uruchomienie samodzielne:
    python tests/test_readonly_workdir.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import spektrometryka.gui as gui  # noqa: E402
from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402


def _bez_zapisu(_katalog: Path) -> bool:
    """Udaje, że nigdzie nie wolno pisać."""
    return False


def _tylko_nie_obok_programu(katalog: Path) -> bool:
    """Udaje folder instalacji: zapis obok programu odmawia, w profilu pozwala.

    Tak wygląda instalacja w „Program Files" u zwykłego użytkownika.
    """
    return Path(katalog).resolve() != Path.cwd().resolve()


def test_data_goes_next_to_the_program_when_writing_is_allowed() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        poprzedni = Path.cwd()
        os.chdir(tmp)
        try:
            assert gui._katalog_danych() == Path(tmp).resolve(), (
                "przy zapisywalnym folderze dane mają zostać obok programu"
            )
            assert gui._katalog_wynikow() == Path(tmp).resolve() / "output"
        finally:
            os.chdir(poprzedni)


def test_data_moves_to_the_user_profile_when_writing_is_denied() -> None:
    oryginalna = gui._katalog_zapisywalny
    poprzedni_appdata = os.environ.get("LOCALAPPDATA")
    with tempfile.TemporaryDirectory() as tmp:
        gui._katalog_zapisywalny = _tylko_nie_obok_programu
        os.environ["LOCALAPPDATA"] = tmp
        try:
            dane = gui._katalog_danych()
            assert dane == Path(tmp) / "SpektroMetryka", f"archiwum trafiło do {dane}"

            wyniki = gui._katalog_wynikow()
            assert Path.cwd() not in wyniki.parents and wyniki != Path.cwd(), (
                f"wyniki nadal celują w katalog roboczy: {wyniki}"
            )
            assert wyniki.parts[-2:] == ("SpektroMetryka", "output"), (
                f"nieoczekiwane miejsce na wyniki: {wyniki}"
            )
        finally:
            gui._katalog_zapisywalny = oryginalna
            if poprzedni_appdata is None:
                os.environ.pop("LOCALAPPDATA", None)
            else:
                os.environ["LOCALAPPDATA"] = poprzedni_appdata


def test_temp_folder_is_the_last_resort_when_nothing_else_is_writable() -> None:
    """Nawet bez miejsca w profilu program ma się otworzyć.

    Archiwum przestaje wtedy pamiętać cokolwiek między uruchomieniami, ale to
    lepsze niż okno z wyjątkiem zamiast programu.
    """
    oryginalna = gui._katalog_zapisywalny
    poprzedni_appdata = os.environ.get("LOCALAPPDATA")
    gui._katalog_zapisywalny = _bez_zapisu
    os.environ["LOCALAPPDATA"] = str(Path(tempfile.gettempdir()) / "nie-ma-takiego-miejsca")
    try:
        dane = gui._katalog_danych()
        assert dane == Path(tempfile.gettempdir()) / "SpektroMetryka", (
            f"przy braku miejsca w profilu spodziewam się katalogu tymczasowego, jest {dane}"
        )
    finally:
        gui._katalog_zapisywalny = oryginalna
        if poprzedni_appdata is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = poprzedni_appdata


def test_the_window_opens_even_when_the_program_folder_is_read_only() -> None:
    """To jest ten przypadek, który wywalał się u użytkownika po instalacji."""
    oryginalna = gui._katalog_zapisywalny
    poprzedni_appdata = os.environ.get("LOCALAPPDATA")
    with tempfile.TemporaryDirectory() as tmp:
        gui._katalog_zapisywalny = _tylko_nie_obok_programu
        os.environ["LOCALAPPDATA"] = tmp
        try:
            root = tk.Tk()
        except tk.TclError:
            gui._katalog_zapisywalny = oryginalna
            print("POMINIETO - brak dostepnego pulpitu")
            return
        try:
            app = SpektroMetrykaApp(root)
            for _ in range(3):
                root.update()

            baza = Path(app.archive_store.db_path)
            assert baza.is_file(), f"baza archiwum nie powstała: {baza}"
            assert Path(tmp) in baza.parents, (
                f"baza powstała poza profilem użytkownika: {baza}"
            )

            proponowany = Path(app.output_dir.get())
            assert Path.cwd() not in proponowany.parents, (
                f"wyniki nadal celują w katalog roboczy: {proponowany}"
            )
            assert "SpektroMetryka" in proponowany.parts, (
                f"nieoczekiwany domyślny folder wyników: {proponowany}"
            )
        finally:
            try:
                app.stop_ui_queue()
            except Exception:
                pass
            try:
                root.update()
            except tk.TclError:
                pass
            root.destroy()
            gui._katalog_zapisywalny = oryginalna
            if poprzedni_appdata is None:
                os.environ.pop("LOCALAPPDATA", None)
            else:
                os.environ["LOCALAPPDATA"] = poprzedni_appdata


if __name__ == "__main__":
    test_data_goes_next_to_the_program_when_writing_is_allowed()
    test_data_moves_to_the_user_profile_when_writing_is_denied()
    test_temp_folder_is_the_last_resort_when_nothing_else_is_writable()
    test_the_window_opens_even_when_the_program_folder_is_read_only()
    print("OK - program dziala takze z folderu bez prawa zapisu.")
