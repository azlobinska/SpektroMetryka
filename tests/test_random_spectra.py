"""Widma losowe i patologiczne — czy program ich nie przewraca i nie kłamie.

Dotychczasowe testy sprawdzają przypadki, które ktoś wymyślił. Ten robi coś
innego: generuje setki widm losowych oraz zestaw przypadków skrajnych (same
zera, same wartości ujemne, pojedynczy szpic, dwa punkty, wartości rzędu 10¹²)
i pilnuje niezmienników, które muszą zachodzić **zawsze**, niezależnie od tego,
co dostanie na wejściu:

  * żadne wejście nie może wywrócić obliczeń zrzutem stosu,
  * każda zwrócona liczba jest skończona albo świadomie pusta,
  * wielkości mające swój zakres w nim pozostają (czystość 0–1, SAM 0–90°,
    udział wartości ujemnych 0–1, współrzędne chromatyczności w trójkącie),
  * wiarygodna temperatura barwowa mieści się w zakresie, który sama deklaruje,
  * przetwarzanie nie gubi ani nie dokłada punktów.

Ziarno generatora jest stałe, więc niepowodzenie da się odtworzyć.

Uruchomienie samodzielne:
    python tests/test_random_spectra.py
"""
from __future__ import annotations

import math
import sys
from dataclasses import fields
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka.analysis import CCT_MAX_K, CCT_MIN_K, compute_metrics  # noqa: E402
from spektrometryka.compare import build_pairwise_deltas  # noqa: E402
from spektrometryka.models import SpectrumRecord  # noqa: E402
from spektrometryka.processing import ProcessingOptions, apply_processing  # noqa: E402

ZIARNO = 20261017


def _record(wavelength_nm: np.ndarray, value: np.ndarray, nazwa: str = "losowe") -> SpectrumRecord:
    return SpectrumRecord(
        file_path=Path(f"/t/{nazwa}.txt"), sample_name=nazwa, unit="mW/m^2/nm",
        metadata={}, status={}, wavelength_nm=wavelength_nm, value=value,
    )


def _losowe_widma(ile: int) -> list[SpectrumRecord]:
    """Widma o losowym zakresie, gęstości, liczbie pików, poziomie i szumie."""
    los = np.random.default_rng(ZIARNO)
    widma = []
    for numer in range(ile):
        poczatek = float(los.uniform(330.0, 480.0))
        koniec = float(los.uniform(600.0, 900.0))
        krok = float(los.uniform(0.5, 6.0))
        siatka = np.arange(poczatek, koniec, krok)
        if siatka.size < 3:
            continue
        wartosci = np.zeros_like(siatka)
        for _ in range(int(los.integers(1, 5))):
            srodek = float(los.uniform(poczatek, koniec))
            szerokosc = float(los.uniform(2.0, 90.0))
            wysokosc = float(los.uniform(0.001, 1e4))
            wartosci += wysokosc * np.exp(-((siatka - srodek) ** 2) / (2 * szerokosc ** 2))
        # Szum, przesunięcie zera i okazjonalne wartości ujemne — jak w pomiarze
        wartosci += los.normal(0.0, max(wartosci.max() * 0.02, 1e-6), siatka.size)
        wartosci -= float(los.uniform(0.0, wartosci.max() * 0.1))
        widma.append(_record(siatka, wartosci, f"losowe-{numer}"))
    return widma


def _przypadki_skrajne() -> list[SpectrumRecord]:
    siatka = np.arange(380.0, 781.0, 2.0)
    krotka = np.array([500.0, 501.0, 502.0])
    return [
        _record(siatka, np.zeros_like(siatka), "same zera"),
        _record(siatka, np.full_like(siatka, -3.0), "same ujemne"),
        _record(siatka, np.full_like(siatka, 7.0), "stała wartość"),
        _record(siatka, np.where(siatka == 500.0, 1.0, 0.0), "pojedynczy szpic"),
        _record(siatka, np.full_like(siatka, 1e12), "wartości ogromne"),
        _record(siatka, np.full_like(siatka, 1e-12), "wartości znikome"),
        _record(krotka, np.array([0.0, 1.0, 0.0]), "trzy punkty"),
        _record(siatka, np.linspace(-5.0, 5.0, siatka.size), "przechodzi przez zero"),
        _record(np.arange(200.0, 361.0, 2.0), np.ones(81), "poza zakresem widzialnym"),
        _record(np.arange(781.0, 1101.0, 2.0), np.ones(160), "podczerwień"),
    ]


