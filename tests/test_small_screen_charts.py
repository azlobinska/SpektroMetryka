"""Czytelność wykresów w oknie na małym ekranie.

Na ekranie o wysokości 720 punktów zakładka Analiza dostaje około 260 pikseli,
z czego na samo płótno zostaje niecałe dwa cale. Przy dwóch wykresach naraz każdy
dostaje jeszcze połowę tej szerokości. W takiej przestrzeni piętnaście nazw próbek
pochylonych pod kątem zabierało ponad połowę wysokości, wartości nad słupkami
zlewały się w plamę, a legenda diagramu chromatyczności zasłaniała cały wykres.

Test sprawdza dla każdego widoku i obu rozmiarów:
  - czy nic nie wychodzi poza rysunek,
  - czy na samo pole wykresu zostaje sensowna część wysokości,
  - czy rysowane podpisy nie nachodzą na siebie,
  - czy legenda nie zasłania wykresu.

Uruchomienie samodzielne:
    python tests/test_small_screen_charts.py
"""
from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.text import Text  # noqa: E402

from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402

_WIDOKI = (
    "chart_overlay", "chart_normalized", "chart_mean_std", "chart_cie1931",
    "chart_luminance_cct", "chart_tm30", "chart_ra_r9",
    "chart_integral_fwhm",
    # Wykresy zakładki Porównanie — rysowane osobno
    "porownanie_macierz",
)

# Rozmiary zmierzone w oknie na ekranie 1280×720: cały panel i połowa przy
# dwóch wykresach naraz
_ROZMIARY = ((5.72, 1.93, "cały panel"), (2.86, 1.93, "połowa panelu"))

# Zachodzenie poniżej tego progu jest przy tym rozmiarze pisma niewidoczne
_TOLERANCJA_PX = 1.0

# Tyle wysokości rysunku musi zostać na samo pole wykresu
_MIN_POLE = 0.45

# Tyle wykresu wolno zająć legendzie
_MAX_LEGENDA = 0.55

_DANE = Path(__file__).resolve().parent.parent.parent


def _rysowane_podpisy(figure, renderer):
    """Podpisy, które naprawdę trafiają na rysunek.

    Podziałki spoza zakresu osi oraz oś ukryta przy drugiej skali mają swoje
    obiekty tekstowe, ale nikt ich nie widzi — liczenie ich dawało fałszywe
    alarmy w narożniku osi.
    """
    pola = []
    for osie in figure.axes:
        for napis in osie.texts:
            if napis.get_text().strip():
                if hasattr(napis, "update_positions"):
                    napis.update_positions(renderer)
                pola.append((napis.get_text(), Text.get_window_extent(napis, renderer)))

        def w_zakresie(polozenia, granice):
            lo, hi = min(granice), max(granice)
            return [lo - 1e-9 <= poz <= hi + 1e-9 for poz in polozenia]

        podzialki = []
        if osie.xaxis.get_visible():
            maska = w_zakresie(osie.get_xticks(), osie.get_xlim())
            podzialki += [n for n, ok in zip(osie.get_xticklabels(), maska) if ok]
        if osie.yaxis.get_visible():
            maska = w_zakresie(osie.get_yticks(), osie.get_ylim())
            podzialki += [n for n, ok in zip(osie.get_yticklabels(), maska) if ok]
        for napis in podzialki:
            if napis.get_text().strip() and napis.get_visible():
                pola.append((napis.get_text(), napis.get_window_extent(renderer)))
    return pola


def _kolizje(pola):
    zderzenia = []
    for i in range(len(pola)):
        for j in range(i + 1, len(pola)):
            (tekst_a, a), (tekst_b, b) = pola[i], pola[j]
            poziom = min(a.x1, b.x1) - max(a.x0, b.x0)
            pion = min(a.y1, b.y1) - max(a.y0, b.y0)
            if poziom > _TOLERANCJA_PX and pion > _TOLERANCJA_PX:
                zderzenia.append(f"{tekst_a[:16]!r} × {tekst_b[:16]!r}")
    return zderzenia


def _przygotuj(zestaw: str):
    folder = _DANE / zestaw
    pliki = [p for p in sorted(folder.glob("*.txt")) if not p.name.startswith("CK")]
    if not pliki:
        return None
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    root.withdraw()
    set_language("pl")
    app = SpektroMetrykaApp(root)
    for path in pliki:
        app._add_file_path(path)
    app._odswiez_liste_plikow()
    app.select_all()
    records = app._current_plot_records()
    return root, app, records, app._metrics_for(records)


