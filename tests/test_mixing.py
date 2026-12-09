"""Mieszanie widm: fizyka sumy widm, dopasowanie wag i karta w oknie.

Część testów sprawdza wielkości, które z definicji muszą wyjść konkretnie:
natężenie oświetlenia mieszanki jest dokładnie sumą natężeń składników z wagami,
a punkt mieszanki na diagramie chromatyczności leży na odcinku między
składnikami. Temperatura barwowa takiej addytywności nie ma — mieszanka widm
Plancka 2700 K i 6500 K po połowie nie ma 4600 K.

Uruchomienie samodzielne:
    python tests/test_mixing.py
"""
from __future__ import annotations

import sys
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from matplotlib import image as mpimg  # noqa: E402
from spektrometryka import image_sizes  # noqa: E402
from spektrometryka.analysis import compute_metrics, metrics_to_dataframe  # noqa: E402
from spektrometryka.i18n import set_language  # noqa: E402
from spektrometryka.mixing import (  # noqa: E402
    common_grid,
    fit_weights,
    mix_spectra,
    mixture_table,
    mixture_to_text,
    weights_for_cct,
)
from spektrometryka.models import SpectrumRecord  # noqa: E402
from spektrometryka.parser import parse_spectrosoft_txt  # noqa: E402

GRID = np.arange(360.0, 831.0, 1.0)
_DANE = Path(__file__).resolve().parent.parent.parent / "zestaw 1"


def _planck(temperature_K: float, grid: np.ndarray = GRID) -> np.ndarray:
    wl_m = grid * 1e-9
    spd = 3.74177e-16 / (wl_m ** 5 * (np.exp(1.43878e-2 / (wl_m * temperature_K)) - 1.0))
    return spd / spd.max() * 10.0


def _dioda(srodek: float, grid: np.ndarray = GRID) -> np.ndarray:
    """Widmo białej diody: wąska pompa niebieska i szerokie pasmo luminoforu."""
    return (6.0 * np.exp(-((grid - 452.0) ** 2) / (2 * 10.0 ** 2))
            + 10.0 * np.exp(-((grid - srodek) ** 2) / (2 * 55.0 ** 2)))


def _widmo(values: np.ndarray, nazwa: str = "widmo", grid: np.ndarray = GRID,
           jednostka: str = "mW/m^2/nm") -> SpectrumRecord:
    return SpectrumRecord(
        file_path=Path(f"/t/{nazwa}.txt"), sample_name=nazwa, unit=jednostka,
        metadata={}, status={}, wavelength_nm=grid, value=values,
    )


def test_mixing_a_spectrum_with_itself_keeps_its_colour() -> None:
    set_language("pl")
    widmo = _widmo(_dioda(580.0))
    zrodlo = compute_metrics(widmo)
    mieszanka = compute_metrics(mix_spectra([widmo, widmo], [0.5, 0.5]))
    assert abs(mieszanka.chroma_x - zrodlo.chroma_x) < 1e-12
    assert abs(mieszanka.chroma_y - zrodlo.chroma_y) < 1e-12
    assert abs(mieszanka.illuminance_lux - zrodlo.illuminance_lux) <= 1e-9 * zrodlo.illuminance_lux


def test_illuminance_and_integral_of_a_mixture_add_up_exactly() -> None:
    set_language("pl")
    pierwsze, drugie = _widmo(_dioda(570.0), "a"), _widmo(_dioda(620.0), "b")
    m1, m2 = compute_metrics(pierwsze), compute_metrics(drugie)
    mieszanka = compute_metrics(mix_spectra([pierwsze, drugie], [0.3, 1.7]))
    oczekiwane_lx = 0.3 * m1.illuminance_lux + 1.7 * m2.illuminance_lux
    oczekiwana_calka = 0.3 * m1.integrated_value + 1.7 * m2.integrated_value
    assert abs(mieszanka.illuminance_lux - oczekiwane_lx) <= 1e-9 * oczekiwane_lx
    assert abs(mieszanka.integrated_value - oczekiwana_calka) <= 1e-9 * oczekiwana_calka