def _sprawdz_metryki(metrics, opis: str) -> None:
    def skonczona(wartosc) -> bool:
        return wartosc is None or (isinstance(wartosc, bool)) or math.isfinite(float(wartosc))

    # SpectrumMetrics ma `slots`, więc pola czytam przez `fields`, nie `vars`
    for pole in fields(metrics):
        wartosc = getattr(metrics, pole.name)
        if isinstance(wartosc, (str, dict, type(None), bool)):
            continue
        assert skonczona(wartosc), f"{opis}: {pole.name} = {wartosc}"

    if metrics.purity is not None:
        assert -0.001 <= metrics.purity <= 1.001, f"{opis}: czystość {metrics.purity}"
    if metrics.negative_share is not None:
        assert 0.0 <= metrics.negative_share <= 1.0, f"{opis}: udział ujemnych {metrics.negative_share}"
    if metrics.chroma_valid:
        assert metrics.chroma_x is not None and metrics.chroma_y is not None
        assert -0.001 <= metrics.chroma_x <= 1.001 and -0.001 <= metrics.chroma_y <= 1.001, (
            f"{opis}: chromatyczność ({metrics.chroma_x}, {metrics.chroma_y})"
        )
        assert metrics.chroma_x + metrics.chroma_y <= 1.001, (
            f"{opis}: x + y = {metrics.chroma_x + metrics.chroma_y} poza trójkątem"
        )
    if metrics.cct_valid:
        assert metrics.cct_K is not None and CCT_MIN_K <= metrics.cct_K <= CCT_MAX_K, (
            f"{opis}: CCT {metrics.cct_K} uznana za wiarygodną poza zakresem"
        )
        assert metrics.duv is not None and abs(metrics.duv) <= 0.006 + 1e-9, (
            f"{opis}: CCT wiarygodna mimo Duv {metrics.duv}"
        )
    if metrics.fwhm_nm is not None:
        assert metrics.fwhm_nm > 0.0, f"{opis}: FWHM {metrics.fwhm_nm}"
    # Widmo bez wartości ujemnych nie może dać ujemnego natężenia oświetlenia
    if (metrics.illuminance_lux is not None and metrics.min_value is not None
            and metrics.min_value >= 0.0):
        assert metrics.illuminance_lux >= -1e-6, (
            f"{opis}: natężenie {metrics.illuminance_lux} przy najmniejszej wartości "
            f"widma {metrics.min_value}"
        )


def test_random_spectra_never_break_the_metrics() -> None:
    widma = _losowe_widma(200)
    assert len(widma) > 150, f"wygenerowano tylko {len(widma)} widm"
    for rekord in widma:
        metryki = compute_metrics(rekord)
        _sprawdz_metryki(metryki, rekord.sample_name)


def test_extreme_spectra_are_handled_without_crashing() -> None:
    for rekord in _przypadki_skrajne():
        metryki = compute_metrics(rekord)
        _sprawdz_metryki(metryki, rekord.sample_name)


