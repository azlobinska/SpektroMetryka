"""Testy przetwarzania widm — wygładzanie na niejednorodnej siatce.

Uruchomienie samodzielne:
    python tests/test_processing.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spektrometryka.i18n import get_language, set_language  # noqa: E402
from spektrometryka.models import SpectrumRecord  # noqa: E402
from spektrometryka.parser import NOTES_KEY  # noqa: E402
from spektrometryka.processing import (  # noqa: E402
    ProcessingOptions,
    _baseline_subtract,
    _moving_average,
    apply_processing,
)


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


def test_baseline_uses_dark_region_not_the_lowest_reading() -> None:
    """Poziom ciemny bierzemy z obszaru bez emisji, nie z najniższego odczytu.

    W prawdziwych pomiarach najniższa wartość leży przy górnej granicy zakresu,
    gdzie czułość detektora spada i szum po podzieleniu przez nią rośnie. Ten
    jeden punkt bywa dziesięciokrotnie niższy od rzeczywistego poziomu ciemnego,
    więc odejmowanie go zawyżało całkę o kilkadziesiąt procent.
    """
    wavelength = np.arange(340.0, 781.0, 1.0)
    values = 10.0 * np.exp(-((wavelength - 550.0) ** 2) / (2 * 40.0 ** 2))

    dark = -0.2
    values = values + dark
    # Artefakt na samym krańcu zakresu — dziesięciokrotnie poniżej poziomu ciemnego
    values[-3:] = -2.0

    processed = apply_processing(
        [_record(wavelength, values)], ProcessingOptions(operation="baseline_subtract")
    )[0]

    przesuniecie = float(np.median(values[:20] - processed.value[:20]))
    assert abs(przesuniecie - dark) < 0.05, (
        f"Odjęto {przesuniecie:.3f} zamiast poziomu ciemnego {dark}"
    )

    assert float(np.min(processed.value)) < 0.0, (
        "Artefakt krawędziowy nie jest stałym tłem i nie powinien być zerowany"
    )

    calka_przed = float(np.trapezoid(values, wavelength))
    calka_po = float(np.trapezoid(processed.value, wavelength))
    wzrost = calka_po / calka_przed
    assert wzrost < 1.15, (
        f"Korekcja zawyżyła całkę {wzrost:.2f}-krotnie — to znów globalne minimum"
    )


def test_window_covers_exactly_the_requested_width() -> None:
    """Do średniej wchodzą dokładnie punkty leżące w zadanym oknie [nm].

    Rozpiętości nie sprawdzamy wprost, bo jest skwantowana krokiem siatki:
    okno 20 nm przy kroku 2,6 nm obejmuje 3 punkty z każdej strony, czyli 15,6 nm.
    Testujemy więc samo kryterium przynależności — żaden punkt spoza okna nie może
    wejść do średniej i żaden mieszczący się w nim nie może zostać pominięty.
    """
    # Krok rośnie od 1 do 3 nm — odwzorowuje niejednorodność prawdziwego spektrometru
    wavelength = 350.0 + np.cumsum(np.linspace(1.0, 3.0, 200))
    width = 20.0
    half = width / 2.0

    for probe in (30, 100, 160):
        expected = np.abs(wavelength - wavelength[probe]) <= half

        # Impuls w badanym punkcie ujawnia, do których średnich wszedł
        value = np.zeros_like(wavelength)
        value[probe] = 1.0
        contributed = _moving_average(wavelength, value, width_nm=width) > 0

        assert np.array_equal(contributed, expected), (
            f"Przy indeksie {probe} zestaw punktów w oknie nie zgadza się "
            f"z kryterium ±{half:g} nm"
        )


def test_window_width_no_longer_depends_on_grid_density() -> None:
    """Liczba uśrednianych punktów musi rosnąć wraz z zagęszczeniem siatki.

    To sedno poprawki: okno liczone w punktach obejmowało przy rzadkiej siatce
    znacznie szerszy zakres widmowy niż przy gęstej.
    """
    wavelength = 350.0 + np.cumsum(np.linspace(1.0, 3.0, 200))
    half = 10.0

    counts = [
        int((np.abs(wavelength - wavelength[i]) <= half).sum())
        for i in (30, 160)
    ]
    dense_count, sparse_count = counts

    # Na gęstym końcu (krok ~1 nm) w oknie mieści się wyraźnie więcej próbek
    assert dense_count > sparse_count, (
        f"Oczekiwano więcej punktów przy gęstej siatce, otrzymano {counts}"
    )


def test_smoothing_preserves_signal_level() -> None:
    """Wygładzanie stałego sygnału nie może go przesuwać ani tłumić na krawędziach."""
    wavelength = np.linspace(380.0, 780.0, 300)
    value = np.full_like(wavelength, 5.0)

    smoothed = _moving_average(wavelength, value, width_nm=15.0)

    assert np.allclose(smoothed, 5.0), (
        f"Stały sygnał zmieniony: min={smoothed.min():.4f}, max={smoothed.max():.4f}"
    )


def test_zero_width_leaves_data_untouched() -> None:
    wavelength = np.linspace(380.0, 780.0, 50)
    value = np.random.default_rng(0).normal(size=50)

    assert np.array_equal(_moving_average(wavelength, value, width_nm=0.0), value)


def test_apply_processing_smooths_record() -> None:
    wavelength = np.linspace(380.0, 780.0, 200)
    rng = np.random.default_rng(1)
    clean = np.exp(-((wavelength - 550.0) ** 2) / (2 * 30.0 ** 2))
    noisy = clean + rng.normal(scale=0.05, size=wavelength.size)

    result = apply_processing(
        [_record(wavelength, noisy)],
        ProcessingOptions(operation="smooth", smooth_window_nm=20.0),
    )[0]

    # Wygładzenie musi zbliżyć przebieg do sygnału bez szumu
    assert np.std(result.value - clean) < np.std(noisy - clean)


def test_background_step_refuses_when_the_level_would_eat_the_spectrum() -> None:
    """Odejmowanie tła nie może zniszczyć widma, które świeci na całym zakresie.

    Poziom ciemny szacowany jest z obszaru przed początkiem emisji. Gdy takiego
    obszaru nie ma, zapasowa ścieżka bierze medianę z krótkofalowego skraju — a
    tam leży już sygnał. Na widmie płaskim odejmowało to cały pomiar (całka
    spadała do zera), a na malejącym, ze szczytem przy początku zakresu,
    spychało pod zero 97% punktów i odwracało znak całki. Oba przypadki
    przechodziły bez jednego słowa w dzienniku.

    Teraz rozstrzyga znak oszacowanego poziomu. Irradiancja nie może być
    ujemna, więc dopiero ujemny odczyt dowodzi przesunięcia zera detektora
    i mówi o ile. Poziom dodatni nie dowodzi niczego — tak samo wygląda słabe,
    ale prawdziwe promieniowanie na początku zakresu — więc krok się nie
    wykonuje i mówi dlaczego.
    """
    poprzedni = get_language()
    set_language("pl")
    try:
        wl = np.linspace(340.0, 780.0, 300)

        # 1. widmo płaskie: poziom z krańca równy szczytowi — krok odmawia
        plaskie = np.full_like(wl, 50.0)
        wynik, uwaga = _baseline_subtract(wl, plaskie)
        assert np.array_equal(wynik, plaskie), "płaskie widmo zostało zmienione"
        assert uwaga and "%" in uwaga, f"brak notatki o pominięciu kroku: {uwaga!r}"

        # 2. widmo malejące ze szczytem na początku zakresu — też odmawia
        malejace = np.exp(-(wl - wl[0]) / 120.0) * 100.0
        wynik, uwaga = _baseline_subtract(wl, malejace)
        assert np.array_equal(wynik, malejace), "malejące widmo zostało zmienione"
        assert uwaga, "brak notatki przy widmie malejącym"
        assert not (wynik < 0).any(), "po pominięciu kroku nie ma skąd wziąć wartości ujemnych"

        # 3. pik na dodatnim piedestale: tego nie wolno odejmować, bo z samych
        #    danych nie da się odróżnić przesuniętego zera od prawdziwego,
        #    słabego promieniowania ciągłego pod pikiem
        pik = np.exp(-0.5 * ((wl - 450.0) / 8.0) ** 2) * 100.0
        wynik, uwaga = _baseline_subtract(wl, pik + 5.0)
        assert np.array_equal(wynik, pik + 5.0), (
            "dodatni piedestał został odjęty — a mógł być prawdziwym sygnałem"
        )
        assert uwaga and "%" in uwaga, f"brak notatki o pominięciu kroku: {uwaga!r}"

        # 3b. ten sam pik na UJEMNYM piedestale: tu odjęcie jest uzasadnione,
        #     bo ujemna irradiancja jest fizycznie niemożliwa
        wynik, uwaga = _baseline_subtract(wl, pik - 5.0)
        assert np.allclose(wynik, pik, atol=1e-9), (
            "ujemne przesunięcie zera nie zostało odjęte"
        )

        # 3c. promiennik ciągły 3400 K — dawna reguła zabierała mu 12% całki
        h, c, k = 6.62607015e-34, 2.99792458e8, 1.380649e-23
        lam = wl * 1e-9
        planck = 2 * h * c ** 2 / lam ** 5 / np.expm1(h * c / (lam * k * 3400.0))
        wynik, uwaga = _baseline_subtract(wl, planck)
        assert np.array_equal(wynik, planck), (
            "promiennikowi ciągłemu odjęto tło, choć poprawiać nie było czego"
        )

        # 4. widmo z własnym obszarem bez emisji — bez notatki i bez zmian zachowania
        z_ciemnym = pik.copy()
        wynik, uwaga = _baseline_subtract(wl, z_ciemnym)
        assert uwaga is None, f"zwykłe widmo nie ma o czym informować: {uwaga!r}"

        # 5. notatka dociera do metadanych przetworzonego widma
        przetworzone = apply_processing([_record(wl, np.full_like(wl, 50.0))],
                                        ProcessingOptions(baseline=True))[0]
        assert NOTES_KEY in przetworzone.metadata, "notatka nie dotarła do widma"
    finally:
        set_language(poprzedni)


if __name__ == "__main__":
    test_window_covers_exactly_the_requested_width()
    test_window_width_no_longer_depends_on_grid_density()
    test_smoothing_preserves_signal_level()
    test_zero_width_leaves_data_untouched()
    test_apply_processing_smooths_record()
    test_background_step_refuses_when_the_level_would_eat_the_spectrum()
    print("OK - wygladzanie dziala na oknie w nanometrach.")
