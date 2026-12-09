"""Zachowanie przy błędnych danych wejściowych.

Każda nieprawidłowa sytuacja ma kończyć się czytelnym komunikatem i kodem
wyjścia, a nie zrzutem stosu.

Uruchomienie samodzielne:
    python tests/test_error_handling.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka.archive import ArchiveStore  # noqa: E402
from spektrometryka.cli import EXIT_ERROR, EXIT_OK, build_parser, run  # noqa: E402
from spektrometryka.i18n import set_language  # noqa: E402

# Treść komunikatów sprawdzam w wersji angielskiej — w oknie idą w języku
# wybranym przy starcie
set_language("en")

_VALID_SPECTRUM = "\n".join(f"{380.0 + i:.1f}\t{i % 30}" for i in range(200))


def _run_cli(*argv: str) -> int:
    return run(build_parser().parse_args(list(argv)))


def test_missing_input_arguments_are_reported() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        assert _run_cli("--output", tmp) == EXIT_ERROR


def test_nonexistent_input_directory_is_reported() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        assert _run_cli("--input", str(Path(tmp) / "nie_ma"), "--output", tmp) == EXIT_ERROR


def test_nonexistent_file_is_reported() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        assert _run_cli("--files", str(Path(tmp) / "brak.txt"), "--output", tmp) == EXIT_ERROR


def test_directory_without_matching_files_is_reported() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        assert _run_cli("--input", tmp, "--output", tmp) == EXIT_ERROR


def test_unparsable_files_give_message_not_traceback() -> None:
    """Katalog z plikami, których nie da się odczytać jako widma."""
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "dane"
        source.mkdir()
        for index in range(2):
            (source / f"smieci{index}.txt").write_text(
                "to nie jest widmo\nani troche\n", encoding="utf-8"
            )

        assert _run_cli("--input", str(source), "--output", str(Path(tmp) / "wynik")) == EXIT_ERROR


def test_negative_smoothing_window_is_rejected() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "dane"
        source.mkdir()
        (source / "widmo.txt").write_text(_VALID_SPECTRUM, encoding="utf-8")

        assert _run_cli(
            "--input", str(source), "--output", str(Path(tmp) / "wynik"),
            "--operation", "smooth", "--smooth-window-nm", "-5",
        ) == EXIT_ERROR


def test_invalid_grid_step_is_reported() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "dane"
        source.mkdir()
        (source / "widmo.txt").write_text(_VALID_SPECTRUM, encoding="utf-8")

        assert _run_cli(
            "--input", str(source), "--output", str(Path(tmp) / "wynik"),
            "--unify-grid", "--grid-step", "0",
        ) == EXIT_ERROR


def test_valid_run_succeeds_despite_some_unreadable_files() -> None:
    """Kilka uszkodzonych plików nie może przerwać analizy pozostałych."""
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "dane"
        source.mkdir()
        for index in range(3):
            (source / f"widmo{index}.txt").write_text(_VALID_SPECTRUM, encoding="utf-8")
        (source / "uszkodzony.txt").write_text("bez sensu\n", encoding="utf-8")

        assert _run_cli(
            "--input", str(source), "--output", str(Path(tmp) / "wynik"),
            "--no-pdf", "--no-plots", "--no-json", "--no-svg",
        ) == EXIT_OK


def _archive(tmp: Path) -> ArchiveStore:
    return ArchiveStore(tmp / "archiwum.db")


def test_importing_non_zip_file_reports_cause() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        broken = folder / "nie_zip.zip"
        broken.write_text("to zwykly tekst", encoding="utf-8")

        try:
            _archive(folder).import_from_zip(broken)
        except ValueError as exc:
            assert "not a valid ZIP" in str(exc)
        else:
            raise AssertionError("Oczekiwano błędu dla pliku niebędącego archiwum ZIP")


def test_importing_zip_without_measurement_reports_cause() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        wrong = folder / "obcy.zip"
        with zipfile.ZipFile(wrong, "w") as zf:
            zf.writestr("cokolwiek.txt", "dane")

        try:
            _archive(folder).import_from_zip(wrong)
        except ValueError as exc:
            assert "does not contain" in str(exc)
        else:
            raise AssertionError("Oczekiwano błędu dla archiwum bez danych pomiaru")


def test_importing_unsupported_format_reports_cause() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        future = folder / "przyszlosc.zip"
        with zipfile.ZipFile(future, "w") as zf:
            zf.writestr("measurement.json", json.dumps({"format": "spectrosoft-archive-v9"}))

        try:
            _archive(folder).import_from_zip(future)
        except ValueError as exc:
            assert "Unsupported archive format" in str(exc)
        else:
            raise AssertionError("Oczekiwano błędu dla nieobsługiwanej wersji formatu")


def test_archive_roundtrip_preserves_measurement() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        store = _archive(folder)

        original = store.save_measurement(
            name="pomiar testowy", comment="uwagi", output_dir=str(folder),
            config={"a": 1}, file_paths=["x.txt"], selected_paths=["x.txt"],
        )
        exported = folder / "eksport.zip"
        store.export_to_zip(original, exported)

        imported = store.import_from_zip(exported)
        entry = store.get_measurement(imported)

        assert entry is not None
        assert entry.name == "pomiar testowy"
        assert entry.comment == "uwagi"


def test_a_failure_while_drawing_leaves_a_trace_instead_of_silence() -> None:
    """Błąd przy obsłudze okna musi gdzieś zostać zapisany.

    Program zbudowany jako okienkowy nie ma dokąd wypisać wyjątku — Windows
    wyrzuca standardowe wyjście donikąd. Błąd przy rysowaniu kończył się więc
    tym, że po zmianie wyboru zostawał stary rysunek i nic nie mówiło, że coś
    poszło nie tak. Wygląda to identycznie jak program, który nie reaguje.
    """
    import os
    import tkinter as tk
    from tkinter import messagebox

    import spektrometryka.gui as gui
    from spektrometryka.gui import SpektroMetrykaApp
    from spektrometryka.i18n import t

    dane = Path(__file__).resolve().parent.parent.parent / "zestaw 1"
    pliki = [p for p in sorted(dane.glob("*.txt")) if not p.name.startswith("CK")][:3]
    if not pliki:
        print("POMINIETO - brak danych pomiarowych")
        return

    poprzedni_appdata = os.environ.get("LOCALAPPDATA")
    oryginalny_katalog = gui._katalog_zapisywalny
    oryginalny_dialog = messagebox.showerror
    pokazane: list[tuple[str, str]] = []

    with tempfile.TemporaryDirectory() as tmp:
        os.environ["LOCALAPPDATA"] = tmp
        # Udaje folder programu bez prawa zapisu, żeby dziennik trafił do profilu
        gui._katalog_zapisywalny = lambda katalog: (
            Path(katalog).resolve() != Path.cwd().resolve()
        )
        messagebox.showerror = lambda tytul, tresc, **kw: pokazane.append((tytul, tresc))
        try:
            root = tk.Tk()
        except tk.TclError:
            gui._katalog_zapisywalny = oryginalny_katalog
            messagebox.showerror = oryginalny_dialog
            print("POMINIETO - brak dostepnego pulpitu")
            return
        try:
            app = SpektroMetrykaApp(root)
            for path in pliki:
                app._add_file_path(path)
            app._odswiez_liste_plikow()
            app.select_all()
            for _ in range(4):
                root.update()

            def wybuch(*_args, **_kwargs):
                raise ValueError("celowa usterka")

            app._rysuj_wykres_o_nazwie = wybuch
            app.chart1_var.set(t("chart_integral_fwhm"))
            for _ in range(6):
                root.update()

            dziennik = Path(tmp) / "SpektroMetryka" / gui._PLIK_BLEDOW
            assert dziennik.is_file(), "błąd nie został nigdzie zapisany"
            assert "celowa usterka" in dziennik.read_text(encoding="utf-8"), (
                "w dzienniku nie ma śladu po wyjątku"
            )
            assert len(pokazane) == 1, (
                f"okno z błędem miało pojawić się raz, pojawiło się {len(pokazane)}"
            )

            # Powtarzający się błąd nie może zasypać ekranu kolejnymi oknami
            app.chart1_var.set(t("chart_mean_std"))
            for _ in range(6):
                root.update()
            assert len(pokazane) == 1, "drugi błąd otworzył kolejne okno"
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
            gui._katalog_zapisywalny = oryginalny_katalog
            messagebox.showerror = oryginalny_dialog
            if poprzedni_appdata is None:
                os.environ.pop("LOCALAPPDATA", None)
            else:
                os.environ["LOCALAPPDATA"] = poprzedni_appdata


def test_console_without_the_arrow_does_not_break_the_run() -> None:
    """Znak spoza strony kodowej konsoli nie może przerwać przebiegu.

    Polska konsola Windows pracuje w stronie kodowej 1250, w której nie ma
    strzałki z opisu kroków przetwarzania. `print` zgłaszał wtedy błąd
    kodowania — a ten dziedziczy po `ValueError`, więc wiersz poleceń brał go
    za błąd danych i kończył przebieg, zamiast zapisać wyniki.
    """
    import contextlib
    import io

    from spektrometryka.pipeline import _wypisz

    bufor = io.BytesIO()
    konsola = io.TextIOWrapper(bufor, encoding="cp1250", newline="")
    with contextlib.redirect_stdout(konsola):
        _wypisz("odjęcie tła → wygładzanie")
        konsola.flush()

    wypisane = bufor.getvalue().decode("cp1250")
    assert "odjęcie tła" in wypisane, wypisane
    assert "?" in wypisane, "strzałka miała zostać zastąpiona znakiem zapytania"


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - bledne dane koncza sie komunikatem, nie zrzutem stosu.")
