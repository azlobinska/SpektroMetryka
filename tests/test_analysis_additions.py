"""Uzupełnienia analizy: statystyka zestawów, Δu′v′ i łączenie kroków przetwarzania.

Na pytanie, czego analizie brakuje, użytkowniczka wybrała: średnią
± odchylenie w każdym zestawie, różnicę barwy w u′v′ obok samego xy
i łączenie operacji w kolejności tło → wygładzanie → normalizacja.

Uruchomienie samodzielne:
    python tests/test_analysis_additions.py
"""
from __future__ import annotations

import json
import math
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka import reporting  # noqa: E402
from spektrometryka.analysis import format_mean_sd, set_statistics  # noqa: E402
from spektrometryka.cli import build_parser, run  # noqa: E402
from spektrometryka.compare import build_pairwise_deltas  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402
from spektrometryka.models import SpectrumMetrics, SpectrumRecord  # noqa: E402
from spektrometryka.pipeline import _describe_processing  # noqa: E402
from spektrometryka.processing import ProcessingOptions, apply_processing  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)


def _metryka(sciezka: str, **pola) -> SpectrumMetrics:
    wartosci = dict(
        file_path=sciezka, sample_name=Path(sciezka).stem, set_name=Path(sciezka).parent.name,
        min_wavelength_nm=380.0, max_wavelength_nm=780.0, peak_wavelength_nm=450.0, peak_value=1.0,
        integrated_value=100.0, fwhm_nm=20.0, chroma_x=0.4, chroma_y=0.4, chroma_valid=True,
        cct_K=3000.0, cct_valid=True, illuminance_lux=100.0, dominant_wavelength_nm=580.0, purity=0.3,
    )
    wartosci.update(pola)
    return SpectrumMetrics(**wartosci)


def _widmo(nazwa: str, srodek: float, przesuniecie: float = 0.0) -> SpectrumRecord:
    wartosci = 10.0 * np.exp(-((GRID - srodek) / 30.0) ** 2) + przesuniecie
    return SpectrumRecord(file_path=Path(f"/dane/{nazwa}.txt"), sample_name=nazwa, unit="mW/m^2/nm",
                          metadata={}, status={}, wavelength_nm=GRID.copy(), value=wartosci)


def test_set_statistics_skip_rendering_indices_without_a_usable_reference() -> None:
    """Ra, R₉, Rf i Rg odpadają ze średniej tam, gdzie CCT ich nie opisuje.

    Ten sam warunek co przy temperaturze barwowej: wszystkie cztery porównują
    źródło ze wzorcem dobieranym wyłącznie po niej. Dla próbki odstającej
    wnoszą do średniej liczbę bez sensu fizycznego — nasycona czerwień dostaje
    Ra = −39,6 i zaniżyłaby średnią zestawu o kilkadziesiąt jednostek, choć
    w tabeli ta sama wartość stoi z gwiazdką jako niewiarygodna.
    """
    metryki = [
        _metryka("/dane/A/p1.txt", cri_ra=90.0, tm30_rf=88.0),
        _metryka("/dane/A/p2.txt", cri_ra=92.0, tm30_rf=90.0),
        _metryka("/dane/A/p3.txt", cri_ra=-39.6, tm30_rf=0.0, cct_valid=False),
    ]
    wiersz = set_statistics(metryki).set_index("set_name").loc["A"]

    assert wiersz["n"] == 3, "zestaw nadal liczy trzy pomiary"
    assert wiersz["cri_ra_n"] == 2, f"Ra policzone z {wiersz['cri_ra_n']} wartości zamiast z 2"
    assert abs(float(wiersz["cri_ra_mean"]) - 91.0) < 1e-9, wiersz["cri_ra_mean"]
    assert wiersz["tm30_rf_n"] == 2, wiersz["tm30_rf_n"]
    assert abs(float(wiersz["tm30_rf_mean"]) - 89.0) < 1e-9, wiersz["tm30_rf_mean"]


def test_set_statistics_per_folder_with_sample_deviation() -> None:
    metryki = [
        _metryka("/dane/A/p1.txt", illuminance_lux=100.0, cct_K=3000.0),
        _metryka("/dane/A/p2.txt", illuminance_lux=110.0, cct_K=3100.0),
        # CCT spoza zakresu użyteczności nie może zawyżyć średniej
        _metryka("/dane/A/p3.txt", illuminance_lux=120.0, cct_K=9000.0, cct_valid=False),
        _metryka("/dane/B/p1.txt", illuminance_lux=50.0, cri_ra=80.0),
        _metryka("/inne/A/p1.txt", illuminance_lux=70.0),
    ]
    df = set_statistics(metryki).set_index("set_name")
    # Dwa foldery „A" w różnych miejscach nie zlewają się w jeden zestaw
    assert list(df.index) == ["dane/A", "B", "inne/A"], list(df.index)
    a = df.loc["dane/A"]
    assert a["n"] == 3
    assert math.isclose(a["illuminance_lux_mean"], 110.0) and math.isclose(a["illuminance_lux_sd"], 10.0)
    assert a["cct_K_n"] == 2 and math.isclose(a["cct_K_mean"], 3050.0)
    b = df.loc["B"]
    assert b["n"] == 1 and math.isnan(b["illuminance_lux_sd"])
    assert b["cri_ra_n"] == 1 and math.isclose(b["cri_ra_mean"], 80.0)
    assert df.loc["inne/A", "cri_ra_n"] == 0 and math.isnan(df.loc["inne/A", "cri_ra_mean"])

    assert format_mean_sd(110.0, 10.0, 1) == "110.0 ± 10.0"
    assert format_mean_sd(80.0, float("nan"), 1) == "80.0"
    assert format_mean_sd(float("nan"), float("nan"), 1, "-") == "-"


