"""Usterki znalezione dopiero przy klikaniu po oknie.

  - „Pokaż siatkę" nie wyłączał siatki — `ax.grid(False, alpha=0.2)`
    matplotlib traktuje jak włączenie, bo dostał właściwości linii;
  - otwarta zakładka Porównanie po zmianie wyboru widm pokazywała stare dane,
    dopóki nie kliknęło się „Odśwież porównanie";
  - po odznaczeniu wszystkich widm zakładka Analiza pokazywała stare wykresy;
  - skracanie nazw ucinało wspólny początek w środku liczby („3:00:57");
  - na wykresach z drugą osią romby przykrywały wartości słupków, a legenda
    przykrywała wartości albo wypychała je nad wykres;
  - tabela na karcie „Warunki pomiaru" miała 1 px wysokości.

Uruchomienie samodzielne:
    python tests/test_settings_and_comparison.py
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

from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)


def _build(folder: Path, ile: int = 4):
    set_language("pl")
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    root.withdraw()
    app = SpektroMetrykaApp(root)
    sciezki = []
    for indeks in range(ile):
        wartosci = 10.0 * np.exp(-((GRID - (450.0 + indeks * 40.0)) ** 2) / (2 * 30.0 ** 2)) + 0.5
        sciezka = folder / f"widmo-{indeks}.txt"
        sciezka.write_text(
            "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, wartosci)),
            encoding="utf-8",
        )
        sciezki.append(sciezka)
    app._load_paths(sciezki)
    app.select_all()
    for _ in range(4):
        root.update()
    return root, app


def _teardown(root: tk.Tk, app: SpektroMetrykaApp) -> None:
    app.stop_ui_queue()
    try:
        root.update()
    except tk.TclError:
        pass
    root.destroy()


def test_grid_switch_turns_the_grid_off_and_on() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp))
        if built is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = built
        try:
            def siatka_widoczna() -> bool:
                return any(linia.get_visible() for linia in app.ax.get_xgridlines())

            app.show_grid.set(True)
            app.odswiez_wykres()
            assert siatka_widoczna(), "siatka nie pojawia się mimo włączonego przełącznika"

            app.show_grid.set(False)
            app.odswiez_wykres()
            assert not siatka_widoczna(), "„Pokaż siatkę” wyłączone, a siatka nadal jest"

            # Pusty podgląd ma osobną gałąź rysowania
            app.clear_selection()
            app.odswiez_wykres()
            assert not siatka_widoczna(), "pusty podgląd pokazuje siatkę mimo wyłączenia"
        finally:
            _teardown(root, app)


def test_open_comparison_tab_follows_the_selection() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp))
        if built is None:
            return
        root, app = built
        try:
            app.plot_notebook.select(2)
            for _ in range(4):
                root.update()
            assert app._comparison_summary_var.get() != t("comparison_min_files")

            # Użytkownik ogląda tabelę metryk i zmienia wybór widm
            karty = app._comparison_notebook
            karta_metryk = next(k for k in karty.tabs() if karty.tab(k, "text") == t("tab_metrics"))
            karty.select(karta_metryk)
            root.update()

            app.clear_selection()
            app._przelacz_wybor_wczytanego(0)
            for _ in range(4):
                root.update()
            assert app._comparison_summary_var.get() == t("comparison_min_files"), (
                "otwarta zakładka Porównanie nie zauważyła, że zostało jedno widmo: "
                f"{app._comparison_summary_var.get()!r}"
            )

            app.select_all()
            for _ in range(4):
                root.update()
            assert app._comparison_summary_var.get() != t("comparison_min_files"), (
                "po ponownym wybraniu widm porównanie się nie odświeżyło"
            )
            karty = app._comparison_notebook
            assert karty.tab(karty.select(), "text") == t("tab_metrics"), (
                "odświeżenie przerzuciło z tabeli metryk na pierwszą kartę"
            )
        finally:
            _teardown(root, app)


def test_analysis_tab_empties_when_nothing_is_selected() -> None:
    """Po odznaczeniu wszystkich widm zakładka Analiza nie może pokazywać starych wykresów."""
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp))
        if built is None:
            return
        root, app = built
        try:
            app.plot_notebook.select(1)
            for _ in range(4):
                root.update()
            app.clear_selection()
            for _ in range(4):
                root.update()
            napisy = [n.get_text() for osie in app.analysis_figure.axes for n in osie.texts]
            linie = [linia for osie in app.analysis_figure.axes for linia in osie.get_lines()]
            assert t("no_files_analysis") in napisy and not linie, (
                "po odznaczeniu wszystkiego Analiza nadal pokazuje wykresy widm "
                f"({len(linie)} linii)"
            )
        finally:
            _teardown(root, app)


def test_short_names_are_cut_at_separators() -> None:
    """Wspólny początek nazw ucinam na granicy fragmentu, nie w środku liczby.

    Z „2024-03-15T13:00:57" i „2024-03-15T14:38:46" wspólne jest „2024-03-15T1",
    więc na osi zostawało „3:00:57" — wyglądało to jak inna godzina.
    """
    from spektrometryka.plotting import shorten_sample_names

    czasy = ["2024-03-15T13:00:57", "2024-03-15T14:38:46", "2024-03-15T12:09:21"]
    wynik = shorten_sample_names(czasy)
    assert wynik == ["13:00:57", "14:38:46", "12:09:21"], wynik

    diody = ["Oprawa-50-0480", "Oprawa-27-0480", "Oprawa-30-0960"]
    wynik = shorten_sample_names(diody)
    assert wynik == ["50-0480", "27-0480", "30-0960"], wynik

    # Nic wspólnego — nazwy zostają całe
    rozne = ["Oprawa-27-0480", "2024-03-15T11:49:50"]
    assert shorten_sample_names(rozne) == rozne


_DANE = Path(__file__).resolve().parent.parent.parent / "zestaw 3"


def _pliki_zestawu(ile: int) -> list[Path]:
    return [p for p in sorted(_DANE.glob("*.txt")) if not p.name.startswith("CK")][:ile]


def test_values_and_markers_do_not_cover_each_other() -> None:
    """Wartości nad słupkami nie mogą leżeć pod rombami drugiej osi ani na tytule.

    Na wykresach z dwiema osiami podpisy słupków powstawały, zanim na wykresie
    stanęły romby CCT i FWHM, a podpisy rombów — zanim druga oś dostała swój
    zakres. Na obrazku 13 × 9 cm romb przekreślał „285", a „163" wchodziło
    na tytuł „Całka i FWHM".
    """
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.collections import PathCollection
    from matplotlib.figure import Figure
    from matplotlib.text import Text

    pliki = _pliki_zestawu(8)
    if len(pliki) < 8:
        print("POMINIETO - brak danych pomiarowych")
        return
    set_language("pl")
    try:
        root = tk.Tk()
    except tk.TclError:
        return
    root.withdraw()
    app = SpektroMetrykaApp(root)
    try:
        app._load_paths(pliki)
        app.select_all()
        root.update()
        records, metrics = app._dane_do_wykresow()
        app.chart1_var.set(t("chart_luminance_cct"))
        app.chart2_var.set(t("chart_integral_fwhm"))

        for szer_cm, wys_cm, dpi in ((13, 9, 250), (16, 10, 300)):
            figura = Figure(figsize=(szer_cm / 2.54, wys_cm / 2.54), dpi=dpi, layout="constrained")
            FigureCanvasAgg(figura)
            app._rysuj_panel_analizy(figura, records, metrics)
            figura.canvas.draw()
            rysownik = figura.canvas.get_renderer()

            znaczniki = []
            for osie in figura.axes:
                for zbior in osie.collections:
                    if not isinstance(zbior, PathCollection) or not len(zbior.get_offsets()):
                        continue
                    ekran = zbior.get_offset_transform().transform(zbior.get_offsets())
                    rozmiary = zbior.get_sizes()
                    for k, (px, py) in enumerate(ekran):
                        pol = (float(rozmiary[k % len(rozmiary)]) ** 0.5) * dpi / 72 / 2
                        znaczniki.append((px - pol, py - pol, px + pol, py + pol))

            legendy = [osie.get_legend().get_window_extent(rysownik)
                       for osie in figura.axes if osie.get_legend() is not None]

            def nachodza(b, x0, y0, x1, y1) -> bool:
                return min(b.x1, x1) - max(b.x0, x0) > 1 and min(b.y1, y1) - max(b.y0, y0) > 1

            # Legenda stawiana na końcu przykrywała wartości nad najwyższymi
            # słupkami, a „best" nie widział rombów narysowanych na drugiej osi
            for legenda in legendy:
                for znacznik in znaczniki:
                    assert not nachodza(legenda, *znacznik), (
                        f"{szer_cm}×{wys_cm} cm: legenda przykrywa romb"
                    )

            for osie in figura.axes:
                pole = osie.get_window_extent(rysownik)
                for napis in osie.texts:
                    if not napis.get_text().strip():
                        continue
                    if hasattr(napis, "update_positions"):
                        napis.update_positions(rysownik)
                    b = Text.get_window_extent(napis, rysownik)
                    assert b.y1 <= pole.y1 + 1, (
                        f"{szer_cm}×{wys_cm} cm: podpis „{napis.get_text()}” wychodzi nad wykres"
                    )
                    for znacznik in znaczniki:
                        assert not nachodza(b, *znacznik), (
                            f"{szer_cm}×{wys_cm} cm: podpis „{napis.get_text()}” leży pod rombem"
                        )
                    for legenda in legendy:
                        assert not nachodza(b, legenda.x0, legenda.y0, legenda.x1, legenda.y1), (
                            f"{szer_cm}×{wys_cm} cm: legenda przykrywa podpis „{napis.get_text()}”"
                        )
    finally:
        app.stop_ui_queue()
        try:
            root.update()
        except tk.TclError:
            pass
        root.destroy()


def test_conditions_table_is_visible_next_to_the_description() -> None:
    """Karta „Warunki pomiaru" ma pokazywać tabelę, nie tylko opis.

    Pole opisu miało stałe dziewięć wierszy i w oknie normalnej wielkości
    zabierało całą wysokość karty — z tabeli widać było sam nagłówek.
    """
    pliki = _pliki_zestawu(8)
    if len(pliki) < 8:
        return
    set_language("pl")
    try:
        root = tk.Tk()
    except tk.TclError:
        return
    root.geometry("1280x720+0+0")
    app = SpektroMetrykaApp(root)
    try:
        app._load_paths(pliki)
        app.select_all()
        app.plot_notebook.select(2)
        for _ in range(8):
            root.update()
        karty = app._comparison_notebook
        karta = next(k for k in karty.tabs() if karty.tab(k, "text") == t("tab_conditions"))
        karty.select(karta)
        for _ in range(8):
            root.update()

        drzewa = []

        def zbierz(widget) -> None:
            if widget.winfo_class() == "Treeview":
                drzewa.append(widget)
            for dziecko in widget.winfo_children():
                zbierz(dziecko)

        zbierz(karty.nametowidget(karta))
        assert drzewa, "karta warunków nie ma tabeli"
        assert drzewa[0].winfo_height() >= 60, (
            f"tabela warunków ma {drzewa[0].winfo_height()} px wysokości — widać sam nagłówek"
        )
    finally:
        app.stop_ui_queue()
        try:
            root.update()
        except tk.TclError:
            pass
        root.destroy()


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - siatka sie wylacza, a porownanie nadaza za wyborem.")
