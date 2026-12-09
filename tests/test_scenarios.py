"""Całe ścieżki pracy, krok po kroku — nie pojedyncze polecenia.

Pozostałe testy sprawdzają funkcje osobno. Ten prowadzi program przez
kilkanaście kroków z rzędu i po każdym pyta, czy stan jest spójny: czy to, co
widać w jednej zakładce, zgadza się z drugą, czy ustawienia zmienione w środku
pracy docierają wszędzie i czy wynik zapisany na dysku odpowiada temu, co okno
pokazywało w chwili zapisu.

Scenariusze:
  1. kontrola partii — wczytanie folderu, zawężenie wyboru, przetwarzanie,
     wzorzec, eksport i pełny przebieg analizy,
  2. dołożenie serii z archiwum do bieżącej pracy i porównanie obu,
  3. zaprojektowanie mieszanki, zapisanie jej jako pomiar i użycie z powrotem,
  4. zmiana ustawień w środku pracy, gdy wyniki są już policzone,
  5. dwa przebiegi analizy do tego samego folderu.

Uruchomienie samodzielne:
    python tests/test_scenarios.py
"""
from __future__ import annotations

import csv
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka import gui as gui_modul  # noqa: E402
from spektrometryka import image_sizes as rozmiary  # noqa: E402
from spektrometryka.analysis import compute_metrics  # noqa: E402
from spektrometryka.archive import ArchiveStore  # noqa: E402
from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402
from spektrometryka.parser import parse_spectrosoft_txt  # noqa: E402
from spektrometryka.processing import apply_processing  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)
CZAS_PRZEBIEGU_S = 180.0


class _Dialogi:
    """Zaślepki okien dialogowych; `plik` i `folder` to kolejne odpowiedzi."""

    def __init__(self) -> None:
        self.plik = ""
        self.folder = ""
        self.pliki: tuple[str, ...] = ()
        self.komunikaty: list[str] = []

    def __enter__(self) -> "_Dialogi":
        self._zapisane = (gui_modul.filedialog, gui_modul.messagebox, gui_modul.simpledialog)
        dialogi = self
        gui_modul.filedialog = SimpleNamespace(
            askopenfilenames=lambda **_k: dialogi.pliki,
            askopenfilename=lambda **_k: dialogi.plik,
            asksaveasfilename=lambda **_k: dialogi.plik,
            askdirectory=lambda **_k: dialogi.folder,
        )
        gui_modul.messagebox = SimpleNamespace(
            showinfo=lambda *a, **k: dialogi.komunikaty.append(str(a)),
            showwarning=lambda *a, **k: dialogi.komunikaty.append(str(a)),
            showerror=lambda *a, **k: dialogi.komunikaty.append(str(a)),
            askyesno=lambda *a, **k: False,
            askokcancel=lambda *a, **k: True,
        )
        gui_modul.simpledialog = SimpleNamespace(askstring=lambda *a, **k: "wpis")
        return self

    def __exit__(self, *_wyjatek: object) -> None:
        gui_modul.filedialog, gui_modul.messagebox, gui_modul.simpledialog = self._zapisane


def _zapisz_serie(folder: Path, ile: int, przesuniecie: float = 0.0) -> list[Path]:
    """Seria widm białych diod o rosnącej barwie — jak pomiary jednej partii.

    Poziom zera jest ujemny (−0,25), tak jak w plikach z przyrządu: prąd ciemny
    odejmuje oprogramowanie przyrządu i odejmuje go z nadwyżką, więc poza
    pasmem emisji odczyty bywają poniżej zera. Znak ma tu znaczenie, bo
    odejmowanie tła wykonuje się właśnie przy poziomie ujemnym — dodatniego
    piedestału program nie rusza, bo nie da się go odróżnić od prawdziwego,
    słabego promieniowania.
    """
    sciezki = []
    for indeks in range(ile):
        wartosci = (10.0 * np.exp(-((GRID - 452.0) ** 2) / (2 * 16.0 ** 2))
                    + (3.0 + 0.4 * indeks) * np.exp(
                        -((GRID - (600.0 + przesuniecie + 4.0 * indeks)) ** 2) / (2 * 60.0 ** 2))
                    - 0.25)
        sciezka = folder / f"pomiar-{indeks}.txt"
        sciezka.write_text(
            chr(10).join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, wartosci)),
            encoding="utf-8",
        )
        sciezki.append(sciezka)
    return sciezki


