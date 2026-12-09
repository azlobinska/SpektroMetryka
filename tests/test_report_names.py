"""Raport i wykresy zapisywane przez analizę nazywają próbki tak jak okno.

Tabele raportu brały nazwę z nagłówka pomiaru, a tabela par — nazwę pliku,
więc ta sama próbka nazywała się w jednym dokumencie „2024-03-15T11:49:50"
i „m2024-03-15T114950", a dwa pliki o tym samym nagłówku dawały identyczne
wiersze. Diagram CIE przy siedemnastu próbkach nie miał legendy, ale miał
numery przy punktach — „1, 6, 11, 16, 17" bez klucza.

Uruchomienie samodzielne:
    python tests/test_report_names.py
"""
from __future__ import annotations

import re
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import pandas as pd  # noqa: E402

from spektrometryka import reporting, visualization  # noqa: E402
from spektrometryka.analysis import compute_metrics  # noqa: E402
from spektrometryka.compare import spectrum_labels  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402
from spektrometryka.parser import parse_spectrosoft_txt  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)


def _pliki(folder: Path, ile: int) -> list[Path]:
    sciezki = []
    nazwy = [f"m2024-03-15T{12 + i // 5:02d}{(i * 7) % 60:02d}{(i * 13) % 60:02d}.txt" for i in range(ile)]
    nazwy += ["partia_A/pomiar.txt", "partia_B/pomiar.txt"]
    for i, nazwa in enumerate(nazwy):
        wartosci = (10.0 * np.exp(-((GRID - (560.0 + 4.0 * i)) ** 2) / (2 * 45.0 ** 2))
                    + 6.0 * np.exp(-((GRID - 455.0) ** 2) / (2 * 12.0 ** 2)) + 0.5)
        sciezka = folder / nazwa
        sciezka.parent.mkdir(parents=True, exist_ok=True)
        sciezka.write_text("\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, wartosci)),
                           encoding="utf-8")
        sciezki.append(sciezka)
    return sciezki


def _dane(folder: Path, ile: int):
    records = [parse_spectrosoft_txt(p) for p in _pliki(folder, ile)]
    # Nazwa z nagłówka inna niż nazwa pliku, a w obu kopiach „pomiar" taka sama
    metryki = [
        replace(compute_metrics(r), sample_name="naglowek-kopia" if r.file_path.stem == "pomiar" else f"naglowek-{i}")
        for i, r in enumerate(records)
    ]
    return records, metryki


def test_report_tables_name_samples_like_the_pairs_table() -> None:
    set_language("pl")
    with tempfile.TemporaryDirectory() as tmp:
        records, metryki = _dane(Path(tmp), 4)
        oczekiwane = spectrum_labels(records)
        tabele: list[pd.DataFrame] = []
        oryginal = reporting._table_pages
        reporting._table_pages = lambda pdf, title, df, **kw: tabele.append(df)
        try:
            reporting.create_pdf_report(Path(tmp) / "raport.pdf", pd.DataFrame(), [], metryki)
        finally:
            reporting._table_pages = oryginal

        kolumna = t("rep_col_sample")
        z_nazwami = [df for df in tabele if not df.empty and kolumna in df.columns]
        assert z_nazwami, "raport nie ma tabel z nazwami próbek"
        assert list(z_nazwami[0][kolumna]) == oczekiwane, (
            f"tabela metryk: {list(z_nazwami[0][kolumna])} zamiast {oczekiwane}"
        )
        for df in z_nazwami:
            assert not any(str(n).startswith("naglowek") for n in df[kolumna]), (
                f"tabela raportu podpisuje próbki nazwą z nagłówka: {list(df[kolumna])}"
            )
        # Wartości zostają nietknięte — zmienia się sam podpis
        assert metryki[0].sample_name == "naglowek-0"


def test_saved_cie_diagram_does_not_show_numbers_without_a_key() -> None:
    set_language("pl")
    with tempfile.TemporaryDirectory() as tmp:
        _records, metryki = _dane(Path(tmp), 15)
        rysunki = []
        oryginal = visualization._save

        def przechwyc(fig, *args, **kwargs):
            visualization._layout(fig)
            fig.canvas.draw()
            rysunki.append(fig)
            return []

        visualization._save = przechwyc
        try:
            visualization.plot_cie1931(metryki, Path(tmp))
        finally:
            visualization._save = oryginal

        assert rysunki, "diagram nie powstał"
        fig = rysunki[0]
        ax = fig.axes[0]
        numery = [n.get_text() for n in ax.texts if re.fullmatch(r"\d+(, \d+)*", n.get_text().strip())]
        legenda = ax.get_legend()
        assert not numery or legenda is not None, f"numery {numery[:3]} bez legendy, która je rozwija"
        if legenda is not None:
            wpisy = [w.get_text() for w in legenda.get_texts()]
            assert len(wpisy) == len(metryki), f"legenda ma {len(wpisy)} wpisów z {len(metryki)}"
            assert not any("naglowek" in w for w in wpisy), f"legenda z nazwami z nagłówka: {wpisy[:3]}"
            assert any("partia_A/pomiar" in w for w in wpisy), wpisy
            rysownik = fig.canvas.get_renderer()
            obrys = legenda.get_window_extent(rysownik)
            ramka = fig.bbox
            assert obrys.x1 <= ramka.x1 + 2 and obrys.y0 >= ramka.y0 - 2 and obrys.y1 <= ramka.y1 + 2, (
                "legenda wychodzi poza obrazek"
            )


def test_chart_pages_have_translated_headings() -> None:
    """Strony z wykresami mają nagłówek w języku raportu, a nie nazwę pliku.

    Nagłówek brany z nazwy pliku dawał w polskim raporcie „spectra overlay"
    i „cie1931 xy".
    """
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure

    set_language("pl")
    with tempfile.TemporaryDirectory() as tmp:
        _records, metryki = _dane(Path(tmp), 3)
        obrazki = []
        for nazwa in ("spectra_overlay", "set_mean_spectra", "cie1931_xy"):
            rysunek = Figure(figsize=(2, 2))
            rysunek.add_subplot(111).plot([0, 1], [0, 1])
            rysunek.savefig(Path(tmp) / f"{nazwa}.png", dpi=40)
            obrazki.append(Path(tmp) / f"{nazwa}.png")

        naglowki: list[str] = []
        oryginal = PdfPages.savefig

        def przechwyc(self, figure=None, **kwargs):
            if figure is not None and not isinstance(figure, int):
                naglowki.extend(a.get_title(loc="left") for a in figure.axes)
            return oryginal(self, figure, **kwargs)

        PdfPages.savefig = przechwyc
        try:
            reporting.create_pdf_report(Path(tmp) / "raport.pdf", pd.DataFrame(), obrazki, metryki)
        finally:
            PdfPages.savefig = oryginal

        for oczekiwany in (t("chart_overlay"), t("chart_title_set_means"), t("chart_cie1931")):
            assert oczekiwany in naglowki, f"brak nagłówka „{oczekiwany}”: {naglowki}"
        assert not any(n in naglowki for n in ("spectra overlay", "set mean spectra", "cie1931 xy")), (
            f"nagłówek z nazwy pliku: {naglowki}"
        )


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - raport i zapisane wykresy nazywaja probki tak jak okno.")