def test_mixture_lies_on_the_segment_or_inside_the_triangle_of_its_components() -> None:
    set_language("pl")
    skladniki = [_widmo(_dioda(560.0), "a"), _widmo(_planck(6500.0), "b"), _widmo(_dioda(640.0), "c")]
    punkty = [np.array([m.chroma_x, m.chroma_y]) for m in map(compute_metrics, skladniki)]

    mieszanka = compute_metrics(mix_spectra(skladniki[:2], [0.7, 0.4]))
    p = np.array([mieszanka.chroma_x, mieszanka.chroma_y])
    odcinek = punkty[1] - punkty[0]
    polozenie = float(np.dot(p - punkty[0], odcinek) / np.dot(odcinek, odcinek))
    odchylenie = abs(odcinek[0] * (p - punkty[0])[1] - odcinek[1] * (p - punkty[0])[0])
    assert 0.0 < polozenie < 1.0 and odchylenie < 1e-9, (polozenie, odchylenie)

    mieszanka = compute_metrics(mix_spectra(skladniki, [0.5, 0.2, 0.9]))
    p = np.array([mieszanka.chroma_x, mieszanka.chroma_y])
    macierz = np.column_stack([punkty[1] - punkty[0], punkty[2] - punkty[0]])
    u, v = np.linalg.solve(macierz, p - punkty[0])
    assert u > 0 and v > 0 and u + v < 1, (u, v)


def test_colour_temperature_of_a_mixture_is_not_the_average() -> None:
    set_language("pl")
    cieple, zimne = _widmo(_planck(2700.0), "2700"), _widmo(_planck(6500.0), "6500")
    cct = compute_metrics(mix_spectra([cieple, zimne], [0.5, 0.5])).cct_K
    assert 2700.0 < cct < 6500.0
    assert abs(cct - 4600.0) > 100.0, f"CCT mieszanki {cct:.0f} K prawie równa średniej — sprawdź rachunek"


def test_fit_recovers_known_weights_and_never_goes_negative() -> None:
    set_language("pl")
    a, b, c = _widmo(_dioda(560.0), "a"), _widmo(_dioda(620.0), "b"), _widmo(_planck(3000.0), "c")
    cel = _widmo(0.3 * a.value + 0.7 * b.value, "cel")
    wynik = fit_weights([a, b, c], cel, ["a", "b", "c"])
    assert np.allclose(wynik.weights, [0.3, 0.7, 0.0], atol=1e-9), wynik.weights
    assert wynik.sam_deg < 1e-5 and wynik.nrmse_pct < 1e-6
    assert wynik.mixture.sample_name == "0.3×a + 0.7×b"

    # Pomiaru nie da się złożyć bez wagi ujemnej — dopasowanie zostaje przy zerze
    cel = _widmo(a.value - 0.4 * b.value, "cel")
    wynik = fit_weights([a, b], cel)
    assert all(w >= 0 for w in wynik.weights) and wynik.weights[1] == 0.0, wynik.weights


def test_weights_for_a_target_colour_temperature() -> None:
    set_language("pl")
    cieple, zimne = _widmo(_planck(2700.0), "2700"), _widmo(_planck(6500.0), "6500")
    udzialy, mieszanka, cct = weights_for_cct(cieple, zimne, 4000.0)
    assert abs(cct - 4000.0) <= 0.5
    assert abs(sum(udzialy) - 1.0) < 1e-12 and all(0.0 <= u <= 1.0 for u in udzialy)
    assert abs(compute_metrics(mieszanka).cct_K - cct) < 1e-6

    for poza_zakresem in (2000.0, 9000.0):
        try:
            weights_for_cct(cieple, zimne, poza_zakresem)
        except ValueError:
            continue
        raise AssertionError(f"{poza_zakresem:.0f} K nie da się uzyskać z 2700 i 6500 K, a błędu nie było")


def test_mixing_refuses_what_makes_no_sense() -> None:
    set_language("pl")
    a = _widmo(_dioda(580.0), "a")
    przypadki = {
        "różne jednostki": ([a, _widmo(_dioda(600.0), "b", jednostka="a.u.")], [1.0, 1.0]),
        "rozłączne zakresy": ([_widmo(_dioda(450.0, np.arange(360.0, 500.0)), "a", np.arange(360.0, 500.0)),
                               _widmo(_dioda(650.0, np.arange(600.0, 830.0)), "b", np.arange(600.0, 830.0))],
                              [1.0, 1.0]),
        "waga ujemna": ([a, a], [1.0, -0.1]),
        "same zera": ([a, a], [0.0, 0.0]),
        "waga nie liczbą": ([a], [float("nan")]),
    }
    for opis, (widma, wagi) in przypadki.items():
        try:
            mix_spectra(widma, wagi)
        except ValueError:
            continue
        raise AssertionError(f"mieszanie przepuściło: {opis}")