def _zbuduj(folder: Path | None = None):
    set_language("pl")
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    root.withdraw()
    root.geometry("1280x760")
    app = SpektroMetrykaApp(root)
    app.generate_svg.set(False)
    if folder is not None:
        # Archiwum w katalogu scenariusza. Bez tego scenariusz zapisujący
        # partię do archiwum trafiał do bazy obok programu, czyli do
        # prawdziwego archiwum osoby uruchamiającej testy.
        app.archive_store = ArchiveStore(folder / "archiwum-testowe.db")
    return root, app


def _sprzataj(root: tk.Tk, app: SpektroMetrykaApp) -> None:
    app.stop_ui_queue()
    try:
        root.update()
    except tk.TclError:
        pass
    root.destroy()
    set_language("pl")


def _poczekaj_na_przebieg(root: tk.Tk, app: SpektroMetrykaApp) -> bool:
    koniec = time.time() + CZAS_PRZEBIEGU_S
    while time.time() < koniec:
        root.update()
        app._drain_ui_queue()
        if not app._analysis_running:
            for _ in range(5):
                root.update()
                app._drain_ui_queue()
                time.sleep(0.05)
            return True
        time.sleep(0.05)
    return False


def test_scenario_batch_control_from_folder_to_report() -> None:
    """Scenariusz 1: wczytanie partii, zawężenie, wzorzec, eksport, przebieg."""
    with tempfile.TemporaryDirectory() as tmp, _Dialogi() as dialogi:
        folder = Path(tmp)
        zbudowane = _zbuduj(folder)
        if zbudowane is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = zbudowane
        try:
            # 1. Wczytanie całego folderu
            dialogi.folder = str(folder)
            _zapisz_serie(folder, 6)
            app.add_folder()
            for _ in range(4):
                root.update()
            assert len(app.selected_files) == 6

            # 2. Zawężenie pracy do czterech widm
            app.select_all()
            for klucz in list(app._selected_list_keys)[4:]:
                app._selected_list_keys.remove(klucz)
            app.selected_list.delete(4, tk.END)
            app._after_selection_change()
            for _ in range(3):
                root.update()
            assert len(app._selected_list_keys) == 4, f"wybrano {len(app._selected_list_keys)}"

            # 3. Przetwarzanie włączone w środku pracy
            app.processing_baseline.set(True)
            app.processing_smooth.set(True)
            app.smooth_window_nm.set(6.0)
            for _ in range(3):
                root.update()

            # 4. Porównanie z wzorcem
            app.odswiez_karte_porownania()
            for _ in range(3):
                root.update()
            etykiety = list(app._reference_box.cget("values"))
            assert len(etykiety) == 5, f"lista wzorców: {etykiety}"
            app.reference_var.set(etykiety[1])
            app.odswiez_karte_porownania()
            for _ in range(3):
                root.update()
            assert app._reference_df is not None and len(app._reference_df) == 3

            # 5. Eksport tabeli wzorca i porównanie z tym, co w oknie
            cel = folder / "wzorzec.csv"
            dialogi.plik = str(cel)
            app._zapisz_csv_wzgledem_wzorca()
            for _ in range(2):
                root.update()
            with cel.open(encoding="utf-8") as plik:
                wiersze = list(csv.DictReader(plik))
            assert len(wiersze) == 3
            z_okna = float(app._reference_df.iloc[0]["sam_deg"])
            z_pliku = float(wiersze[0]["sam_deg"])
            assert abs(z_okna - z_pliku) < 1e-9, f"okno {z_okna}, plik {z_pliku}"

            # 6. Pełny przebieg analizy
            wyjscie = folder / "wyniki"
            app.output_dir.set(str(wyjscie))
            app._zapytaj_o_rozmiar_obrazka = lambda **_k: (rozmiary.SCREEN_KEY, None)
            app.run_analysis()
            assert _poczekaj_na_przebieg(root, app), "przebieg się nie zakończył"

            assert (wyjscie / "summary_metrics.csv").exists()
            assert (wyjscie / "raport_spektrometr.pdf").exists()
            assert (wyjscie / "comparison_vs_reference.csv").exists(), (
                "wskazany wzorzec nie trafił do plików wynikowych"
            )
            with (wyjscie / "summary_metrics.csv").open(encoding="utf-8") as plik:
                metryki_pliku = list(csv.DictReader(plik))
            assert len(metryki_pliku) == 4, f"w pliku {len(metryki_pliku)} próbek zamiast 4"

            # 7. Liczby w pliku = liczby w oknie. Okno pokazuje metryki widm
            #    przetworzonych (`_comparison_records`), a nie surowych — te
            #    drugie zwraca `_current_plot_records`
            w_oknie = {m.sample_name: m
                       for m in app._metrics_for(app._comparison_records())}
            for wiersz in metryki_pliku:
                metryka = w_oknie[wiersz["sample_name"]]
                assert abs(float(wiersz["illuminance_lux"]) - metryka.illuminance_lux) < 1e-6
                assert abs(float(wiersz["cct_K"]) - metryka.cct_K) < 1e-6
        finally:
            _sprzataj(root, app)


