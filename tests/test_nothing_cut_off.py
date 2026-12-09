"""Nic nie może być ucięte ani nieodróżnialne.

Usterki znalezione skanerem, który przechodził każdą kartę okna w trzech
językach przy skalowaniu ekranu 150% i mierzył napisy, tabele oraz wykresy:
  - nagłówki kolumn tabel były ucięte, bo szerokości wpisano w pikselach;
  - opis porównania ucinał drugą nazwę najbardziej różniącej się pary;
  - liczby w komórkach macierzy SAM wchodziły na siebie przy 17 próbkach;
  - opis osi Y i tytuł wystawały poza rysunek po jego ostatecznym ułożeniu;
  - pod różnymi słupkami stało to samo „m2024-…", legenda miała dwa wpisy
    „pomiar", część wykresów podpisywała próbki nazwą z nagłówka, a część
    nazwą pliku, a na wykresie całki i FWHM brakowało piętnastej próbki;
  - w raporcie PDF nagłówek „FWHM [nm]" był szerszy od swojej kolumny.

Uruchomienie samodzielne:
    python tests/test_nothing_cut_off.py
"""
from __future__ import annotations

import sys
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont
from tkinter import ttk

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.text import Text  # noqa: E402

from spektrometryka.compare import spectrum_labels  # noqa: E402
from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)

# Nazwy jak z przyrządu: ten sam dzień, różni je dopiero godzina na końcu
_NAZWY = [f"m2024-03-15T{12 + i // 5:02d}{(i * 7) % 60:02d}{(i * 13) % 60:02d}" for i in range(15)]


def _widmo(sciezka: Path, srodek: float, szerokosc: float = 30.0) -> Path:
    # Dwa pasma, żeby było z czego liczyć temperaturę barwową i wskaźniki barw
    wartosci = (10.0 * np.exp(-((GRID - srodek) ** 2) / (2 * szerokosc ** 2))
                + 6.0 * np.exp(-((GRID - 455.0) ** 2) / (2 * 12.0 ** 2)) + 0.5)
    sciezka.parent.mkdir(parents=True, exist_ok=True)
    sciezka.write_text(
        "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, wartosci)), encoding="utf-8"
    )
    return sciezka


def _zestaw(folder: Path, ile: int = 15) -> list[Path]:
    sciezki = [_widmo(folder / f"{nazwa}.txt", 540.0 + 6.0 * i, 40.0 + i)
               for i, nazwa in enumerate(_NAZWY[:ile])]
    # Ten sam plik w dwóch folderach — dwie próbki o tej samej nazwie
    sciezki.append(_widmo(folder / "partia_A" / "pomiar.txt", 580.0))
    sciezki.append(_widmo(folder / "partia_B" / "pomiar.txt", 610.0))
    return sciezki


def _aplikacja(jezyk: str, sciezki: list[Path], widoczne: bool = False):
    set_language(jezyk)
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    if widoczne:
        root.geometry("1280x720+0+0")
    else:
        root.withdraw()
    app = SpektroMetrykaApp(root)
    app._load_paths(sciezki)
    app.select_all()
    for _ in range(4):
        root.update()
    return root, app


def _zamknij(root: tk.Tk, app: SpektroMetrykaApp) -> None:
    app.stop_ui_queue()
    try:
        root.update()
    except tk.TclError:
        pass
    root.destroy()


def _pasuje(podpis: str, nazwa: str) -> bool:
    """Czy podpis, być może skrócony wielokropkiem, pochodzi od tej nazwy."""
    czesci = podpis.split("…")
    if len(czesci) == 1:
        return podpis == nazwa
    return (nazwa.startswith(czesci[0]) and nazwa.endswith(czesci[-1])
            and len(nazwa) >= len(czesci[0]) + len(czesci[-1]))


def _nachodza(a, b) -> bool:
    return min(a.x1, b.x1) - max(a.x0, b.x0) > 1 and min(a.y1, b.y1) - max(a.y0, b.y0) > 1


def _wystaje(obrys, ramka) -> float:
    return max(ramka.x0 - obrys.x0, obrys.x1 - ramka.x1, ramka.y0 - obrys.y0, obrys.y1 - ramka.y1)


