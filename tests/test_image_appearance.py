"""Wygląd zapisywanego obrazka i porządki w oknie zapisu oraz liście wykresów.

Uwagi z przeklikania programu:
  * „Własny rozmiar" stał w drugiej kolumnie i nie wyglądał na rozmiar,
  * w oknie zapisu brakowało położenia legendy, siatki, liczb przy słupkach
    i przezroczystego tła,
  * „Całki widmowe" dublowały „Całkę i FWHM" — wykres usunięty.

Uruchomienie samodzielne:
    python tests/test_image_appearance.py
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

import matplotlib.image as mpimg  # noqa: E402
from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from spektrometryka import image_sizes as rozmiary  # noqa: E402
from spektrometryka.gui import _WYKRESY_ANALIZY  # noqa: E402
from spektrometryka.i18n import _TRANSLATIONS, set_language, t  # noqa: E402
from spektrometryka.image_sizes import ImageSize  # noqa: E402
from spektrometryka.plotting import VALUE_LABEL_GID  # noqa: E402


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
            cialo(root, app, Path(tmp))
        finally:
            set_language("pl")
            _teardown(root, app)


def _rysunek(app, wykres1: str, wykres2: str) -> Figure:
    app.chart1_var.set(t(wykres1))
    app.chart2_var.set(t(wykres2))
    rekordy, metryki = app._dane_do_wykresow()
    figura = Figure(figsize=(12, 9), dpi=100, layout="constrained")
    FigureCanvasAgg(figura)
    app._rysuj_panel_analizy(figura, rekordy, metryki)
    figura.canvas.draw()
    return figura


def test_integrals_chart_is_gone_and_old_sessions_still_open() -> None:
    assert "chart_integrals" not in _WYKRESY_ANALIZY
    assert all("chart_integrals" not in slownik for slownik in _TRANSLATIONS.values())

    def cialo(root, app, tmp):
        app.select_all()
        zapis = app._zbuduj_zapis_widoku()
        zapis["analysis_charts"] = ["chart_integrals", "chart_ra_r9"]
        app._zastosuj_zapis_widoku(zapis)
        assert app.chart1_var.get() == t("chart_integral_fwhm"), app.chart1_var.get()
        assert app.chart2_var.get() == t("chart_ra_r9")

    _w_oknie(2, cialo)


def test_custom_size_stands_under_the_ready_sizes() -> None:
    def cialo(root, app, tmp):
        pomiar: dict = {}

        def zmierz():
            okno = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
            okno.update()
            radia = [w for w in _widgety(okno) if isinstance(w, ttk.Radiobutton)]
            wlasny = next(r for r in radia if str(r.cget("value")) == rozmiary.CUSTOM_KEY)
            gotowe = [r for r in radia if r is not wlasny]
            tytul = next(w for w in _widgety(okno) if isinstance(w, ttk.Entry)
                         and root.getvar(str(w.cget("textvariable"))) == "Pierwszy")
            pomiar.update(
                wlasny_x=wlasny.winfo_rootx(), gotowe_x=min(r.winfo_rootx() for r in gotowe),
                wlasny_y=wlasny.winfo_rooty(), gotowe_y=max(r.winfo_rooty() for r in gotowe),
                tytul_x=tytul.winfo_rootx(),
                opcje=[w.cget("text") for w in _widgety(okno) if isinstance(w, ttk.Checkbutton)],
            )
            okno.destroy()

        root.after(400, zmierz)
        app._zapytaj_o_rozmiar_obrazka(
            tytul="x", podpowiedz="x", pierwszy_klucz=rozmiary.SCREEN_KEY,
            wybrany_klucz=rozmiary.SCREEN_KEY, wlasny=None, przycisk="Dalej",
            tytuly=["Pierwszy"], wyglad=dict(app._wyglad_obrazka))
        assert abs(pomiar["wlasny_x"] - pomiar["gotowe_x"]) < 30, pomiar
        assert pomiar["wlasny_y"] > pomiar["gotowe_y"], "własny rozmiar nie stoi pod gotowymi"
        assert pomiar["tytul_x"] > pomiar["wlasny_x"] + 100, "tytuły nie są w prawej kolumnie"
        assert pomiar["opcje"] == [t("chk_image_grid"), t("chk_image_values"), t("chk_image_transparent")]

    _w_oknie(2, cialo)


def test_appearance_hides_grid_values_and_legend_or_moves_legend_below() -> None:
    def cialo(root, app, tmp):
        app.select_all()
        figura = _rysunek(app, "chart_luminance_cct", "chart_ra_r9")
        assert any(n.get_gid() == VALUE_LABEL_GID and n.get_visible()
                   for osie in figura.axes for n in osie.texts), "wykres bez podpisów wartości do sprawdzenia"
        app._zastosuj_wyglad_obrazka(figura, {"legenda": "bez", "siatka": False, "liczby": False})
        figura.canvas.draw()
        assert not any(osie.get_legend() for osie in figura.axes) and not figura.legends
        assert not any(linia.get_visible() for osie in figura.axes
                       for linia in osie.get_xgridlines() + osie.get_ygridlines())
        assert not any(n.get_gid() == VALUE_LABEL_GID and n.get_visible()
                       for osie in figura.axes for n in osie.texts)

        figura = _rysunek(app, "chart_luminance_cct", "chart_ra_r9")
        app._zastosuj_wyglad_obrazka(figura, {"legenda": "pod_wykresem", "siatka": True, "liczby": True})
        figura.canvas.draw()
        rysownik = figura.canvas.get_renderer()
        assert not any(osie.get_legend() for osie in figura.axes)
        assert len(figura.legends) == 1
        podpisy = [n.get_text() for n in figura.legends[0].get_texts()]
        assert t("legend_ra") in podpisy and t("axis_cct") in podpisy, podpisy
        ramka = figura.legends[0].get_window_extent(rysownik)
        najnizej = min(osie.get_tightbbox(rysownik).y0 for osie in figura.axes)
        assert ramka.y1 <= najnizej + 2 and ramka.y0 >= -1, (ramka, najnizej)

    _w_oknie(4, cialo)


def test_transparent_background_and_remembered_appearance() -> None:
    def cialo(root, app, tmp):
        app.select_all()
        app.chart1_var.set(t("chart_overlay"))
        app.chart2_var.set(t("chart_none"))
        plik = tmp / "przezroczysty.png"
        app._zapisz_w_rozmiarze(plik, ImageSize(10.0, 6.0, 100),
                                wyglad={"legenda": "na_wykresie", "siatka": True, "liczby": True,
                                        "przezroczyste": True})
        obraz = mpimg.imread(plik)
        assert obraz.shape[2] == 4 and obraz[0, 0, 3] == 0.0, "rogi obrazka nie są przezroczyste"

        from tkinter import filedialog, messagebox
        prawdziwe = (filedialog.asksaveasfilename, messagebox.showinfo)
        try:
            wybrany = {"legenda": "bez", "siatka": False, "liczby": False, "przezroczyste": False}

            def okno(**k):
                app._wyglad_z_okna = dict(wybrany)
                return rozmiary.SCREEN_KEY, None

            app._zapytaj_o_rozmiar_obrazka = okno
            filedialog.asksaveasfilename = lambda *a, **k: str(tmp / "ekran.png")
            messagebox.showinfo = lambda *a, **k: None
            app.eksportuj_panel()
            root.update()
            assert (tmp / "ekran.png").is_file()
            assert app._wyglad_obrazka == wybrany, app._wyglad_obrazka
            # Wykres w oknie wraca do swojego wyglądu
            assert any(osie.get_legend() for osie in app.analysis_figure.axes), "okno straciło legendę"
        finally:
            filedialog.asksaveasfilename, messagebox.showinfo = prawdziwe

    _w_oknie(3, cialo)


if __name__ == "__main__":
    test_integrals_chart_is_gone_and_old_sessions_still_open()
    test_custom_size_stands_under_the_ready_sizes()
    test_appearance_hides_grid_values_and_legend_or_moves_legend_below()
    test_transparent_background_and_remembered_appearance()
    print("OK - wyglad obrazka, wlasny rozmiar pod gotowymi, bez Calek widmowych.")