def test_different_grids_are_merged_without_inventing_data() -> None:
    set_language("pl")
    rzadsza = np.arange(400.0, 780.1, 2.5)
    a = _widmo(_dioda(580.0), "a")
    b = _widmo(_dioda(600.0, rzadsza), "b", rzadsza)
    siatka = common_grid([a, b])
    assert siatka.min() >= 400.0 and siatka.max() <= 780.0
    assert set(np.round(rzadsza, 6)) <= set(np.round(siatka, 6))
    mieszanka = mix_spectra([a, b], [1.0, 1.0])
    assert mieszanka.wavelength_nm.min() >= 400.0 and mieszanka.wavelength_nm.max() <= 780.0


def test_saved_mixture_reads_back_as_the_same_spectrum() -> None:
    set_language("pl")
    mieszanka = mix_spectra([_widmo(_dioda(570.0), "a"), _widmo(_planck(5000.0), "b")], [0.25, 1.5], ["a", "b"])
    with tempfile.TemporaryDirectory() as tmp:
        sciezka = Path(tmp) / "mieszanka.txt"
        sciezka.write_text(mixture_to_text(mieszanka), encoding="utf-8")
        wczytana = parse_spectrosoft_txt(sciezka)
    assert wczytana.sample_name == "0.25×a + 1.5×b"
    assert wczytana.unit == mieszanka.unit
    assert "syntetyczne" in " ".join(wczytana.metadata.values())
    assert np.allclose(wczytana.wavelength_nm, mieszanka.wavelength_nm)
    assert np.allclose(wczytana.value, mieszanka.value, rtol=1e-9)
    lx_zapisanej = compute_metrics(wczytana).illuminance_lux
    lx_mieszanki = compute_metrics(mieszanka).illuminance_lux
    assert abs(lx_zapisanej - lx_mieszanki) <= 1e-7 * lx_mieszanki


def test_two_white_leds_versus_a_third_one() -> None:
    """Na pomiarach: mieszanka diod 2700 K i 5000 K dopasowana do diody 3500 K.

    Dopasowanie musi być co najmniej tak dobre jak najlepsze przeskalowanie
    każdej diody z osobna — to wynika z definicji najmniejszych kwadratów
    z wagami nieujemnymi, niezależnie od tego, jak podobne są widma.
    """
    set_language("pl")
    nazwy = ("Oprawa-27-0480", "Oprawa-50-0480", "Oprawa-35-0480")
    sciezki = [_DANE / f"{n}.txt" for n in nazwy]
    if not all(p.exists() for p in sciezki):
        print("POMINIETO - brak danych pomiarowych")
        return
    cieple, zimne, cel = (parse_spectrosoft_txt(p) for p in sciezki)
    wynik = fit_weights([cieple, zimne], cel, list(nazwy[:2]))
    assert all(w > 0 for w in wynik.weights), wynik.weights

    siatka = common_grid([cieple, zimne, cel])
    b = np.interp(siatka, cel.wavelength_nm, cel.value)
    kolumny = [np.interp(siatka, r.wavelength_nm, r.value) for r in (cieple, zimne)]
    reszta = float(np.sum((kolumny[0] * wynik.weights[0] + kolumny[1] * wynik.weights[1] - b) ** 2))
    for kolumna in kolumny:
        skala = max(float(np.dot(kolumna, b) / np.dot(kolumna, kolumna)), 0.0)
        assert reszta <= float(np.sum((skala * kolumna - b) ** 2)) + 1e-9
    print(f"  {nazwy[2]} z {nazwy[0]} i {nazwy[1]}: wagi "
          f"{wynik.weights[0]:.3f} / {wynik.weights[1]:.3f}, SAM {wynik.sam_deg:.2f}°")