def test_samples_have_the_same_distinct_names_on_every_chart() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        gotowe = _aplikacja("pl", _zestaw(Path(tmp)))
        if gotowe is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = gotowe
        try:
            records, metrics = app._dane_do_wykresow()
            oczekiwane = set(spectrum_labels(records))
            assert "partia_A/pomiar" in oczekiwane and "partia_B/pomiar" in oczekiwane

            for klucz in ("chart_luminance_cct", "chart_ra_r9",
                          "chart_integral_fwhm", "chart_overlay", "chart_normalized", "chart_tm30"):
                figura = Figure(figsize=(24, 5), dpi=100, layout="constrained")
                FigureCanvasAgg(figura)
                ax = figura.add_subplot(111)
                app.analysis_figure = figura
                app._rysuj_wykres_o_nazwie(ax, t(klucz), records, metrics, show_subtitle=True)
                figura.canvas.draw()
                if klucz in ("chart_overlay", "chart_normalized", "chart_tm30"):
                    podpisy = [e for e in ax.get_legend_handles_labels()[1]
                               if e in oczekiwane or e.endswith("pomiar")]
                else:
                    podpisy = [n.get_text() for n in ax.get_xticklabels() if n.get_text()]
                if klucz == "chart_ra_r9" and not ax.patches:
                    continue
                assert len(podpisy) == len(set(podpisy)), f"{t(klucz)}: powtórzone nazwy {sorted(podpisy)}"
                # Podpis bywa skrócony („m2024-03-15T1200…"), ale ma wskazywać
                # dokładnie jedną próbkę z listy plików
                trafione: set[str] = set()
                for podpis in podpisy:
                    kandydaci = [n for n in oczekiwane if _pasuje(podpis, n)]
                    assert len(kandydaci) == 1, f"{t(klucz)}: podpis „{podpis}” pasuje do {kandydaci}"
                    trafione.update(kandydaci)
                assert trafione == oczekiwane, (
                    f"{t(klucz)}: brakuje nazw z listy plików: {sorted(oczekiwane - trafione)[:4]}"
                )
                if klucz == "chart_integral_fwhm":
                    slupki = [p for p in ax.patches if p.get_height() == p.get_height()]
                    assert len(slupki) == len(records), (
                        f"całka i FWHM: {len(slupki)} słupków przy {len(records)} próbkach"
                    )
        finally:
            _zamknij(root, app)


def test_truncated_names_stay_distinct() -> None:
    wynik = SpektroMetrykaApp._przytnij_rozroznialnie(_NAZWY[:8], 8)
    assert len(set(wynik)) == 8, wynik
    assert all(len(n) <= 8 for n in wynik), wynik
    assert SpektroMetrykaApp._przytnij_rozroznialnie(["A1", "B2"], 8) == ["A1", "B2"]


def test_table_headings_and_cells_fit_their_columns() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        gotowe = _aplikacja("de", _zestaw(Path(tmp), 6))
        if gotowe is None:
            return
        root, app = gotowe
        try:
            app.plot_notebook.select(2)
            for _ in range(6):
                root.update()
            wartosci = list(app._reference_box.cget("values"))
            app.reference_var.set(wartosci[1])
            app.odswiez_karte_porownania()
            root.update()

            styl = ttk.Style()

            def czcionka(opis: str, domyslna: str):
                try:
                    return tkfont.nametofont(opis or domyslna)
                except tk.TclError:
                    return tkfont.Font(root=root, font=opis or domyslna)

            f_wiersz = czcionka(styl.lookup("Treeview", "font"), "TkDefaultFont")
            f_naglowek = czcionka(styl.lookup("Heading", "font"), "TkHeadingFont")
            drzewa = []

            def zbierz(w) -> None:
                if w.winfo_class() == "Treeview":
                    drzewa.append(w)
                for dziecko in w.winfo_children():
                    zbierz(dziecko)

            zbierz(app._comparison_notebook)
            assert len(drzewa) >= 3, f"znaleziono {len(drzewa)} tabel"
            for drzewo in drzewa:
                for indeks, kolumna in enumerate(drzewo["columns"]):
                    szerokosc = int(drzewo.column(kolumna, "width"))
                    naglowek = str(drzewo.heading(kolumna, "text"))
                    assert f_naglowek.measure(naglowek) + 10 <= szerokosc, (
                        f"nagłówek „{naglowek}” ({f_naglowek.measure(naglowek)} px) w kolumnie {szerokosc} px"
                    )
                    for iid in drzewo.get_children(""):
                        wartosc = str(drzewo.item(iid, "values")[indeks])
                        assert f_wiersz.measure(wartosc) + 10 <= szerokosc, (
                            f"„{wartosc}” w kolumnie „{naglowek}” ({szerokosc} px) jest ucięte"
                        )
        finally:
            _zamknij(root, app)


