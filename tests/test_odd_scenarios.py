"""Scenariusze nietypowe — praca w warunkach, których nikt nie planował.

`test_scenarios.py` prowadzi program przez zwykłą pracę: folder pomiarów,
przetwarzanie, wzorzec, raport. Ten plik robi to samo, ale w sytuacjach, w
których łatwo o cichy rozjazd:

  7. ta sama praca w oknie angielskim i niemieckim — liczby muszą wyjść co do
     bitu takie same jak po polsku, bo tłumaczenie ma zmieniać tylko napisy,
  8. pliki skasowane i podmienione na dysku już po wczytaniu — okno i eksport
     nie mogą rozejść się co do tego, które widmo pokazują,
  9. praca z jednym widmem — wszystko, co bez pary nic nie znaczy, ma zniknąć,
     a nie stać puste (to zarzut, który dostaliśmy o selektor wzorca),
 10. widma bez wspólnego zakresu długości fali — brak części wspólnej musi być
     widoczny jako brak, a nie jako zero, czyli „idealna zgodność".

Uruchomienie samodzielne:
    python tests/test_odd_scenarios.py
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
from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402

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


def _zapisz_widmo(sciezka: Path, siatka: np.ndarray, wartosci: np.ndarray) -> Path:
    sciezka.write_text(
        chr(10).join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(siatka, wartosci)),
        encoding="utf-8",
    )
    return sciezka


def _biala_dioda(przesuniecie: float = 0.0, waga_luminoforu: float = 3.0) -> np.ndarray:
    """Widmo białej diody: pompa niebieska plus szerokie pasmo luminoforu."""
    return (10.0 * np.exp(-((GRID - 452.0) ** 2) / (2 * 16.0 ** 2))
            + waga_luminoforu * np.exp(
                -((GRID - (600.0 + przesuniecie)) ** 2) / (2 * 60.0 ** 2))
            + 0.25)


def _zapisz_serie(folder: Path, ile: int) -> list[Path]:
    return [
        _zapisz_widmo(folder / f"pomiar-{i}.txt", GRID, _biala_dioda(4.0 * i, 3.0 + 0.4 * i))
        for i in range(ile)
    ]


def _zbuduj(jezyk: str = "pl"):
    set_language(jezyk)
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    root.withdraw()
    root.geometry("1280x760")
    app = SpektroMetrykaApp(root)
    app.generate_svg.set(False)
    return root, app


def _sprzataj(root: tk.Tk, app: SpektroMetrykaApp) -> None:
    app.stop_ui_queue()
    try:
        root.update()
    except tk.TclError:
        pass
    root.destroy()
    set_language("pl")


def _przemiel(root: tk.Tk, ile: int = 3) -> None:
    for _ in range(ile):
        root.update()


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


def _obejdz_wszystkie_zakladki(root: tk.Tk) -> None:
    """Klika po kolei każdą zakładkę w oknie — tak jak robi to użytkownik.

    Wybranie zakładki potrafi przebudować kartę Porównanie razem z notatnikiem,
    po którym właśnie chodzimy. W oknie to nic nie szkodzi, bo pętla zdarzeń nie
    trzyma go za rękę — tutaj trzeba za każdym razem sprawdzić, czy widget
    jeszcze istnieje.
    """
    def szukaj(widget: tk.Misc, znalezione: list[tk.Misc]) -> list[tk.Misc]:
        if widget.winfo_class() == "TNotebook":
            znalezione.append(widget)
        for dziecko in widget.winfo_children():
            szukaj(dziecko, znalezione)
        return znalezione

    odwiedzone: set[str] = set()
    for _runda in range(6):
        do_obejscia = [n for n in szukaj(root, []) if str(n) not in odwiedzone]
        if not do_obejscia:
            return
        for notatnik in do_obejscia:
            odwiedzone.add(str(notatnik))
            try:
                zakladki = notatnik.tabs()
            except tk.TclError:
                continue
            for zakladka in zakladki:
                try:
                    notatnik.select(zakladka)
                except tk.TclError:
                    break
                root.update()


def _kluczowe_liczby(app: SpektroMetrykaApp) -> dict[str, tuple]:
    """Metryki pokazywane w oknie, sprowadzone do porównywalnej postaci."""
    liczby = {}
    for metryka in app._dane_do_wykresow()[1]:
        liczby[Path(metryka.file_path).name] = (
            metryka.peak_wavelength_nm,
            metryka.integrated_value,
            metryka.illuminance_lux,
            metryka.cct_K,
            metryka.duv,
            metryka.fwhm_nm,
            metryka.cri_ra,
        )
    return liczby


def _przebieg_w_jezyku(jezyk: str, folder: Path) -> tuple[dict[str, tuple], list[str], int]:
    """Cała ścieżka pracy w oknie zbudowanym w podanym języku."""
    with _Dialogi():
        zbudowane = _zbuduj(jezyk)
        if zbudowane is None:
            return {}, [], 0
        root, app = zbudowane
        try:
            app._load_paths(_zapisz_serie(folder, 3))
            app.select_all()
            app.processing_baseline.set(True)
            app.processing_smooth.set(True)
            app.smooth_window_nm.set(6.0)
            app.odswiez_wykres()
            app.odswiez_karte_porownania()
            app.odswiez_karte_mieszania()
            _przemiel(root, 4)
            _obejdz_wszystkie_zakladki(root)

            # Wzorzec wskazany tak samo w każdym języku: drugi na liście
            etykiety = list(app._reference_box.cget("values"))
            app.reference_var.set(etykiety[1])
            app.odswiez_karte_porownania()
            _przemiel(root)

            liczby = _kluczowe_liczby(app)

            wyjscie = folder / f"wyniki-{jezyk}"
            app.output_dir.set(str(wyjscie))
            app._zapytaj_o_rozmiar_obrazka = lambda **_k: (rozmiary.SCREEN_KEY, None)
            app.run_analysis()
            assert _poczekaj_na_przebieg(root, app), f"[{jezyk}] przebieg się nie zakończył"
            assert (wyjscie / "raport_spektrometr.pdf").exists(), (
                f"[{jezyk}] raport nie powstał"
            )
            with (wyjscie / "summary_metrics.csv").open(encoding="utf-8") as plik:
                czytnik = csv.DictReader(plik)
                kolumny = list(czytnik.fieldnames or [])
                wierszy = len(list(czytnik))
            return liczby, kolumny, wierszy
        finally:
            _sprzataj(root, app)


def test_scenario_other_languages_give_the_same_numbers() -> None:
    """Scenariusz 7: angielski i niemiecki liczą dokładnie to, co polski.

    Program w kilku miejscach rozpoznaje rzeczy po ich nazwie — wybrany wykres
    Analizy, karta Porównania, wpis „brak" w selektorach. Każde takie miejsce
    to okazja, żeby po przełączeniu języka przestało działać dopasowanie i okno
    po cichu pokazało coś innego. Test prowadzi tę samą pracę trzy razy i
    porównuje wynik liczbowy.
    """
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        wzorzec, kolumny_pl, wierszy_pl = _przebieg_w_jezyku("pl", folder)
        if not wzorzec:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        assert len(wzorzec) == 3 and wierszy_pl == 3

        for jezyk in ("en", "de"):
            liczby, kolumny, wierszy = _przebieg_w_jezyku(jezyk, folder)
            assert set(liczby) == set(wzorzec), (
                f"[{jezyk}] inne widma w oknie: {sorted(liczby)}"
            )
            for nazwa, wartosci in liczby.items():
                for numer, (a, b) in enumerate(zip(wartosci, wzorzec[nazwa])):
                    assert (a is None) == (b is None), (
                        f"[{jezyk}] {nazwa}: wielkość {numer} raz policzona, raz nie"
                    )
                    if a is not None:
                        assert abs(a - b) < 1e-9, (
                            f"[{jezyk}] {nazwa}: wielkość {numer} = {a} zamiast {b}"
                        )
            # Nagłówki pliku wynikowego są nazwami pól, nie napisami okna —
            # inaczej tabel z dwóch komputerów nie dałoby się zestawić
            assert kolumny == kolumny_pl, (
                f"[{jezyk}] inne kolumny w summary_metrics.csv: "
                f"{set(kolumny) ^ set(kolumny_pl)}"
            )
            assert wierszy == wierszy_pl


def test_scenario_files_vanish_and_change_under_our_hands() -> None:
    """Scenariusz 8: plik skasowany i plik podmieniony już po wczytaniu.

    Pomiary leżą w folderze, do którego ma dostęp też ktoś inny. Program trzyma
    wczytane widma w pamięci, więc po zmianie plików ma dwa źródła prawdy.
    Wolno mu wybrać dowolne — ale okno, eksport i raport muszą wybrać to samo.
    """
    with tempfile.TemporaryDirectory() as tmp, _Dialogi() as dialogi:
        folder = Path(tmp)
        zbudowane = _zbuduj()
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            sciezki = _zapisz_serie(folder, 4)
            app._load_paths(sciezki)
            app.select_all()
            app.odswiez_karte_porownania()
            _przemiel(root, 4)
            przed = _kluczowe_liczby(app)
            assert len(przed) == 4

            # Jeden plik znika, drugi dostaje zupełnie inną zawartość
            sciezki[0].unlink()
            _zapisz_widmo(sciezki[1], GRID,
                          40.0 * np.exp(-((GRID - 520.0) ** 2) / (2 * 8.0 ** 2)))

            app.odswiez_wykres()
            app.odswiez_karte_porownania()
            app.odswiez_karte_mieszania()
            _przemiel(root, 4)
            _obejdz_wszystkie_zakladki(root)

            # Program wciąż pokazuje cztery widma albo mniej — ale nie więcej
            # i nie pusto, i nic się po drodze nie wywróciło
            w_oknie = _kluczowe_liczby(app)
            assert 0 < len(w_oknie) <= 4, f"w oknie {len(w_oknie)} widm"

            # Eksport musi zgadzać się z oknem co do liczby
            cel = folder / "metryki.csv"
            dialogi.plik = str(cel)
            app._zapisz_csv_parametrow()
            _przemiel(root)
            assert cel.exists(), "eksport nie powstał mimo wczytanych widm"
            with cel.open(encoding="utf-8") as plik:
                wiersze = {w["sample_name"]: w for w in csv.DictReader(plik)}
            przez_nazwe = {nazwa.rsplit(".", 1)[0]: wartosci
                           for nazwa, wartosci in w_oknie.items()}
            for nazwa, wiersz in wiersze.items():
                assert nazwa in przez_nazwe, f"w pliku jest {nazwa}, w oknie go nie ma"
                lux_okna = przez_nazwe[nazwa][2]
                if lux_okna is not None and wiersz.get("illuminance_lux"):
                    assert abs(float(wiersz["illuminance_lux"]) - lux_okna) < 1e-6, (
                        f"{nazwa}: w oknie {lux_okna} lx, w pliku {wiersz['illuminance_lux']}"
                    )

            # Pełny przebieg czyta pliki jeszcze raz — ma się zakończyć
            # komunikatem, a nie zawisnąć na brakującym pliku
            wyjscie = folder / "wyniki"
            app.output_dir.set(str(wyjscie))
            app._zapytaj_o_rozmiar_obrazka = lambda **_k: (rozmiary.SCREEN_KEY, None)
            app.run_analysis()
            assert _poczekaj_na_przebieg(root, app), (
                "przebieg utknął po zniknięciu pliku"
            )

            # Program dalej działa: można dołożyć nowy pomiar i odświeżyć karty
            app._load_paths([_zapisz_widmo(folder / "nowy.txt", GRID, _biala_dioda(10.0))])
            app.select_all()
            app.odswiez_karte_porownania()
            _przemiel(root, 4)
            assert _kluczowe_liczby(app), "po tym wszystkim okno nie pokazuje już nic"
        finally:
            _sprzataj(root, app)


def test_scenario_a_single_spectrum_hides_what_needs_a_pair() -> None:
    """Scenariusz 9: jedno widmo — nic, co wymaga pary, nie może stać puste."""
    with tempfile.TemporaryDirectory() as tmp, _Dialogi():
        folder = Path(tmp)
        zbudowane = _zbuduj()
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            app._load_paths(_zapisz_serie(folder, 1))
            app.select_all()
            app.odswiez_wykres()
            app.odswiez_karte_porownania()
            app.odswiez_karte_mieszania()
            _przemiel(root, 4)
            _obejdz_wszystkie_zakladki(root)

            # Karta Porównanie: komunikat zamiast tabel, bez paska wzorca
            assert app._comparison_summary_var.get() == t("comparison_min_files"), (
                f"przy jednym widmie karta mówi: {app._comparison_summary_var.get()!r}"
            )
            assert app._reference_df is None, "wzorzec policzony dla jednego widma"
            # `winfo_manager` zamiast `winfo_ismapped`: okno testowe jest
            # schowane, więc „zamapowany" nie jest nikt i asercja przechodziłaby
            # trywialnie. Menedżer układu mówi, czy rząd w ogóle jest spakowany.
            # Wybór wzorca mieszka w karcie „Względem wzorca": przy jednym widmie
            # nie ma żadnych kart, więc nie ma też czego chować.
            assert not app._comp_row_exports.winfo_manager(), (
                "przyciski eksportu tabel widoczne przy jednym widmie"
            )

            # Analiza liczy normalnie — jedno widmo to poprawny pomiar
            liczby = _kluczowe_liczby(app)
            assert len(liczby) == 1 and liczby["pomiar-0.txt"][0] > 0.0

            # Pełny przebieg: raport i tabela metryk powstają, tabel różnic nie ma
            wyjscie = folder / "wyniki"
            app.output_dir.set(str(wyjscie))
            app._zapytaj_o_rozmiar_obrazka = lambda **_k: (rozmiary.SCREEN_KEY, None)
            app.run_analysis()
            assert _poczekaj_na_przebieg(root, app), "przebieg się nie zakończył"
            assert (wyjscie / "raport_spektrometr.pdf").exists()
            with (wyjscie / "summary_metrics.csv").open(encoding="utf-8") as plik:
                assert len(list(csv.DictReader(plik))) == 1
            tabela_par = wyjscie / "pairwise_deltas.csv"
            if tabela_par.exists():
                with tabela_par.open(encoding="utf-8") as plik:
                    assert not list(csv.DictReader(plik)), (
                        "tabela różnic par powstała mimo braku pary"
                    )

            # Drugie widmo przywraca wszystko, co było schowane
            app._load_paths([_zapisz_widmo(folder / "drugi.txt", GRID, _biala_dioda(25.0))])
            app.select_all()
            app.odswiez_karte_porownania()
            _przemiel(root, 4)
            # Wybór wzorca wrócił razem z kartami - stoi teraz w karcie
            # „Względem wzorca", więc sprawdzamy ją, a nie pasek nad kartami.
            assert app._reference_box is not None, (
                "po dołożeniu drugiego widma nie ma gdzie wybrać wzorca"
            )
            assert app._comp_row_exports.winfo_manager(), (
                "po dołożeniu drugiego widma eksporty nie wróciły"
            )
        finally:
            _sprzataj(root, app)


def test_scenario_spectra_with_no_common_range_show_a_gap_not_a_zero() -> None:
    """Scenariusz 10: widmo widzialne i widmo ultrafioletowe w jednym zestawie.

    Różnic nie da się policzyć, bo widma nie mają ani jednej wspólnej długości
    fali. Zero w tabeli znaczyłoby „idealna zgodność", a to nieprawda — ma tam
    stać kreska. Przy okazji: cała reszta programu ma to przeżyć, z raportem
    włącznie.
    """
    with tempfile.TemporaryDirectory() as tmp, _Dialogi() as dialogi:
        folder = Path(tmp)
        zbudowane = _zbuduj()
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            uv = np.arange(200.0, 361.0, 2.0)
            _zapisz_widmo(folder / "widzialne.txt", GRID, _biala_dioda())
            _zapisz_widmo(folder / "ultrafiolet.txt", uv,
                          8.0 * np.exp(-((uv - 310.0) ** 2) / (2 * 12.0 ** 2)))
            app._load_paths([folder / "widzialne.txt", folder / "ultrafiolet.txt"])
            app.select_all()
            app.odswiez_wykres()
            app.odswiez_karte_porownania()
            _przemiel(root, 4)
            _obejdz_wszystkie_zakladki(root)

            # Tabela różnic: kreski zamiast liczb tam, gdzie nie ma czego liczyć
            tabele = _tabele(root)
            assert tabele, "nie znalazłam żadnej tabeli w karcie Porównanie"
            wiersze_par = [
                tabela.item(pozycja, "values")
                for tabela in tabele if "sam_deg" in tabela.cget("columns")
                for pozycja in tabela.get_children()
            ]
            assert len(wiersze_par) == 1, f"wierszy w tabeli różnic: {len(wiersze_par)}"
            sam, nrmse, rmse, korelacja = wiersze_par[0][1:5]
            for nazwa, pokazane in (("SAM", sam), ("NRMSE", nrmse),
                                    ("RMSE", rmse), ("korelacja", korelacja)):
                assert pokazane.strip() in {"-", ""}, (
                    f"{nazwa} pokazana jako {pokazane!r}, choć widma nie mają "
                    f"wspólnego zakresu"
                )

            # Ultrafiolet nie ma barwy w rozumieniu obserwatora — program nie
            # może podawać jego temperatury barwowej jako wiarygodnej
            metryki = {Path(m.file_path).stem: m for m in app._dane_do_wykresow()[1]}
            assert not metryki["ultrafiolet"].cct_valid, (
                f"widmo spoza zakresu widzialnego dostało wiarygodne "
                f"{metryki['ultrafiolet'].cct_K} K"
            )

            # Ujednolicenie siatki nie ma z czego zrobić wspólnej osi, bo część
            # wspólna zakresów jest pusta. Program ma odmówić i powiedzieć
            # dlaczego — nie policzyć czegokolwiek i nie wywrócić okna.
            app.unify_grid.set(True)
            app.grid_step.set("2.0")
            app.odswiez_wykres()
            app.odswiez_karte_porownania()
            _przemiel(root, 4)

            wyjscie = folder / "wyniki"
            app.output_dir.set(str(wyjscie))
            app._zapytaj_o_rozmiar_obrazka = lambda **_k: (rozmiary.SCREEN_KEY, None)
            dialogi.komunikaty.clear()
            app.run_analysis()
            assert _poczekaj_na_przebieg(root, app), "przebieg się nie zakończył"
            powod = t("err_grid_empty", start=380, end=360).split("—")[0].strip()
            assert any(powod in k for k in dialogi.komunikaty), (
                f"odmowa bez wyjaśnienia; komunikaty: {dialogi.komunikaty}"
            )
            assert not (wyjscie / "raport_spektrometr.pdf").exists(), (
                "raport powstał mimo niemożliwej wspólnej siatki"
            )

            # Wyłączenie ujednolicenia przywraca pracę: widma liczą się osobno,
            # każde na swojej siatce, i raport powstaje
            app.unify_grid.set(False)
            app.odswiez_wykres()
            app.odswiez_karte_porownania()
            _przemiel(root, 4)
            app.run_analysis()
            assert _poczekaj_na_przebieg(root, app), "drugi przebieg się nie zakończył"
            assert (wyjscie / "raport_spektrometr.pdf").exists(), (
                "raport nie powstał dla widm bez wspólnego zakresu"
            )
        finally:
            _sprzataj(root, app)


def test_scenario_open_tabs_follow_the_list_with_auto_refresh_off() -> None:
    """Scenariusz 11: praca z wyłączonym automatycznym odświeżaniem wykresu.

    Przy pięćdziesięciu widmach odrysowanie podglądu trwa, więc ktoś wyłącza
    automatyczne odświeżanie i pracuje dalej. Przełącznik dotyczy rysunku — ale
    otwarta karta Porównanie i Mieszanie pokazują **które widma są w pracy**,
    a to już nie rysunek, tylko stan. Odświeżały się wyłącznie przez
    `odswiez_wykres`, więc po zdjęciu widma z listy selektor wzorca dalej je
    wymieniał, tabela różnic liczyła jego pary, a mieszanka brała je jako
    składnik.
    """
    with tempfile.TemporaryDirectory() as tmp, _Dialogi():
        folder = Path(tmp)
        zbudowane = _zbuduj()
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            app._load_paths(_zapisz_serie(folder, 4))
            app.select_all()
            _przemiel(root, 4)

            app.auto_refresh_plot.set(False)
            app.plot_notebook.select(2)          # karta Porównanie
            _przemiel(root, 4)

            etykiety = list(app._reference_box.cget("values"))
            app.reference_var.set(etykiety[-1])  # wzorcem ostatnie widmo
            app.odswiez_karte_porownania()
            _przemiel(root)
            zdejmowany = etykiety[-1]

            app._selected_list_keys.pop()
            app.selected_list.delete(tk.END)
            app._after_selection_change()
            _przemiel(root, 4)

            assert zdejmowany not in app._reference_box.cget("values"), (
                f"selektor wzorca dalej wymienia {zdejmowany}, zdjęte z listy"
            )
            assert app.reference_var.get() in app._reference_box.cget("values"), (
                f"wzorzec wskazuje na {app.reference_var.get()!r}, czego nie ma w wyborze"
            )
            pary = [
                tabela.item(pozycja, "values")[0]
                for tabela in _tabele(root) if "sam_deg" in (tabela.cget("columns") or ())
                for pozycja in tabela.get_children()
            ]
            assert len(pary) == 3, f"dla trzech widm tabela ma {len(pary)} par: {pary}"
            assert not any(zdejmowany in para for para in pary), (
                f"w tabeli różnic zostały pary ze zdjętym widmem: {pary}"
            )

            # To samo w karcie Mieszanie: składnik zdjęty z listy
            app.select_all()
            app.plot_notebook.select(3)
            _przemiel(root, 4)
            ostatnie = list(app._mix_rekordy)[-1]
            app._mix_nazwy[0].set(ostatnie)
            _przemiel(root)
            app._selected_list_keys.pop()
            app.selected_list.delete(tk.END)
            app._after_selection_change()
            _przemiel(root, 4)
            assert app._mix_nazwy[0].get() != ostatnie, (
                f"składnikiem mieszanki zostało {ostatnie}, zdjęte z listy"
            )
            assert ostatnie not in app._mix_rekordy, (
                "karta Mieszanie dalej zna widmo zdjęte z listy"
            )
        finally:
            _sprzataj(root, app)


def test_scenario_exported_chart_shows_what_the_window_shows() -> None:
    """Scenariusz 12: zapisany obrazek z karty Analiza zgadza się z ekranem.

    Zapis „jak na ekranie" bierze rysunek stojący w oknie, a każdy inny rozmiar
    rysuje od nowa z bieżących widm. Przy wyłączonym automatycznym odświeżaniu
    te dwie drogi rozchodziły się — a w nazwie pliku i tak stawała dzisiejsza
    liczba próbek. Obrazek z czterema krzywymi nazwany „3prob" to dokładnie ten
    rodzaj rozjazdu, którego nikt nie zauważy w porę.
    """
    with tempfile.TemporaryDirectory() as tmp, _Dialogi() as dialogi:
        folder = Path(tmp)
        zbudowane = _zbuduj()
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            app._load_paths(_zapisz_serie(folder, 4))
            app.select_all()
            _przemiel(root, 4)
            app.auto_refresh_plot.set(False)
            app.plot_notebook.select(1)          # karta Analiza
            _przemiel(root, 5)

            zdejmowany = Path(app._selected_list_keys[-1]).stem
            app._selected_list_keys.pop()
            app.selected_list.delete(tk.END)
            app._after_selection_change()
            _przemiel(root, 5)

            cel = folder / "wykres.png"
            dialogi.plik = str(cel)
            app._zapytaj_o_rozmiar_obrazka = lambda **_k: (rozmiary.SCREEN_KEY, None)
            app.eksportuj_panel()
            _przemiel(root, 3)
            assert cel.exists(), "obrazek nie powstał"

            podpisy = [linia.get_label()
                       for osie in app.analysis_figure.axes for linia in osie.lines]
            assert not any(zdejmowany in str(podpis) for podpis in podpisy), (
                f"na zapisanym rysunku zostało {zdejmowany}, zdjęte z listy: {podpisy}"
            )
            assert len(app._dane_do_wykresow()[0]) == 3
        finally:
            _sprzataj(root, app)


def test_scenario_recovering_from_every_bad_entry() -> None:
    """Scenariusz 13: nonsens wpisany w każde pole, a potem wartość poprawna.

    Złe dane wpisuje się przy pracy stale — ręka zahaczy o klawisz, ktoś wpisze
    zakres od końca, wklei przecinek zamiast kropki. Program ma wtedy
    powiedzieć, co jest nie tak, i **wrócić do pracy**, gdy wartość zostanie
    poprawiona. Zostanie w stanie „nic nie działa, a nie wiadomo dlaczego" to
    usterka gorsza niż sam błędny wpis, bo widać ją dopiero po chwili.
    """
    with tempfile.TemporaryDirectory() as tmp, _Dialogi():
        folder = Path(tmp)
        zbudowane = _zbuduj()
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            app._load_paths(_zapisz_serie(folder, 3))
            app.select_all()
            _przemiel(root, 4)
            assert len(_kluczowe_liczby(app)) == 3

            # 1. Zakres osi: tekst, zakres od końca, zakres zerowy
            for od, do in (("abc", "700"), ("700", "400"), ("500", "500"), ("", "nie-liczba")):
                app.x_min.set(od)
                app.x_max.set(do)
                app.odswiez_wykres()
                _przemiel(root)
            app.x_min.set("400")
            app.x_max.set("700")
            app.odswiez_wykres()
            _przemiel(root, 3)
            lewo, prawo = app.ax.get_xlim()
            assert abs(lewo - 400.0) < 1.0 and abs(prawo - 700.0) < 1.0, (
                f"po poprawieniu zakresu oś pokazuje {lewo}–{prawo}"
            )

            # 2. Szerokość wygładzania: ujemna, nieliczbowa, absurdalnie duża.
            #    Program ma powiedzieć, że jej nie użył albo co z nią zrobił —
            #    inaczej przełącznik „Wygładzanie" wygląda na zepsuty
            app.processing_smooth.set(True)
            for szerokosc, oczekiwany in ((-5.0, "log_smooth_width_ignored"),
                                          (0.0, "log_smooth_width_ignored"),
                                          (1e9, "log_smooth_width_wider_than_range")):
                app.log_text.delete("1.0", tk.END)
                app.smooth_window_nm.set(szerokosc)
                app.odswiez_wykres()
                _przemiel(root, 3)
                dziennik = app.log_text.get("1.0", tk.END)
                poczatek = t(oczekiwany, szerokosc="1e+09", zakres="398").split("(")[0].strip()
                assert poczatek in dziennik, (
                    f"szerokość {szerokosc} przeszła bez słowa; dziennik: {dziennik.strip()!r}"
                )
            # Wpis nieliczbowy. Program podstawia wtedy 10 nm i poprawia pole,
            # więc musi powiedzieć, czego nie zrozumiał — inaczej wygładza
            # szerokością, której nikt nie podał, a pole zmienia się samo.
            app.log_text.delete("1.0", tk.END)
            app.smooth_window_nm.set("siedem")
            app.odswiez_wykres()
            _przemiel(root, 3)
            dziennik = app.log_text.get("1.0", tk.END)
            assert t("log_smooth_width_replaced", wpis="siedem", szerokosc="10") in dziennik, (
                f"nieliczbowa szerokość przeszła bez słowa; dziennik: {dziennik.strip()!r}"
            )
            assert abs(app.smooth_window_nm.get() - 10.0) < 1e-9, (
                f"po nieliczbowym wpisie w polu stoi {app.smooth_window_nm.get()}"
            )

            app.smooth_window_nm.set(float("nan"))
            app.odswiez_wykres()
            _przemiel(root, 3)
            app.smooth_window_nm.set(8.0)
            app.odswiez_wykres()
            _przemiel(root, 3)
            assert len(_kluczowe_liczby(app)) == 3, "po poprawieniu wygładzania zniknęły widma"

            # 3. Krok i zakres wspólnej siatki
            app.unify_grid.set(True)
            for krok, start, koniec in (("0", "", ""), ("-2", "", ""), ("xyz", "", ""),
                                        ("2", "700", "400"), ("2", "abc", "def")):
                app.grid_step.set(krok)
                app.grid_start.set(start)
                app.grid_end.set(koniec)
                app.odswiez_wykres()
                _przemiel(root)
            app.grid_step.set("2.0")
            app.grid_start.set("")
            app.grid_end.set("")
            app.odswiez_wykres()
            _przemiel(root, 3)
            rekordy = app._dane_do_wykresow()[0]
            assert len(rekordy) == 3 and len({r.wavelength_nm.size for r in rekordy}) == 1, (
                "po poprawieniu kroku wspólna siatka nie zadziałała"
            )

            # 4. Wagi mieszanki: tekst, przecinek dziesiętny, zero, ujemna
            app.plot_notebook.select(3)
            _przemiel(root, 4)
            assert app._mix_stan is not None, f"mieszanka nie policzyła się: {app._mix_komunikat}"
            for waga in ("abc", "1,5", "0", "-3", ""):
                app._mix_wagi[0].set(waga)
                app._przelicz_mieszanke()
                _przemiel(root)
            app._mix_wagi[0].set("1.0")
            app._przelicz_mieszanke()
            _przemiel(root, 3)
            assert app._mix_stan is not None, (
                f"po poprawieniu wagi mieszanka dalej się nie liczy: {app._mix_komunikat}"
            )

            # 5. Docelowa temperatura barwowa: nonsens i wartości niemożliwe
            for cel in ("abc", "0", "-100", "999999", ""):
                app._mix_cct.set(cel)
                app._mieszanka_pod_cct()
                _przemiel(root)
            app._mix_cct.set("4000")
            app._mieszanka_pod_cct()
            _przemiel(root, 4)
            assert app._mix_stan is not None, (
                f"po podaniu sensownej temperatury nie dobrano wag: {app._mix_komunikat}"
            )

            # 6. Po tym wszystkim pełny przebieg musi się udać
            wyjscie = folder / "wyniki"
            app.output_dir.set(str(wyjscie))
            app._zapytaj_o_rozmiar_obrazka = lambda **_k: (rozmiary.SCREEN_KEY, None)
            app.run_analysis()
            assert _poczekaj_na_przebieg(root, app), "przebieg utknął po serii błędnych wpisów"
            assert (wyjscie / "raport_spektrometr.pdf").exists(), (
                "program został w zepsutym stanie po błędnych wpisach"
            )
        finally:
            _sprzataj(root, app)


def _tabele(widget: tk.Misc) -> list[tk.Misc]:
    znalezione: list[tk.Misc] = []
    if widget.winfo_class() == "Treeview":
        znalezione.append(widget)
    for dziecko in widget.winfo_children():
        znalezione.extend(_tabele(dziecko))
    return znalezione


if __name__ == "__main__":
    for nazwa, funkcja in sorted(globals().items()):
        if nazwa.startswith("test_") and callable(funkcja):
            print(f"  {nazwa}", flush=True)
            funkcja()
    print("OK - scenariusze nietypowe nie rozjezdzaja programu.")
