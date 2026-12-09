"""Przewijanie kółkiem myszy w obszarach z paskiem przewijania.

Test konstruuje okno aplikacji w stanie ukrytym — wymaga dostępnego pulpitu,
więc przy jego braku jest pomijany.

Uruchomienie samodzielne:
    python tests/test_gui_scrolling.py
"""
from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402


class _FakeWheelEvent:
    """Zdarzenie kółka myszy w konwencji Windows (wielokrotność 120)."""

    def __init__(self, x_root: int, y_root: int, delta: int = 120) -> None:
        self.x_root = x_root
        self.y_root = y_root
        self.delta = delta
        self.num = 0


def _build_app() -> tuple[tk.Tk, SpektroMetrykaApp] | None:
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    root.withdraw()
    return root, SpektroMetrykaApp(root)


def _teardown(root: tk.Tk) -> None:
    """Zamyka okno po opróżnieniu kolejki zdarzeń.

    Wykresy matplotlib planują odrysowanie przez `after_idle`; zniszczenie okna
    przed ich wykonaniem powoduje wysyp komunikatów o nieznanej komendzie.
    """
    try:
        root.update()
    except tk.TclError:
        pass
    root.destroy()


def test_scrollable_areas_are_registered() -> None:
    built = _build_app()
    if built is None:
        print("POMINIETO - brak dostepnego pulpitu")
        return
    root, app = built
    try:
        # Miniatury i ustawienia. Lista stylów rozwija się wewnątrz ustawień,
        # więc nie ma własnego paska — przewijanie w przewijaniu było uciążliwe.
        assert len(app._scrollable_canvases) == 2, (
            f"Zarejestrowano {len(app._scrollable_canvases)} obszarów zamiast 2"
        )
        assert app.settings_canvas in app._scrollable_canvases
        assert app.thumbnails_canvas in app._scrollable_canvases
    finally:
        _teardown(root)


def test_mousewheel_is_bound_globally() -> None:
    built = _build_app()
    if built is None:
        return
    root, _ = built
    try:
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            assert root.bind_all(sequence), f"Brak wiązania dla {sequence}"
    finally:
        _teardown(root)


def test_style_list_scrolls_together_with_the_settings_panel() -> None:
    """Lista stylów nie ma własnego paska — przewija się razem z ustawieniami.

    Wcześniej miała własne płótno z paskiem, przez co powstawało przewijanie
    w przewijaniu i trudno było trafić kółkiem we właściwy obszar.
    """
    built = _build_app()
    if built is None:
        return
    root, app = built
    try:
        root.update_idletasks()

        widget = app._style_inner
        while widget is not None:
            if any(widget is canvas for canvas in app._scrollable_canvases):
                break
            widget = getattr(widget, "master", None)

        assert widget is app.settings_canvas, (
            "Lista stylów powinna przewijać się wraz z panelem ustawień"
        )
    finally:
        _teardown(root)


def test_wheel_outside_scrollable_area_is_ignored() -> None:
    """Poza obszarami przewijalnymi zdarzenie ma zostać przekazane dalej."""
    built = _build_app()
    if built is None:
        return
    root, app = built
    try:
        root.update_idletasks()
        assert app._on_mousewheel(_FakeWheelEvent(-10_000, -10_000)) is None
    finally:
        _teardown(root)


if __name__ == "__main__":
    test_scrollable_areas_are_registered()
    test_mousewheel_is_bound_globally()
    test_style_list_scrolls_together_with_the_settings_panel()
    test_wheel_outside_scrollable_area_is_ignored()
    print("OK - przewijanie kolkiem myszy skonfigurowane.")
