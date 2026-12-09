"""Opcjonalne tło w barwach widma.

Pas barw pod krzywymi pokazuje wprost, w której części widma leży dany pik.
Opcja jest domyślnie wyłączona: przy kilkunastu nałożonych widmach barwne tło
utrudnia odczyt cienkich linii.

Uruchomienie samodzielne:
    python tests/test_spectral_background.py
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

import matplotlib.pyplot as plt  # noqa: E402

from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402
from spektrometryka.i18n import set_language  # noqa: E402
from spektrometryka.plotting import draw_spectral_background, spectral_colours  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)


def test_colours_match_the_named_parts_of_the_spectrum() -> None:
    """Barwy muszą odpowiadać temu, co widzi oko przy danej długości fali."""
    oczekiwane = {
        450.0: "niebieski",
        530.0: "zielony",
        630.0: "czerwony",
    }
    rgba = spectral_colours(np.array(list(oczekiwane)))

    for (wavelength, nazwa), (r, g, b, _a) in zip(oczekiwane.items(), rgba):
        if nazwa == "niebieski":
            assert b > 0.9 and b > r and b > g, f"{wavelength} nm nie jest niebieskie"
        elif nazwa == "zielony":
            assert g > 0.9 and g > r and g > b, f"{wavelength} nm nie jest zielone"
        else:
            assert r > 0.9 and r > g and r > b, f"{wavelength} nm nie jest czerwone"


def test_sensitivity_peaks_in_the_middle_and_fades_at_the_ends() -> None:
    """Krycie ma iść za czułością oka, żeby krańce nie kończyły się krawędzią."""
    wavelengths = np.arange(360.0, 801.0, 5.0)
    alpha = spectral_colours(wavelengths)[:, 3]

    szczyt = float(wavelengths[int(np.argmax(alpha))])
    assert 540.0 <= szczyt <= 570.0, f"Maksimum krycia przy {szczyt} nm, nie w zieleni"

    for skraj in (360.0, 800.0):
        wartosc = float(alpha[int(np.argmin(np.abs(wavelengths - skraj)))])
        assert wartosc == 0.0, f"Przy {skraj} nm tło nadal jest widoczne"


def test_background_does_not_move_the_axes() -> None:
    """Pas barw nie może zmienić zakresów wykresu."""
    figure, axis = plt.subplots()
    axis.plot(GRID, np.ones_like(GRID))
    axis.set_xlim(340.0, 800.0)
    axis.set_ylim(-5.0, 30.0)

    draw_spectral_background(axis)

    assert axis.get_xlim() == (340.0, 800.0)
    assert axis.get_ylim() == (-5.0, 30.0)
    plt.close(figure)


def test_option_is_off_by_default_and_reaches_the_chart() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        set_language("pl")
        try:
            root = tk.Tk()
        except tk.TclError:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        app = SpektroMetrykaApp(root)
        try:
            folder = Path(tmp)
            values = 10.0 * np.exp(-((GRID - 550.0) ** 2) / (2 * 30.0 ** 2))
            path = folder / "widmo.txt"
            path.write_text(
                "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, values)),
                encoding="utf-8",
            )
            app._load_paths([path])
            app.select_all()
            root.update()

            assert not app.spectral_background.get(), "Opcja jest domyślnie włączona"
            assert not app.ax.images, "Tło pojawiło się mimo wyłączonej opcji"

            app.spectral_background.set(True)
            app.odswiez_wykres()
            root.update()
            assert app.ax.images, "Włączona opcja nie narysowała tła"

            app.spectral_background.set(False)
            app.odswiez_wykres()
            root.update()
            assert not app.ax.images, "Tło zostało po wyłączeniu opcji"
        finally:
            app.stop_ui_queue()
            try:
                root.update()
            except tk.TclError:
                pass
            root.destroy()


def test_setting_survives_a_session_round_trip() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        set_language("pl")
        try:
            root = tk.Tk()
        except tk.TclError:
            return
        app = SpektroMetrykaApp(root)
        try:
            app.spectral_background.set(True)
            zapis = app._zbuduj_zapis_widoku()
            assert zapis["spectral_background"] is True

            app.spectral_background.set(False)
            app._zastosuj_zapis_widoku(zapis)
            assert app.spectral_background.get() is True, (
                "Ustawienie nie wróciło po wczytaniu sesji"
            )
        finally:
            app.stop_ui_queue()
            try:
                root.update()
            except tk.TclError:
                pass
            root.destroy()


def test_report_charts_follow_the_option() -> None:
    """Opcja musi dojść aż do wykresów zapisywanych na dysk."""
    from spektrometryka.models import SpectrumRecord
    from spektrometryka.visualization import plot_all_spectra

    values = 10.0 * np.exp(-((GRID - 550.0) ** 2) / (2 * 30.0 ** 2))
    records = [
        SpectrumRecord(
            file_path=Path("widmo.txt"), sample_name="widmo", unit="mW/m^2/nm",
            metadata={}, status={}, wavelength_nm=GRID, value=values,
        )
    ]

    with tempfile.TemporaryDirectory() as tmp:
        bez = Path(tmp) / "bez"
        z_tlem = Path(tmp) / "z_tlem"
        bez.mkdir()
        z_tlem.mkdir()

        plot_all_spectra(records, bez, formats=("png",))
        plot_all_spectra(records, z_tlem, formats=("png",), spectral_background=True)

        pierwszy = (bez / "spectra_overlay.png").read_bytes()
        drugi = (z_tlem / "spectra_overlay.png").read_bytes()
        assert pierwszy != drugi, "Opcja nie zmieniła wykresu w raporcie"


def test_option_does_not_change_any_number() -> None:
    """Tło jest wyłącznie warstwą graficzną — wyniki muszą zostać te same."""
    from spektrometryka.models import SpectrumRecord
    from spektrometryka.pipeline import run_pipeline

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for index in range(3):
            values = 10.0 * np.exp(-((GRID - (450.0 + index * 40.0)) ** 2) / (2 * 30.0 ** 2))
            (folder / f"w{index}.txt").write_text(
                "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, values)),
                encoding="utf-8",
            )
        pliki = sorted(folder.glob("w*.txt"))

        wyniki = {}
        diagramy = {}
        for nazwa, flaga in (("bez", False), ("z_tlem", True)):
            cel = folder / nazwa
            run_pipeline(
                input_files=pliki, output_dir=cel,
                generate_pdf=False, generate_svg=False,
                spectral_background=flaga,
            )
            wyniki[nazwa] = (cel / "summary_metrics.csv").read_text(encoding="utf-8")
            diagramy[nazwa] = (cel / "cie1931_xy.png").read_bytes()

        assert wyniki["bez"] == wyniki["z_tlem"], (
            "Włączenie tła zmieniło wyliczone metryki"
        )
        # Przebieg musi przekazać opcję także do diagramu chromatyczności
        assert diagramy["bez"] != diagramy["z_tlem"], (
            "Opcja nie dotarła do cie1931_xy.png"
        )


def test_chromaticity_colours_match_the_regions_of_the_diagram() -> None:
    """Wnętrze podkowy: zieleń u góry, czerwień w prawym rogu, błękit u dołu, biel w środku."""
    from spektrometryka.plotting import chromaticity_colours

    punkty = {
        "zielony": (0.20, 0.70),
        "czerwony": (0.65, 0.32),
        "niebieski": (0.16, 0.05),
        "biały": (1 / 3, 1 / 3),
    }
    barwy = chromaticity_colours(
        np.array([p[0] for p in punkty.values()]),
        np.array([p[1] for p in punkty.values()]),
    )
    for (nazwa, xy), (r, g, b) in zip(punkty.items(), barwy):
        if nazwa == "zielony":
            assert g > 0.9 and g > r + 0.3 and g > b + 0.3, f"{xy} nie jest zielone"
        elif nazwa == "czerwony":
            assert r > 0.9 and r > g + 0.3 and r > b + 0.3, f"{xy} nie jest czerwone"
        elif nazwa == "niebieski":
            assert b > 0.9 and b > r + 0.3 and b > g + 0.3, f"{xy} nie jest niebieskie"
        else:
            assert min(r, g, b) > 0.8, f"Punkt równoenergetyczny {xy} nie jest biały"


def test_cie_colours_stay_inside_the_locus_and_keep_the_limits() -> None:
    """Barwy tylko wewnątrz podkowy — poza nią nie ma barw widzialnych."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    from spektrometryka.plotting import CIE1931_XLIM, CIE1931_YLIM, draw_cie1931_background

    figura = Figure(figsize=(4, 4), dpi=100)
    FigureCanvasAgg(figura)
    osie = figura.add_subplot(111)
    osie.set_facecolor("white")
    osie.set_xlim(*CIE1931_XLIM)
    osie.set_ylim(*CIE1931_YLIM)
    draw_cie1931_background(osie, with_labels=False, colours=True)

    assert osie.images, "Opcja nie narysowała barw"
    assert osie.get_xlim() == CIE1931_XLIM and osie.get_ylim() == CIE1931_YLIM, (
        "Barwy zmieniły zakresy osi"
    )

    figura.canvas.draw()
    piksele = np.asarray(figura.canvas.buffer_rgba())
    wysokosc = piksele.shape[0]

    def barwa(x: float, y: float):
        px, py = osie.transData.transform((x, y))
        return piksele[int(round(wysokosc - py)), int(round(px)), :3].astype(int)

    r, g, b = barwa(0.20, 0.70)
    assert g > 180 and g > r + 60 and g > b + 60, f"Wnętrze podkowy nie jest zielone: {r, g, b}"
    assert (barwa(0.65, 0.65) >= 250).all(), "Barwy wyszły poza podkowę"


