"""Dane skrajne i zdegenerowane.

Sprawdza zachowanie tam, gdzie założenia obliczeń przestają obowiązywać: jedno
widmo, widma identyczne, zerowy sygnał, rozłączne zakresy pomiarowe.

Uruchomienie samodzielne:
    python tests/test_edge_cases.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka.analysis import (  # noqa: E402
    compute_metrics,
    metrics_to_dataframe,
    spectra_to_matrix,
    status_to_dataframe,
)
from spektrometryka.compare import build_distance_matrix, build_pairwise_deltas  # noqa: E402
from spektrometryka.models import SpectrumRecord  # noqa: E402
from spektrometryka.pipeline import run_pipeline  # noqa: E402
from spektrometryka.processing import ProcessingOptions, apply_processing  # noqa: E402
from spektrometryka.visualization import (  # noqa: E402
    plot_all_spectra,
    plot_cie1931,
    plot_set_averages,
)

GRID = np.arange(380.0, 781.0, 2.0)


def _record(name: str, values: np.ndarray, grid: np.ndarray | None = None) -> SpectrumRecord:
    wavelength = GRID if grid is None else grid
    return SpectrumRecord(
        file_path=Path(f"/dane/{name}.txt"), sample_name=name, unit="mW/m^2/nm",
        metadata={}, status={}, wavelength_nm=wavelength, value=values,
    )


def _gauss(centre: float, grid: np.ndarray | None = None) -> np.ndarray:
    wavelength = GRID if grid is None else grid
    return 10.0 * np.exp(-((wavelength - centre) ** 2) / (2 * 40.0 ** 2))


def test_all_zero_spectrum_reports_no_colour_quantities() -> None:
    """Widmo bez sygnału nie ma barwy — nie może udawać, że ma.

    Przeliczenie zerowych składowych trójchromatycznych na współrzędne zwraca
    punkt (0, 0) bez zgłoszenia błędu. Wyprowadzone z niego wielkości wyglądały
    wiarygodnie, choć były pozbawione sensu: wskaźnik oddawania barw wychodził
    poniżej −500, a czystość przekraczała jedność.
    """
    metrics = compute_metrics(_record("zera", np.zeros_like(GRID)))

    assert metrics.peak_value == 0.0
    assert metrics.fwhm_nm is None, "Widmo zerowe nie ma szerokości połówkowej"
    assert metrics.centroid_wavelength_nm is None
    assert not metrics.chroma_valid, "Widmo zerowe nie ma współrzędnych chromatyczności"
    assert metrics.cct_K is None
    assert metrics.duv is None
    assert metrics.cri_ra is None
    assert metrics.purity is None


def test_negative_only_spectrum_reports_no_colour_quantities() -> None:
    metrics = compute_metrics(_record("ujemne", np.full_like(GRID, -1.0)))

    assert not metrics.chroma_valid
    assert metrics.cct_K is None


def test_excitation_purity_never_exceeds_one() -> None:
    """Czystość to udział drogi do locusa, więc z definicji nie przekracza 1."""
    for centre in (420.0, 500.0, 550.0, 620.0, 700.0):
        metrics = compute_metrics(_record("w", _gauss(centre)))
        if metrics.purity is not None:
            assert 0.0 <= metrics.purity <= 1.0, (
                f"Czystość {metrics.purity:.4f} przy {centre:.0f} nm wykracza poza [0, 1]"
            )


def test_identical_spectra_report_zero_difference() -> None:
    records = [_record(f"w{i}", _gauss(550.0)) for i in range(3)]
    metrics = [compute_metrics(r) for r in records]

    pairwise = build_pairwise_deltas(records, metrics)

    assert (pairwise["sam_deg"].abs() < 1e-9).all(), "Identyczne widma dały niezerowy kąt"
    assert (pairwise["rmse"].abs() < 1e-9).all()
    assert (pairwise["delta_cct_K"].abs() < 1e-6).all()


def test_single_spectrum_passes_through_whole_pipeline() -> None:
    """Analiza jednego pliku nie ma z czym porównywać, ale musi się wykonać."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        source = folder / "dane"
        source.mkdir()

        body = "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, _gauss(550.0)))
        (source / "jedyne.txt").write_text(body + "\n", encoding="utf-8")

        result = run_pipeline(
            sorted(source.glob("*.txt")), folder / "wynik",
            generate_plots=True, generate_pdf=True,
            generate_json=False, generate_svg=False, logger=lambda _: None,
        )

        assert result.parsed_files == 1
        assert (folder / "wynik" / "raport_spektrometr.pdf").exists()


def test_disjoint_wavelength_ranges_are_handled() -> None:
    """Widma bez wspólnego zakresu nie dają się porównać, ale nie mogą wywalić."""
    lower_grid = np.arange(380.0, 501.0, 2.0)
    upper_grid = np.arange(600.0, 781.0, 2.0)

    records = [
        _record("dolne", _gauss(450.0, lower_grid), lower_grid),
        _record("gorne", _gauss(700.0, upper_grid), upper_grid),
    ]
    metrics = [compute_metrics(r) for r in records]

    pairwise = build_pairwise_deltas(records, metrics)

    assert len(pairwise) == 1
    assert np.isnan(pairwise.iloc[0]["sam_deg"]), (
        "Bez wspólnego zakresu podobieństwo kształtu jest nieokreślone"
    )

    # Macierz musi powstać mimo braku wyniku
    matrix = build_distance_matrix(records, pairwise)
    assert matrix.shape == (2, 2)


