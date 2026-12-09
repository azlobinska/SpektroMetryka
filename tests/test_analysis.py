"""Testy poprawności obliczeń na danych syntetycznych o znanym wyniku.

Walidacja wobec referencji producenta sprawdza zgodność na rzeczywistych
pomiarach; te testy weryfikują same wzory w przypadkach, dla których wynik
da się wyprowadzić analitycznie, oraz w sytuacjach granicznych.

Uruchomienie samodzielne:
    python tests/test_analysis.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spektrometryka.analysis import (  # noqa: E402
    compute_centroid_wavelength,
    compute_cct,
    compute_fwhm,
    compute_illuminance,
    compute_metrics,
)
from spektrometryka.models import SpectrumRecord  # noqa: E402
from spektrometryka.processing import _normalize_max  # noqa: E402


def _record(wavelength: np.ndarray, value: np.ndarray) -> SpectrumRecord:
    return SpectrumRecord(
        file_path=Path("/tmp/widmo.txt"),
        sample_name="widmo",
        unit="mW/m^2/nm",
        metadata={},
        status={},
        wavelength_nm=wavelength,
        value=value,
    )


def test_fwhm_measures_main_peak_not_span_between_peaks() -> None:
    """Widmo dwupikowe: wynikiem ma być szerokość piku głównego.

    Odwzorowuje białą diodę LED — wąski pik pompy niebieskiej i szerokie pasmo
    luminoforu. Odległość między pikami jest tu wielokrotnie większa niż
    szerokość któregokolwiek z nich.
    """
    wavelength = np.arange(380.0, 781.0, 1.0)
    blue = 10.0 * np.exp(-((wavelength - 450.0) ** 2) / (2 * 5.0 ** 2))
    phosphor = 6.0 * np.exp(-((wavelength - 600.0) ** 2) / (2 * 40.0 ** 2))

    fwhm = compute_fwhm(wavelength, blue + phosphor)

    # Dla rozkładu Gaussa FWHM = 2·sqrt(2·ln2)·sigma ≈ 2.3548·sigma
    expected = 2.3548 * 5.0
    assert abs(fwhm - expected) < 1.0, (
        f"Otrzymano {fwhm:.2f} nm zamiast ~{expected:.2f} nm — prawdopodobnie "
        f"zmierzono rozpiętość między pikami zamiast szerokości piku głównego"
    )


def test_centroid_of_symmetric_spectrum_is_its_axis() -> None:
    wavelength = np.arange(400.0, 701.0, 1.0)
    value = np.exp(-((wavelength - 550.0) ** 2) / (2 * 30.0 ** 2))

    assert abs(compute_centroid_wavelength(wavelength, value) - 550.0) < 0.1


def test_centroid_unaffected_by_symmetric_noise() -> None:
    """Szum wokół zera nie może przesuwać środka ciężkości."""
    wavelength = np.arange(400.0, 701.0, 1.0)
    signal = np.exp(-((wavelength - 550.0) ** 2) / (2 * 20.0 ** 2))

    rng = np.random.default_rng(7)
    noise = rng.normal(scale=0.02, size=wavelength.size)

    clean = compute_centroid_wavelength(wavelength, signal)
    noisy = compute_centroid_wavelength(wavelength, signal + noise)

    assert abs(clean - noisy) < 1.0, (
        f"Szum przesunął środek ciężkości z {clean:.2f} na {noisy:.2f} nm"
    )


def test_luminance_of_monochromatic_555nm_matches_photometric_constant() -> None:
    """Przy 555 nm 1 W/m² odpowiada dokładnie 683 lx — definicja kandeli.

    Sprawdza jednocześnie poprawność jednostek: dane wejściowe w mW/m²/nm,
    wynik w luksach.
    """
    wavelength = np.arange(400.0, 701.0, 1.0)
    # Prostokąt o szerokości 1 nm i wysokości 1000 mW/m²/nm = 1 W/m² łącznie
    value = np.where(np.abs(wavelength - 555.0) < 0.5, 1000.0, 0.0)

    lux = compute_illuminance(wavelength, value)

    assert abs(lux - 683.0) < 7.0, (
        f"Otrzymano {lux:.1f} lx zamiast ~683 lx — sprawdź stałą fotometryczną "
        f"lub przeliczenie jednostek"
    )


def test_cct_matches_known_planckian_points() -> None:
    """Punkty na krzywej Plancka o znanych temperaturach."""
    for chroma_x, chroma_y, expected in [
        (0.4369, 0.4041, 3000.0),   # ciepła biel
        (0.3805, 0.3768, 4000.0),   # neutralna biel
        (0.3127, 0.3290, 6504.0),   # iluminant D65
    ]:
        cct, valid = compute_cct(chroma_x, chroma_y)
        # Metoda Ohno trafia w te punkty z dokładnością poniżej 1,5 K —
        # luźniejsza tolerancja przepuściłaby powrót do przybliżenia McCamy'ego
        assert abs(cct - expected) < 5.0, (
            f"Dla ({chroma_x}, {chroma_y}) otrzymano {cct:.0f} K zamiast ~{expected:.0f} K"
        )
        assert valid, f"{cct:.0f} K oznaczone jako poza zakresem użyteczności"


def test_cct_marked_invalid_far_from_planckian_locus() -> None:
    """Źródło odchylone od krzywej Plancka nie ma sensownej temperatury barwowej.

    Chromatyczność przesunięta w stronę zieleni daje formalnie policzalne CCT,
    ale barwa światła nie odpowiada wtedy bieli o żadnej temperaturze.
    """
    wavelength = np.arange(380.0, 781.0, 1.0)
    # Silna składowa zielona przesuwa punkt wyraźnie ponad krzywą Plancka
    value = (
        1.0 * np.exp(-((wavelength - 450.0) ** 2) / (2 * 20.0 ** 2))
        + 3.0 * np.exp(-((wavelength - 540.0) ** 2) / (2 * 25.0 ** 2))
        + 1.0 * np.exp(-((wavelength - 610.0) ** 2) / (2 * 25.0 ** 2))
    )

    metrics = compute_metrics(_record(wavelength, value))

    if metrics.duv is not None and abs(metrics.duv) > 0.006:
        assert not metrics.cct_valid, (
            f"CCT oznaczone jako ważne mimo Duv={metrics.duv:+.5f}"
        )


def test_normalize_max_uses_peak_not_largest_magnitude() -> None:
    """Ujemny artefakt większy od szczytu nie może wyznaczać skali.

    Funkcja zwraca też dzielnik: wielkości fotometryczne liczone są z widma
    sprzed normalizacji, więc skala, przez którą podzielono, musi wędrować
    razem z widmem (patrz `SpectrumRecord.normalization_divisor`).
    """
    values = np.array([-5.0, -3.0, 2.0, 4.0, -1.0])

    normalized, divisor = _normalize_max(values)

    assert abs(float(normalized.max()) - 1.0) < 1e-9, (
        f"Szczyt po normalizacji wynosi {normalized.max():.4f} zamiast 1.0"
    )
    assert abs(divisor - 4.0) < 1e-12, f"dzielnik {divisor} zamiast szczytu 4,0"
    assert np.allclose(normalized * divisor, values), (
        "pomnożenie przez dzielnik musi odtworzyć widmo sprzed normalizacji"
    )


def test_normalize_max_handles_all_negative_spectrum() -> None:
    values = np.array([-4.0, -2.0, -8.0])

    normalized, divisor = _normalize_max(values)

    assert np.isfinite(normalized).all()
    assert abs(float(np.abs(normalized).max()) - 1.0) < 1e-9
    assert np.allclose(normalized * divisor, values)


if __name__ == "__main__":
    test_fwhm_measures_main_peak_not_span_between_peaks()
    test_centroid_of_symmetric_spectrum_is_its_axis()
    test_centroid_unaffected_by_symmetric_noise()
    test_luminance_of_monochromatic_555nm_matches_photometric_constant()
    test_cct_matches_known_planckian_points()
    test_cct_marked_invalid_far_from_planckian_locus()
    test_normalize_max_uses_peak_not_largest_magnitude()
    test_normalize_max_handles_all_negative_spectrum()
    print("OK - wzory daja poprawne wyniki na danych syntetycznych.")