def test_scenario_compare_current_work_with_an_archived_batch() -> None:
    """Scenariusz 2: zapis partii do archiwum, nowa partia, dołożenie starej, porównanie."""
    with tempfile.TemporaryDirectory() as tmp, _Dialogi():
        folder = Path(tmp)
        zbudowane = _zbuduj(folder)
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            stara = folder / "stara"
            stara.mkdir()
            app._load_paths(_zapisz_serie(stara, 3))
            app.select_all()
            for _ in range(3):
                root.update()
            app.zapisz_w_archiwum()
            for _ in range(3):
                root.update()
            wpisy = app.archive_store.list_measurements()
            assert wpisy, "partia nie trafiła do archiwum"

            # Nowa partia zamiast starej
            app.clear_files()
            nowa = folder / "nowa"
            nowa.mkdir()
            app._load_paths(_zapisz_serie(nowa, 3, przesuniecie=18.0))
            app.select_all()
            for _ in range(3):
                root.update()
            assert len(app._selected_list_keys) == 3

            # Dołożenie archiwalnej partii do bieżącej
            app.open_archive_window()
            for _ in range(3):
                root.update()
            dzieci = app.archive_tree.get_children()
            app.archive_tree.selection_set(dzieci[0])
            app.compare_with_archive()
            for _ in range(4):
                root.update()
            assert len(app._selected_list_keys) == 6, (
                f"po dołożeniu archiwum jest {len(app._selected_list_keys)} widm zamiast 6"
            )

            # Obie partie dają się porównać i różnią się tak, jak je zrobiono
            app.odswiez_karte_porownania()
            for _ in range(3):
                root.update()
            metryki = app._metrics_for(app._current_plot_records())
            temperatury = sorted(m.cct_K for m in metryki if m.cct_K)
            assert len(temperatury) == 6
            assert temperatury[-1] - temperatury[0] > 100.0, (
                "obie partie wyszły identyczne, więc test niczego nie sprawdza"
            )
        finally:
            _sprzataj(root, app)


