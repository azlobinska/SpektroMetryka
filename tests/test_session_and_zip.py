"""Zapis i odczyt sesji oraz wymiana archiwum przez plik ZIP.

Zapis sesji istniał w kodzie, ale nie był podpięty pod żaden przycisk —
aplikacja proponowała wczytanie pliku, którego nie potrafiła wytworzyć.
Wczytywanie przyjmowało też dowolny poprawny JSON i wywracało się na nim
bez czytelnego wyjaśnienia.

Uruchomienie samodzielne:
    python tests/test_session_and_zip.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import tkinter as tk
import zipfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from tkinter import filedialog, messagebox  # noqa: E402

from spektrometryka.archive import ArchiveStore  # noqa: E402
from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402
from spektrometryka.i18n import set_language  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)


def _spectra(folder: Path, count: int = 3) -> list[Path]:
    paths = []
    for index in range(count):
        values = 10.0 * np.exp(-((GRID - (450.0 + index * 60.0)) ** 2) / (2 * 30.0 ** 2))
        path = folder / f"widmo{index}.txt"
        path.write_text(
            "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, values)),
            encoding="utf-8",
        )
        paths.append(path)
    return paths


class _Dialogs:
    """Podmienia okna dialogowe, żeby przejść ścieżkę użytkownika bez klikania."""

    def __init__(self) -> None:
        self.messages: list[str] = []
        # Osobno błędy i ostrzeżenia: „jakikolwiek komunikat" przechodził
        # również wtedy, gdy program meldował sukces, choć nie powinien
        self.errors: list[str] = []
        self._saved: dict = {}

    def __enter__(self) -> "_Dialogs":
        self._saved = {
            "info": messagebox.showinfo,
            "error": messagebox.showerror,
            "warning": messagebox.showwarning,
        }
        messagebox.showinfo = self._record
        messagebox.showerror = self._record_error
        messagebox.showwarning = self._record_error
        return self

    def _record(self, title, message, **kwargs):
        self.messages.append(str(message))
        return "ok"

    def _record_error(self, title, message, **kwargs):
        self.messages.append(str(message))
        self.errors.append(str(message))
        return "ok"

    def __exit__(self, *exc) -> None:
        messagebox.showinfo = self._saved["info"]
        messagebox.showerror = self._saved["error"]
        messagebox.showwarning = self._saved["warning"]


def _app(folder: Path):
    set_language("pl")
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    app = SpektroMetrykaApp(root)
    app.archive_store = ArchiveStore(folder / "archiwum.db")
    return root, app


def _teardown(root: tk.Tk, app: SpektroMetrykaApp) -> None:
    app.stop_ui_queue()
    try:
        root.update()
    except tk.TclError:
        pass
    root.destroy()


def test_session_can_be_saved_and_read_back() -> None:
    """Zapis i odczyt muszą tworzyć zamkniętą parę."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        built = _app(folder)
        if built is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = built
        target = folder / "sesja.json"

        prawdziwy_save = filedialog.asksaveasfilename
        prawdziwy_open = filedialog.askopenfilename
        try:
            app._load_paths(_spectra(folder))
            app.select_all()
            app.processing_smooth.set(True)
            app.smooth_window_nm.set(14.0)
            app.x_min.set("400")
            root.update()

            filedialog.asksaveasfilename = lambda *a, **k: str(target)
            with _Dialogs():
                app.zapisz_sesje()
            assert target.exists(), "Nie powstał plik sesji"

            zapisane = json.loads(target.read_text(encoding="utf-8"))
            assert zapisane["processing_smooth"] is True and zapisane["processing_operation"] == "smooth"

            # Zmieniamy ustawienia, żeby odczyt miał co przywrócić
            app.processing_smooth.set(False)
            app.smooth_window_nm.set(1.0)
            app.x_min.set("")
            app.clear_files()
            root.update()

            filedialog.askopenfilename = lambda *a, **k: str(target)
            with _Dialogs():
                app.load_view_config()
            root.update()

            assert app.processing_smooth.get() is True, "Nie wróciło wygładzanie"
            assert abs(app.smooth_window_nm.get() - 14.0) < 1e-9, "Nie wróciło okno wygładzania"
            assert app.x_min.get() == "400", "Nie wrócił zakres osi"
            assert len(app.selected_files) == 3, (
                f"Wróciło {len(app.selected_files)} widm zamiast 3"
            )
        finally:
            filedialog.asksaveasfilename = prawdziwy_save
            filedialog.askopenfilename = prawdziwy_open
            _teardown(root, app)