def test_spectra_matrix_has_no_gaps_for_overlapping_ranges() -> None:
    dense = np.arange(380.0, 781.0, 1.0)
    records = [
        _record("rzadkie", _gauss(550.0), GRID),
        _record("geste", _gauss(560.0, dense), dense),
    ]

    matrix = spectra_to_matrix(records)

    assert not matrix.isna().any().any(), "Macierz widm zawiera luki"
    assert matrix.shape[1] == 2


def test_spectra_matrix_does_not_invent_values_outside_measured_range() -> None:
    """Poza zmierzonym zakresem widma w macierzy musi zostać pusto.

    Przy rozłącznych zakresach macierz obejmuje sumę obu, więc każde widmo ma
    wiersze, w których nic nie zmierzono. `interpolate` przedłużało tam ostatni
    odczyt: widmo kończące się na 600 nm dostawało tę samą wartość aż do 900 nm
    i nic nie odróżniało jej od pomiaru.
    """
    lower_grid = np.arange(400.0, 601.0, 10.0)
    upper_grid = np.arange(700.0, 901.0, 10.0)
    records = [
        _record("dolne", _gauss(500.0, lower_grid), lower_grid),
        _record("gorne", _gauss(800.0, upper_grid), upper_grid),
    ]

    matrix = spectra_to_matrix(records)

    below = matrix.index < 700.0
    above = matrix.index > 600.0

    assert matrix.loc[above, "dolne"].isna().all(), (
        "Widmo kończące się na 600 nm nie może mieć wartości powyżej tej granicy"
    )
    assert matrix.loc[below, "gorne"].isna().all(), (
        "Widmo zaczynające się na 700 nm nie może mieć wartości poniżej tej granicy"
    )
    assert matrix.loc[below, "dolne"].notna().all(), "Zmierzony zakres musi być wypełniony"
    assert matrix.loc[above, "gorne"].notna().all(), "Zmierzony zakres musi być wypełniony"


def test_dataframes_are_produced_for_empty_metadata() -> None:
    records = [_record("bez_metadanych", _gauss(550.0))]
    metrics = [compute_metrics(r) for r in records]

    status = status_to_dataframe(records)
    frame = metrics_to_dataframe(metrics)

    assert len(status) == 1
    assert len(frame) == 1
    assert "cri_ra" in frame.columns, "Nowe metryki muszą trafiać do zestawienia"
    assert "duv" in frame.columns


def test_processing_operations_preserve_sample_count() -> None:
    """Żadna operacja przetwarzania nie może gubić punktów pomiarowych."""
    records = [_record("w", _gauss(550.0))]

    for operation in ("none", "normalize_max", "normalize_area", "baseline_subtract", "smooth"):
        processed = apply_processing(
            records, ProcessingOptions(operation=operation, smooth_window_nm=10.0)
        )[0]
        assert processed.wavelength_nm.size == GRID.size, (
            f"Operacja '{operation}' zmieniła liczbę punktów"
        )
        assert np.isfinite(processed.value).all(), (
            f"Operacja '{operation}' wprowadziła wartości nieliczbowe"
        )


def test_normalisation_of_flat_zero_spectrum_is_safe() -> None:
    """Dzielenie przez zero przy normalizacji musi być przechwycone."""
    records = [_record("zera", np.zeros_like(GRID))]

    for operation in ("normalize_max", "normalize_area"):
        processed = apply_processing(records, ProcessingOptions(operation=operation))[0]
        assert np.isfinite(processed.value).all(), f"'{operation}' dało nieskończoność"


def test_unified_grid_resamples_every_spectrum() -> None:
    dense = np.arange(380.0, 781.0, 1.0)
    records = [
        _record("rzadkie", _gauss(550.0), GRID),
        _record("geste", _gauss(560.0, dense), dense),
    ]

    processed = apply_processing(
        records, ProcessingOptions(unify_grid=True, grid_step=5.0)
    )

    first_grid = processed[0].wavelength_nm
    assert all(np.array_equal(p.wavelength_nm, first_grid) for p in processed), (
        "Po ujednoliceniu wszystkie widma muszą leżeć na tej samej siatce"
    )
    assert np.allclose(np.diff(first_grid), 5.0)


def test_charts_are_produced_for_a_single_spectrum() -> None:
    """Wykresy zbiorcze muszą działać także gdy nie ma czego zestawiać."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        records = [_record("jedyne", _gauss(550.0))]
        metrics = [compute_metrics(r) for r in records]

        assert plot_all_spectra(records, folder)
        assert plot_set_averages(records, folder)
        assert plot_cie1931(metrics, folder)


def test_cie_chart_skipped_when_no_valid_chromaticity() -> None:
    """Bez poprawnej chromatyczności diagram nie ma czego pokazać."""
    with tempfile.TemporaryDirectory() as tmp:
        metrics = [compute_metrics(_record("zera", np.zeros_like(GRID)))]
        assert plot_cie1931(metrics, Path(tmp)) == []


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - dane skrajne obsluzone poprawnie.")