def _sprawdz_zestaw(zestaw: str) -> list[str]:
    gotowe = _przygotuj(zestaw)
    if gotowe is None:
        return []
    root, app, records, metrics = gotowe
    zarzuty: list[str] = []
    try:
        for szerokosc, wysokosc, opis in _ROZMIARY:
            for klucz in _WIDOKI:
                figure = Figure(figsize=(szerokosc, wysokosc), dpi=110, layout="constrained")
                FigureCanvasAgg(figure)
                osie = figure.add_subplot(111)
                app.analysis_figure = figure
                nazwa = klucz if klucz.startswith("porownanie_") else t(klucz)
                try:
                    if klucz == "porownanie_macierz":
                        from spektrometryka.compare import build_distance_matrix, build_pairwise_deltas
                        macierz = build_distance_matrix(records, build_pairwise_deltas(records, metrics))
                        app._rysuj_macierz_sam(figure, [r.file_path.stem for r in records], macierz.values)
                    else:
                        app._rysuj_wykres_o_nazwie(osie, nazwa, records, metrics, show_subtitle=True)
                    figure.canvas.draw()
                except Exception as exc:
                    zarzuty.append(f"[{zestaw}/{opis}/{nazwa}] wyjątek: "
                                   f"{type(exc).__name__}: {exc}")
                    continue

                renderer = figure.canvas.get_renderer()
                ramka = figure.bbox

                wystaje = 0.0
                for a in figure.axes:
                    # Legenda wyjęta z układu wiązanego nie wchodzi do obrysu osi,
                    # więc sprawdzam ją osobno — inaczej wystająca poza rysunek
                    # legenda obok diagramu chromatyczności przechodziła niezauważona
                    obrysy = [a.get_tightbbox(renderer)]
                    if a.get_legend() is not None:
                        obrysy.append(a.get_legend().get_window_extent(renderer))
                    for obrys in obrysy:
                        if obrys is not None:
                            wystaje = max(wystaje, ramka.x0 - obrys.x0, obrys.x1 - ramka.x1,
                                          ramka.y0 - obrys.y0, obrys.y1 - ramka.y1)
                if wystaje > 2.0:
                    zarzuty.append(f"[{zestaw}/{opis}/{nazwa}] zawartość wychodzi "
                                   f"poza rysunek o {wystaje:.0f} px")

                pole = max(a.get_position().height for a in figure.axes)
                if pole < _MIN_POLE:
                    zarzuty.append(f"[{zestaw}/{opis}/{nazwa}] na pole wykresu "
                                   f"zostało {pole * 100:.0f}%")

                for zderzenie in _kolizje(_rysowane_podpisy(figure, renderer))[:3]:
                    zarzuty.append(f"[{zestaw}/{opis}/{nazwa}] podpisy nachodzą: {zderzenie}")

                for a in figure.axes:
                    legenda = a.get_legend()
                    if legenda is None:
                        continue
                    obrys = legenda.get_window_extent(renderer)
                    obszar = a.get_window_extent(renderer)
                    # Liczy się tylko ta część legendy, która leży na polu wykresu.
                    # Legenda diagramu chromatyczności stoi obok niego i niczego
                    # nie zasłania, choć bywa szersza niż połowa pola.
                    zakryte_szer = max(0.0, min(obrys.x1, obszar.x1) - max(obrys.x0, obszar.x0))
                    zakryte_wys = max(0.0, min(obrys.y1, obszar.y1) - max(obrys.y0, obszar.y0))
                    if zakryte_szer <= _TOLERANCJA_PX or zakryte_wys <= _TOLERANCJA_PX:
                        continue
                    if (zakryte_wys > obszar.height * _MAX_LEGENDA
                            or zakryte_szer > obszar.width * _MAX_LEGENDA):
                        zarzuty.append(
                            f"[{zestaw}/{opis}/{nazwa}] legenda zasłania wykres: "
                            f"{zakryte_wys / obszar.height * 100:.0f}% wysokości, "
                            f"{zakryte_szer / obszar.width * 100:.0f}% szerokości"
                        )
    finally:
        app.stop_ui_queue()
        try:
            root.update()
        except tk.TclError:
            pass
        root.destroy()
    return zarzuty


