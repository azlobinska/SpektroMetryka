"""Czy ustawienia widoku działają dokładnie tam, gdzie mają działać.

Najdroższe usterki tego programu miały wspólny kształt: przełącznik wyglądał,
jakby coś robił, a na danym wykresie nie robił nic. Tak było z normalizacją do
pola pod krzywą, z tłem w barwach widma, a potem z siatką, zakresem osi i typem
wykresu w zakładce Analiza. Żaden test tego nie widział, bo każdy sprawdzał
pojedynczą funkcję, a nie związek „ustawienie → wygląd wykresu".

Ten test rysuje wykres dwa razy — z ustawieniem domyślnym i zmienionym — i
porównuje obrazy. Oczekiwania są wpisane wprost, osobno dla każdej pary
ustawienie–wykres, łącznie z tymi, w których zmiany być **nie powinno**:

  * pas barw widmowych nie ma sensu tam, gdzie oś pozioma to numer próbki,
  * normalizacja nie może zmieniać chromatyczności ani oddawania barw, bo te
    nie zależą od tego, ile światła dotarło do przyrządu.

Uruchomienie samodzielne:
    python tests/test_view_settings.py
"""
from __future__ import annotations

import io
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

SIATKA = np.arange(380.0, 781.0, 2.0)


def _zbuduj(folder: Path, ile: int = 3):
    """Program z kilkoma widmami o różnych barwach, wszystkie wybrane.

    Piki rozsunięte, żeby próbki różniły się także chromatycznością i oddawaniem
    barw — inaczej wykresy parametrów byłyby identyczne niezależnie od ustawień
    i test nie odróżniłby „nie zmienia" od „nie ma czego zmieniać".
    """
    set_language("pl")
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    root.withdraw()
    root.geometry("1280x760")
    app = SpektroMetrykaApp(root)
    sciezki = []
    for indeks in range(ile):
        wartosci = (
            10.0 * np.exp(-((SIATKA - 450.0) ** 2) / (2 * 18.0 ** 2))
            + (4.0 + 2.0 * indeks) * np.exp(-((SIATKA - (580.0 + 15.0 * indeks)) ** 2) / (2 * 55.0 ** 2))
            + 0.4
        )
        sciezka = folder / f"widmo-{indeks}.txt"
        sciezka.write_text(
            "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(SIATKA, wartosci)),
            encoding="utf-8",
        )
        sciezki.append(sciezka)
    app._load_paths(sciezki)
    app.select_all()
    for _ in range(5):
        root.update()
    return root, app


def _sprzataj(root: tk.Tk, app: SpektroMetrykaApp) -> None:
    app.stop_ui_queue()
    try:
        root.update()
    except tk.TclError:
        pass
    root.destroy()
    set_language("pl")


