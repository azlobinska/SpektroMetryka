"""Palety kolorów wykresów: kolorowa, czarno-biała do druku i bezpieczna dla daltonistów.

Użytkowniczka zauważyła, że barw wykresów o stałych kolorach (słupki Ra i R9,
całka, romby CCT i FWHM, średnia) nie da się zmienić. Wybrała palety do wyboru,
jedną dla wszystkich wykresów naraz.

Po obejrzeniu zapisanych plików poprawione: średnia w druku wyglądała jak
jeszcze jedno szare kreskowane widmo, a żółta linia z palety dla daltonistów
prawie ginęła na białym tle.

Uruchomienie samodzielne:
    python tests/test_chart_palettes.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from test_file_list_buttons import _build, _teardown  # noqa: E402

import numpy as np  # noqa: E402
from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.colors import to_hex, to_rgba, to_rgba_array  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

import spektrometryka.pipeline as pipeline  # noqa: E402
import spektrometryka.visualization as visualization  # noqa: E402
from spektrometryka.compare import spectrum_labels  # noqa: E402
from spektrometryka.gui import _WYKRESY_ANALIZY  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402
from spektrometryka.plotting import (  # noqa: E402
    chart_palette,
    chart_palette_context,
    color_from_cmap,
    palette_for,
    series_color,
    series_linestyle,
    set_chart_palette,
)


def _szary(kolor) -> bool:
    """Czy barwa jest odcieniem szarości — przezroczystość się nie liczy."""
    r, g, b, _a = to_rgba(kolor)
    return max(r, g, b) - min(r, g, b) < 0.02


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
        root, app, _sciezki = zbudowane
        try:
            cialo(root, app, Path(tmp))
        finally:
            set_language("pl")
            set_chart_palette("color")
            _teardown(root, app)


def _rysunek(app, wykres1: str, wykres2: str = "chart_none") -> Figure:
    app.chart1_var.set(t(wykres1))
    app.chart2_var.set(t(wykres2))
    rekordy, metryki = app._dane_do_wykresow()
    figura = Figure(figsize=(12, 9), dpi=100, layout="constrained")
    FigureCanvasAgg(figura)
    app._rysuj_panel_analizy(figura, rekordy, metryki)
    figura.canvas.draw()
    return figura


def _barwy_danych(figura) -> list:
    """Barwy wszystkiego, co przedstawia dane: linii, punktów, pasów i słupków."""
    barwy: list = []
    for osie in figura.axes:
        barwy += [linia.get_color() for linia in osie.get_lines()]
        for zbior in osie.collections:
            barwy += list(to_rgba_array(zbior.get_facecolor())) + list(to_rgba_array(zbior.get_edgecolor()))
        for ksztalt in osie.patches:
            barwy += [ksztalt.get_facecolor(), ksztalt.get_edgecolor()]
    return barwy


def _srednia_grubsza_od_widm(osie, nazwy: set[str]) -> None:
    """W druku średnia ma się odróżniać od szarych kreskowanych widm."""
    widma = [linia for linia in osie.get_lines() if linia.get_label() in nazwy]
    srednia = next(linia for linia in osie.get_lines() if linia.get_label() == t("legend_mean"))
    assert widma and srednia.get_linewidth() >= 2.6 > max(linia.get_linewidth() for linia in widma), (
        f"średnia {srednia.get_linewidth()} pt przy widmach {[linia.get_linewidth() for linia in widma]}")
    assert to_hex(srednia.get_color()) == "#000000", srednia.get_color()


def test_colour_palette_keeps_the_old_colours_and_the_others_tell_series_apart() -> None:
    assert chart_palette() == "color"
    for ile in (3, 10, 14):
        assert [to_hex(series_color(i, ile)) for i in range(ile)] == \
            [to_hex(color_from_cmap(palette_for(ile), i, ile)) for i in range(ile)]
        assert {series_linestyle(i, ile) for i in range(ile)} == {"-"}
    with chart_palette_context("print"):
        pary = {(to_hex(series_color(i, 12)), series_linestyle(i, 12)) for i in range(12)}
        assert len(pary) == 12, "w druku dwie serie wyglądają tak samo"
        assert all(_szary(series_color(i, 12)) for i in range(12))
    with chart_palette_context("colorblind"):
        barwy = [to_hex(series_color(i, 7)) for i in range(7)]
        assert len(set(barwy)) == 7 and barwy[0] == "#0072b2", barwy
        # Bez żółtej — cienka żółta linia na białym tle prawie ginie
        assert "#f0e442" not in {to_hex(series_color(i, 30)) for i in range(30)}
        pary = {(to_hex(series_color(i, 16)), series_linestyle(i, 16)) for i in range(16)}
        assert len(pary) == 16, "po wyczerpaniu barw serie się powtarzają"
        w_watku: list[str] = []
        watek = threading.Thread(target=lambda: w_watku.append(chart_palette()))
        watek.start()
        watek.join()
        assert w_watku == ["color"], "paleta przeciekła do innego wątku"
    assert chart_palette() == "color"


def test_print_palette_leaves_no_colour_on_any_chart_and_separates_series_by_lines_and_hatching() -> None:
    def cialo(root, app, tmp):
        app.select_all()
        app.chart_palette.set("print")
        assert chart_palette() == "print"
        nazwy = set(spectrum_labels(app._current_plot_records()))
        for klucz in _WYKRESY_ANALIZY:
            barwne = [kolor for kolor in _barwy_danych(_rysunek(app, klucz)) if not _szary(kolor)]
            assert not barwne, f"{t(klucz)}: w palecie do druku zostały barwy {[to_hex(k) for k in barwne[:4]]}"

        nalozenie = _rysunek(app, "chart_overlay").axes[0]
        linie = [linia for linia in nalozenie.get_lines() if linia.get_label() in nazwy]
        assert len(linie) == 4 and len({linia.get_linestyle() for linia in linie}) == 4, \
            [linia.get_linestyle() for linia in linie]
        _srednia_grubsza_od_widm(nalozenie, nazwy)
        _srednia_grubsza_od_widm(_rysunek(app, "chart_normalized").axes[0], nazwy)

        ra, r9 = _rysunek(app, "chart_ra_r9").axes[0].containers[:2]
        assert not ra.patches[0].get_hatch() and r9.patches[0].get_hatch() == "////"
        assert to_hex(r9.patches[0].get_facecolor()) == "#ffffff"

        # Podgląd i próbki kolorów w zakładce Styl idą za paletą
        app.odswiez_wykres()
        root.update()
        linie = [linia for linia in app.ax.get_lines() if linia.get_label() in nazwy]
        assert linie and all(_szary(linia.get_color()) for linia in linie)
        assert len({linia.get_linestyle() for linia in linie}) == len(linie)
        probki = [w for w in _widgety(app._style_inner) if isinstance(w, tk.Button)]
        assert probki and all(_szary(w.cget("bg")) for w in probki), [w.cget("bg") for w in probki]

    _w_oknie(4, cialo)


def test_colour_palette_is_unchanged_and_the_colour_blind_one_uses_okabe_ito() -> None:
    def cialo(root, app, tmp):
        app.select_all()

        def slupki():
            ra, r9 = _rysunek(app, "chart_ra_r9").axes[0].containers[:2]
            return to_hex(ra.patches[0].get_facecolor()), to_hex(r9.patches[0].get_facecolor())

        assert slupki() == ("#4c72b0", "#c0392b")
        nalozenie = _rysunek(app, "chart_overlay").axes[0]
        srednia = next(linia for linia in nalozenie.get_lines() if linia.get_label() == t("legend_mean"))
        assert (srednia.get_linewidth(), srednia.get_linestyle()) == (1.4, "--"), "kolorowa średnia się zmieniła"

        app.chart_palette.set("colorblind")
        assert slupki() == ("#0072b2", "#d55e00")
        romby = [to_hex(k) for osie in _rysunek(app, "chart_luminance_cct").axes
                 for zbior in osie.collections for k in to_rgba_array(zbior.get_facecolor())]
        assert "#e69f00" in romby, romby
        nazwy = set(spectrum_labels(app._current_plot_records()))
        barwy = [to_hex(linia.get_color()) for linia in _rysunek(app, "chart_overlay").axes[0].get_lines()
                 if linia.get_label() in nazwy]
        assert barwy == ["#0072b2", "#e69f00", "#009e73", "#d55e00"], barwy

    _w_oknie(4, cialo)


def test_palette_is_saved_in_the_session() -> None:
    def cialo(root, app, tmp):
        app.chart_palette.set("print")
        zapis = json.loads(json.dumps(app._zbuduj_zapis_widoku()))
        assert zapis["chart_palette"] == "print"
        app.chart_palette.set("color")
        app._zastosuj_zapis_widoku(zapis)
        assert app.chart_palette.get() == "print" and chart_palette() == "print"
        for zepsuta in ("sepia", ["print"], None):
            app._zastosuj_zapis_widoku({**zapis, "chart_palette": zepsuta})
            assert app.chart_palette.get() == "print", zepsuta

    _w_oknie(2, cialo)


def test_analysis_draws_its_files_and_the_report_charts_in_the_chosen_palette() -> None:
    wywolania: list[tuple[str, str]] = []
    prawdziwe = {nazwa: getattr(pipeline, nazwa)
                 for nazwa in ("plot_all_spectra", "plot_set_averages", "plot_cie1931", "create_pdf_report")}

    def zapisujaca(nazwa):
        def funkcja(*_a, **_k):
            wywolania.append((nazwa, chart_palette()))
            return []
        return funkcja

    for nazwa in prawdziwe:
        setattr(pipeline, nazwa, zapisujaca(nazwa))
    try:
        with tempfile.TemporaryDirectory() as tmp:
            siatka = np.arange(380.0, 781.0, 2.0)
            plik = Path(tmp) / "w.txt"
            plik.write_text("\n".join(f"{w:.1f}\t{np.exp(-((w - 520) / 40) ** 2):.5f}" for w in siatka),
                            encoding="utf-8")
            # Inne pismo, więc raport dostaje osobny komplet wykresów
            pipeline.run_pipeline([plik], Path(tmp) / "wynik", generate_plots=True, generate_pdf=True,
                                  generate_json=False, generate_svg=False, logger=lambda *_: None,
                                  font_scale=1.2, palette="print")
            info = json.loads((Path(tmp) / "wynik" / "run_info.json").read_text(encoding="utf-8"))
    finally:
        for nazwa, funkcja in prawdziwe.items():
            setattr(pipeline, nazwa, funkcja)
    assert info["palette"] == "print"
    assert len(wywolania) == 7 and all(paleta == "print" for _nazwa, paleta in wywolania), wywolania
    assert chart_palette() == "color"


def test_saved_files_have_grey_lines_and_white_cie_points_for_print() -> None:
    def cialo(root, app, tmp):
        app.select_all()
        rekordy, metryki = app._dane_do_wykresow()
        rysunki: list = []
        prawdziwy_zapis = visualization._save
        visualization._save = lambda figura, *_a, **_k: (rysunki.append(figura), [])[1]
        try:
            with chart_palette_context("print"):
                visualization.plot_all_spectra(rekordy, tmp)
                visualization.plot_cie1931(metryki, tmp)
        finally:
            visualization._save = prawdziwy_zapis
        widma, cie = rysunki
        nazwy = set(spectrum_labels(rekordy))
        linie = [linia for linia in widma.axes[0].get_lines() if linia.get_label() in nazwy]
        assert linie and all(_szary(linia.get_color()) for linia in linie)
        assert len({linia.get_linestyle() for linia in linie}) == len(linie)
        _srednia_grubsza_od_widm(widma.axes[0], nazwy)
        punkty = [k for zbior in cie.axes[0].collections for k in to_rgba_array(zbior.get_facecolor())]
        assert punkty and all(to_hex(k) == "#ffffff" for k in punkty), [to_hex(k) for k in punkty]
        assert not [k for k in _barwy_danych(cie) if not _szary(k)], "diagram CIE w druku ma barwy"

    _w_oknie(4, cialo)


if __name__ == "__main__":
    test_colour_palette_keeps_the_old_colours_and_the_others_tell_series_apart()
    test_analysis_draws_its_files_and_the_report_charts_in_the_chosen_palette()
    test_print_palette_leaves_no_colour_on_any_chart_and_separates_series_by_lines_and_hatching()
    test_colour_palette_is_unchanged_and_the_colour_blind_one_uses_okabe_ito()
    test_palette_is_saved_in_the_session()
    test_saved_files_have_grey_lines_and_white_cie_points_for_print()
    print("OK - palety kolorow dzialaja na wszystkich wykresach.")