def test_processing_survives_anything_and_keeps_the_grid() -> None:
    """Każde połączenie kroków przetwarzania, na widmach losowych i skrajnych."""
    warianty = [
        ProcessingOptions(baseline=True),
        ProcessingOptions(smooth=True, smooth_window_nm=15.0),
        ProcessingOptions(normalize="max"),
        ProcessingOptions(normalize="area"),
        ProcessingOptions(baseline=True, smooth=True, normalize="area", smooth_window_nm=4.0),
    ]
    wszystkie = _losowe_widma(40) + _przypadki_skrajne()
    for rekord in wszystkie:
        for opcje in warianty:
            przetworzone = apply_processing([rekord], opcje)[0]
            assert przetworzone.value.size == rekord.value.size, (
                f"{rekord.sample_name}: przetwarzanie zmieniło liczbę punktów"
            )
            assert np.all(np.isfinite(przetworzone.value)), (
                f"{rekord.sample_name}: przetwarzanie dało wartości nieskończone"
            )
            _sprawdz_metryki(compute_metrics(przetworzone), rekord.sample_name)


def test_comparison_measures_stay_in_their_ranges() -> None:
    """SAM w 0–90°, korelacja w −1–1, błędy nieujemne — dla losowych par."""
    widma = _losowe_widma(24)
    metryki = [compute_metrics(r) for r in widma]
    pary = build_pairwise_deltas(widma, metryki)
    assert len(pary) == len(widma) * (len(widma) - 1) // 2

    for _, wiersz in pary.iterrows():
        opis = f"{wiersz['sample_left']} vs {wiersz['sample_right']}"
        sam = float(wiersz["sam_deg"])
        assert math.isnan(sam) or -1e-9 <= sam <= 90.0 + 1e-9, f"{opis}: SAM {sam}"
        korelacja = float(wiersz["corrcoef"])
        assert math.isnan(korelacja) or -1.000001 <= korelacja <= 1.000001, (
            f"{opis}: korelacja {korelacja}"
        )
        for miara in ("rmse", "mae", "nrmse_pct"):
            wartosc = float(wiersz[miara])
            assert math.isnan(wartosc) or wartosc >= -1e-9, f"{opis}: {miara} = {wartosc}"
        for roznica in ("delta_peak_nm", "delta_xy", "delta_uv", "delta_cct_K",
                        "delta_illuminance_lux"):
            wartosc = float(wiersz[roznica])
            assert math.isnan(wartosc) or wartosc >= -1e-9, f"{opis}: {roznica} = {wartosc}"


def test_identical_random_spectra_compare_as_identical() -> None:
    """Każde losowe widmo porównane samo ze sobą: SAM 0°, błędy 0, korelacja 1."""
    policzone_sam = 0
    widma = _losowe_widma(30)
    for rekord in widma:
        kopia = _record(rekord.wavelength_nm.copy(), rekord.value.copy(),
                        rekord.sample_name + "-kopia")
        pary = build_pairwise_deltas([rekord, kopia],
                                     [compute_metrics(rekord), compute_metrics(kopia)])
        wiersz = pary.iloc[0]

        # Dla widma losowego część parametrów bywa niepoliczalna (na przykład
        # temperatura barwowa dla barwy spoza zakresu) i wtedy różnica jest
        # pusta. Policzona różnica musi być jednak zerowa co do bitu.
        for miara in ("sam_deg", "rmse", "mae", "nrmse_pct", "delta_cct_K",
                      "delta_uv", "delta_xy", "delta_peak_nm", "delta_illuminance_lux"):
            wartosc = float(wiersz[miara])
            assert math.isnan(wartosc) or abs(wartosc) < 1e-9, (
                f"{rekord.sample_name}: {miara} = {wartosc} dla widma z samym sobą"
            )
        korelacja = float(wiersz["corrcoef"])
        assert math.isnan(korelacja) or abs(korelacja - 1.0) < 1e-9
        if not math.isnan(float(wiersz["sam_deg"])):
            policzone_sam += 1

    # Kontrola samej próby: gdyby miary wychodziły puste, powyższe przeszłoby
    # bez sprawdzenia czegokolwiek
    assert policzone_sam > 0.9 * len(widma), (
        f"SAM policzył się tylko dla {policzone_sam} z {len(widma)} widm"
    )


if __name__ == "__main__":
    for nazwa, funkcja in sorted(globals().items()):
        if nazwa.startswith("test_") and callable(funkcja):
            funkcja()
    print("OK - widma losowe i skrajne nie lamia obliczen.")
