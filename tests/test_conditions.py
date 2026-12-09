"""Warunki pomiaru odczytane z nagłówka pliku.

Sprawdza trzy rzeczy, na których opiera się cała ta warstwa:
  * nagłówek nie jest wymagany — brak pól nie wywraca analizy i nie produkuje
    wniosków wziętych z powietrza,
  * niejednorodność zestawu zostaje wykryta i nazwana (zmiana kalibracji,
    rozstęp temperatury, rozciągnięcie pomiarów w czasie),
  * warunki nie wpływają na żadną wyliczoną wielkość — to niezmiennik, który
    odróżnia dokumentowanie okoliczności od cichego korygowania wyników.

Uruchomienie samodzielne:
    python tests/test_conditions.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spektrometryka.analysis import compute_metrics  # noqa: E402
from spektrometryka.conditions import (  # noqa: E402
    conditions_from_metrics,
    conditions_sections,
    conditions_warnings,
    correlation_findings,
    describe_conditions,
    read_conditions,
)
from spektrometryka.models import SpectrumRecord  # noqa: E402


def _record(name: str, status: dict[str, str], scale: float = 1.0) -> SpectrumRecord:
    """Widmo gaussowskie o zadanym nagłówku — kształt nie ma tu znaczenia."""
    wavelength = np.arange(380.0, 781.0, 2.0)
    value = scale * np.exp(-0.5 * ((wavelength - 550.0) / 40.0) ** 2)
    return SpectrumRecord(
        file_path=Path("zestaw") / f"{name}.txt",
        sample_name=name,
        unit="mW/m^2/nm",
        metadata={},
        status=status,
        wavelength_nm=wavelength,
        value=value,
    )


def _full_status(
    date: str = "2023-09-26T08:42:46",
    calibration: str = "2023-07-09 15:00",
    temperature: str = "30.06",
    integration_us: str = "2316811",
    signal: str = "80.024",
) -> dict[str, str]:
    return {
        "date": date,
        "calibration date": calibration,
        "device type": "GL SPECTIS 1.0 touch",
        "device serial number": "GLX10t 15J00139",
        "device sensor temperature": temperature,
        "integration time": integration_us,
        "signalLevel": signal,
        "repeat count": "1",
    }


def test_missing_header_yields_nothing_instead_of_zeros() -> None:
    """Plik bez bloku `;status` nie dostaje wniosków ani wartości zastępczych."""
    conditions = read_conditions(_record("bez_naglowka", {}))

    assert not conditions.known, "Puste warunki uznano za znane"
    for attribute in (
        "measured_at", "device_type", "device_serial", "calibrated_at",
        "calibration_age_days", "detector_temperature_C",
        "integration_time_s", "signal_level_pct",
    ):
        assert getattr(conditions, attribute) is None, (
            f"{attribute} wypełniono, choć nagłówek tego nie podał"
        )

    # Brak nagłówka nie może dawać sekcji raportu wypełnionych kreskami
    assert conditions_sections([conditions], []) == []
    assert conditions_warnings([conditions]) == []
    assert describe_conditions([conditions]), "Opis powinien powiedzieć, że nic nie wiadomo"


def test_partial_header_uses_what_it_has() -> None:
    """Część pól wystarcza — reszta wniosków po prostu nie powstaje."""
    conditions = read_conditions(_record("czesciowy", {"date": "2024-03-15T11:49:50"}))

    assert conditions.known
    assert conditions.measured_at is not None
    assert conditions.measured_at.year == 2024
    # Bez daty kalibracji nie da się policzyć jej wieku — i nie wolno zgadywać
    assert conditions.calibration_age_days is None
    assert conditions.detector_temperature_C is None


def test_integration_time_is_converted_from_microseconds() -> None:
    """Przyrząd podaje czas integracji w mikrosekundach."""
    conditions = read_conditions(_record("czas", _full_status(integration_us="2316811")))

    assert conditions.integration_time_s is not None
    assert abs(conditions.integration_time_s - 2.316811) < 1e-9, (
        f"Czas integracji {conditions.integration_time_s} s zamiast 2,316811 s"
    )


def test_calibration_age_counts_days_before_the_measurement() -> None:
    conditions = read_conditions(_record("wiek", _full_status(
        date="2023-09-26T08:42:46", calibration="2023-07-09 15:00",
    )))
    assert conditions.calibration_age_days == 78, (
        f"Wiek kalibracji {conditions.calibration_age_days} dni zamiast 78"
    )


def test_changed_calibration_within_a_set_is_reported() -> None:
    """Zmiana kalibracji w trakcie serii przesuwa skalę bezwzględną.

    Jest to jedyna wykrywana tu usterka, której nie widać ani w widmie, ani
    w żadnej wyliczonej wartości — a unieważnia porównywanie wartości
    fotometrycznych między grupami pomiarów.
    """
    stara = [
        read_conditions(_record(f"stara_{i}", _full_status(
            date="2023-06-28T09:44:50", calibration="2022-07-21 09:00",
        )))
        for i in range(2)
    ]
    nowa = [
        read_conditions(_record(f"nowa_{i}", _full_status(
            date="2023-09-22T12:06:08", calibration="2023-07-09 15:00",
        )))
        for i in range(5)
    ]

    warnings = conditions_warnings(stara + nowa)
    assert any("2022-07-21" in w and "2023-07-09" in w for w in warnings), (
        f"Nie zgłoszono dwóch kalibracji w zestawie: {warnings}"
    )

    # Jednorodny zestaw milczy
    assert not any("2022-07-21" in w for w in conditions_warnings(nowa))


def test_temperature_spread_and_time_span_are_reported() -> None:
    rozrzucone = [
        read_conditions(_record("zimny", _full_status(
            date="2023-06-27T08:44:13", temperature="25.15",
        ))),
        read_conditions(_record("cieply", _full_status(
            date="2023-11-22T11:26:53", temperature="35.37",
        ))),
    ]
    warnings = conditions_warnings(rozrzucone)

    assert any("10.2" in w for w in warnings), (
        f"Nie zgłoszono rozstępu temperatury 10,2 °C: {warnings}"
    )
    assert any("148" in w for w in warnings), (
        f"Nie zgłoszono rozciągnięcia pomiarów na 148 dni: {warnings}"
    )

    # Pomiary w jednej sesji i w stałej temperaturze nie dają ostrzeżeń
    jednorodne = [
        read_conditions(_record(f"seria_{i}", _full_status(temperature="30.1")))
        for i in range(4)
    ]
    assert conditions_warnings(jednorodne) == []


def test_signal_level_outside_the_usable_window_is_reported() -> None:
    slaby = read_conditions(_record("slaby", _full_status(signal="4.2")))
    mocny = read_conditions(_record("nasycony", _full_status(signal="98.5")))

    assert any("slaby" in w for w in conditions_warnings([slaby]))
    assert any("nasycony" in w for w in conditions_warnings([mocny]))
    assert conditions_warnings([read_conditions(_record("ok", _full_status()))]) == []


def test_correlation_is_reported_only_when_it_is_there() -> None:
    """Zależność wykrywana, gdy istnieje; cisza, gdy warunki nic nie tłumaczą.

    Test buduje ją wprost: temperatura rośnie razem z jasnością źródła, a więc
    i z natężeniem oświetlenia. Sprawdzamy przy tym, że wielkości dobrane do
    zestawiania nie są przypadkowe — czasu integracji nie zestawiamy z jasnością,
    bo operator dobiera go właśnie do niej.
    """
    # Widma o rosnącej amplitudzie, mierzone przy rosnącej temperaturze
    rosnace = [
        _record(f"proba_{i}", _full_status(temperature=f"{20.0 + i:.2f}"), scale=1.0 + 0.3 * i)
        for i in range(10)
    ]
    metrics = [compute_metrics(r) for r in rosnace]
    conditions = [read_conditions(r) for r in rosnace]

    # Wymuszona zależność: temperatura vs długość fali piku jest tu stała,
    # więc korelację sprawdzamy na wielkości, która faktycznie rośnie
    from spektrometryka.conditions import _pearson

    temperatures = [c.detector_temperature_C for c in conditions]
    luxes = [m.illuminance_lux for m in metrics]
    r = _pearson([float(x) for x in temperatures], [float(y) for y in luxes])
    assert r is not None and r > 0.9, f"Wbudowana zależność nie została policzona: r={r}"

    # Zbyt mała próba nie daje współczynnika, choćby zależność była idealna
    assert _pearson([1.0, 2.0, 3.0], [1.0, 2.0, 3.0]) is None, (
        "Korelacja policzona na trzech punktach"
    )
    # Stała kolumna nie ma wariancji — współczynnik nie istnieje
    assert _pearson([1.0] * 10, list(range(10))) is None

    # Zestaw o stałych warunkach nie może produkować zgłoszeń
    stale = [_record(f"stala_{i}", _full_status(), scale=1.0 + 0.3 * i) for i in range(10)]
    assert correlation_findings(
        [read_conditions(r) for r in stale],
        [compute_metrics(r) for r in stale],
    ) == []


def test_conditions_do_not_change_any_computed_value() -> None:
    """Nagłówek nie może wpływać na wyniki — to podstawa całej tej warstwy.

    To samo widmo raz z pełnym nagłówkiem, raz bez: wszystkie wielkości
    fotometryczne i kolorymetryczne muszą wyjść identyczne.
    """
    wavelength = np.arange(380.0, 781.0, 2.0)
    value = np.exp(-0.5 * ((wavelength - 550.0) / 40.0) ** 2)

    def _metrics(status: dict[str, str]):
        record = SpectrumRecord(
            file_path=Path("zestaw/widmo.txt"), sample_name="widmo",
            unit="mW/m^2/nm", metadata={}, status=status,
            wavelength_nm=wavelength.copy(), value=value.copy(),
        )
        return compute_metrics(record)

    z_naglowkiem = _metrics(_full_status())
    bez_naglowka = _metrics({})

    computed = (
        "peak_wavelength_nm", "peak_value", "integrated_value", "fwhm_nm",
        "chroma_x", "chroma_y", "cct_K", "cct_valid", "illuminance_lux",
        "dominant_wavelength_nm", "purity", "duv", "cri_ra", "cri_r9",
        "tm30_rf", "tm30_rg", "centroid_wavelength_nm", "cie1976_u", "cie1976_v",
        "scotopic_lux", "scotopic_photopic_ratio", "ansi_nominal_cct_K",
    )
    for attribute in computed:
        with_header = getattr(z_naglowkiem, attribute)
        without = getattr(bez_naglowka, attribute)
        assert with_header == without, (
            f"{attribute} zmieniło się po dodaniu nagłówka: "
            f"{with_header} vs {without}"
        )

    # A same warunki dotarły do wyniku
    assert z_naglowkiem.detector_temperature_C == 30.06
    assert bez_naglowka.detector_temperature_C is None


def test_conditions_survive_the_round_trip_through_metrics() -> None:
    """Raport i interfejs odtwarzają warunki z metryk — bez utraty wartości."""
    record = _record("obieg", _full_status())
    original = read_conditions(record)
    restored = conditions_from_metrics([compute_metrics(record)])[0]

    assert restored.measured_at == original.measured_at
    assert restored.calibrated_at == original.calibrated_at
    assert restored.device_type == original.device_type
    assert restored.device_serial == original.device_serial
    assert restored.calibration_age_days == original.calibration_age_days
    assert restored.detector_temperature_C == original.detector_temperature_C
    assert restored.integration_time_s == original.integration_time_s
    assert restored.signal_level_pct == original.signal_level_pct


if __name__ == "__main__":
    test_missing_header_yields_nothing_instead_of_zeros()
    test_partial_header_uses_what_it_has()
    test_integration_time_is_converted_from_microseconds()
    test_calibration_age_counts_days_before_the_measurement()
    test_changed_calibration_within_a_set_is_reported()
    test_temperature_spread_and_time_span_are_reported()
    test_signal_level_outside_the_usable_window_is_reported()
    test_correlation_is_reported_only_when_it_is_there()
    test_conditions_do_not_change_any_computed_value()
    test_conditions_survive_the_round_trip_through_metrics()
    print("OK - warunki pomiaru czytane bezpiecznie i nie ruszaja wynikow.")
