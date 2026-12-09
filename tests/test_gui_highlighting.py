"""Wyróżnianie widma na wykresie podglądu.

Wyróżnienie ma być świadomym działaniem użytkownika: klik włącza, ponowny klik
wyłącza. Dopóki nic nie jest wyróżnione, wszystkie widma są jednakowo widoczne.

Uruchomienie samodzielne:
    python tests/test_gui_highlighting.py
"""
from __future__ import annotations

import sys
import tempfile
import tkinter as tk
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)
FULL_OPACITY = 1.0
DIMMED = 0.45


class _PickEvent:
    """Zdarzenie wskazania elementu wykresu, w postaci używanej przez matplotlib."""

    def __init__(self, artist: object) -> None:
        self.artist = artist


def _build_with_spectra(folder: Path, count: int = 3):
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    root.withdraw()
    app = SpektroMetrykaApp(root)

    paths = []
    for index in range(count):
        values = 10.0 * np.exp(-((GRID - (450.0 + index * 100.0)) ** 2) / (2 * 40.0 ** 2))
        path = folder / f"widmo{index}.txt"
        path.write_text(
            "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, values)),
            encoding="utf-8",
        )
        paths.append(path)

    app._load_paths(paths)
    app.select_all()
    app.odswiez_wykres()
    return root, app, paths


def _opacities(app: SpektroMetrykaApp) -> set[float]:
    return {round(line.get_alpha(), 2) for line in app.ax.get_lines()}


def _teardown(root: tk.Tk, app: SpektroMetrykaApp) -> None:
    app.stop_ui_queue()
    try:
        root.update()
    except tk.TclError:
        pass
    root.destroy()


def test_nothing_is_highlighted_until_user_clicks() -> None:
    """Po wczytaniu widma mają być jednakowo widoczne.

    Wcześniej pierwsze z nich wyróżniało się samo, więc pozostałe od razu były
    przygaszone — wyglądało to jak usterka rysowania.
    """
    with tempfile.TemporaryDirectory() as tmp:
        built = _build_with_spectra(Path(tmp))
        if built is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app, _ = built
        try:
            assert app.focused_path is None, "Po wczytaniu nic nie powinno być wyróżnione"
            assert _opacities(app) == {FULL_OPACITY}, (
                f"Widma przygaszone mimo braku wyróżnienia: {_opacities(app)}"
            )
        finally:
            _teardown(root, app)


def test_click_highlights_and_second_click_clears() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        built = _build_with_spectra(Path(tmp))
        if built is None:
            return
        root, app, paths = built
        try:
            app._toggle_focus(str(paths[1]))
            app.odswiez_wykres()
            assert app.focused_path == str(paths[1])
            assert _opacities(app) == {DIMMED, FULL_OPACITY}, (
                "Po wyróżnieniu pozostałe widma powinny zblednąć"
            )

            app._toggle_focus(str(paths[1]))
            app.odswiez_wykres()
            assert app.focused_path is None, "Ponowny klik powinien zdjąć wyróżnienie"
            assert _opacities(app) == {FULL_OPACITY}
        finally:
            _teardown(root, app)


def test_legend_entries_are_clickable() -> None:
    """Każde widmo ma być wskazywalne przez linię i przez podpis w legendzie."""
    with tempfile.TemporaryDirectory() as tmp:
        built = _build_with_spectra(Path(tmp))
        if built is None:
            return
        root, app, paths = built
        try:
            assert len(app._legend_targets) == 2 * len(paths), (
                f"Powiązano {len(app._legend_targets)} elementów legendy "
                f"zamiast {2 * len(paths)} (linia i podpis na widmo)"
            )
            assert set(app._legend_targets.values()) == {str(p) for p in paths}

            artist = next(iter(app._legend_targets))
            expected = app._legend_targets[artist]

            app._on_legend_pick(_PickEvent(artist))
            assert app.focused_path == expected, "Klik w legendę nie wyróżnił widma"

            # Po przerysowaniu legenda składa się z nowych obiektów, więc kolejne
            # kliknięcie trafia w element z odświeżonej mapy — tak jak u użytkownika
            again = next(a for a, key in app._legend_targets.items() if key == expected)
            app._on_legend_pick(_PickEvent(again))
            assert app.focused_path is None, "Ponowny klik w legendę nie zdjął wyróżnienia"
        finally:
            _teardown(root, app)


class _DeleteEvent:
    """Zdarzenie klawisza Delete — obsługa czyta bieżące zaznaczenie listy."""


def test_removing_another_spectrum_keeps_the_highlight() -> None:
    """Usunięcie innego widma nie może zdejmować bieżącego wyróżnienia.

    Wyróżnienie było kasowane przy każdym usunięciu, niezależnie od tego, którego
    widma dotyczyło — wystarczyło skasować sąsiedni wpis, by stracić podświetlenie.
    """
    with tempfile.TemporaryDirectory() as tmp:
        built = _build_with_spectra(Path(tmp))
        if built is None:
            return
        root, app, paths = built
        try:
            highlighted = str(paths[2])
            app._toggle_focus(highlighted)
            assert app.focused_path == highlighted

            # Kasujemy zupełnie inne widmo
            app.selected_list.selection_clear(0, tk.END)
            app.selected_list.selection_set(0)
            app._on_selected_delete(_DeleteEvent())

            assert app.focused_path == highlighted, (
                "Usunięcie innego widma zdjęło wyróżnienie"
            )
            assert str(paths[0]) not in app._selected_list_keys
        finally:
            _teardown(root, app)


def test_removing_the_highlighted_spectrum_clears_the_highlight() -> None:
    """Po usunięciu wyróżnionego widma wyróżnienie znika, nie przeskakuje dalej."""
    with tempfile.TemporaryDirectory() as tmp:
        built = _build_with_spectra(Path(tmp))
        if built is None:
            return
        root, app, paths = built
        try:
            app._toggle_focus(str(paths[0]))
            assert app.focused_path == str(paths[0])

            app.selected_list.selection_clear(0, tk.END)
            app.selected_list.selection_set(0)
            app._on_selected_delete(_DeleteEvent())

            assert app.focused_path is None, (
                "Wyróżnienie powinno zniknąć wraz z usuniętym widmem"
            )
        finally:
            _teardown(root, app)


def test_hover_no_longer_changes_the_highlight() -> None:
    """Samo najechanie myszą nie może zmieniać wyróżnienia."""
    with tempfile.TemporaryDirectory() as tmp:
        built = _build_with_spectra(Path(tmp))
        if built is None:
            return
        root, app, _ = built
        try:
            assert not hasattr(app, "_on_selected_hover"), (
                "Pozostała obsługa najechania myszą"
            )
            assert "<Motion>" not in app.selected_list.bind(), (
                "Lista wybranych nadal reaguje na ruch myszy"
            )
        finally:
            _teardown(root, app)


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - wyroznianie dziala na klik, nie na najechanie.")