def test_comparison_summary_is_wrapped_not_cut() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        sciezki = [_widmo(folder / f"dioda-bardzo-dluga-nazwa-probki-numer-{i:02d}-seria-kontrolna.txt",
                          520.0 + 25.0 * i) for i in range(4)]
        gotowe = _aplikacja("pl", sciezki, widoczne=True)
        if gotowe is None:
            return
        root, app = gotowe
        try:
            app.plot_notebook.select(2)
            for _ in range(10):
                root.update()
            zmienna = str(app._comparison_summary_var)
            etykiety = []

            def zbierz(w) -> None:
                if w.winfo_class() == "TLabel" and str(w.cget("textvariable")) == zmienna:
                    etykiety.append(w)
                for dziecko in w.winfo_children():
                    zbierz(dziecko)

            zbierz(root)
            assert etykiety, "brak opisu porównania"
            opis = etykiety[0]
            assert "vs" in app._comparison_summary_var.get()
            assert opis.winfo_reqwidth() <= opis.winfo_width() + 1, (
                f"opis porównania potrzebuje {opis.winfo_reqwidth()} px, a ma {opis.winfo_width()} px"
            )
        finally:
            _zamknij(root, app)


def test_sam_matrix_numbers_do_not_run_into_each_other() -> None:
    set_language("pl")
    try:
        root = tk.Tk()
    except tk.TclError:
        return
    root.withdraw()
    app = SpektroMetrykaApp(root)
    try:
        los = np.random.default_rng(3)
        ile = 17
        wartosci = los.uniform(10.0, 26.0, size=(ile, ile))
        wartosci = (wartosci + wartosci.T) / 2
        np.fill_diagonal(wartosci, 0.0)
        # Rozmiar karty zmierzony w oknie 1575 × 993 przy skalowaniu 150%
        figura = Figure(figsize=(840 / 144, 301 / 144), dpi=144, layout="constrained")
        FigureCanvasAgg(figura)
        app._rysuj_macierz_sam(figura, _NAZWY[:15] + ["partia_A/pomiar", "partia_B/pomiar"], wartosci)
        figura.canvas.draw()
        rysownik = figura.canvas.get_renderer()
        obrysy = [n.get_window_extent(rysownik) for a in figura.axes for n in a.texts]
        for i in range(len(obrysy)):
            for j in range(i + 1, len(obrysy)):
                assert not _nachodza(obrysy[i], obrysy[j]), "liczby w sąsiednich komórkach macierzy nachodzą na siebie"
    finally:
        _zamknij(root, app)


