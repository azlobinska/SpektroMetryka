"""Opis osi Y z nazwą wielkości, okno rozmiaru na ekranie, pasek Analizy bez zapisu.

Uwagi z przeklikania programu:
  * po zmianie operacji opis osi Y „się psuł" — w podglądzie zostawała sama
    jednostka „[mW/m²/nm]", a po normalizacji „znorm. do maksimum [0–1]" bez
    słowa o tym, jaka wielkość jest na osi,
  * pól z tytułami w oknie rozmiaru nie było widać — okno w jednej kolumnie
    było wyższe niż ekran i jego dół leżał poza nim,
  * przycisk zapisu na pasku Analizy dublował „Eksportuj PNG", tylko bez
    wyboru rozmiaru i tytułów.

Uruchomienie samodzielne:
    python tests/test_axis_label_and_size_dialog.py
"""
from __future__ import annotations

import sys
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from test_file_list_buttons import _build, _teardown  # noqa: E402

from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from spektrometryka import image_sizes as rozmiary  # noqa: E402
from spektrometryka.gui import SpektroMetrykaApp, _PasekWykresu  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402
from spektrometryka.models import SpectrumRecord  # noqa: E402
from spektrometryka.processing import ProcessingOptions, apply_processing  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)


def _widgety(rodzic):
    for dziecko in rodzic.winfo_children():
        yield dziecko
        yield from _widgety(dziecko)


def _w_oknie(ile: int, cialo) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        zbudowane = _build(Path(tmp), ile)
        if zbudowane is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app, sciezki = zbudowane
        try:
            cialo(root, app, sciezki)
        finally:
            set_language("pl")
            _teardown(root, app)


def test_label_splits_name_from_unit() -> None:
    dwa = SpektroMetrykaApp._dwa_wiersze
    assert dwa("Irradiancja spektralna [mW/m²/nm]") == "Irradiancja spektralna\n[mW/m²/nm]"
    assert dwa("Irradiancja spektralna, znorm. do maksimum [0–1]") == \
        "Irradiancja spektralna\nznorm. do maksimum [0–1]"
    assert dwa("Nasycenie Rg") == "Nasycenie Rg"
    assert dwa("A\nB") == "A\nB"


def test_label_keeps_the_quantity_name_as_long_as_two_lines_fit() -> None:
    """Od wysokiego do niskiego pola: jeden wiersz, dwa wiersze, dopiero potem sama jednostka."""
    set_language("pl")
    opis = t("axis_spectral_irradiance", unit="mW/m²/nm")
    wyniki = []
    for wysokosc in np.arange(6.0, 0.4, -0.1):
        figura = Figure(figsize=(6.0, float(wysokosc)), dpi=100)
        FigureCanvasAgg(figura)
        ax = figura.add_subplot(111)
        wynik = SpektroMetrykaApp._opis_osi_y(SpektroMetrykaApp.__new__(SpektroMetrykaApp), ax, opis, False)
        wyniki.append("jeden" if wynik == opis else "dwa" if "\n" in wynik else "jednostka")
    kolejnosc = [w for i, w in enumerate(wyniki) if i == 0 or w != wyniki[i - 1]]
    assert kolejnosc == ["jeden", "dwa", "jednostka"], kolejnosc


def test_normalised_axis_names_the_quantity() -> None:
    set_language("pl")
    rekord = SpectrumRecord(Path("a.txt"), "a", "mW/m2/nm", {}, {}, GRID.copy(),
                            np.exp(-((GRID - 450) / 30) ** 2))
    szczyt = apply_processing([rekord], ProcessingOptions(operation="normalize_max"))[0].unit
    pole = apply_processing([rekord], ProcessingOptions(operation="normalize_area"))[0].unit
    assert szczyt == "Irradiancja spektralna, znorm. do maksimum [0–1]", szczyt
    assert pole.startswith("Irradiancja spektralna, ") and pole.endswith("[nm⁻¹]"), pole
    bez_jednostki = SpectrumRecord(Path("b.txt"), "b", "", {}, {}, GRID.copy(), GRID.copy())
    assert apply_processing([bez_jednostki], ProcessingOptions(operation="normalize_max"))[0].unit \
        .startswith(t("axis_value") + ", ")


def test_size_dialog_fits_on_screen_in_two_columns() -> None:
    def cialo(root, app, sciezki):
        # Okno programu nisko na ekranie — okno rozmiaru i tak ma się zmieścić
        root.geometry(f"+0+{max(0, root.winfo_screenheight() - 500)}")
        root.update()
        pomiar: dict[str, object] = {}

        def zmierz():
            okno = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
            okno.update()
            pomiar["dol"] = okno.winfo_rooty() + okno.winfo_height()
            pomiar["prawo"] = okno.winfo_rootx() + okno.winfo_width()
            radia = [w for w in _widgety(okno) if isinstance(w, ttk.Radiobutton)]
            tytuly = [w for w in _widgety(okno) if isinstance(w, ttk.Entry)
                      and root.getvar(str(w.cget("textvariable"))) == "Pierwszy"]
            pomiar["kolumny"] = (radia[0].winfo_rootx(), tytuly[0].winfo_rootx())
            przyciski = [w for w in _widgety(okno) if isinstance(w, ttk.Button)]
            pomiar["przyciski"] = [p.winfo_rooty() + p.winfo_height() for p in przyciski]
            okno.destroy()

        root.after(400, zmierz)
        app._zapytaj_o_rozmiar_obrazka(
            tytul="x", podpowiedz="x", pierwszy_klucz=rozmiary.SCREEN_KEY,
            wybrany_klucz=rozmiary.SCREEN_KEY, wlasny=None, przycisk="Dalej",
            tytuly=["Pierwszy", "Drugi"])
        ekran_wys, ekran_szer = root.winfo_screenheight(), root.winfo_screenwidth()
        assert pomiar["dol"] <= ekran_wys, f"dół okna {pomiar['dol']} poza ekranem {ekran_wys}"
        assert pomiar["prawo"] <= ekran_szer, f"prawy brzeg {pomiar['prawo']} poza ekranem {ekran_szer}"
        assert all(dol <= ekran_wys for dol in pomiar["przyciski"]), pomiar["przyciski"]
        lewa, prawa = pomiar["kolumny"]
        assert prawa > lewa + 100, f"pola tytułów nie stoją w prawej kolumnie: {pomiar['kolumny']}"

    _w_oknie(2, cialo)


def test_analysis_toolbar_has_no_save_button_other_charts_keep_it() -> None:
    def cialo(root, app, sciezki):
        app.select_all()
        root.update()
        paski = {w.canvas: w for w in _widgety(root) if isinstance(w, _PasekWykresu)}
        assert "Save" not in paski[app.analysis_canvas]._buttons, "pasek Analizy dalej ma przycisk zapisu"
        assert "Save" in paski[app.canvas]._buttons, "podgląd stracił jedyny sposób zapisu wykresu"

    _w_oknie(2, cialo)


if __name__ == "__main__":
    test_label_splits_name_from_unit()
    test_label_keeps_the_quantity_name_as_long_as_two_lines_fit()
    test_normalised_axis_names_the_quantity()
    test_size_dialog_fits_on_screen_in_two_columns()
    test_analysis_toolbar_has_no_save_button_other_charts_keep_it()
    print("OK - opis osi z nazwa wielkosci, okno rozmiaru na ekranie, Analiza bez zapisu na pasku.")