def test_scenario_design_a_mixture_and_use_it_as_a_measurement() -> None:
    """Scenariusz 3: dobór wag pod temperaturę, zapis mieszanki, wczytanie jej z powrotem."""
    with tempfile.TemporaryDirectory() as tmp, _Dialogi() as dialogi:
        folder = Path(tmp)
        zbudowane = _zbuduj(folder)
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            # Proporcje pompy niebieskiej i luminoforu dobrane tak, żeby oba
            # widma miały wiarygodną temperaturę barwową — inaczej mieszanka
            # celowałaby w liczbę, która niczego nie opisuje
            ciepla = (4.0 * np.exp(-((GRID - 452.0) ** 2) / (2 * 14.0 ** 2))
                      + 9.0 * np.exp(-((GRID - 605.0) ** 2) / (2 * 75.0 ** 2)))
            zimna = (10.0 * np.exp(-((GRID - 452.0) ** 2) / (2 * 14.0 ** 2))
                     + 7.0 * np.exp(-((GRID - 560.0) ** 2) / (2 * 85.0 ** 2)))
            for nazwa, wartosci in (("ciepla.txt", ciepla), ("zimna.txt", zimna)):
                (folder / nazwa).write_text(
                    chr(10).join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, wartosci)),
                    encoding="utf-8")
            app._load_paths([folder / "ciepla.txt", folder / "zimna.txt"])
            app.select_all()
            app.odswiez_karte_mieszania()
            for _ in range(4):
                root.update()

            metryki = {m.sample_name: m for m in app._metrics_for(app._current_plot_records())}
            cct_ciepla = metryki["ciepla"].cct_K
            cct_zimna = metryki["zimna"].cct_K
            assert metryki["ciepla"].cct_valid and metryki["zimna"].cct_valid, (
                f"składniki mają niewiarygodną barwę: {cct_ciepla:.0f} K i {cct_zimna:.0f} K"
            )
            cel_cct = round((cct_ciepla + cct_zimna) / 2.0)

            app._mix_cct.set(str(cel_cct))
            app._mieszanka_pod_cct()
            for _ in range(4):
                root.update()
            assert app._mix_stan is not None, f"nie dobrano wag: {app._mix_komunikat}"
            osiagnieta = app._mix_stan["metryki_mieszanki"].cct_K
            assert abs(osiagnieta - cel_cct) < 1.0, (
                f"zadano {cel_cct} K, wyszło {osiagnieta:.1f} K"
            )

            # Zapis mieszanki jako pomiar i wczytanie jej z powrotem
            cel = folder / "mieszanka.txt"
            dialogi.plik = str(cel)
            app._zapisz_mieszanke()
            for _ in range(3):
                root.update()
            assert cel.exists(), "mieszanka nie została zapisana"

            wczytana = parse_spectrosoft_txt(cel)
            z_pliku = compute_metrics(wczytana)
            assert abs(z_pliku.cct_K - osiagnieta) < 1.0, (
                f"po zapisie i wczytaniu CCT zmieniła się: {osiagnieta:.1f} na {z_pliku.cct_K:.1f}"
            )
            assert wczytana.metadata, "wczytana mieszanka nie niesie uwagi o pochodzeniu"
        finally:
            _sprzataj(root, app)