def test_titles_and_axis_labels_stay_inside_the_chart() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        for jezyk, wykres1, wykres2, rozmiar, dpi, pismo in (
            ("en", "chart_tm30", "chart_ra_r9", (812, 378), 144, "10"),
            # Jeden wykres pod drugim: opisy osi Y zlewały się w jeden napis,
            # a legenda Ra i R9 stała na słupkach ostatnich próbek. W oknie przy
            # skalowaniu 150% rysunek ma 165 dpi — przy 144 legenda się mieściła
            # i test tego nie widział.
            ("pl", "chart_tm30", "chart_ra_r9", (936, 378), 144, "10"),
            ("pl", "chart_tm30", "chart_ra_r9", (940, 380), 165, "10"),
            ("pl", "chart_overlay", "chart_none", (844, 378), 144, "10"),
            ("pl", "chart_luminance_cct", "chart_integral_fwhm", (1089, 425), 144, "10"),
            # Największa czcionka w najszerszym kroju — DejaVu Sans jest szerszy
            # od każdego innego kroju z listy
            ("pl", "chart_tm30", "chart_ra_r9", (940, 380), 165, "14"),
            ("pl", "chart_overlay", "chart_none", (844, 378), 144, "14"),
            ("pl", "chart_luminance_cct", "chart_integral_fwhm", (1089, 425), 144, "14"),
        ):
            gotowe = _aplikacja(jezyk, _zestaw(Path(tmp) / jezyk / wykres1))
            if gotowe is None:
                return
            root, app = gotowe
            try:
                app.font_size.set(pismo)
                app.chart1_var.set(t(wykres1))
                app.chart2_var.set(t(wykres2))
                records, metrics = app._dane_do_wykresow()
                figura = Figure(figsize=(rozmiar[0] / dpi, rozmiar[1] / dpi), dpi=dpi, layout="constrained")
                FigureCanvasAgg(figura)
                app._rysuj_panel_analizy(figura, records, metrics)
                for _proba in range(3):
                    figura.canvas.draw()
                    if not app._dopracuj_po_ulozeniu(figura, figura.canvas.get_renderer()):
                        break
                figura.canvas.draw()
                rysownik = figura.canvas.get_renderer()
                # Poprawki muszą się ustalić: gdyby każde rysowanie coś zmieniało,
                # okno przerysowywałoby wykres bez końca
                assert not app._dopracuj_po_ulozeniu(figura, rysownik), (
                    f"[{jezyk}, {pismo} pt] {t(wykres1)}: poprawki po ułożeniu nie ustalają się"
                )
                figura.canvas.draw()
                rysownik = figura.canvas.get_renderer()
                ramka = figura.bbox
                for a in figura.axes:
                    for napis in (a.title, a._left_title, a.yaxis.label, a.xaxis.label):
                        if napis.get_visible() and napis.get_text():
                            wystaje = _wystaje(napis.get_window_extent(rysownik), ramka)
                            assert wystaje <= 2, (
                                f"[{jezyk}, {pismo} pt] {t(wykres1)}: „{napis.get_text()}” wystaje poza rysunek o {wystaje:.0f} px"
                            )
                    pole = a.get_window_extent(rysownik)
                    if a.yaxis.label.get_visible() and a.yaxis.label.get_text():
                        wysokosc = a.yaxis.label.get_window_extent(rysownik).height
                        assert wysokosc <= pole.height + 2, (
                            f"[{jezyk}, {pismo} pt] {t(wykres1)}: opis osi „{a.yaxis.label.get_text()}” ma {wysokosc:.0f} px "
                            f"przy polu {pole.height:.0f} px — wchodzi na sąsiedni wykres"
                        )
                    legenda = a.get_legend()
                    if legenda is not None:
                        obrys_legendy = legenda.get_window_extent(rysownik)
                        for p in a.patches:
                            if p.__class__.__name__ != "Rectangle" or not np.isfinite(p.get_height()):
                                continue
                            s = p.get_window_extent(rysownik)
                            if s.width <= 0 or s.height <= 0:
                                continue
                            assert not (obrys_legendy.x0 < s.x1 - 1 and obrys_legendy.x1 > s.x0 + 1
                                        and obrys_legendy.y0 < s.y1 - 1 < obrys_legendy.y1), (
                                f"[{jezyk}, {pismo} pt] {t(wykres1)}: legenda przykrywa wierzchołek słupka"
                            )
                    widoczne = [Text.get_window_extent(n, rysownik) for n in a.texts
                                if n.get_visible() and n.get_text().strip()]
                    for i in range(len(widoczne)):
                        for j in range(i + 1, len(widoczne)):
                            assert not _nachodza(widoczne[i], widoczne[j]), (
                                f"[{jezyk}, {pismo} pt] {t(wykres1)}: podpisy na wykresie nachodzą na siebie"
                            )
            finally:
                # Wielkość pisma jest ustawieniem wątku — nie może przejść na kolejne testy
                app.font_size.set("10")
                _zamknij(root, app)


def test_corrections_after_layout_reach_the_screen() -> None:
    """Poprawka po ułożeniu rysunku musi zamówić jeszcze jedno narysowanie.

    `draw_idle` wołane z wnętrza rysowania zamówionego przez `draw_idle` nic nie
    robiło, więc poprawiony tytuł i skrócony opis osi czekały na ekranie do
    następnego odświeżenia. Skaner tego nie widział, bo sam rysował drugi raz.
    Tu poprawka udaje, że coś zmieniła, i sprawdzam, czy płótno narysowało się
    ponownie — dla podglądu, Analizy i karty Mieszanie.
    """
    with tempfile.TemporaryDirectory() as tmp:
        gotowe = _aplikacja("pl", _zestaw(Path(tmp), 3))
        if gotowe is None:
            return
        root, app = gotowe
        try:
            for nazwa, plotno in (("podgląd", app.canvas), ("Analiza", app.analysis_canvas),
                                  ("Mieszanie", app._mix_canvas)):
                for _ in range(10):
                    root.update()
                odpowiedzi = iter([True])
                app._dopracuj_po_ulozeniu = lambda _figura, _rysownik: next(odpowiedzi, False)
                narysowania: list[int] = []
                polaczenie = plotno.mpl_connect("draw_event", lambda _z: narysowania.append(1))
                plotno.draw_idle()
                for _ in range(10):
                    root.update()
                plotno.mpl_disconnect(polaczenie)
                del app._dopracuj_po_ulozeniu
                assert len(narysowania) >= 2, (
                    f"{nazwa}: po poprawce płótno narysowało się {len(narysowania)} raz — "
                    "poprawiony rysunek nie trafił na ekran"
                )
        finally:
            _zamknij(root, app)