def test_foreign_json_is_rejected_with_a_clear_message() -> None:
    """Obcy plik JSON nie może skasować pracy i zameldować sukcesu.

    Każde pole sesji odczytywane jest z wartością zapasową, więc dowolny słownik
    przechodził jako sesja pusta: program czyścił listę wczytanych widm i pisał
    „wczytano konfigurację, przywrócono 0 plików". Wystarczyło otworzyć nie ten
    plik co trzeba, żeby stracić wczytane pomiary.
    """
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        built = _app(folder)
        if built is None:
            return
        root, app = built

        # Coś do stracenia — bez wczytanych widm test niczego nie pilnuje
        app._load_paths(_spectra(folder, 3))
        app.select_all()
        root.update()
        assert app.selected_files, "test nie ma czego bronić"

        prawdziwy_open = filedialog.askopenfilename
        try:
            for nazwa, tresc in (
                ("lista.json", "[1, 2, 3]"),
                ("liczba.json", "42"),
                ("obcy.json", '{"zupelnie": "co innego"}'),
                ("polamany.json", "{ to nie jest json"),
            ):
                sciezka = folder / nazwa
                sciezka.write_text(tresc, encoding="utf-8")

                def wskaz(*args, _wybrana=str(sciezka), **kwargs):
                    return _wybrana

                filedialog.askopenfilename = wskaz

                wczytane_przed = len(app.selected_files)
                zaznaczone_przed = len(app._selected_list_keys)

                with _Dialogs() as okna:
                    app.load_view_config()
                root.update()

                assert okna.errors, (
                    f"{nazwa}: program przyjął obcy plik jako sesję "
                    f"i zameldował: {okna.messages}"
                )
                assert len(app.selected_files) == wczytane_przed, (
                    f"{nazwa}: obcy plik skasował wczytane widma "
                    f"({wczytane_przed} -> {len(app.selected_files)})"
                )
                assert len(app._selected_list_keys) == zaznaczone_przed, (
                    f"{nazwa}: obcy plik zmienił zaznaczenie"
                )
        finally:
            filedialog.askopenfilename = prawdziwy_open
            _teardown(root, app)


def test_session_that_breaks_midway_leaves_the_loaded_work_alone() -> None:
    """Sesja, która wywróci się w trakcie odtwarzania, nie może skasować pracy.

    Strażnik `_POLA_SESJI` odrzuca obce pliki, ale nie sprawdza, czy pola mają
    sensowną zawartość. Plik z polem `files` niebędącym listą przechodzi przez
    niego i wywraca się dopiero w środku odtwarzania — a wtedy lista widm była
    już wyczyszczona i nie było czego przywrócić. Widma wczytuję więc obok,
    a stan okna podmieniam dopiero z kompletem w ręku.
    """
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        built = _app(folder)
        if built is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = built

        app._load_paths(_spectra(folder, 3))
        app.select_all()
        root.update()
        assert len(app.selected_files) == 3, "test nie ma czego bronić"

        prawdziwy_open = filedialog.askopenfilename
        try:
            # Ma pola sesji, więc przechodzi strażnika, ale `files` nie jest
            # listą i pętla odtwarzająca wywraca się na nim
            sciezka = folder / "polowicznie_zla.json"
            sciezka.write_text(
                json.dumps({"files": 42, "selected_files": []}), encoding="utf-8"
            )
            filedialog.askopenfilename = lambda *a, **k: str(sciezka)

            with _Dialogs() as okna:
                app.load_view_config()
            root.update()

            assert okna.errors, f"program przyjął zepsutą sesję: {okna.messages}"
            assert len(app.selected_files) == 3, (
                f"zepsuta sesja skasowała wczytane widma "
                f"(3 -> {len(app.selected_files)})"
            )
            assert len(app.records_by_path) == 3, "widma zniknęły z pamięci"
        finally:
            filedialog.askopenfilename = prawdziwy_open
            _teardown(root, app)