def test_colour_temperature_search_warns_off_the_planckian_locus() -> None:
    """Dobór wag pod CCT mówi wprost, gdy mieszanka leży daleko od krzywej Plancka.

    Mieszanka dwóch widm leży na odcinku między nimi, a nie na krzywej. Z widma
    zielonkawego (Duv około +0,05) i widma Plancka 6500 K da się trafić w 6267 K,
    ale przy Duv około +0,02 ta liczba kelwinów nie opisuje już barwy.

    Razem z nią przestają opisywać źródło wskaźniki oddawania barw, więc tabela
    musi oznaczyć gwiazdką i jedno, i drugie.
    """
    set_language("pl")
    zielonkawa = (5.0 * np.exp(-((GRID - 452.0) ** 2) / (2 * 10.0 ** 2))
                  + 10.0 * np.exp(-((GRID - 545.0) ** 2) / (2 * 45.0 ** 2)))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for nazwa, wartosci in (("a_zielonkawa", zielonkawa), ("b_6500", _planck(6500.0))):
            (folder / f"{nazwa}.txt").write_text(
                "\n".join(f"{wl:.1f}\t{v:.8f}" for wl, v in zip(GRID, wartosci)), encoding="utf-8")
        try:
            root = tk.Tk()
        except tk.TclError:
            return
        root.withdraw()
        from spektrometryka.gui import SpektroMetrykaApp

        app = SpektroMetrykaApp(root)
        statusy: list[str | None] = []
        oryginalny_status = app._update_status
        app._update_status = lambda note=None: (statusy.append(note), oryginalny_status(note))
        try:
            app._load_paths([folder / "a_zielonkawa.txt", folder / "b_6500.txt"])
            app.select_all()
            app.plot_notebook.select(3)
            for _ in range(6):
                root.update()
            app._mix_cct.set("6267")
            app._mieszanka_pod_cct()
            metryki = app._mix_stan["metryki_mieszanki"]
            assert abs(metryki.duv) > 0.006, metryki.duv
            assert statusy and "Duv" in str(statusy[-1]), f"brak ostrzeżenia o Duv: {statusy[-1:]}"
            wiersz_mieszanki = app._mix_tabela.get_children()[-1]
            wartosci = app._mix_tabela.item(wiersz_mieszanki, "values")
            assert wartosci[3].endswith("*"), (
                "tabela nie oznacza temperatury barwowej mieszanki jako niepewnej"
            )
            # Ra, R₉, Rf i Rg porównują źródło ze wzorcem dobranym wyłącznie
            # według temperatury barwowej. Skoro ta nie opisuje już barwy,
            # wskaźniki muszą być oznaczone tak samo — inaczej czytający tabelę
            # weźmie liczbę bez wzorca za wynik pomiaru. Kolumny: Ra, R₉, Rf, Rg.
            oddawanie = [wartosci[k] for k in (5, 6, 7, 8) if wartosci[k] != "–"]
            assert oddawanie, "mieszanka nie ma żadnego wskaźnika oddawania barw"
            assert all(tekst.endswith("*") for tekst in oddawanie), (
                f"tabela nie oznacza wskaźników oddawania barw jako niepewnych: {oddawanie}"
            )
        finally:
            app.stop_ui_queue()
            try:
                root.update()
            except tk.TclError:
                pass
            root.destroy()


def test_mixing_warns_about_different_calibrations() -> None:
    """Mieszanie widm zmierzonych po różnych kalibracjach dostaje ostrzeżenie.

    W zestawie 2 K-VHE27-0960 ma kalibrację z 2023-07-09, a K-VHE30-0960 z 2022-07-21.
    Wagi opierają się na wartościach bezwzględnych, więc takie mieszanie porównuje
    przy okazji dwie kalibracje.
    """
    folder = _DANE.parent / "zestaw 2"
    pliki = [folder / "K-VHE27-0960-24.txt", folder / "K-VHE30-0960-24.txt"]
    if not all(p.exists() for p in pliki):
        print("POMINIETO - brak danych pomiarowych")
        return
    set_language("pl")
    try:
        root = tk.Tk()
    except tk.TclError:
        return
    root.withdraw()
    from spektrometryka.gui import SpektroMetrykaApp

    app = SpektroMetrykaApp(root)
    try:
        app._load_paths(pliki)
        app.select_all()
        app.plot_notebook.select(3)
        for _ in range(6):
            root.update()
        assert app._mix_stan is not None, app._mix_komunikat
        tekst = str(app._mix_ostrzezenie.cget("text"))
        assert "2022-07-21" in tekst and "2023-07-09" in tekst, f"brak ostrzeżenia o kalibracjach: {tekst!r}"
        assert app._mix_ostrzezenie.winfo_manager() == "pack", "ostrzeżenie nie jest wyświetlone"

        # Te same widmo w obu polach — jedna kalibracja, ostrzeżenie znika
        app._mix_nazwy[1].set("K-VHE27-0960-24")
        app._przelicz_mieszanke()
        assert not str(app._mix_ostrzezenie.cget("text"))
        assert app._mix_ostrzezenie.winfo_manager() == "", "ostrzeżenie zostało, choć nie ma o czym ostrzegać"
    finally:
        app.stop_ui_queue()
        try:
            root.update()
        except tk.TclError:
            pass
        root.destroy()