def test_scenario_settings_changed_mid_work_reach_every_tab() -> None:
    """Scenariusz 4: zmiana przetwarzania, gdy wyniki są już policzone i oglądane."""
    with tempfile.TemporaryDirectory() as tmp, _Dialogi():
        folder = Path(tmp)
        zbudowane = _zbuduj(folder)
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            app._load_paths(_zapisz_serie(folder, 4))
            app.select_all()
            app.odswiez_karte_porownania()
            app.odswiez_karte_mieszania()
            for _ in range(4):
                root.update()

            # `_dane_do_wykresow` to dokładnie ta droga, którą okno liczy
            # metryki pokazywane w karcie Analiza: widma po przetworzeniu.
            # `_current_plot_records` zwraca widma surowe, więc czytanie metryk
            # stamtąd nie zauważyłoby żadnej zmiany ustawień.
            przed = {m.sample_name: m.illuminance_lux
                     for m in app._dane_do_wykresow()[1]}

            # Odjęcie tła w trakcie oglądania wyników musi przeliczyć wszystko
            app.processing_baseline.set(True)
            app.odswiez_wykres()
            for _ in range(4):
                root.update()
            po = {m.sample_name: m.illuminance_lux
                  for m in app._dane_do_wykresow()[1]}
            assert set(przed) == set(po)
            assert all(abs(po[k] - przed[k]) > 1e-6 for k in przed), (
                "odjęcie tła nie dotarło do metryk pokazywanych w oknie"
            )

            # Ujednolicenie siatki nie może zmienić liczby widm ani ich nazw
            app.unify_grid.set(True)
            app.grid_step.set("5.0")
            app.odswiez_wykres()
            for _ in range(4):
                root.update()
            rekordy = app._dane_do_wykresow()[0]
            assert len(rekordy) == 4
            assert len({r.wavelength_nm.size for r in rekordy}) == 1, (
                "po ujednoliceniu siatki widma mają różną liczbę punktów"
            )
            assert {float(np.diff(r.wavelength_nm)[0]) for r in rekordy} == {5.0}, (
                "zadany krok siatki 5 nm nie dotarł do widm rysowanych w oknie"
            )

            # Zmiana wyboru wzorca na widmo, które zaraz zniknie z wyboru
            app.odswiez_karte_porownania()
            for _ in range(2):
                root.update()
            etykiety = list(app._reference_box.cget("values"))
            app.reference_var.set(etykiety[-1])
            app.odswiez_karte_porownania()
            for _ in range(2):
                root.update()
            usuwany = app._selected_list_keys[-1]
            app._selected_list_keys.remove(usuwany)
            app.selected_list.delete(tk.END)
            app._after_selection_change()
            app.odswiez_karte_porownania()
            for _ in range(3):
                root.update()
            assert app.reference_var.get() in app._reference_box.cget("values"), (
                "wzorzec wskazuje na widmo, którego już nie ma"
            )
        finally:
            _sprzataj(root, app)


def test_scenario_mixing_tab_first_does_not_poison_the_other_tabs() -> None:
    """Scenariusz 6: Mieszanie otwarte przed Porównaniem, przy włączonym wygładzaniu.

    Karta Mieszanie liczy metryki widm **surowych**, bo miesza się widma bez
    przetwarzania. Analiza i Porównanie liczą je z widm przetworzonych. Obie
    drogi korzystają z jednej pamięci podręcznej, więc klucz musi je rozróżniać.
    Dawny klucz opierał się na sumie wartości zaokrąglonej do sześciu miejsc,
    a wygładzanie zachowuje tę sumę, gdy widmo schodzi do zera na brzegach —
    czyli przy zwykłym poprawnym pomiarze. Porównanie pokazywało wtedy FWHM
    sprzed wygładzenia.
    """
    with tempfile.TemporaryDirectory() as tmp, _Dialogi():
        folder = Path(tmp)
        zbudowane = _zbuduj(folder)
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            # Widmo schodzące do zera na obu brzegach — przypadek, w którym
            # wygładzanie zachowuje sumę wartości
            wartosci = 10.0 * np.exp(-((GRID - 580.0) ** 2) / (2 * 25.0 ** 2))
            sciezka = folder / "gauss.txt"
            sciezka.write_text(
                chr(10).join(f"{wl:.1f}\t{v:.9f}" for wl, v in zip(GRID, wartosci)),
                encoding="utf-8")
            app._load_paths([sciezka])
            app.select_all()
            app.processing_smooth.set(True)
            app.smooth_window_nm.set(40.0)
            for _ in range(4):
                root.update()

            surowe = app._current_plot_records()
            przetworzone = app._comparison_records() or apply_processing(
                surowe, app._current_processing_options())
            fwhm_surowe = compute_metrics(surowe[0]).fwhm_nm
            fwhm_przetworzone = compute_metrics(przetworzone[0]).fwhm_nm
            assert abs(fwhm_przetworzone - fwhm_surowe) > 1.0, (
                "wygładzanie nie zmieniło FWHM, więc scenariusz niczego nie sprawdza"
            )

            # Kolejność jak u użytkownika: najpierw Mieszanie, potem Porównanie
            app._metrics_cache.clear()
            z_mieszania = app._metrics_for(surowe)[0]
            z_porownania = app._metrics_for(przetworzone)[0]

            assert abs(z_mieszania.fwhm_nm - fwhm_surowe) < 1e-9, (
                f"Mieszanie pokazało {z_mieszania.fwhm_nm:.3f} nm zamiast {fwhm_surowe:.3f} nm"
            )
            assert abs(z_porownania.fwhm_nm - fwhm_przetworzone) < 1e-9, (
                f"Porównanie pokazało {z_porownania.fwhm_nm:.3f} nm zamiast "
                f"{fwhm_przetworzone:.3f} nm — metryki z innej karty"
            )

            # Pamięć podręczna ma nadal działać: drugie pytanie bez liczenia
            przed = len(app._metrics_cache)
            app._metrics_for(przetworzone)
            assert len(app._metrics_cache) == przed, "pamięć podręczna przestała działać"
        finally:
            _sprzataj(root, app)


