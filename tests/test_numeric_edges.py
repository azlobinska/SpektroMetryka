"""Miejsca, w których wzory zbliżają się do granicy swojej stosowalności.

Uruchomienie samodzielne:
    python tests/test_numeric_edges.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spektrometryka.analysis import spectra_to_matrix  # noqa: E402
from spektrometryka.compare import _nrmse_percent, _spectral_angle_deg  # noqa: E402
from spektrometryka.i18n import t  # noqa: E402
from spektrometryka.models import SpectrumRecord  # noqa: E402
from spektrometryka.pipeline import _resolve_reference  # noqa: E402
from spektrometryka.processing import ProcessingOptions, _resolve_common_grid  # noqa: E402


def _record(name: str, grid: np.ndarray, values: np.ndarray | None = None) -> SpectrumRecord:
    if values is None:
        values = 10.0 * np.exp(-((grid - 550.0) ** 2) / (2 * 40.0 ** 2))
    return SpectrumRecord(
        file_path=Path(f"/dane/{name}.txt"), sample_name=name, unit="",
        metadata={}, status={}, wavelength_nm=grid, value=values,
    )


def test_spectra_matrix_has_no_gaps_for_shifted_ranges() -> None:
    """Widma o przesuniętych zakresach nie mogą zostawiać pustych miejsc.

    Macierz powstaje przez wpasowanie każdego widma we wspólną siatkę. Gdyby
    uzupełnianie działało tylko w jedną stronę, początek kolumny pozostałby pusty
    i wartości cicho zniknęłyby z pliku wynikowego.
    """
    records = [
        _record("wczesne", np.arange(380.0, 700.0, 2.0)),
        _record("pozne", np.arange(420.0, 780.0, 2.0)),
        _record("gestsze", np.arange(400.0, 760.0, 1.0)),
    ]

    matrix = spectra_to_matrix(records)

    missing = matrix.isna().sum()
    assert not missing.any(), f"Macierz widm zawiera luki: {missing[missing > 0].to_dict()}"
    assert matrix.shape[1] == 3


def test_spectra_matrix_covers_only_the_shared_range() -> None:
    """Poza wspólnym zakresem wartości musiałyby być zgadywane."""
    records = [
        _record("waskie", np.arange(500.0, 601.0, 2.0)),
        _record("szerokie", np.arange(380.0, 781.0, 2.0)),
    ]

    matrix = spectra_to_matrix(records)

    assert matrix.index.min() >= 500.0 - 1e-9
    assert matrix.index.max() <= 600.0 + 1e-9


def test_nrmse_of_near_zero_signal_stays_finite() -> None:
    """Sygnał bliski zeru daje mianownik bliski zeru — wynik nie może być nieskończony."""
    grid = np.arange(380.0, 781.0, 2.0)
    faint = np.full_like(grid, 1e-15)
    other = np.full_like(grid, 2e-15)

    value = _nrmse_percent(faint, other)
    assert np.isnan(value) or np.isfinite(value), f"Otrzymano {value}"


def test_spectral_angle_of_empty_input_is_undefined() -> None:
    empty = np.array([])
    assert np.isnan(_spectral_angle_deg(empty, empty))


def test_spectral_angle_never_leaves_its_range() -> None:
    """Kąt musi mieścić się w przedziale od zera do kąta prostego."""
    generator = np.random.default_rng(3)
    for _ in range(200):
        first = np.abs(generator.normal(size=64))
        second = np.abs(generator.normal(size=64))
        angle = _spectral_angle_deg(first, second)
        assert 0.0 <= angle <= 90.0 + 1e-9, f"Kąt poza zakresem: {angle}"


def test_common_grid_respects_explicit_bounds() -> None:
    records = [_record("a", np.arange(380.0, 781.0, 2.0))]
    grid = _resolve_common_grid(
        records, ProcessingOptions(unify_grid=True, grid_start=400.0,
                                   grid_end=700.0, grid_step=5.0)
    )

    assert grid[0] == 400.0
    assert grid[-1] <= 700.0
    assert np.allclose(np.diff(grid), 5.0)


def test_common_grid_rejects_reversed_bounds() -> None:
    records = [_record("a", np.arange(380.0, 781.0, 2.0))]
    try:
        _resolve_common_grid(
            records, ProcessingOptions(unify_grid=True, grid_start=700.0,
                                       grid_end=400.0, grid_step=5.0)
        )
    except ValueError as exc:
        # Komunikat jest tłumaczony, więc porównujemy go ze słownikiem
        assert str(exc) == t("err_grid_empty", start="700", end="400"), (
            f"Nieoczekiwana treść błędu: {exc}"
        )
    else:
        raise AssertionError("Odwrócony zakres powinien zostać odrzucony")


def test_reference_accepts_name_with_and_without_extension() -> None:
    records = [_record("pomiar_a", np.arange(380.0, 781.0, 2.0)),
               _record("pomiar_b", np.arange(380.0, 781.0, 2.0))]

    assert _resolve_reference(records, "pomiar_a") == "pomiar_a"
    assert _resolve_reference(records, "pomiar_a.txt") == "pomiar_a"
    assert _resolve_reference(records, "  pomiar_a  ") == "pomiar_a"


def test_reference_reports_unknown_name() -> None:
    records = [_record("a", np.arange(380.0, 781.0, 2.0))]
    try:
        _resolve_reference(records, "nie_ma")
    except ValueError as exc:
        # Komunikat idzie w języku okna — sprawdzam, że wskazuje brakujący wzorzec
        assert "nie_ma" in str(exc), str(exc)
    else:
        raise AssertionError("Nieznany wzorzec powinien zostać zgłoszony")


def test_translation_ignores_unexpected_arguments() -> None:
    """Nadmiarowe pola nie mogą psuć komunikatu ani zgłaszać wyjątku."""
    text = t("rep_analysed", n=5, czegoś_takiego_nie_ma=1)
    assert "5" in text and "{" not in text


def test_translation_of_unknown_key_is_visible_not_silent() -> None:
    """Brak klucza ma być widoczny, żeby dało się go wychwycić."""
    assert t("na_pewno_nie_ma_takiego_klucza") == "na_pewno_nie_ma_takiego_klucza"


def test_saturated_red_stays_on_the_chromaticity_diagram() -> None:
    """Czerwień o zerowej składowej z leży na brzegu diagramu, a nie poza nim.

    Dla długości fali powyżej mniej więcej 645 nm czułość z(λ) już zanikła,
    więc x + y wypada dokładnie jeden. Sprawdzenie „x + y < 1" odrzucało takie
    źródła w całości — bez chromatyczności nie powstawała ani temperatura
    barwowa, ani wskaźnik oddawania barw, ani długość fali dominującej.
    Rozstrzygało przy tym zaokrąglenie: 680 nm przechodziło, bo suma wypadała
    o 10⁻¹⁶ poniżej jedności, a 650 nm nie.
    """
    from spektrometryka.analysis import compute_metrics

    grid = np.arange(380.0, 781.0, 1.0)

    for wavelength in (650.0, 655.0, 660.0, 700.0):
        values = np.where(np.abs(grid - wavelength) < 0.6, 1.0, 0.0)
        record = SpectrumRecord(
            file_path=Path("zestaw") / f"mono{wavelength:.0f}.txt",
            sample_name=f"mono{wavelength:.0f}", unit="mW/m^2/nm",
            metadata={}, status={}, wavelength_nm=grid, value=values,
        )
        metrics = compute_metrics(record)

        assert metrics.chroma_valid, (
            f"Światło {wavelength:.0f} nm odrzucone jako leżące poza diagramem "
            f"(x + y = {(metrics.chroma_x or 0) + (metrics.chroma_y or 0):.9f})"
        )
        assert metrics.purity is not None and abs(metrics.purity - 1.0) < 0.02, (
            f"Światło monochromatyczne {wavelength:.0f} nm ma czystość "
            f"{metrics.purity}, a powinno mieć 1"
        )

    # Punkt bez sygnału nadal musi zostać odrzucony
    pusty = SpectrumRecord(
        file_path=Path("zestaw/puste.txt"), sample_name="puste", unit="mW/m^2/nm",
        metadata={}, status={}, wavelength_nm=grid, value=np.zeros_like(grid),
    )
    assert not compute_metrics(pusty).chroma_valid, (
        "Widmo bez sygnału zostało uznane za mające chromatyczność"
    )


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - przypadki graniczne obliczen obsluzone.")