def test_mixing_tab_in_the_window() -> None:
    set_language("pl")
    ostrzezenia: list[tuple] = []
    oryginaly = (messagebox.showwarning, messagebox.showerror, filedialog.asksaveasfilename)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for nazwa, wartosci in (("a_2700", _planck(2700.0)), ("b_6500", _planck(6500.0)),
                                ("c_pomiar", 0.4 * _planck(2700.0) + 0.6 * _planck(6500.0))):
            (folder / f"{nazwa}.txt").write_text(
                "\n".join(f"{wl:.1f}\t{v:.8f}" for wl, v in zip(GRID, wartosci)), encoding="utf-8")
        zapis = folder / "zapisana.txt"
        try:
            root = tk.Tk()
        except tk.TclError:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root.withdraw()
        messagebox.showwarning = lambda *a, **k: ostrzezenia.append(a)
        messagebox.showerror = lambda *a, **k: ostrzezenia.append(a)
        filedialog.asksaveasfilename = lambda *a, **k: str(zapis)
        from spektrometryka.gui import SpektroMetrykaApp

        app = SpektroMetrykaApp(root)
        try:
            app._load_paths([folder / "a_2700.txt", folder / "b_6500.txt", folder / "c_pomiar.txt"])
            app.select_all()
            app.plot_notebook.select(3)
            for _ in range(6):
                root.update()
            assert [n.get() for n in app._mix_nazwy[:2]] == ["a_2700", "b_6500"], (
                "karta nie podsunęła dwóch pierwszych widm"
            )
            assert app._mix_stan is not None, app._mix_komunikat
            assert len(app._mix_tabela.get_children()) == 3

            app._mix_cel.set("c_pomiar")
            app._przelicz_mieszanke()
            assert len(app._mix_tabela.get_children()) == 4

            app._dopasuj_mieszanke()
            wagi = [float(w.get()) for w in app._mix_wagi[:2]]
            assert np.allclose(wagi, [0.4, 0.6], atol=1e-3), wagi

            app._mix_cct.set("4000")
            app._mieszanka_pod_cct()
            assert abs(app._mix_stan["metryki_mieszanki"].cct_K - 4000.0) <= 1.0

            app._zapisz_mieszanke()
            assert zapis.exists(), "mieszanka nie została zapisana"
            wczytana = compute_metrics(parse_spectrosoft_txt(zapis))
            assert abs(wczytana.illuminance_lux - app._mix_stan["metryki_mieszanki"].illuminance_lux) < 1e-3
            assert not ostrzezenia, ostrzezenia

            # Tabela i wykres — przez pozycje menu przycisku Zapisz, tak jak w oknie
            menu = app._mix_menu_zapisu
            assert menu.index(tk.END) == 2, "menu zapisu nie ma trzech pozycji"
            tabela = folder / "tabela.csv"
            filedialog.asksaveasfilename = lambda *a, **k: str(tabela)
            menu.invoke(2)
            wiersze = pd.read_csv(tabela)
            assert list(wiersze["mix_role"]) == ["component", "component", "mixture", "target"]
            assert list(wiersze["sample_name"][[0, 1, 3]]) == ["a_2700", "b_6500", "c_pomiar"]
            assert np.allclose(wiersze["mix_weight"][:2], [float(w.get()) for w in app._mix_wagi[:2]])
            stan = app._mix_stan
            assert abs(wiersze["illuminance_lux"][2] - stan["metryki_mieszanki"].illuminance_lux) <= (
                1e-9 * stan["metryki_mieszanki"].illuminance_lux)
            # Plik i okno pokazują te same liczby, w oknie tylko zaokrąglone
            w_oknie = [app._mix_tabela.item(w, "values") for w in app._mix_tabela.get_children()]
            kolumny = app._mix_tabela["columns"]
            for nr in range(3):
                assert w_oknie[nr][kolumny.index("cct")].split()[0] == f"{wiersze['cct_K'][nr]:.0f}"
                assert w_oknie[nr][kolumny.index("sam")] == f"{wiersze['sam_to_target_deg'][nr]:.2f}"
            assert np.isnan(wiersze["sam_to_target_deg"][3])

            ksztalt_w_oknie = tuple(app._mix_figura.get_size_inches())
            wykres = folder / "wykres.png"
            app._zapytaj_o_rozmiar_obrazka = lambda **k: (k["pierwszy_klucz"], None)
            filedialog.asksaveasfilename = lambda *a, **k: str(wykres)
            menu.invoke(1)
            assert wykres.exists(), "wykres w rozmiarze z okna nie został zapisany"
            klucz, rozmiar = next(iter(image_sizes.PRESETS.items()))
            app._zapytaj_o_rozmiar_obrazka = lambda **k: (klucz, None)
            filedialog.asksaveasfilename = lambda *a, **k: str(folder / "wykres_do_pracy")
            menu.invoke(1)
            obraz = mpimg.imread(folder / "wykres_do_pracy.png")
            assert abs(obraz.shape[1] - rozmiar.inches[0] * rozmiar.dpi) <= 1, (obraz.shape, rozmiar)
            assert abs(obraz.shape[0] - rozmiar.inches[1] * rozmiar.dpi) <= 1, (obraz.shape, rozmiar)
            # Zapis w innym rozmiarze rysuje osobny rysunek i nie rusza tego z okna
            assert tuple(app._mix_figura.get_size_inches()) == ksztalt_w_oknie
            assert len(app._mix_figura.axes) == 2
            assert not ostrzezenia, ostrzezenia

            # Po odznaczeniu wszystkich widm i ponownym ich wybraniu karta ma
            # znów coś pokazywać, a nie zostawać z pustymi polami
            app.clear_selection()
            for _ in range(6):
                root.update()
            assert app._mix_stan is None
            app.select_all()
            for _ in range(6):
                root.update()
            assert app._mix_stan is not None, "po ponownym wybraniu widm karta nie podsunęła składników"
        finally:
            messagebox.showwarning, messagebox.showerror, filedialog.asksaveasfilename = oryginaly
            app.stop_ui_queue()
            try:
                root.update()
            except tk.TclError:
                pass
            root.destroy()