def test_scenario_two_runs_into_the_same_folder() -> None:
    """Scenariusz 5: drugi przebieg do tego samego folderu nadpisuje wyniki."""
    with tempfile.TemporaryDirectory() as tmp, _Dialogi():
        folder = Path(tmp)
        zbudowane = _zbuduj(folder)
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            app._load_paths(_zapisz_serie(folder, 3))
            app.select_all()
            wyjscie = folder / "wyniki"
            app.output_dir.set(str(wyjscie))
            app._zapytaj_o_rozmiar_obrazka = lambda **_k: (rozmiary.SCREEN_KEY, None)
            for _ in range(3):
                root.update()

            app.run_analysis()
            assert _poczekaj_na_przebieg(root, app), "pierwszy przebieg się nie zakończył"
            pierwszy = sorted(p.name for p in wyjscie.iterdir())
            metryki_1 = (wyjscie / "summary_metrics.csv").read_text(encoding="utf-8")

            # Drugi przebieg z innym przetwarzaniem
            app.processing_normalize.set("area")
            app.processing_baseline.set(True)
            for _ in range(3):
                root.update()
            app.run_analysis()
            assert _poczekaj_na_przebieg(root, app), "drugi przebieg się nie zakończył"
            drugi = sorted(p.name for p in wyjscie.iterdir())

            assert pierwszy == drugi, (
                f"drugi przebieg zostawił inny zestaw plików:\n{set(pierwszy) ^ set(drugi)}"
            )
            metryki_2 = (wyjscie / "summary_metrics.csv").read_text(encoding="utf-8")
            assert metryki_1 != metryki_2, "drugi przebieg nie nadpisał wyników"
            # Normalizacja nie zmienia fotometrii, ale odjęcie tła tak
            import json
            info = json.loads((wyjscie / "run_info.json").read_text(encoding="utf-8"))
            assert "baseline_subtract" in info["processing"]["steps"]
            assert "normalize_area" in info["processing"]["steps"]
        finally:
            _sprzataj(root, app)


if __name__ == "__main__":
    for nazwa, funkcja in sorted(globals().items()):
        if nazwa.startswith("test_") and callable(funkcja):
            print(f"  {nazwa}")
            funkcja()
    print("OK - scenariusze pracy przechodza od poczatku do konca.")
