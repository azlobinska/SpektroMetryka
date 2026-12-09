"""Pasek pod wykresem, zakładka Styl i diagram CIE — uwagi z przeklikania programu.

  * Podpowiedzi paska były po angielsku i nie mówiły, jak oddalić powiększenie,
    a po przetłumaczeniu każda miała inny układ zdań.
  * „Configure subplots" otwierał okno z polami left, bottom, wspace, hspace,
    które przy układzie wiązanym nic nie zmienia.
  * Zakładka Styl pokazywała wszystkie wczytane widma zamiast wybranych.
  * Diagram chromatyczności stał przy lewym brzegu, a za legendą zostawała
    pustka na pół okna.

Uruchomienie samodzielne:
    python tests/test_chart_toolbar_and_styles.py
"""
from __future__ import annotations

import sys
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import ttk

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from test_file_list_buttons import _build, _teardown  # noqa: E402

from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from spektrometryka.gui import SpektroMetrykaApp, _PasekWykresu  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402

_KLUCZE_PODPOWIEDZI = ("toolbar_home", "toolbar_back", "toolbar_forward",
                       "toolbar_pan", "toolbar_zoom", "toolbar_save")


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


def test_every_chart_toolbar_speaks_the_window_language_without_margins_tool() -> None:
    def cialo(root, app, sciezki):
        app.select_all()
        app.odswiez_karte_porownania()
        root.update()
        paski = [w for w in _widgety(root) if isinstance(w, _PasekWykresu)]
        # Podgląd, Analiza i macierz SAM w Porównaniu. Nałożenie widm w Porównaniu
        # usunięte — dublowało ten sam wykres z zakładki Analiza
        assert len(paski) == 3, f"pasków z tłumaczeniem: {len(paski)} z 3"
        for pasek in paski:
            nazwy = [pozycja[0] for pozycja in pasek.toolitems if pozycja[0]]
            assert "Subplots" not in nazwy and "Subplots" not in pasek._buttons, "został przycisk okna marginesów"
            # Własne podpowiedzi zamiast angielskich z matplotliba
            assert not any(pozycja[1] for pozycja in pasek.toolitems)
            teksty = {nazwa: podpowiedz.tekst for nazwa, podpowiedz in pasek._podpowiedzi.items()}
            assert teksty["Zoom"] == t("toolbar_zoom") and teksty["Home"] == t("toolbar_home"), teksty

    _w_oknie(3, cialo)


def test_toolbar_hints_share_one_layout_in_every_language() -> None:
    """Tytuł, pod nim wiersze „etykieta: opis" — w każdej podpowiedzi i każdym języku."""
    try:
        for jezyk in ("pl", "en", "de"):
            set_language(jezyk)
            for klucz in _KLUCZE_PODPOWIEDZI:
                tytul, *wiersze = t(klucz).split("\n")
                assert tytul and ": " not in tytul and wiersze, (jezyk, klucz)
                assert all(": " in wiersz for wiersz in wiersze), (jezyk, klucz, wiersze)
        set_language("pl")
        assert "Prawy przycisk: zaznacz prostokąt, żeby oddalić" in t("toolbar_zoom")
    finally:
        set_language("pl")


def test_tooltip_bolds_the_labels() -> None:
    def cialo(root, app, sciezki):
        pasek = next(w for w in _widgety(root) if isinstance(w, _PasekWykresu))
        podpowiedz = pasek._podpowiedzi["Pan"]
        podpowiedz._pokaz()
        root.update()
        etykiety = [w for w in _widgety(podpowiedz._okno) if isinstance(w, tk.Label)]
        pogrubione = [w.cget("text") for w in etykiety if "bold" in str(w.cget("font"))]
        assert pogrubione[0] == "Przesuwanie", pogrubione
        assert "Lewy przycisk:" in pogrubione and "Prawy przycisk:" in pogrubione, pogrubione
        zwykle = [w.cget("text") for w in etykiety if "bold" not in str(w.cget("font"))]
        assert "przeciągnij, żeby zmienić skalę osi" in zwykle, zwykle
        podpowiedz._schowaj()
        assert podpowiedz._okno is None

    _w_oknie(2, cialo)