def test_preview_legend_does_not_bury_many_spectra() -> None:
    """Przy kilkudziesięciu widmach legenda podglądu nie może zasłonić wykresu.

    Powyżej dwudziestu widm legenda przechodziła na dwie kolumny i przy
    czterdziestu zajmowała większość pola — widm nie było spod niej widać.
    """
    import tempfile

    import numpy as np

    siatka = np.arange(380.0, 781.0, 2.0)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            root = tk.Tk()
        except tk.TclError:
            return
        root.withdraw()
        set_language("pl")
        app = SpektroMetrykaApp(root)
        try:
            sciezki = []
            for index in range(40):
                wartosci = 10.0 * np.exp(-((siatka - (430.0 + index * 7)) ** 2) / (2 * 30.0 ** 2))
                sciezka = Path(tmp) / f"Oprawa-{index:02d}-0480-24.txt"
                sciezka.write_text(
                    "\n".join(f"{w:.1f}\t{v:.5f}" for w, v in zip(siatka, wartosci)),
                    encoding="utf-8",
                )
                sciezki.append(sciezka)
            app._load_paths(sciezki)
            app.select_all()
            app.odswiez_wykres()
            app.figure.canvas.draw()
            renderer = app.figure.canvas.get_renderer()

            legenda = app.ax.get_legend()
            if legenda is not None:
                obrys = legenda.get_window_extent(renderer)
                pole = app.ax.get_window_extent(renderer)
                assert obrys.width <= pole.width * 0.5 and obrys.height <= pole.height, (
                    f"legenda zasłania podgląd: {obrys.width / pole.width * 100:.0f}% "
                    f"szerokości, {obrys.height / pole.height * 100:.0f}% wysokości"
                )
            else:
                napisy = " ".join(n.get_text() for n in app.ax.texts)
                assert "40" in napisy, (
                    "legenda zniknęła bez słowa — nic nie mówi, dlaczego jej nie ma"
                )
        finally:
            app.stop_ui_queue()
            try:
                root.update()
            except tk.TclError:
                pass
            root.destroy()


def test_preview_texts_fit_in_german() -> None:
    """Po niemiecku opis osi podglądu i podpowiedź o ukrytej legendzie mają się mieścić.

    Niemieckie napisy są najdłuższe. „Spektrale Bestrahlungsstärke [mW/m²/nm]"
    obrócony wzdłuż osi był wyższy niż cały rysunek i zostawało z niego
    „…[mW/m²/r", a podpowiedź o ukrytej legendzie wychodziła poza lewy brzeg
    wykresu i przykrywała liczby na osi.
    """
    import tempfile

    import numpy as np

    siatka = np.arange(380.0, 781.0, 2.0)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            root = tk.Tk()
        except tk.TclError:
            return
        root.withdraw()
        set_language("de")
        app = SpektroMetrykaApp(root)
        try:
            sciezki = []
            for index in range(40):
                wartosci = 10.0 * np.exp(-((siatka - (430.0 + index * 7)) ** 2) / (2 * 30.0 ** 2))
                sciezka = Path(tmp) / f"Oprawa-{index:02d}-0480-24.txt"
                sciezka.write_text(
                    ";Unit1\tmW/m^2/nm\n"
                    + "\n".join(f"{w:.1f}\t{v:.5f}" for w, v in zip(siatka, wartosci)),
                    encoding="utf-8",
                )
                sciezki.append(sciezka)
            app._load_paths(sciezki)
            app.select_all()
            app.odswiez_wykres()
            app.figure.canvas.draw()
            renderer = app.figure.canvas.get_renderer()
            rysunek = app.figure.bbox
            pole = app.ax.get_window_extent(renderer)

            opis = app.ax.yaxis.label.get_window_extent(renderer)
            assert opis.y0 >= rysunek.y0 - 1 and opis.y1 <= rysunek.y1 + 1, (
                f"opis osi Y „{app.ax.get_ylabel()}” wystaje poza rysunek: "
                f"{opis.height:.0f} px przy wysokości rysunku {rysunek.height:.0f} px"
            )
            for napis in app.ax.texts:
                if not napis.get_text().strip():
                    continue
                ramka = napis.get_window_extent(renderer)
                assert ramka.x0 >= pole.x0 - 1 and ramka.x1 <= pole.x1 + 1, (
                    f"napis „{napis.get_text()[:40]}” wychodzi poza wykres "
                    f"({ramka.x0:.0f}–{ramka.x1:.0f} px, wykres {pole.x0:.0f}–{pole.x1:.0f} px)"
                )
        finally:
            set_language("pl")
            app.stop_ui_queue()
            try:
                root.update()
            except tk.TclError:
                pass
            root.destroy()


def test_charts_are_readable_on_a_small_screen() -> None:
    zarzuty: list[str] = []
    sprawdzone = 0
    for numer in (1, 3):
        zestaw = f"zestaw {numer}"
        if not (_DANE / zestaw).is_dir():
            continue
        sprawdzone += 1
        zarzuty.extend(_sprawdz_zestaw(zestaw))
    if not sprawdzone:
        print("POMINIETO - brak danych pomiarowych")
        return
    assert not zarzuty, (
        "Wykresy w oknie na małym ekranie:\n  " + "\n  ".join(zarzuty[:12])
    )


if __name__ == "__main__":
    test_preview_legend_does_not_bury_many_spectra()
    test_preview_texts_fit_in_german()
    test_charts_are_readable_on_a_small_screen()
    print("OK - wykresy sa czytelne takze na malym ekranie.")
