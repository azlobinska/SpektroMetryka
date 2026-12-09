"""Koszt odrysowania podglądu przy wielu widmach.

Podgląd przeliczał pełne metryki — łącznie ze wskaźnikiem oddawania barw
i TM-30 — przy każdym odrysowaniu. Kosztuje to około 80 ms na widmo, więc przy
stu wczytanych plikach każde kliknięcie kazało czekać osiem sekund. Wynik zależy
wyłącznie od zawartości widma i ustawień przetwarzania, więc jest zapamiętywany.

Uruchomienie samodzielne:
    python tests/test_gui_performance.py
"""
from __future__ import annotations

import sys
import tempfile
import tkinter as tk
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka.analysis import compute_metrics  # noqa: E402
from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402
from spektrometryka.i18n import set_language  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)

# Tyle widm wystarczy, żeby różnica była wyraźna, a test nie trwał zbyt długo
_SAMPLE_COUNT = 40


def _build(folder: Path):
    set_language("pl")
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    app = SpektroMetrykaApp(root)

    paths = []
    for index in range(_SAMPLE_COUNT):
        values = 10.0 * np.exp(-((GRID - (440.0 + (index % 7) * 30.0)) ** 2) / (2 * 30.0 ** 2))
        values = values + 0.3 * np.sin(GRID / 3.0)
        path = folder / f"widmo{index:03d}.txt"
        path.write_text(
            "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, values)),
            encoding="utf-8",
        )
        paths.append(path)

    app._load_paths(paths)
    for _ in range(2):
        root.update()
    return root, app


def _teardown(root: tk.Tk, app: SpektroMetrykaApp) -> None:
    app.stop_ui_queue()
    try:
        root.update()
    except tk.TclError:
        pass
    root.destroy()
    set_language("pl")


def test_metrics_are_computed_once_per_spectrum() -> None:
    """Kolejne odrysowania nie mogą liczyć metryk od nowa.

    Liczymy wywołania zamiast mierzyć czas: pozostały koszt to samo rysowanie
    krzywych, którego pamięć podręczna nie usuwa, więc próg czasowy byłby
    zależny od maszyny i mylący.
    """
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp))
        if built is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = built

        import spektrometryka.gui as modul

        oryginal = modul.compute_metrics
        wywolania = {"n": 0}

        def licznik(record):
            wywolania["n"] += 1
            return oryginal(record)

        modul.compute_metrics = licznik
        try:
            app._selected_list_keys = list(app._files_list_keys)

            app.odswiez_wykres()
            po_pierwszym = wywolania["n"]
            assert po_pierwszym == _SAMPLE_COUNT, (
                f"Pierwsze odrysowanie policzyło {po_pierwszym} metryk "
                f"zamiast {_SAMPLE_COUNT}"
            )

            app.odswiez_wykres()
            app.odswiez_wykres()
            assert wywolania["n"] == po_pierwszym, (
                f"Kolejne odrysowania policzyły jeszcze "
                f"{wywolania['n'] - po_pierwszym} metryk"
            )
        finally:
            modul.compute_metrics = oryginal
            _teardown(root, app)


def test_cached_metrics_equal_freshly_computed_ones() -> None:
    """Pamięć podręczna nie może podstawiać wyników innego widma."""
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp))
        if built is None:
            return
        root, app = built
        try:
            app._selected_list_keys = list(app._files_list_keys)
            app.odswiez_wykres()

            for record in app._current_plot_records()[:5]:
                zapamietane = app._metrics_for([record])[0]
                policzone = compute_metrics(record)
                assert zapamietane.fwhm_nm == policzone.fwhm_nm
                assert zapamietane.peak_value == policzone.peak_value
                assert zapamietane.cri_ra == policzone.cri_ra
        finally:
            _teardown(root, app)


def test_processing_change_is_not_served_from_the_old_entry() -> None:
    """Wygładzanie zachowuje sumę wartości, więc klucz musi znać operację.

    Bez tego widmo po przetworzeniu dostawało metryki sprzed przetworzenia.
    """
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp))
        if built is None:
            return
        root, app = built
        try:
            app._selected_list_keys = list(app._files_list_keys)
            app.odswiez_wykres()
            surowe = len(app._metrics_cache)
            assert surowe == _SAMPLE_COUNT

            app.processing_smooth.set(True)
            app.smooth_window_nm.set(12.0)
            app.odswiez_wykres()

            assert len(app._metrics_cache) == 2 * _SAMPLE_COUNT, (
                f"Po zmianie operacji w pamięci jest {len(app._metrics_cache)} wpisów "
                f"zamiast {2 * _SAMPLE_COUNT} — klucz nie rozróżnia przetworzenia"
            )

            record = app._current_plot_records()[0]
            assert app._metrics_for([record])[0].peak_value == compute_metrics(record).peak_value
        finally:
            _teardown(root, app)


def test_clearing_files_frees_the_cache() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp))
        if built is None:
            return
        root, app = built
        try:
            app._selected_list_keys = list(app._files_list_keys)
            app.odswiez_wykres()
            assert app._metrics_cache

            app.clear_files()
            root.update()
            assert not app._metrics_cache, "Pamięć podręczna przeżyła wyczyszczenie listy"
        finally:
            _teardown(root, app)


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - podglad nie przelicza metryk od nowa.")
