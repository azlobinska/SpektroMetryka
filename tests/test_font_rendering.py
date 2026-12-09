"""Litery każdego kroju z listy muszą się rysować także małym pismem w oknie.

Po przeklikaniu: z Calibri w tytule zostawało samo „ą". Kroje ClearType mają
wbudowane bitmapy małych rozmiarów, z których Agg prawie nic nie rysował.
Wcześniejsze testy mierzyły tylko szerokość napisów, a ta się zgadzała.

Uruchomienie samodzielne:
    python tests/test_font_rendering.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from spektrometryka.plotting import DEFAULT_FONT_FAMILY, available_font_families, font_family_list  # noqa: E402


def _tusz(kroj: str) -> int:
    """Liczba ciemnych pikseli tytułu 12 pt przy 100 dpi — tak jak w oknie."""
    figura = Figure(figsize=(4, 1), dpi=100)
    FigureCanvasAgg(figura)
    figura.text(0.02, 0.4, "Podgląd widm (3 pliki)", fontsize=12, fontweight="bold",
                family=font_family_list(kroj))
    figura.canvas.draw()
    return int((np.asarray(figura.canvas.buffer_rgba())[:, :, 0] < 128).sum())


def test_every_offered_font_draws_its_letters_at_window_size() -> None:
    wzorzec = _tusz(DEFAULT_FONT_FAMILY)
    tusz = {kroj: _tusz(kroj) for kroj in available_font_families()}
    # Kroje węższe mają mniej tuszu (Garamond ok. 0,56 DejaVu), zepsuty miał 0,04
    slabe = {kroj: ile for kroj, ile in tusz.items() if ile < 0.35 * wzorzec}
    assert not slabe, f"litery prawie się nie rysują: {slabe} (DejaVu Sans: {wzorzec} px)"


if __name__ == "__main__":
    test_every_offered_font_draws_its_letters_at_window_size()
    print("OK - wszystkie kroje rysuja litery takze malym pismem.")