def test_each_setting_changes_exactly_the_charts_it_should() -> None:
    with tempfile.TemporaryDirectory() as folder:
        zbudowane = _zbuduj(Path(folder))
        if zbudowane is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = zbudowane

        # (opis, włącz, wyłącz, {wykres: czy obraz ma się zmienić})
        przypadki = [
            ("siatka",
             lambda: app.show_grid.set(False), lambda: app.show_grid.set(True),
             {t("chart_overlay"): True, t("chart_cie1931"): True,
              t("chart_ra_r9"): True, t("chart_integral_fwhm"): True}),

            ("tło w barwach widma",
             lambda: app.spectral_background.set(True),
             lambda: app.spectral_background.set(False),
             {t("chart_overlay"): True, t("chart_cie1931"): True,
              t("chart_ra_r9"): False, t("chart_integral_fwhm"): False}),

            ("wykres punktowy",
             lambda: app.plot_type.set("scatter"), lambda: app.plot_type.set("line"),
             {t("chart_overlay"): True, t("chart_normalized"): True,
              t("chart_ra_r9"): False}),

            ("zakres osi X",
             lambda: (app.x_min.set("500"), app.x_max.set("600")),
             lambda: (app.x_min.set(""), app.x_max.set("")),
             {t("chart_overlay"): True, t("chart_mean_std"): True,
              t("chart_cie1931"): False, t("chart_ra_r9"): False}),

            # Normalizacja zmienia skalę rysowanych widm, ale nie wolno jej
            # ruszyć ani barwy, ani oddawania barw, ani wielkości
            # fotometrycznych: te liczone są z widma sprzed normalizacji,
            # bo inaczej przestałyby być wielkościami fizycznymi
            ("normalizacja do pola",
             lambda: app.processing_normalize.set("area"),
             lambda: app.processing_normalize.set("none"),
             {t("chart_normalized"): True, t("chart_overlay"): True,
              t("chart_luminance_cct"): False, t("chart_integral_fwhm"): False,
              t("chart_cie1931"): False, t("chart_ra_r9"): False,
              t("chart_tm30"): False}),
        ]

        try:
            wzorce: dict[str, bytes] = {}

            def zrzut() -> bytes:
                bufor = io.BytesIO()
                app.analysis_figure.savefig(bufor, format="png", dpi=70)
                return bufor.getvalue()

            def obraz(widok: str) -> bytes:
                """Wykres po ustabilizowaniu się układu.

                Rysunki Analizy dopracowują układ iteracyjnie, już po
                narysowaniu: podpisy, które nie mieszczą się w ramce, zmieniają
                rozmiar i rysunek powstaje jeszcze raz. Przy stałej liczbie
                `root.update()` zdarzało się złapać go w połowie tej pracy —
                test padał wtedy raz na kilkanaście przebiegów, na porównaniu
                „wykres po przywróceniu ustawienia wygląda inaczej". Dlatego
                rysuję aż dwa kolejne zrzuty wyjdą identyczne.
                """
                app.chart1_var.set(widok)
                app.chart2_var.set(t("chart_none"))
                app._odswiez_widok_analizy()
                for _ in range(3):
                    root.update()
                poprzedni = zrzut()
                for _ in range(10):
                    for _ in range(2):
                        root.update()
                    biezacy = zrzut()
                    if biezacy == poprzedni:
                        return biezacy
                    poprzedni = biezacy
                return poprzedni

            skargi: list[str] = []
            for opis, wlacz, wylacz, oczekiwania in przypadki:
                for widok, ma_sie_zmienic in oczekiwania.items():
                    if widok not in wzorce:
                        wzorce[widok] = obraz(widok)
                    wlacz()
                    po_zmianie = obraz(widok)
                    wylacz()
                    zmienilo_sie = po_zmianie != wzorce[widok]
                    if zmienilo_sie != ma_sie_zmienic:
                        skargi.append(
                            f"{opis} → {widok}: "
                            + ("nic nie zmienia, a powinno" if ma_sie_zmienic
                               else "zmienia wykres, choć nie powinno")
                        )
                    # Wzorzec po przywróceniu ustawień musi wrócić do stanu
                    # wyjściowego — inaczej kolejne porównania byłyby fałszywe
                    po_przywroceniu = obraz(widok)
                    if po_przywroceniu != wzorce[widok]:
                        # Zapisuję oba obrazy, żeby dało się zobaczyć różnicę —
                        # sam komunikat nie mówi, co właściwie się rozjechało
                        slad = Path(tempfile.gettempdir()) / "spektrometryka-rozjazd"
                        slad.mkdir(exist_ok=True)
                        (slad / "przed.png").write_bytes(wzorce[widok])
                        (slad / "po.png").write_bytes(po_przywroceniu)
                        raise AssertionError(
                            f"{opis}: po przywróceniu ustawienia wykres {widok} "
                            f"wygląda inaczej niż przed zmianą (obrazy w {slad})"
                        )

            assert not skargi, "Ustawienia nie działają tam, gdzie powinny:\n  " + "\n  ".join(skargi)
        finally:
            _sprzataj(root, app)


if __name__ == "__main__":
    test_each_setting_changes_exactly_the_charts_it_should()
    print("OK - ustawienia widoku dzialaja dokladnie tam, gdzie powinny.")
