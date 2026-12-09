"""Zepsute i skrajne wartości na wejściu: nic nie może zniknąć ani wywrócić się po cichu.

Przypadki znalezione celowym podawaniem złych danych:
  * wiersz z długością fali i nieczytelną wartością („N/A") znikał bez notatki,
  * liczby z separatorem tysięcy („1,234.56") odpadały po cichu — widmo
    traciło najwyższe wartości, a pik przesuwał się o kilka nanometrów,
  * krok wspólnej siatki NaN kończył się komunikatem numpy, a krok
    0,0000001 nm budował setki milionów punktów,
  * okno wygładzania NaN zamieniało widmo w same NaN,
  * uszkodzone dane widma w sesji lub archiwum przechodziły i wywracały
    program dopiero przy liczeniu,
  * korelacja z widmem stałym sypała ostrzeżeniami numpy.

Uruchomienie samodzielne:
    python tests/test_bad_input_values.py
"""
from __future__ import annotations

import sys
import tempfile
import time
import warnings
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spektrometryka.analysis import compute_metrics  # noqa: E402
from spektrometryka.compare import build_pairwise_deltas  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402
from spektrometryka.models import SpectrumRecord  # noqa: E402
from spektrometryka.parser import NOTES_KEY, parse_spectrosoft_txt  # noqa: E402
from spektrometryka.processing import ProcessingOptions, apply_processing  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)
VALUES = 900.0 * np.exp(-((GRID - 452.0) ** 2) / (2 * 12.0 ** 2)) + 400.0


def _plik(folder: Path, nazwa: str, tresc: str) -> Path:
    sciezka = folder / nazwa
    sciezka.write_text(tresc, encoding="utf-8")
    return sciezka


def _tabela(values=VALUES, fmt="{:.4f}") -> list[str]:
    return [f"{w:.1f}\t{fmt.format(v)}" for w, v in zip(GRID, values)]


def test_unreadable_value_is_reported() -> None:
    set_language("pl")
    with tempfile.TemporaryDirectory() as tmp:
        wiersze = _tabela()
        wiersze[60] = f"{GRID[60]:.1f}\tN/A"
        wiersze.insert(0, "Wavelength\tValue")
        rekord = parse_spectrosoft_txt(_plik(Path(tmp), "brak.txt", "\n".join(wiersze)))
    assert rekord.value.size == GRID.size - 1
    notatka = rekord.metadata.get(NOTES_KEY, "")
    assert t("note_unreadable_rows", n=1) in notatka, notatka
    # Nagłówek kolumn to nie dane — nie może być liczony jako zgubiony wiersz
    assert "2 wiersze" not in notatka


def test_thousands_separators_are_read() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        angielski = parse_spectrosoft_txt(_plik(folder, "en.txt", "\n".join(_tabela(fmt="{:,.2f}"))))
        polski = parse_spectrosoft_txt(_plik(
            folder, "pl.txt",
            "\n".join(f"{w:.1f}".replace(".", ",") + ";" + f"{v:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")
                      for w, v in zip(GRID, VALUES))))
    for rekord in (angielski, polski):
        assert rekord.value.size == GRID.size, rekord.value.size
        assert np.allclose(rekord.value, np.round(VALUES, 2)), rekord.file_path.name
        assert NOTES_KEY not in rekord.metadata, rekord.metadata.get(NOTES_KEY)


def _rekord() -> SpectrumRecord:
    return SpectrumRecord(Path("a.txt"), "a", "mW/m2/nm", {}, {}, GRID.copy(), VALUES.copy())


def test_bad_grid_settings_give_a_readable_message() -> None:
    set_language("pl")
    for opcje in (ProcessingOptions(unify_grid=True, grid_step=float("nan")),
                  ProcessingOptions(unify_grid=True, grid_step=float("inf")),
                  ProcessingOptions(unify_grid=True, grid_start=float("nan"))):
        try:
            apply_processing([_rekord()], opcje)
        except ValueError as exc:
            assert "NaN to integer" not in str(exc), str(exc)
        else:
            raise AssertionError(f"przeszło bez błędu: {opcje}")

    start = time.perf_counter()
    try:
        apply_processing([_rekord()], ProcessingOptions(unify_grid=True, grid_step=1e-7))
    except ValueError as exc:
        assert "za mały" in str(exc), str(exc)
    else:
        raise AssertionError("krok 1e-7 nm zbudował siatkę zamiast odmówić")
    assert time.perf_counter() - start < 1.0, "odmowa przyszła dopiero po zbudowaniu siatki"

    # Nieskończone granice znaczą „cały zmierzony zakres" i mają działać
    wynik = apply_processing([_rekord()], ProcessingOptions(
        unify_grid=True, grid_start=float("-inf"), grid_end=float("inf"), grid_step=2.0))
    assert wynik[0].wavelength_nm[0] == GRID[0] and wynik[0].wavelength_nm[-1] == GRID[-1]


def test_nan_smoothing_width_leaves_the_spectrum_intact() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        wynik = apply_processing([_rekord()], ProcessingOptions(operation="smooth", smooth_window_nm=float("nan")))
    assert np.array_equal(wynik[0].value, VALUES)


def test_damaged_stored_spectrum_is_rejected_up_front() -> None:
    dobre = _rekord().to_dict()
    assert np.array_equal(SpectrumRecord.from_dict(dobre).value, VALUES)
    for opis, zmiana in (
        ("pusty", {"wavelength_nm": [], "value": []}),
        ("różne długości", {"value": list(VALUES[:-1])}),
        ("NaN", {"value": [float("nan")] * GRID.size}),
        ("malejące", {"wavelength_nm": list(GRID[::-1])}),
        ("dwa punkty", {"wavelength_nm": [500.0, 510.0], "value": [1.0, 2.0]}),
    ):
        try:
            SpectrumRecord.from_dict({**dobre, **zmiana})
        except ValueError:
            continue
        raise AssertionError(f"przyjęto uszkodzone dane widma: {opis}")


def test_constant_spectrum_correlation_is_quiet() -> None:
    zera = SpectrumRecord(Path("zera.txt"), "zera", "mW/m2/nm", {}, {}, GRID.copy(), np.zeros_like(GRID))
    rekordy = [_rekord(), zera]
    metryki = [compute_metrics(r) for r in rekordy]
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        pary = build_pairwise_deltas(rekordy, metryki)
    assert np.isnan(pary["corrcoef"].iloc[0])


def test_extra_columns_note_agrees_with_the_number() -> None:
    set_language("pl")
    assert t("note_extra_columns", n=3).startswith("plik zawiera 3 kolumny liczbowe")
    assert t("note_extra_columns", n=5).startswith("plik zawiera 5 kolumn liczbowych")


if __name__ == "__main__":
    test_unreadable_value_is_reported()
    test_thousands_separators_are_read()
    test_bad_grid_settings_give_a_readable_message()
    test_nan_smoothing_width_leaves_the_spectrum_intact()
    test_damaged_stored_spectrum_is_rejected_up_front()
    test_constant_spectrum_correlation_is_quiet()
    test_extra_columns_note_agrees_with_the_number()
    print("OK - zle dane na wejsciu nie znikaja i nie wywracaja sie po cichu.")