def test_pdf_table_cells_fit_their_columns() -> None:
    import pandas as pd

    from spektrometryka import reporting

    zmierzone: list[tuple[str, float, float]] = []

    class Zbieracz:
        def savefig(self, fig, **_kw) -> None:
            fig.canvas.draw()
            rysownik = fig.canvas.get_renderer()
            for a in fig.axes:
                for tabela in a.tables:
                    for komorka in tabela.get_celld().values():
                        zmierzone.append((komorka.get_text().get_text(),
                                          komorka.get_text().get_window_extent(rysownik).width,
                                          komorka.get_window_extent(rysownik).width))

    set_language("pl")
    waska = pd.DataFrame({
        "Próbka": ["Oprawa-27-0480", "m2024-03-15T120921", "partia_A/pomiar"] * 2,
        "FWHM [nm]": ["12.34"] * 6, "Całka [mW/m²]": ["1952.1"] * 6, "λd / λdc [nm]": ["583"] * 6,
    })
    szeroka = pd.DataFrame({f"Wskaźnik szczególny R{i} [–]": ["99.9"] * 4 for i in range(1, 16)})
    szeroka.insert(0, "Próbka", ["Oprawa-27-0480"] * 4)
    for df in (waska, szeroka):
        reporting._table_pages(Zbieracz(), "Tabela", df)
    za_szerokie = [(s, round(tw), round(cw)) for s, tw, cw in zmierzone if tw > cw + 1]
    assert zmierzone and not za_szerokie, f"teksty szersze od kolumn: {za_szerokie[:4]}"


def test_narrative_pages_do_not_drop_any_line() -> None:
    """Strona tekstowa przy nadmiarze treści przechodzi na następną, a nie gubi.

    Pętla rysująca przerywała dawniej przy wyczerpaniu miejsca i resztę wierszy
    porzucała bez śladu: na stronie podsumowania ginęły dwie z pięciu par
    wymagających uwagi. Zliczam wiersze oddane do rysowania i porównuję z tym,
    co weszło na strony.
    """
    from spektrometryka import reporting

    sekcje = [
        (f"Sekcja {numer}", [f"Wiersz {numer}.{wiersz} " + "x" * 60 for wiersz in range(9)])
        for numer in range(6)
    ]
    elementy = reporting._text_elements(sekcje)
    strony = reporting._paginate_text(elementy)

    oddane = [tekst for rodzaj, tekst in elementy if rodzaj == "wiersz"]
    wypisane = [tekst for strona in strony for rodzaj, tekst in strona if rodzaj == "wiersz"]
    assert wypisane == oddane, (
        f"zgubionych wierszy: {len(oddane) - len(wypisane)} "
        f"(oddano {len(oddane)}, wypisano {len(wypisane)})"
    )
    assert len(strony) > 1, "przy tej ilości treści powinna powstać więcej niż jedna strona"

    # Żadna strona nie może schodzić poniżej dolnej granicy pola tekstu
    for numer, strona in enumerate(strony, start=1):
        y = reporting._TEXT_TOP
        for rodzaj, _ in strona:
            y -= reporting._TEXT_HEIGHTS[rodzaj]
        assert y >= reporting._TEXT_BOTTOM - reporting._TEXT_HEIGHTS["odstep"], (
            f"strona {numer} wychodzi poza pole tekstu (y = {y:.3f})"
        )

    # Przerwana sekcja dostaje swój nagłówek jeszcze raz
    for strona in strony[1:]:
        if strona and strona[0][0] == "wiersz":
            raise AssertionError("kolejna strona zaczyna się wierszem bez nagłówka sekcji")


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - nic nie jest uciete ani nieodroznialne.")