def test_report_shows_set_statistics_only_for_repeated_measurements() -> None:
    set_language("pl")
    powtorzone = [_metryka(f"/dane/A/p{i}.txt", illuminance_lux=100.0 + i, cri_ra=90.0 + i) for i in range(3)]
    fotometria, oddawanie = reporting._set_statistics_tables(powtorzone)
    assert list(fotometria.columns[:2]) == [t("rep_col_set"), "n"] and fotometria.iloc[0]["n"] == 3
    assert fotometria.iloc[0][t("col_luminance")] == "101.0 ± 1.0", fotometria.iloc[0].to_dict()
    assert oddawanie.iloc[0][t("rep_col_ra")] == "91.0 ± 1.0", oddawanie.iloc[0].to_dict()

    pojedyncze = [_metryka(f"/dane/{nazwa}/p.txt") for nazwa in ("A", "B")]
    assert all(tabela.empty for tabela in reporting._set_statistics_tables(pojedyncze))


def test_pairs_give_the_colour_difference_in_uv() -> None:
    rekordy = [_widmo("a", 450.0), _widmo("b", 600.0)]
    metryki = [_metryka(str(rekordy[0].file_path), cie1976_u=0.20, cie1976_v=0.45),
               _metryka(str(rekordy[1].file_path), cie1976_u=0.23, cie1976_v=0.49)]
    pary = build_pairwise_deltas(rekordy, metryki)
    assert math.isclose(pary.loc[0, "delta_uv"], 0.05, rel_tol=1e-9), pary.loc[0, "delta_uv"]
    assert "delta_xy" in pary.columns

    # Bez współrzędnych u′v′ różnica jest nieznana, a nie zerowa
    metryki[1] = _metryka(str(rekordy[1].file_path))
    assert math.isnan(build_pairwise_deltas(rekordy, metryki).loc[0, "delta_uv"])


def test_processing_steps_combine_in_a_fixed_order() -> None:
    assert ProcessingOptions().steps() == ()
    assert ProcessingOptions(operation="smooth").steps() == ("smooth",)
    assert ProcessingOptions(normalize="max", smooth=True, baseline=True).steps() == (
        "baseline_subtract", "smooth", "normalize_max")
    # Jedna normalizacja — wybrana polem wygrywa z dawną operacją
    assert ProcessingOptions(operation="normalize_area", normalize="max").steps() == ("normalize_max",)
    assert ProcessingOptions(operation="baseline_subtract", smooth=True).steps() == ("baseline_subtract", "smooth")

    widmo = _widmo("c", 520.0, przesuniecie=0.8)
    po_kolei = apply_processing([widmo], ProcessingOptions(operation="baseline_subtract"))
    po_kolei = apply_processing(po_kolei, ProcessingOptions(operation="smooth", smooth_window_nm=12.0))
    po_kolei = apply_processing(po_kolei, ProcessingOptions(operation="normalize_max"))[0]
    naraz = apply_processing([widmo], ProcessingOptions(baseline=True, smooth=True, normalize="max",
                                                        smooth_window_nm=12.0))[0]
    assert np.allclose(naraz.value, po_kolei.value), "kroki łączone dały co innego niż wykonane po kolei"
    assert math.isclose(float(naraz.value.max()), 1.0)
    assert naraz.unit == po_kolei.unit != widmo.unit


def test_processing_description_lists_the_steps_in_order() -> None:
    set_language("pl")
    opis = _describe_processing(ProcessingOptions(baseline=True, smooth=True, normalize="area", smooth_window_nm=8.0))
    oczekiwany = " → ".join((
        t("rep_op_baseline_subtract"),
        t("rep_op_smooth") + t("rep_op_smooth_window", n=8.0),
        t("rep_op_normalize_area"),
    ))
    assert opis == oczekiwany, opis
    assert _describe_processing(ProcessingOptions()) == t("rep_op_none")


def test_command_line_steps_and_set_statistics_file() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "seria"
        folder.mkdir()
        for i in range(3):
            wartosci = 10.0 * np.exp(-((GRID - (560.0 + 5 * i)) / 60.0) ** 2) + 0.5
            (folder / f"w{i}.txt").write_text(
                "\n".join(f"{w:.1f}\t{v:.5f}" for w, v in zip(GRID, wartosci)), encoding="utf-8")
        wynik = Path(tmp) / "wynik"
        kod = run(build_parser().parse_args([
            "--input", str(folder), "--output", str(wynik), "--no-plots", "--no-pdf", "--no-svg",
            "--baseline", "--normalize", "max",
        ]))
        assert kod == 0
        info = json.loads((wynik / "run_info.json").read_text(encoding="utf-8"))
        assert info["processing"]["steps"] == ["baseline_subtract", "normalize_max"], info["processing"]
        assert info["processing"]["operation"] == "baseline_subtract+normalize_max"
        zestawy = pd.read_csv(wynik / "summary_sets.csv")
        assert list(zestawy["set_name"]) == ["seria"] and int(zestawy.loc[0, "n"]) == 3
        assert (wynik / "summary_sets.json").is_file()


if __name__ == "__main__":
    for nazwa, funkcja in sorted(globals().items()):
        if nazwa.startswith("test_") and callable(funkcja):
            funkcja()
    print("OK - statystyka zestawow, delta u'v' i laczenie krokow dzialaja.")
