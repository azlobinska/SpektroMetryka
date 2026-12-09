"""Skład stron tekstowych raportu PDF.

Strony narracyjne budowane są z bezwzględnych współrzędnych, więc długi akapit
potrafi wyjść poza margines albo wejść na nagłówek — a matplotlib niczego nie
zgłosi. Tak stało się z ostrzeżeniem o przesunięciu zera detektora: przy
`wrap=True` tekst wielowierszowy wyrównywany jest do linii bazowej ostatniego
wiersza, więc akapit rósł w górę i przykrywał tytuł sekcji.

Uruchomienie samodzielne:
    python tests/test_report_layout.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402

from spektrometryka.reporting import _narrative_page  # noqa: E402

# Kolumna tekstu strony: patrz `_narrative_page`
_LEFT_EDGE = 0.06
_RIGHT_EDGE = 0.94
_BOTTOM_EDGE = 0.04

# Zachodzenie poniżej tego progu jest niewidoczne przy tym rozmiarze pisma
_OVERLAP_TOLERANCE_PX = 1.0


def _render(sections: list[tuple[str, list[str]]], title: str = "Kontrola jakości"):
    """Składa stronę i zwraca prostokąty wszystkich napisów wraz z rozmiarem strony."""
    measured: dict[str, object] = {}
    original = PdfPages.savefig

    def capture(self, figure=None, **kwargs):
        if figure is not None and not isinstance(figure, int):
            figure.canvas.draw()
            renderer = figure.canvas.get_renderer()
            measured["boxes"] = [
                (text.get_text(), text.get_window_extent(renderer))
                for text in figure.texts
                if text.get_text().strip()
            ]
            measured["size"] = figure.get_window_extent()
        return original(self, figure, **kwargs)

    PdfPages.savefig = capture
    try:
        with tempfile.TemporaryDirectory() as tmp:
            with PdfPages(Path(tmp) / "r.pdf") as pdf:
                _narrative_page(pdf, title, sections)
    finally:
        PdfPages.savefig = original

    return measured["boxes"], measured["size"]


def _outside_margins(boxes, page) -> list[str]:
    left = page.x0 + _LEFT_EDGE * page.width
    right = page.x0 + _RIGHT_EDGE * page.width
    bottom = page.y0 + _BOTTOM_EDGE * page.height

    escaped: list[str] = []
    for text, box in boxes:
        if box.x0 < left - 1.0:
            escaped.append(f"{text[:40]!r} wychodzi poza lewy margines")
        elif box.x1 > right + 1.0:
            escaped.append(f"{text[:40]!r} wychodzi poza prawy margines")
        elif box.y0 < bottom - 1.0:
            escaped.append(f"{text[:40]!r} schodzi poniżej dolnej krawędzi")
    return escaped


def _overlaps(boxes) -> list[str]:
    clashes: list[str] = []
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            (text_a, a), (text_b, b) = boxes[i], boxes[j]
            horizontal = min(a.x1, b.x1) - max(a.x0, b.x0)
            vertical = min(a.y1, b.y1) - max(a.y0, b.y0)
            if horizontal > _OVERLAP_TOLERANCE_PX and vertical > _OVERLAP_TOLERANCE_PX:
                clashes.append(f"{text_a[:32]!r} nachodzi na {text_b[:32]!r}")
    return clashes


def test_short_lines_lay_out_cleanly() -> None:
    boxes, page = _render([
        ("Charakterystyka zbioru", [
            "Przeanalizowano 10 widm.",
            "Średnia długość fali piku: 579.7 nm (rozrzut 179.6 nm).",
            "Średni wskaźnik oddawania barw Ra: 95.0.",
        ]),
        ("Ocena jednorodności", [
            "Zgodność położenia piku: niska.",
        ]),
    ])

    assert not _outside_margins(boxes, page)
    assert not _overlaps(boxes)


def test_long_paragraph_stays_inside_the_page() -> None:
    """Akapit dłuższy niż wiersz musi się zawinąć, a nie wyjść poza margines."""
    long_warning = (
        "10 próbek ma ujemną irradiancję, w skrajnym przypadku na 35% zakresu "
        "(np. Oprawa-50-0480, Oprawa-27-0480, Oprawa-30-0480). Świadczy "
        "to o przesunięciu zera detektora. Wartości ujemne zaniżają całkowanie, "
        "więc wpływają na natężenie oświetlenia i centroid — rozważ odjęcie "
        "linii bazowej."
    )
    boxes, page = _render([("Wykryte zagadnienia", [long_warning])])

    assert len(boxes) > 3, "Długi akapit powinien zostać zawinięty na kilka wierszy"

    escaped = _outside_margins(boxes, page)
    assert not escaped, "Tekst poza obszarem strony:\n  " + "\n  ".join(escaped)

    clashes = _overlaps(boxes)
    assert not clashes, "Napisy nachodzą na siebie:\n  " + "\n  ".join(clashes)


def test_several_long_paragraphs_do_not_pile_up() -> None:
    """Kilka długich ostrzeżeń pod rząd musi się ułożyć jedno pod drugim."""
    warning = (
        "{n} próbek ma maksimum na krawędzi zakresu pomiarowego, przez co "
        "rzeczywisty pik może leżeć poza zmierzonym zakresem i wyznaczone "
        "parametry są zaniżone (np. PRÓBKA-ABC-0480-24, PRÓBKA-DEF-0960-24)."
    )
    boxes, page = _render([
        ("Wykryte zagadnienia", [warning.replace("{n}", str(n)) for n in (3, 5, 7, 9)]),
    ])

    escaped = _outside_margins(boxes, page)
    assert not escaped, "Tekst poza obszarem strony:\n  " + "\n  ".join(escaped)

    clashes = _overlaps(boxes)
    assert not clashes, "Napisy nachodzą na siebie:\n  " + "\n  ".join(clashes)


def test_page_never_overflows_even_when_flooded() -> None:
    """Nadmiar treści zostaje ucięty, zamiast wychodzić poza dolną krawędź."""
    boxes, page = _render([
        ("Wykryte zagadnienia", [
            f"Ostrzeżenie numer {i} dotyczące jakości danych pomiarowych."
            for i in range(60)
        ]),
    ])

    escaped = _outside_margins(boxes, page)
    assert not escaped, "Tekst poza obszarem strony:\n  " + "\n  ".join(escaped)
    assert not _overlaps(boxes)


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - strony tekstowe raportu miesza sie w marginesach.")
