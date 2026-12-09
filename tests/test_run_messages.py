"""Przebieg analizy od strony komunikatów: zamknięcie w trakcie i wpis w dzienniku.

  * Zamknięcie okna w trakcie analizy przerywało ją bez słowa w połowie
    zapisu — w folderze wyników zostawały niekompletne pliki.
  * Dziennik okna opisywał przetwarzanie surowymi „smooth" i „False".

Uruchomienie samodzielne:
    python tests/test_run_messages.py
"""
from __future__ import annotations

import sys
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402
from spektrometryka.pipeline import run_pipeline  # noqa: E402
from spektrometryka.processing import ProcessingOptions  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)


def _istnieje(root: tk.Tk) -> bool:
    try:
        return bool(root.winfo_exists())
    except tk.TclError:
        return False


def _okno():
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    root.withdraw()
    return root, SpektroMetrykaApp(root)


def test_closing_during_analysis_asks_first() -> None:
    set_language("pl")
    prawdziwe = messagebox.askokcancel
    pytania: list[tuple] = []
    odpowiedz = [False]

    def pytanie(*args, **kwargs):
        pytania.append(args)
        return odpowiedz[0]

    messagebox.askokcancel = pytanie
    try:
        zbudowane = _okno()
        if zbudowane is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = zbudowane
        app._analysis_running = True
        app.zamknij()
        assert _istnieje(root), "okno zamknięte mimo odmowy"
        assert len(pytania) == 1 and pytania[0][1] == t("dlg_close_during_analysis")

        odpowiedz[0] = True
        app.zamknij()
        assert not _istnieje(root), "okno zostało mimo potwierdzenia"

        # Bez trwającej analizy nie ma o co pytać
        pytania.clear()
        root, app = _okno()
        app.zamknij()
        assert not pytania, "pytanie o zamknięcie bez trwającej analizy"
        assert not _istnieje(root)
    finally:
        messagebox.askokcancel = prawdziwe


def test_processing_log_line_speaks_the_window_language() -> None:
    set_language("pl")
    wpisy: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        pliki = []
        for indeks in range(2):
            wartosci = np.exp(-((GRID - (450.0 + 20 * indeks)) ** 2) / (2 * 25.0 ** 2))
            sciezka = folder / f"w{indeks}.txt"
            sciezka.write_text("\n".join(f"{w:.1f}\t{v:.5f}" for w, v in zip(GRID, wartosci)), encoding="utf-8")
            pliki.append(sciezka)
        run_pipeline(pliki, folder / "wynik", generate_plots=False, generate_pdf=False,
                     generate_json=False, generate_svg=False,
                     processing_options=ProcessingOptions(operation="smooth", unify_grid=True, grid_step=2.0),
                     logger=wpisy.append)
    wiersz = next(w for w in wpisy if w.startswith("Przetwarzanie:"))
    for surowe in ("smooth", "True", "False"):
        assert surowe not in wiersz, wiersz
    assert "wspólna siatka=tak" in wiersz and "JSON=nie" in wiersz, wiersz


def test_rejected_run_leaves_no_output_folder() -> None:
    """Zły wzorzec albo zła siatka nie mogą zostawić wyników wyglądających na przebieg.

    Nieznany wzorzec wychodził dopiero przy zapisie: w folderze zostawało pięć
    plików CSV bez raportu. Błąd kroku siatki zostawiał pusty folder wyników.
    """
    set_language("pl")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        pliki = []
        for indeks in range(2):
            wartosci = np.exp(-((GRID - (450.0 + 20 * indeks)) ** 2) / (2 * 25.0 ** 2))
            sciezka = folder / f"w{indeks}.txt"
            sciezka.write_text("\n".join(f"{w:.1f}\t{v:.5f}" for w, v in zip(GRID, wartosci)), encoding="utf-8")
            pliki.append(sciezka)
        for opis, opcje in (
            ("nieznany wzorzec", dict(reference="nie-ma-takiego")),
            ("krok siatki NaN", dict(processing_options=ProcessingOptions(unify_grid=True, grid_step=float("nan")))),
        ):
            wyjscie = folder / opis.replace(" ", "_")
            try:
                run_pipeline(pliki, wyjscie, generate_plots=False, generate_pdf=False,
                             logger=lambda *_: None, **opcje)
            except ValueError as exc:
                assert "nie" in str(exc) or "liczbą" in str(exc), exc
            else:
                raise AssertionError(f"{opis}: przebieg przeszedł")
            assert not wyjscie.exists(), f"{opis}: został folder {sorted(p.name for p in wyjscie.iterdir())}"


if __name__ == "__main__":
    test_closing_during_analysis_asks_first()
    test_processing_log_line_speaks_the_window_language()
    test_rejected_run_leaves_no_output_folder()
    print("OK - zamkniecie w trakcie analizy pyta, dziennik mowi po ludzku.")