def test_cie_diagram_stands_in_the_middle() -> None:
    """Diagram z opisami osi i legendą ma takie same marginesy z lewej i z prawej.

    Sprawdzam szeroki panel (legenda obok diagramu) i wąski, wysoki (legenda
    na diagramie), po tym samym przebiegu poprawek, co w oknie i przy zapisie.
    """
    from matplotlib.transforms import Bbox

    def cialo(root, app, sciezki):
        app.select_all()
        app.chart1_var.set(t("chart_cie1931"))
        app.chart2_var.set(t("chart_none"))
        rekordy, metryki = app._dane_do_wykresow()
        for rozmiar in ((11.4, 4.8), (4.2, 5.0)):
            figura = Figure(figsize=rozmiar, dpi=110, layout="constrained")
            FigureCanvasAgg(figura)
            app._rysuj_panel_analizy(figura, rekordy, metryki)
            for _ in range(8):
                figura.canvas.draw()
                if not app._dopracuj_po_ulozeniu(figura, figura.canvas.get_renderer()):
                    break
            figura.canvas.draw()
            rysownik = figura.canvas.get_renderer()
            ax = figura.axes[0]
            obrysy = [ax.get_tightbbox(rysownik)]
            legenda = ax.get_legend()
            if legenda is not None and legenda.get_visible():
                obrysy.append(legenda.get_window_extent(rysownik))
            grupa = Bbox.union(obrysy)
            lewy, prawy = grupa.x0, figura.bbox.width - grupa.x1
            assert abs(lewy - prawy) <= 0.03 * figura.bbox.width + 4, (
                f"{rozmiar}: diagram nie na środku — z lewej {lewy:.0f} px, z prawej {prawy:.0f} px")

    _w_oknie(4, cialo)


def test_style_tab_lists_only_the_selected_spectra() -> None:
    def cialo(root, app, sciezki):
        def pola_grubosci():
            return [w for w in _widgety(app._style_inner) if isinstance(w, ttk.Spinbox)]

        app.clear_selection()
        app._przelacz_wybor_wczytanego(0)
        app._przelacz_wybor_wczytanego(2)
        root.update()
        assert len(pola_grubosci()) == 2, f"wierszy stylu: {len(pola_grubosci())}, wybrane: 2"
        podpisy = [w.cget("text") for w in _widgety(app._style_inner)
                   if isinstance(w, ttk.Label) and w.cget("text").startswith("widmo")]
        assert podpisy == ["widmo-00", "widmo-02"], podpisy

        app._przelacz_wybor_wczytanego(3)
        root.update()
        assert len(pola_grubosci()) == 3

        # Wpisywanie grubości nie może przebudować zakładki pod kursorem
        pole = pola_grubosci()[0]
        root.setvar(str(pole.cget("textvariable")), "2.5")
        root.update()
        assert pole.winfo_exists(), "zakładka Styl przebudowała się w trakcie wpisywania grubości"
        assert app._spectrum_styles[str(sciezki[0])]["width"] == 2.5

        app.clear_selection()
        root.update()
        assert not pola_grubosci()
        napisy = [w.cget("text") for w in _widgety(app._style_inner) if isinstance(w, ttk.Label)]
        assert t("hint_no_selected_style") in napisy, napisy

    _w_oknie(4, cialo)


def test_analysis_charts_are_redrawn_for_the_new_window_size() -> None:
    """Po zmianie rozmiaru okna wykresy Analizy są ułożone pod nowy rozmiar.

    Układ — jeden pod drugim czy obok siebie — zapada przy rysowaniu i zależy
    od wysokości rysunku. Bez rysowania od nowa po maksymalizacji okna zostawały
    dwa spłaszczone wykresy jeden pod drugim, z podpisami między nimi.
    """
    import time

    def siatka(figura):
        glowne = [osie for osie in figura.axes if osie.get_title(loc="left")]
        return glowne[0].get_subplotspec().get_geometry()[:2] if glowne else "komunikat"

    def cialo(root, app, sciezki):
        app.select_all()
        app.plot_notebook.select(1)
        app.chart1_var.set(t("chart_luminance_cct"))
        app.chart2_var.set(t("chart_integral_fwhm"))
        for geometria in ("1100x650", "1900x1000", "1200x700"):
            root.geometry(geometria + "+0+0")
            koniec = time.perf_counter() + 1.5
            while time.perf_counter() < koniec:
                root.update()
                time.sleep(0.02)
            wzor = Figure(figsize=app.analysis_figure.get_size_inches(), layout="constrained")
            FigureCanvasAgg(wzor)
            rekordy, metryki = app._dane_do_wykresow()
            app._rysuj_panel_analizy(wzor, rekordy, metryki)
            assert siatka(app.analysis_figure) == siatka(wzor), (
                f"{geometria}: w oknie {siatka(app.analysis_figure)}, "
                f"dla tego rozmiaru powinno być {siatka(wzor)}")

    _w_oknie(4, cialo)


def test_style_names_stay_distinct_when_shortened() -> None:
    nazwy = ["m2024-03-15T114950-pomiar", "m2024-03-15T114912-pomiar"]
    skrocone = SpektroMetrykaApp._przytnij_rozroznialnie(nazwy, 16)
    assert len(set(skrocone)) == 2 and all(len(n) <= 16 for n in skrocone), skrocone


if __name__ == "__main__":
    test_style_names_stay_distinct_when_shortened()
    test_toolbar_hints_share_one_layout_in_every_language()
    test_every_chart_toolbar_speaks_the_window_language_without_margins_tool()
    test_tooltip_bolds_the_labels()
    test_cie_diagram_stands_in_the_middle()
    test_analysis_charts_are_redrawn_for_the_new_window_size()
    test_style_tab_lists_only_the_selected_spectra()
    print("OK - pasek wykresu, podpowiedzi, styl tylko dla wybranych, diagram CIE na srodku.")
