"""Sprawdza, czy raport PDF jest w pełni przetłumaczony na wszystkie języki.

Wykrywa dwa typowe błędy: brakujący klucz w słowniku (t() zwraca wtedy samą
nazwę klucza) oraz string zaszyty na sztywno po polsku, który nie zmienia się
przy przełączeniu języka.

Uruchomienie samodzielne:
    python tests/test_report_i18n.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spektrometryka import reporting  # noqa: E402
from spektrometryka.i18n import available_languages, get_language, set_language  # noqa: E402
from spektrometryka.models import SpectrumMetrics  # noqa: E402

import pandas as pd  # noqa: E402

# Słowa występujące wyłącznie po polsku — ich obecność w wersji EN/DE oznacza
# tekst zaszyty na sztywno
_POLISH_MARKERS = (
    "Przeanalizowano", "Średnia", "próbek", "Zgodność", "Wykryto",
    "Brak par", "Nie wykryto", "Raport", "Próbka",
)


def _sample_metrics() -> list[SpectrumMetrics]:
    return [
        SpectrumMetrics(
            file_path=f"/tmp/probka{i}.txt",
            sample_name=f"probka{i}",
            set_name="zestaw",
            min_wavelength_nm=380.0,
            max_wavelength_nm=780.0,
            peak_wavelength_nm=450.0 + i,
            peak_value=10.0,
            integrated_value=1000.0,
            fwhm_nm=25.0,
            chroma_x=0.35,
            chroma_y=0.36,
            chroma_valid=True,
            cct_K=4500.0,
            cct_valid=True,
            illuminance_lux=300.0,
            dominant_wavelength_nm=570.0,
            purity=0.2,
        )
        for i in range(3)
    ]


def _rendered_text(language: str) -> str:
    """Zbiera cały tekst generowany do raportu w danym języku."""
    previous = get_language()
    try:
        set_language(language)
        metrics = _sample_metrics()
        pairwise = pd.DataFrame([{
            "sample_left": "probka0",
            "sample_right": "probka1",
            "sam_deg": 7.5,
            "nrmse_pct": 12.0,
            "rmse": 0.5,
            "mae": 0.4,
            "corrcoef": 0.99,
            "delta_peak_nm": 1.0,
            "delta_xy": 0.01,
            "delta_cct_K": 50.0,
            "delta_illuminance_lux": 5.0,
        }])

        parts: list[str] = []
        for heading, lines in reporting._build_summary_sections(metrics, pairwise):
            parts.append(heading)
            parts.extend(lines)
        parts.extend(reporting._build_warnings(metrics))
        parts.extend(str(c) for c in reporting._photometric_table(metrics).columns)
        parts.extend(str(c) for c in reporting._pairwise_table(pairwise).columns)
        return "\n".join(parts)
    finally:
        set_language(previous)


def test_no_missing_translation_keys() -> None:
    for language in available_languages():
        text = _rendered_text(language)
        leaked = [line for line in text.splitlines() if line.startswith("rep_")]
        assert not leaked, (
            f"Brakujące klucze tłumaczeń dla '{language}': {', '.join(leaked)}"
        )


def test_non_polish_languages_are_translated() -> None:
    for language in available_languages():
        if language == "pl":
            continue
        text = _rendered_text(language)
        found = [marker for marker in _POLISH_MARKERS if marker in text]
        assert not found, (
            f"Tekst zaszyty po polsku w wersji '{language}': {', '.join(found)}"
        )


if __name__ == "__main__":
    test_no_missing_translation_keys()
    test_non_polish_languages_are_translated()
    print(f"OK - raport przetlumaczony na: {', '.join(available_languages())}")