def test_deliberately_empty_selection_comes_back_empty() -> None:
    """Odznaczenie wszystkiego ma przeżyć zapis sesji.

    Wczytywanie miało zapasowe „nic nie zaznaczono, to zaznacz wszystko".
    Ratowało to starsze zapisy, w których pola zaznaczenia w ogóle nie było,
    ale przy okazji unieważniało świadomy wybór: kto odznaczył wszystko przed
    zapisem, dostawał po wczytaniu komplet zaznaczony z powrotem. Puste pole
    i brak pola to dwie różne rzeczy.
    """
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        built = _app(folder)
        if built is None:
            return
        root, app = built

        sesja = folder / "sesja.json"
        prawdziwy_save = filedialog.asksaveasfilename
        prawdziwy_open = filedialog.askopenfilename
        try:
            app._load_paths(_spectra(folder, 3))
            app.select_all()
            root.update()

            filedialog.asksaveasfilename = lambda *a, **k: str(sesja)
            with _Dialogs():
                app.zapisz_sesje()

            # Tak wygląda zapis zrobiony po odznaczeniu wszystkiego
            payload = json.loads(sesja.read_text(encoding="utf-8"))
            payload["selected_files"] = []
            sesja.write_text(json.dumps(payload), encoding="utf-8")

            filedialog.askopenfilename = lambda *a, **k: str(sesja)
            with _Dialogs() as okna:
                app.load_view_config()
            root.update()

            assert not okna.errors, f"wczytanie zgłosiło błąd: {okna.errors}"
            assert len(app.selected_files) == 3, (
                f"widma nie wróciły ({len(app.selected_files)} z 3)"
            )
            assert app._selected_list_keys == [], (
                f"puste zaznaczenie zamieniło się w {len(app._selected_list_keys)} "
                f"zaznaczonych widm"
            )

            # A brak pola nadal ma znaczyć „zaznacz wszystko", bo tak wyglądają
            # starsze zapisy i wpisy archiwum bez tej kolumny
            payload.pop("selected_files")
            bez_pola = folder / "bez_pola.json"
            bez_pola.write_text(json.dumps(payload), encoding="utf-8")
            filedialog.askopenfilename = lambda *a, **k: str(bez_pola)
            with _Dialogs():
                app.load_view_config()
            root.update()

            assert len(app._selected_list_keys) == 3, (
                f"sesja bez pola zaznaczenia zostawiła "
                f"{len(app._selected_list_keys)} zaznaczonych zamiast 3"
            )
        finally:
            filedialog.asksaveasfilename = prawdziwy_save
            filedialog.askopenfilename = prawdziwy_open
            _teardown(root, app)


def test_spectrum_styles_survive_a_session_round_trip() -> None:
    """Kolory i grubości z zakładki Styl mają wrócić razem z sesją.

    Zapis sesji ich nie obejmował, więc po powrocie widma dostawały domyślną
    paletę. Dobrany ręcznie kolor jest częścią stanu pracy tak samo jak wybór
    plików — bez niego cała zakładka Styl traci sens przy dłuższej pracy.
    """
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        built = _app(folder)
        if built is None:
            return
        root, app = built

        prawdziwy_save = filedialog.asksaveasfilename
        prawdziwy_open = filedialog.askopenfilename
        try:
            pliki = _spectra(folder, 3)
            app._load_paths(pliki)
            app.select_all()
            root.update()

            app._spectrum_styles[str(pliki[0])] = {"color": "#ff0000", "width": 3.5}
            app._spectrum_styles[str(pliki[2])] = {"color": "#00aa55", "width": 0.8}

            sesja = folder / "sesja.json"
            filedialog.asksaveasfilename = lambda *a, **k: str(sesja)
            with _Dialogs():
                app.zapisz_sesje()
            assert sesja.is_file(), "plik sesji nie powstał"

            zapisane = json.loads(sesja.read_text(encoding="utf-8"))
            assert "spectrum_styles" in zapisane, "sesja nie zapisała stylów widm"

            app._spectrum_styles.clear()
            filedialog.askopenfilename = lambda *a, **k: str(sesja)
            with _Dialogs():
                app.load_view_config()
            root.update()

            styl = app._spectrum_styles.get(str(pliki[0]), {})
            assert styl.get("color") == "#ff0000", f"kolor nie wrócił: {styl}"
            assert abs(float(styl.get("width", 0)) - 3.5) < 1e-9, f"grubość nie wróciła: {styl}"
            drugi = app._spectrum_styles.get(str(pliki[2]), {})
            assert drugi.get("color") == "#00aa55", f"drugi styl nie wrócił: {drugi}"
        finally:
            filedialog.asksaveasfilename = prawdziwy_save
            filedialog.askopenfilename = prawdziwy_open
            _teardown(root, app)


