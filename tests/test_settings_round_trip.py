"""Czy sesja odtwarza **każde** ustawienie, które zapisuje.

Zapis sesji obejmuje dziś blisko trzydzieści pól. Wystarczy, że jedno z nich
zostanie dopisane do zapisu, a pominięte przy wczytywaniu, i program po
wczytaniu sesji cicho wraca do wartości domyślnej — użytkownik nie dowie się
o tym niczym poza tym, że „coś się rozjechało". To ten sam rodzaj usterki co
przełącznik, który nie działa na danym wykresie.

Test nie wylicza pól z nazwy: bierze za wzorzec sam zapis sesji. Zmienia
ustawienia, sprawdza, że zapis to odnotował, a potem przywraca stan poprzedni
i porównuje zapisy pole po polu.

Uruchomienie samodzielne:
    python tests/test_settings_round_trip.py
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


def _zbuduj(folder: Path):
    set_language("pl")
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    root.withdraw()
    app = SpektroMetrykaApp(root)
    sciezki = []
    for indeks in range(2):
        wartosci = 10.0 * np.exp(-((GRID - (450.0 + 40.0 * indeks)) ** 2) / (2 * 30.0 ** 2)) + 0.5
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


def test_every_saved_setting_comes_back_after_loading_a_session() -> None:
    with tempfile.TemporaryDirectory() as folder:
        zbudowane = _zbuduj(Path(folder))
        if zbudowane is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = zbudowane
        try:
            wyjsciowy = app._zbuduj_zapis_widoku()

            # Każde ustawienie na wartość inną niż domyślna
            zmiany = [
                (app.show_grid, False), (app.spectral_background, True),
                (app.focus_mode, False), (app.auto_refresh_plot, False),
                (app.font_size, "12"), (app.chart_palette, "colorblind"),
                (app.plot_type, "scatter"), (app.y_scale, "log"),
                (app.x_min, "420"), (app.x_max, "700"),
                (app.y_min, "0"), (app.y_max, "9"),
                (app.processing_baseline, True), (app.processing_smooth, True),
                (app.processing_normalize, "area"), (app.smooth_window_nm, 7.5),
                (app.unify_grid, True), (app.grid_start, "400"),
                (app.grid_end, "760"), (app.grid_step, "2.0"),
                (app.generate_plots, False), (app.generate_pdf, False),
                (app.generate_json, False), (app.generate_svg, False),
            ]
            for zmienna, wartosc in zmiany:
                zmienna.set(wartosc)
            app._chart_bg_color.set("#eef3aa")
            app.chart1_var.set(t("chart_tm30"))
            app.chart2_var.set(t("chart_ra_r9"))
            # Wzorzec też jest ustawieniem zapisywanym w sesji, więc i on musi
            # się tu zmienić — inaczej strażnik niżej zgłosiłby go jako pole
            # zapisywane, ale nieczytane z okna
            app.odswiez_karte_porownania()
            for _ in range(3):
                root.update()
            wybory_wzorca = list(app._reference_box["values"])
            assert len(wybory_wzorca) > 1, f"selektor wzorca bez wyboru: {wybory_wzorca}"
            app.reference_var.set(wybory_wzorca[1])
            for _ in range(3):
                root.update()

            zmieniony = app._zbuduj_zapis_widoku()

            # Pola z danymi, a nie z ustawieniami — ten test ich nie dotyczy,
            # pilnuje ich `test_session_and_zip.py`
            DANE = ("files", "selected_files", "spectra_data", "spectrum_styles",
                    "output_dir", "version")

            # 1. Zapis musi odnotować każdą zmianę: pole zapisywane, ale
            #    nieczytane z okna przeszłoby niezauważone
            # Pola poza kontrolą „musi się zmienić": krój pisma i rozmiar obrazka
            # zostawiam domyślne, a `processing_operation` to pole zgodności ze
            # starszą wersją programu — mieści jedną operację, więc przy kilku
            # krokach naraz celowo zostaje „none" (patrz `_dawna_operacja`)
            POMIJANE = ("font_family", "image_size", "processing_operation")
            nieruszone = [klucz for klucz, wartosc in wyjsciowy.items()
                          if klucz not in DANE and klucz not in POMIJANE
                          and zmieniony.get(klucz) == wartosc]
            assert not nieruszone, (
                "zapis sesji nie odnotował zmiany tych ustawień: " + ", ".join(sorted(nieruszone))
            )

            # 2. Wczytanie stanu wyjściowego musi przywrócić wszystko
            app._zastosuj_zapis_widoku(dict(wyjsciowy))
            for _ in range(3):
                root.update()
            po_powrocie = app._zbuduj_zapis_widoku()

            rozbieznosci = [
                f"{klucz}: zapisano {wyjsciowy[klucz]!r}, wróciło {po_powrocie.get(klucz)!r}"
                for klucz in wyjsciowy
                if klucz not in DANE and po_powrocie.get(klucz) != wyjsciowy[klucz]
            ]
            assert not rozbieznosci, (
                "sesja nie odtworzyła tych ustawień:\n  " + "\n  ".join(rozbieznosci)
            )
        finally:
            app.stop_ui_queue()
            try:
                root.update()
            except tk.TclError:
                pass
            root.destroy()
            set_language("pl")


def test_session_brings_back_the_chosen_reference() -> None:
    """Sesja musi zapamiętać wybrany wzorzec, bo on zmienia zestaw plików wynikowych.

    Z wybranym wzorcem przebieg dopisuje `comparison_vs_reference.csv`. Sesja,
    która go nie pamięta, odtwarza pracę, ale nie to, co z niej wychodzi — a po
    to się ją zapisuje. Brak wzorca zapisywany jest jako pusty napis, nie jako
    etykieta „— brak —", bo ta jest tłumaczona i sesja z jednego języka
    wnosiłaby ją do okna w innym.
    """
    with tempfile.TemporaryDirectory() as folder:
        zbudowane = _zbuduj(Path(folder))
        if zbudowane is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = zbudowane
        try:
            app.odswiez_karte_porownania()
            for _ in range(4):
                root.update()
            assert app._zbuduj_zapis_widoku().get("reference") == "", (
                "przy braku wzorca sesja powinna zapisywać pusty napis"
            )

            wybory = list(app._reference_box["values"])
            assert len(wybory) > 1, f"selektor wzorca bez wyboru: {wybory}"
            app.reference_var.set(wybory[1])
            app.odswiez_karte_porownania()
            for _ in range(4):
                root.update()

            zapis = app._zbuduj_zapis_widoku()
            assert zapis.get("reference") == wybory[1], (
                f"sesja zapisała wzorzec {zapis.get('reference')!r}, "
                f"a wybrany był {wybory[1]!r}"
            )

            # zdejmuję wzorzec i odtwarzam zapis — ma wrócić
            app.reference_var.set(wybory[0])
            app.odswiez_karte_porownania()
            for _ in range(3):
                root.update()
            app._zastosuj_zapis_widoku(zapis)
            app.odswiez_karte_porownania()
            for _ in range(5):
                root.update()
            assert app.reference_var.get() == wybory[1], (
                f"po wczytaniu sesji wzorzec to {app.reference_var.get()!r}"
            )
            assert app._reference_df is not None, (
                "tabela odchyleń od wzorca nie odbudowała się po wczytaniu sesji"
            )
        finally:
            app.stop_ui_queue()
            try:
                root.update()
            except tk.TclError:
                pass
            root.destroy()
            set_language("pl")


if __name__ == "__main__":
    test_every_saved_setting_comes_back_after_loading_a_session()
    test_session_brings_back_the_chosen_reference()
    print("OK - sesja odtwarza kazde zapisane ustawienie.")