def test_mixture_table_keeps_every_parameter_with_full_precision() -> None:
    """Tabela do CSV ma wszystkie parametry, nie tylko te z okna, i dokładnie te liczby, które policzono."""
    set_language("pl")
    ciepla, zimna = _widmo(_planck(2700.0), "ciepla"), _widmo(_planck(6500.0), "zimna")
    pomiar = _widmo(0.3 * _planck(2700.0) + 0.7 * _planck(6500.0), "pomiar")
    wagi = [0.3, 0.7]
    mieszanka = mix_spectra([ciepla, zimna], wagi, ["ciepla", "zimna"])
    metryki = [compute_metrics(ciepla), compute_metrics(zimna)]
    m_mieszanki, m_pomiaru = compute_metrics(mieszanka), compute_metrics(pomiar)

    tabela = mixture_table([ciepla, zimna], wagi, ["ciepla", "zimna"], metryki,
                           mieszanka, m_mieszanki, pomiar, "pomiar", m_pomiaru)
    assert list(tabela["mix_role"]) == ["component", "component", "mixture", "target"]
    assert list(tabela["sample_name"]) == ["ciepla", "zimna", mieszanka.sample_name, "pomiar"]
    brakujace = set(metrics_to_dataframe(metryki).columns) - set(tabela.columns)
    assert not brakujace, brakujace
    assert tabela["mix_weight"].tolist()[:2] == wagi
    assert tabela["mix_weight"][2:].isna().all()
    assert tabela["illuminance_lux"][2] == m_mieszanki.illuminance_lux
    assert tabela["cct_K"][3] == m_pomiaru.cct_K
    # Mieszanka z dokładnie tych wag odtwarza pomiar, więc kąt do niego jest zerowy
    assert tabela["sam_to_target_deg"][2] < 1e-3
    assert tabela["sam_to_target_deg"][0] > 1.0
    assert np.isnan(tabela["sam_to_target_deg"][3])

    bez_pomiaru = mixture_table([ciepla, zimna], wagi, ["ciepla", "zimna"], metryki,
                                mieszanka, m_mieszanki)
    assert list(bez_pomiaru["mix_role"]) == ["component", "component", "mixture"]
    assert bez_pomiaru["sam_to_target_deg"].isna().all()


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - mieszanie widm liczy sie zgodnie z fizyka.")