def test_session_with_nothing_to_restore_keeps_the_current_work() -> None:
    """Sesja, z której nie da się odtworzyć żadnego widma, nie może wyczyścić listy.

    Plik sesji z innego komputera wskazuje ścieżki, których tu nie ma, a starsze
    zapisy nie niosą danych widm. Wczytanie takiego pliku kasowało bieżącą listę
    i meldowało „Przywrócono plików: 0" — praca znikała, a w zamian nie było nic.
    """
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        built = _app(folder)
        if built is None:
            return
        root, app = built

        app._load_paths(_spectra(folder, 3))
        app.select_all()
        app.spectral_background.set(False)
        app.output_dir.set(str(folder / "moje_wyniki"))
        root.update()

        prawdziwy_open = filedialog.askopenfilename
        try:
            sesja = folder / "z_innego_komputera.json"
            sesja.write_text(json.dumps({
                "output_dir": "C:\\Users\\ktos\\gdzies",
                "spectral_background": True,
                "files": [f"C:\\Users\\ktos\\nie_ma\\widmo{i}.txt" for i in range(15)],
                "selected_files": [],
            }), encoding="utf-8")
            filedialog.askopenfilename = lambda *a, **k: str(sesja)

            with _Dialogs() as okna:
                app.load_view_config()
            root.update()

            assert okna.errors, f"program zameldował sukces: {okna.messages}"
            assert len(app.selected_files) == 3, (
                f"sesja bez widm skasowała listę (3 -> {len(app.selected_files)})"
            )
            assert len(app._selected_list_keys) == 3, "sesja bez widm zmieniła zaznaczenie"
            assert app.spectral_background.get() is False, "sesja bez widm zmieniła ustawienia"
            assert app.output_dir.get() == str(folder / "moje_wyniki"), (
                "sesja bez widm podmieniła folder wynikowy"
            )
        finally:
            filedialog.askopenfilename = prawdziwy_open
            _teardown(root, app)


def test_archive_survives_a_round_trip_through_zip() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        built = _app(folder)
        if built is None:
            return
        root, app = built
        try:
            pliki = _spectra(folder)
            identyfikator = app.archive_store.save_measurement(
                name="Zapis do wymiany", comment="opis", output_dir=str(folder),
                config={"processing_operation": "smooth"},
                file_paths=[str(p) for p in pliki], selected_paths=[str(pliki[0])],
            )

            paczka = folder / "wymiana.zip"
            app.archive_store.export_to_zip(identyfikator, paczka)
            assert paczka.exists() and paczka.stat().st_size > 0

            druga = ArchiveStore(folder / "druga.db")
            nowy = druga.import_from_zip(paczka)
            wpisy = druga.list_measurements()

            assert len(wpisy) == 1, f"Po imporcie jest {len(wpisy)} wpisów"
            assert wpisy[0].id == nowy
            assert wpisy[0].name == "Zapis do wymiany"
            assert wpisy[0].comment == "opis"
            assert len(json.loads(wpisy[0].file_paths_json)) == len(pliki)
        finally:
            _teardown(root, app)


def test_damaged_zip_is_reported_not_crashed_on() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        magazyn = ArchiveStore(folder / "a.db")

        nie_zip = folder / "udaje.zip"
        nie_zip.write_text("to nie jest archiwum", encoding="utf-8")

        obcy = folder / "obcy.zip"
        with zipfile.ZipFile(obcy, "w") as paczka:
            paczka.writestr("cokolwiek.txt", "zawartosc")

        for sciezka in (nie_zip, obcy):
            try:
                magazyn.import_from_zip(sciezka)
            except Exception as exc:
                assert str(exc), f"{sciezka.name}: pusty komunikat błędu"
            else:
                raise AssertionError(f"{sciezka.name}: import powinien zostać odrzucony")

        assert magazyn.list_measurements() == [], "Nieudany import zostawił wpis"


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - sesje i paczki ZIP wracaja w calosci.")
