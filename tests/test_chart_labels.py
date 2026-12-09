"""Czytelność podpisów na wykresach i wykrywanie przesunięcia zera detektora.

Punkty chromatyczności diod tego samego typu przy różnych prądach leżą niemal
w jednym miejscu, a piki luminoforu wypadają przy tej samej długości fali.
Podpisy zlewały się przez to w nieczytelną plamę.

Uruchomienie samodzielne:
    python tests/test_chart_labels.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.text import Text  # noqa: E402

from spektrometryka.analysis import compute_metrics  # noqa: E402
from spektrometryka.models import SpectrumRecord  # noqa: E402
from spektrometryka.reporting import _build_warnings  # noqa: E402
from spektrometryka.plotting import annotate_without_overlap  # noqa: E402
from spektrometryka.visualization import (  # noqa: E402
    _annotate_peaks_without_overlap,
    _label_point_clusters,
)

GRID = np.arange(380.0, 781.0, 1.0)

# Najmniejszy odstęp między prostokątami podpisów, przy którym da się je
# jeszcze rozróżnić wzrokiem
_MIN_GAP_PX = 2.0


def _label_boxes(fig, ax) -> list:
    """Prostokąty samych napisów.

    Adnotacja wlicza do swojego obrysu linię odnośnika, która z założenia sięga
    punktu zaczepienia — mierząc ją, wykrywałoby się przecięcia odnośników
    zamiast nieczytelnych podpisów.
    """
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    return [Text.get_window_extent(child, renderer) for child in ax.texts]


def _overlapping_pairs(boxes: list) -> list[tuple[int, int]]:
    clashes: list[tuple[int, int]] = []
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            a, b = boxes[i], boxes[j]
            horizontal = min(a.x1, b.x1) - max(a.x0, b.x0)
            vertical = min(a.y1, b.y1) - max(a.y0, b.y0)
            if horizontal > _MIN_GAP_PX and vertical > _MIN_GAP_PX:
                clashes.append((i, j))
    return clashes


def test_coincident_chromaticity_points_share_one_label() -> None:
    """Punkty leżące na sobie dostają wspólny podpis, nie osobne."""
    fig, ax = plt.subplots(figsize=(10, 9))
    ax.set_xlim(0.0, 0.85)
    ax.set_ylim(0.0, 0.9)

    # Trzy próbki w jednym miejscu, dwie w innym, jedna osobno
    points = [
        (0.3477, 0.3436), (0.3480, 0.3440), (0.3475, 0.3435),
        (0.3892, 0.3763), (0.3895, 0.3765),
        (0.4639, 0.4186),
    ]
    _label_point_clusters(ax, points)

    texts = sorted(child.get_text() for child in ax.texts)
    assert texts == ["1, 2, 3", "4, 5", "6"], f"Otrzymano podpisy: {texts}"

    clashes = _overlapping_pairs(_label_boxes(fig, ax))
    assert not clashes, f"Podpisy skupisk nachodzą na siebie: {clashes}"
    plt.close(fig)


def test_peak_labels_do_not_overlap() -> None:
    """Piki o tej samej długości fali dostają rozsunięte podpisy.

    Białe diody mają maksimum luminoforu przy 634 nm niezależnie od prądu,
    więc wszystkie podpisy lądowały jeden na drugim.
    """
    fig, ax = plt.subplots(figsize=(12, 7))
    ax.set_xlim(380.0, 780.0)
    ax.set_ylim(-6.0, 30.0)

    # Wysokości zbliżone celowo — sam odstęp pionowy ich nie rozdziela
    peaks = [
        (634.0, 27.3, "#1f77b4"),
        (634.0, 20.4, "#ff7f0e"),
        (632.0, 14.2, "#2ca02c"),
        (634.0, 13.2, "#d62728"),
        (632.0, 12.9, "#9467bd"),
        (634.0, 9.7, "#8c564b"),
        (454.0, 19.4, "#e377c2"),
    ]
    _annotate_peaks_without_overlap(ax, peaks)

    assert len(ax.texts) == len(peaks), "Nie każdy pik został podpisany"

    clashes = _overlapping_pairs(_label_boxes(fig, ax))
    assert not clashes, f"Podpisy pików nachodzą na siebie: {clashes}"
    plt.close(fig)


def _record(values: np.ndarray, name: str) -> SpectrumRecord:
    return SpectrumRecord(
        file_path=Path(f"{name}.txt"),
        sample_name=name,
        unit="mW/m²/nm",
        metadata={},
        status={},
        wavelength_nm=GRID,
        value=values,
    )


def test_detector_zero_offset_is_reported() -> None:
    """Ujemna irradiancja musi trafić do ostrzeżeń raportu.

    Jest fizycznie niemożliwa i zaniża całkowanie, więc przekłada się na
    natężenie oświetlenia i długość fali centroidu.
    """
    peak = 10.0 * np.exp(-((GRID - 550.0) ** 2) / (2 * 30.0 ** 2))

    clean = compute_metrics(_record(peak, "czyste"))
    assert clean.negative_share == 0.0
    assert not any("ujemn" in w.lower() for w in _build_warnings([clean])), (
        "Widmo bez wartości ujemnych nie powinno wywoływać ostrzeżenia"
    )

    shifted = compute_metrics(_record(peak - 0.5, "przesuniete"))
    assert shifted.min_value is not None and shifted.min_value < 0.0
    assert shifted.negative_share is not None and shifted.negative_share > 0.5
    assert any("ujemn" in w.lower() for w in _build_warnings([shifted])), (
        "Przesunięcie zera detektora nie zostało zgłoszone"
    )


def test_negative_share_and_its_effect_on_the_integral_are_separate_facts() -> None:
    """Liczba ujemnych punktów nie mówi, o ile przesunięcie zera zniekształca wynik.

    Odczyty ujemne leżą poza pasmem emisji, więc widmo może mieć ich bardzo dużo
    przy znikomym wpływie na całkę — i odwrotnie. Raport podaje obie wielkości,
    bo dopiero razem pozwalają ocenić, czy pomiar wymaga poprawki.
    """
    narrow = 10.0 * np.exp(-((GRID - 550.0) ** 2) / (2 * 8.0 ** 2))

    # Oba widma schodzą poniżej zera niemal na całej długości — różni je wyłącznie
    # głębokość przesunięcia, czterdziestokrotna
    faint = compute_metrics(_record(narrow - 0.005, "ledwie"))
    heavy = compute_metrics(_record(narrow - 0.2, "mocno"))

    assert faint.negative_share > 0.8, (
        f"Oba widma mają być w większości ujemne, a jest {faint.negative_share:.1%}"
    )
    assert heavy.negative_share > 0.8, (
        f"Oba widma mają być w większości ujemne, a jest {heavy.negative_share:.1%}"
    )

    # Udziały ujemnych punktów prawie się nie różnią, a skutki owszem
    assert abs(faint.negative_share - heavy.negative_share) < 0.1
    assert faint.negative_area_ratio < 0.05, (
        f"Znikome przesunięcie zaniża całkę o {faint.negative_area_ratio:.1%}, "
        "a miało wyjść poniżej 5%"
    )
    assert heavy.negative_area_ratio > 0.5, (
        f"Duże przesunięcie zaniża całkę o {heavy.negative_area_ratio:.1%}, "
        "a miało wyjść powyżej 50%"
    )

    # Widmo bez części ujemnej nie traci nic
    assert compute_metrics(_record(narrow, "czyste")).negative_area_ratio == 0.0

    # Skala skutku musi trafić do treści ostrzeżenia, nie tylko do tabeli metryk
    warning = next(w for w in _build_warnings([heavy]) if "ujemn" in w.lower())
    assert f"{heavy.negative_area_ratio * 100:.1f}" in warning, (
        f"Ostrzeżenie nie podaje skali skutku: {warning}"
    )


def test_wavelength_labels_stand_next_to_their_own_point() -> None:
    """Podpis długości fali na diagramie CIE stoi najbliżej własnego punktu.

    Przy długofalowym końcu punkty leżą blisko siebie i podpis „700" stał bliżej
    znacznika 640 nm niż własnego — z diagramu odczytywało się zły punkt.
    Po której stronie podkowy stanie podpis, test nie wymaga: na małym rysunku
    miejsca na zewnątrz bywa za mało i podpis słusznie wchodzi do środka.
    """
    import math
    import re

    from matplotlib.text import Text

    from spektrometryka.plotting import draw_cie1931_background

    fig, ax = plt.subplots(figsize=(6.5, 6.5), dpi=150)
    try:
        ax.set_xlim(-0.02, 0.78)
        ax.set_ylim(-0.02, 0.88)
        ax.set_aspect("equal")
        draw_cie1931_background(ax, label_scale=1.6)
        fig.canvas.draw()
        rysownik = fig.canvas.get_renderer()

        podpisy = [n for n in ax.texts if re.fullmatch(r"\d{3}", n.get_text())]
        assert len(podpisy) >= 7, [n.get_text() for n in podpisy]
        punkty = {n.get_text(): ax.transData.transform(n.xy) for n in podpisy}
        for podpis in podpisy:
            obrys = Text.get_window_extent(podpis, rysownik)
            srodek = ((obrys.x0 + obrys.x1) / 2, (obrys.y0 + obrys.y1) / 2)
            najblizszy = min(punkty, key=lambda k: math.dist(srodek, punkty[k]))
            assert najblizszy == podpis.get_text(), (
                f"podpis „{podpis.get_text()}” stoi bliżej punktu {najblizszy} nm niż własnego"
            )
    finally:
        plt.close(fig)


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - podpisy sie nie nakladaja, przesuniecie zera wykrywane.")