def test_cie_chart_in_the_window_fills_the_panel() -> None:
    """Szeroki, niski panel nie może rozciągać osi x ponad diagram."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    from spektrometryka.i18n import t
    from spektrometryka.plotting import CIE1931_XLIM, CIE1931_YLIM

    with tempfile.TemporaryDirectory() as tmp:
        set_language("pl")
        try:
            root = tk.Tk()
        except tk.TclError:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root.withdraw()
        app = SpektroMetrykaApp(root)
        try:
            sciezki = []
            for index, srodek in enumerate((450.0, 560.0, 610.0)):
                values = 10.0 * np.exp(-((GRID - srodek) ** 2) / (2 * 40.0 ** 2))
                sciezka = Path(tmp) / f"dioda-{index}.txt"
                sciezka.write_text(
                    "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, values)),
                    encoding="utf-8",
                )
                sciezki.append(sciezka)
            app._load_paths(sciezki)
            app.select_all()
            root.update()
            records = app._current_plot_records()
            metrics = app._metrics_for(records)

            # Panel zakładki Analiza w oknie na ekranie 1280×720: cały i połowa
            # przy dwóch wykresach obok siebie
            przypadki = [(rozmiar, tlo) for rozmiar in ((5.72, 1.93), (2.86, 1.93))
                         for tlo in (False, True)]
            for (szer, wys), tlo in przypadki:
                app.spectral_background.set(tlo)
                figura = Figure(figsize=(szer, wys), dpi=110, layout="constrained")
                FigureCanvasAgg(figura)
                osie = figura.add_subplot(111)
                app.analysis_figure = figura
                app._rysuj_wykres_o_nazwie(osie, t("chart_cie1931"), records, metrics,
                                      show_subtitle=True)
                figura.canvas.draw()
                rysownik = figura.canvas.get_renderer()

                assert np.allclose(osie.get_xlim(), CIE1931_XLIM), (
                    f"Oś x rozciągnięta do {osie.get_xlim()} — diagram zajmuje część pola"
                )
                assert np.allclose(osie.get_ylim(), CIE1931_YLIM)
                assert bool(osie.images) is tlo, (
                    "Barwy podkowy nie idą za opcją tła w barwach widma"
                )

                legenda = osie.get_legend()
                caly_panel = szer > 5
                if caly_panel:
                    assert legenda is not None, "Trzy próbki, a legenda zniknęła"
                if legenda is None:
                    continue
                ramka = legenda.get_window_extent(rysownik)
                pole = osie.get_window_extent(rysownik)
                if caly_panel:
                    assert ramka.x0 >= pole.x1 - 1, (
                        "Legenda leży na diagramie, choć obok jest miejsce"
                    )
                brzeg = figura.bbox
                assert (brzeg.x0 - 1 <= ramka.x0 and ramka.x1 <= brzeg.x1 + 1
                        and brzeg.y0 - 1 <= ramka.y0 and ramka.y1 <= brzeg.y1 + 1), (
                    f"Legenda wychodzi poza rysunek {szer}×{wys} cala: "
                    f"{ramka.x1:.0f} px przy szerokości {brzeg.x1:.0f} px"
                )
        finally:
            app.stop_ui_queue()
            try:
                root.update()
            except tk.TclError:
                pass
            root.destroy()


def test_report_cie_chart_follows_the_option() -> None:
    from spektrometryka.analysis import compute_metrics
    from spektrometryka.models import SpectrumRecord
    from spektrometryka.visualization import plot_cie1931

    values = 10.0 * np.exp(-((GRID - 580.0) ** 2) / (2 * 40.0 ** 2))
    record = SpectrumRecord(
        file_path=Path("dioda.txt"), sample_name="dioda", unit="mW/m^2/nm",
        metadata={}, status={}, wavelength_nm=GRID, value=values,
    )
    metrics = [compute_metrics(record)]

    with tempfile.TemporaryDirectory() as tmp:
        bez = Path(tmp) / "bez"
        z_tlem = Path(tmp) / "z_tlem"
        bez.mkdir()
        z_tlem.mkdir()
        plot_cie1931(metrics, bez)
        plot_cie1931(metrics, z_tlem, spectral_background=True)
        assert (bez / "cie1931_xy.png").read_bytes() != (z_tlem / "cie1931_xy.png").read_bytes(), (
            "Opcja nie zmieniła diagramu chromatyczności w pliku"
        )


def test_every_switch_refreshes_preview_and_analysis() -> None:
    """Przełącznik stoi w trzech miejscach i każdy musi zmienić tło wszędzie.

    Ten w zakładce Analiza przerysowywał tylko ją — po powrocie do podglądu
    tło było stare, choć przełącznik pokazywał już nowy stan.
    """
    with tempfile.TemporaryDirectory() as tmp:
        set_language("pl")
        try:
            root = tk.Tk()
        except tk.TclError:
            return
        root.withdraw()
        app = SpektroMetrykaApp(root)
        try:
            sciezki = []
            for index, srodek in enumerate((480.0, 560.0)):
                values = 10.0 * np.exp(-((GRID - srodek) ** 2) / (2 * 30.0 ** 2))
                sciezka = Path(tmp) / f"widmo-{index}.txt"
                sciezka.write_text(
                    "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, values)),
                    encoding="utf-8",
                )
                sciezki.append(sciezka)
            app._load_paths(sciezki)
            app.select_all()
            root.update()

            przelaczniki = []

            def zbierz(widget: tk.Misc) -> None:
                if (widget.winfo_class() == "TCheckbutton"
                        and str(widget.cget("variable")) == str(app.spectral_background)):
                    przelaczniki.append(widget)
                for dziecko in widget.winfo_children():
                    zbierz(dziecko)

            zbierz(root)
            assert len(przelaczniki) == 3, f"Oczekiwano trzech przełączników, jest {len(przelaczniki)}"

            for numer, przelacznik in enumerate(przelaczniki):
                app.spectral_background.set(False)
                app.odswiez_wykres()
                root.update()
                przelacznik.invoke()
                root.update()
                assert app.spectral_background.get()
                assert app.ax.images, f"Przełącznik nr {numer} nie odświeżył podglądu"
                assert any(osie.images for osie in app.analysis_figure.axes), (
                    f"Przełącznik nr {numer} nie odświeżył zakładki Analiza"
                )
        finally:
            app.stop_ui_queue()
            try:
                root.update()
            except tk.TclError:
                pass
            root.destroy()


def test_cie_title_fits_next_to_another_chart() -> None:
    """Przy dwóch wykresach obok siebie tytuł diagramu nie może wystawać poza rysunek.

    Diagram ma równe skale osi, więc w połówce panelu jego pole jest węższe niż
    połówka. Wyśrodkowane zaczynało się w połowie szerokości, a tytuł wyrównany
    do jego lewego brzegu wychodził za prawą krawędź okna — z „Chromatyczność
    CIE 1931" zostawało „Chromatyczność CIE 193".
    """
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    from spektrometryka.i18n import t

    with tempfile.TemporaryDirectory() as tmp:
        set_language("pl")
        try:
            root = tk.Tk()
        except tk.TclError:
            return
        root.withdraw()
        app = SpektroMetrykaApp(root)
        try:
            sciezki = []
            for index, srodek in enumerate((450.0, 560.0, 610.0)):
                values = 10.0 * np.exp(-((GRID - srodek) ** 2) / (2 * 40.0 ** 2))
                sciezka = Path(tmp) / f"dioda-{index}.txt"
                sciezka.write_text(
                    "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, values)),
                    encoding="utf-8",
                )
                sciezki.append(sciezka)
            app._load_paths(sciezki)
            app.select_all()
            root.update()
            records = app._current_plot_records()
            metrics = app._metrics_for(records)

            app.chart1_var.set(t("chart_overlay"))
            app.chart2_var.set(t("chart_cie1931"))
            # Rozmiary panelu Analiza przy dwóch wykresach obok siebie: okno
            # 1400×900 przy skalowaniu ekranu 150%, ekran 1280×720, szerokie okno
            for szer, wys in ((5.1, 2.3), (5.72, 1.93), (7.6, 2.3)):
                figura = Figure(figsize=(szer, wys), dpi=110, layout="constrained")
                FigureCanvasAgg(figura)
                app._rysuj_panel_analizy(figura, records, metrics)
                figura.canvas.draw()
                rysownik = figura.canvas.get_renderer()
                for osie in figura.axes:
                    for napis in (osie.title, osie._left_title):
                        if not napis.get_text():
                            continue
                        obrys = napis.get_window_extent(rysownik)
                        assert obrys.x0 >= -1 and obrys.x1 <= figura.bbox.x1 + 1, (
                            f"Tytuł „{napis.get_text()}” wystaje poza rysunek "
                            f"{szer}×{wys} cala: kończy się na {obrys.x1:.0f} px "
                            f"przy szerokości {figura.bbox.x1:.0f} px"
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
    print("OK - tlo w barwach widma dziala jako opcja.")
