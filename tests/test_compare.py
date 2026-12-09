"""Porównywanie widm — etykiety, kompletność par i zgodność ścieżek obliczeń.

Uruchomienie samodzielne:
    python tests/test_compare.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spektrometryka.analysis import compute_metrics  # noqa: E402
from spektrometryka.compare import (  # noqa: E402
    build_distance_matrix,
    build_pairwise_deltas,
    build_reference_deltas,
    spectrum_labels,
)
from spektrometryka.models import SpectrumRecord  # noqa: E402


def _record(path: str, shift: float = 0.0, grid: np.ndarray | None = None) -> SpectrumRecord:
    wavelength = grid if grid is not None else np.arange(380.0, 781.0, 2.0)
    value = np.exp(-((wavelength - (550.0 + shift)) ** 2) / (2 * 40.0 ** 2))
    return SpectrumRecord(
        file_path=Path(path),
        sample_name=Path(path).stem,
        unit="mW/m^2/nm",
        metadata={},
        status={},
        wavelength_nm=wavelength,
        value=value,
    )


def _analyse(records: list[SpectrumRecord]):
    metrics = [compute_metrics(r) for r in records]
    pairwise = build_pairwise_deltas(records, metrics)
    return pairwise, build_distance_matrix(records, pairwise)


def test_same_filename_in_different_folders_keeps_every_spectrum() -> None:
    """Powtórzona nazwa pliku nie może usunąć widma z porównania.

    Pomiary bywają układane w foldery odpowiadające partiom, w których pliki
    noszą te same nazwy. Wcześniej widma trafiały do słownika kluczowanego samą
    nazwą i część z nich znikała bez śladu.
    """
    records = [
        _record("/dane/partia_A/pomiar.txt", shift=0.0),
        _record("/dane/partia_B/pomiar.txt", shift=25.0),
        _record("/dane/partia_A/inny.txt", shift=50.0),
    ]

    pairwise, matrix = _analyse(records)

    assert len(pairwise) == 3, f"Otrzymano {len(pairwise)} par zamiast 3"
    assert matrix.shape == (3, 3)
    assert len(set(matrix.index)) == 3, f"Powtórzone etykiety: {list(matrix.index)}"


def test_labels_disambiguate_only_when_needed() -> None:
    unique = [_record("/dane/a/x.txt"), _record("/dane/b/y.txt")]
    assert spectrum_labels(unique) == ["x", "y"]

    clashing = [_record("/dane/a/x.txt"), _record("/dane/b/x.txt")]
    assert spectrum_labels(clashing) == ["a/x", "b/x"]


def test_labels_stay_unique_even_when_folders_also_repeat() -> None:
    records = [
        _record("/dane/a/x.txt"),
        _record("/inne/a/x.txt"),
        _record("/trzecie/a/x.txt"),
    ]
    labels = spectrum_labels(records)
    assert len(set(labels)) == 3, f"Etykiety nie są rozróżnialne: {labels}"


def test_distance_matrix_is_symmetric_with_zero_diagonal() -> None:
    records = [_record(f"/dane/w{i}.txt", shift=i * 15.0) for i in range(4)]
    _, matrix = _analyse(records)

    values = matrix.values
    assert np.allclose(values, values.T), "Macierz nie jest symetryczna"
    assert np.allclose(np.diag(values), 0.0), "Przekątna powinna być zerowa"


def test_shared_and_mixed_grids_give_same_result() -> None:
    """Szybka ścieżka dla wspólnej siatki musi dawać to samo, co interpolacja.

    Widma z jednego przyrządu leżą na identycznej siatce, co pozwala pominąć
    interpolację. Wynik nie może się przez to zmienić.
    """
    grid = np.arange(380.0, 781.0, 2.0)
    shared = [_record(f"/dane/w{i}.txt", shift=i * 20.0, grid=grid) for i in range(3)]

    # Te same widma, ale jedno na przesuniętej siatce — wymusza interpolację
    mixed = list(shared)
    dense = np.arange(380.0, 781.0, 1.0)
    resampled = _record("/dane/w1.txt", shift=20.0, grid=dense)
    mixed[1] = resampled

    shared_pairs, _ = _analyse(shared)
    mixed_pairs, _ = _analyse(mixed)

    shared_sam = shared_pairs.set_index(["sample_left", "sample_right"])["sam_deg"]
    mixed_sam = mixed_pairs.set_index(["sample_left", "sample_right"])["sam_deg"]

    for key, value in shared_sam.items():
        assert abs(value - mixed_sam[key]) < 0.05, (
            f"Para {key}: wspólna siatka {value:.4f}°, interpolacja {mixed_sam[key]:.4f}°"
        )


def test_reference_comparison_covers_every_other_spectrum() -> None:
    """Porównanie z wzorcem daje jeden wiersz na próbkę, bez samego wzorca."""
    records = [_record(f"/dane/w{i}.txt", shift=i * 15.0) for i in range(5)]
    metrics = [compute_metrics(r) for r in records]

    result = build_reference_deltas(records, metrics, "w0")

    assert len(result) == len(records) - 1
    assert "w0" not in set(result["sample"]), "Wzorzec nie może porównywać się sam ze sobą"
    assert set(result["reference"]) == {"w0"}


def test_reference_rows_are_sorted_by_deviation() -> None:
    """Największe odchylenia mają być na początku — to one wymagają uwagi."""
    records = [_record("/dane/wzor.txt", shift=0.0)] + [
        _record(f"/dane/w{i}.txt", shift=i * 20.0) for i in range(1, 5)
    ]
    metrics = [compute_metrics(r) for r in records]

    result = build_reference_deltas(records, metrics, "wzor")
    angles = list(result["sam_deg"])

    assert angles == sorted(angles, reverse=True), f"Kolejność nie maleje: {angles}"


def test_reference_matches_corresponding_pair() -> None:
    """Odchylenie od wzorca musi zgadzać się z tą samą parą w porównaniu par."""
    records = [_record(f"/dane/w{i}.txt", shift=i * 25.0) for i in range(4)]
    metrics = [compute_metrics(r) for r in records]

    reference = build_reference_deltas(records, metrics, "w0").set_index("sample")
    pairwise = build_pairwise_deltas(records, metrics)

    for _, row in pairwise.iterrows():
        if row["sample_left"] == "w0":
            other = row["sample_right"]
        elif row["sample_right"] == "w0":
            other = row["sample_left"]
        else:
            continue
        assert abs(reference.loc[other, "sam_deg"] - row["sam_deg"]) < 1e-9


def test_unknown_reference_is_rejected() -> None:
    records = [_record("/dane/a.txt"), _record("/dane/b.txt")]
    metrics = [compute_metrics(r) for r in records]

    try:
        build_reference_deltas(records, metrics, "nie_ma_takiego")
    except ValueError as exc:
        # Komunikat idzie w języku okna — sprawdzam, że wskazuje brakujący wzorzec
        assert "nie_ma_takiego" in str(exc), str(exc)
    else:
        raise AssertionError("Oczekiwano błędu dla nieistniejącego wzorca")


def test_single_spectrum_yields_no_pairs() -> None:
    pairwise, matrix = _analyse([_record("/dane/jedno.txt")])
    assert pairwise.empty
    assert matrix.shape == (1, 1)


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - porownywanie widm zachowuje komplet probek.")
