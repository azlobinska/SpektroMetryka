"""Skróty klawiszowe.

Aplikacja długo nie miała żadnych skrótów — Delete działał wyłącznie po
kliknięciu w listę wybranych plików, bo było to wiązanie lokalne widgetu.
Skróty globalne muszą milczeć, gdy użytkownik pisze w polu tekstowym: inaczej
Ctrl+A w filtrze zaznaczałoby pliki zamiast tekstu.

Uruchomienie samodzielne:
    python tests/test_gui_shortcuts.py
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

# Skróty, które użytkownik zna z innych programów i będzie ich próbował
EXPECTED_SHORTCUTS = (
    "<Control-o>",
    "<Control-Shift-O>",
    "<Control-a>",
    "<Control-f>",
    "<Control-s>",
    "<Control-r>",
    "<F5>",
    "<Escape>",
    "<Delete>",
)


def _build(folder: Path | None = None, count: int = 3):
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    root.geometry("1200x800")
    app = SpektroMetrykaApp(root)

    paths: list[Path] = []
    if folder is not None:
        for index in range(count):
            values = 10.0 * np.exp(-((GRID - (450.0 + index * 80.0)) ** 2) / (2 * 40.0 ** 2))
            path = folder / f"widmo{index}.txt"
            path.write_text(
                "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, values)),
                encoding="utf-8",
            )
            paths.append(path)
        app._load_paths(paths)

    for _ in range(3):
        root.update()
    return root, app, paths


def _focus(root: tk.Tk, widget: tk.Misc) -> None:
    """Nadaje fokus i czeka, aż Tk go faktycznie przeniesie.

    Kolejne okna tworzone w jednym procesie potrafią nie przejąć fokusu
    aplikacji, więc samo `focus_set` bywa bezskuteczne.
    """
    root.focus_force()
    widget.focus_set()
    for _ in range(3):
        root.update()


def _teardown(root: tk.Tk, app: SpektroMetrykaApp) -> None:
    app.stop_ui_queue()
    try:
        root.update()
    except tk.TclError:
        pass
    root.destroy()


def test_every_shortcut_is_bound() -> None:
    built = _build()
    if built is None:
        print("POMINIETO - brak dostepnego pulpitu")
        return
    root, app, _ = built
    try:
        missing = [s for s in EXPECTED_SHORTCUTS if not root.bind_all(s)]
        assert not missing, f"Brak wiązania dla: {', '.join(missing)}"
    finally:
        _teardown(root, app)


def test_shortcuts_are_global_not_tied_to_one_widget() -> None:
    """Delete musi działać bez wcześniejszego klikania w listę.

    Wiązanie lokalne widgetu wymagało nadania mu fokusu — użytkownik naciskał
    klawisz i nic się nie działo.
    """
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp))
        if built is None:
            return
        root, app, paths = built
        try:
            app.select_all()
            root.update()
            before = len(app._selected_list_keys)

            # Fokus jest gdzie indziej, zaznaczenie robimy programowo
            app.files_list.focus_set()
            app.selected_list.selection_clear(0, tk.END)
            app.selected_list.selection_set(0)
            app._delete_selected_spectrum()

            assert len(app._selected_list_keys) == before - 1, (
                "Delete nie usunął widma spoza aktywnego widgetu"
            )
        finally:
            _teardown(root, app)


def test_delete_without_selection_does_nothing() -> None:
    """Bez zaznaczenia klawisz ma być bezpieczny, nie kasować pierwszego wpisu."""
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp))
        if built is None:
            return
        root, app, _ = built
        try:
            app.select_all()
            root.update()
            before = list(app._selected_list_keys)

            app.selected_list.selection_clear(0, tk.END)
            app._delete_selected_spectrum()

            assert app._selected_list_keys == before, "Delete skasował coś mimo braku zaznaczenia"
        finally:
            _teardown(root, app)


def test_typing_in_a_field_suppresses_shortcuts() -> None:
    """Ctrl+A w polu filtra ma zaznaczyć tekst, a nie wszystkie pliki."""
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp))
        if built is None:
            return
        root, app, _ = built
        try:
            _focus(root, app._filter_entry)
            assert app._is_typing(), "Fokus w polu tekstowym nie został rozpoznany"

            before = len(app._selected_list_keys)
            app._shortcut(app.select_all)(None)
            assert len(app._selected_list_keys) == before, (
                "Skrót zadziałał mimo pisania w polu tekstowym"
            )

            _focus(root, app.files_list)
            assert not app._is_typing(), "Lista została uznana za pole tekstowe"

            app._shortcut(app.select_all)(None)
            assert len(app._selected_list_keys) > before, (
                "Skrót nie zadziałał poza polem tekstowym"
            )
        finally:
            _teardown(root, app)


def test_shortcut_does_not_swallow_the_key_while_typing() -> None:
    """Podczas pisania zdarzenie musi trafić do widgetu.

    Zwrócenie „break" odcięłoby wiązania klasy Entry, więc Ctrl+A przestałoby
    zaznaczać tekst zamiast po prostu nie robić nic dodatkowego.
    """
    built = _build()
    if built is None:
        return
    root, app, _ = built
    try:
        _focus(root, app._filter_entry)
        assert app._is_typing(), "Fokus nie trafił do pola tekstowego"
        assert app._shortcut(app.select_all)(None) is None, (
            "Skrót przechwycił klawisz zamiast oddać go polu tekstowemu"
        )
    finally:
        _teardown(root, app)


def test_shortcut_list_is_reachable_and_complete() -> None:
    """F1 pokazuje spis skrótów — inaczej nikt by się o nich nie dowiedział.

    Aplikacja nie ma paska menu, więc okno pomocy jest jedynym miejscem,
    w którym skróty są widoczne. Spis musi obejmować każdy z nich.
    """
    built = _build()
    if built is None:
        print("POMINIETO - brak dostepnego pulpitu")
        return
    root, app, _ = built
    try:
        assert root.bind_all("<F1>"), "Brak wiązania dla F1"

        app.show_shortcuts()
        root.update()
        window = app._shortcuts_window
        assert window is not None, "F1 nie otworzyło okna ze skrótami"

        opisane = " ".join(keys for keys, _ in app._shortcut_help())
        for sequence in EXPECTED_SHORTCUTS + ("<F1>",):
            klawisz = (
                sequence.strip("<>")
                .replace("Control-Shift-", "Ctrl+Shift+")
                .replace("Control-", "Ctrl+")
                .replace("Escape", "Esc")
            )
            assert klawisz.lower() in opisane.lower(), (
                f"Skrót {sequence} nie występuje w spisie"
            )

        # Ponowne wywołanie ma podnieść istniejące okno, a nie otworzyć drugie
        app.show_shortcuts()
        root.update()
        assert app._shortcuts_window is window, "Otworzyło się drugie okno pomocy"

        window.focus_force()
        root.update()
        window.event_generate("<Escape>", when="now")
        root.update()
        assert app._shortcuts_window is None, "Escape nie zamknął okna pomocy"
    finally:
        _teardown(root, app)


def test_escape_clears_highlight_first() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp))
        if built is None:
            return
        root, app, paths = built
        try:
            app.select_all()
            app._toggle_focus(str(paths[1]))
            assert app.focused_path == str(paths[1])

            app._clear_focus_and_selection()
            assert app.focused_path is None, "Escape nie zdjął wyróżnienia"
        finally:
            _teardown(root, app)


def test_main_window_shortcuts_stay_out_of_other_windows() -> None:
    """Esc, Delete i Ctrl+A w oknie pobocznym nie mogą ruszać wyboru widm.

    Skróty są przypięte do całego programu. Esc zamykające okno rozmiaru
    obrazka odznaczało przy okazji wszystkie widma, Delete w oknie archiwum
    usuwało widmo z listy wybranych, a Ctrl+A tam zaznaczało wszystkie.
    """
    class _Zdarzenie:
        def __init__(self, widget: object) -> None:
            self.widget = widget

    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp))
        if built is None:
            return
        root, app, paths = built
        try:
            app.select_all()
            app.selected_list.selection_set(0)
            app.show_shortcuts()
            root.update()
            poboczne = app._shortcuts_window

            wywolane: list[bool] = []
            obsluga = app._shortcut(lambda: wywolane.append(True))
            assert obsluga(_Zdarzenie(poboczne)) is None and not wywolane, (
                "skrót okna głównego zadziałał w oknie skrótów")
            # Okno zamknięte przez ten sam klawisz — tkinter podaje wtedy samą nazwę
            assert obsluga(_Zdarzenie(".!toplevel99.!frame")) is None and not wywolane, (
                "skrót zadziałał dla okna, które już zniknęło")
            assert obsluga(_Zdarzenie(app.files_list)) == "break" and wywolane, (
                "skrót przestał działać w oknie głównym")

            # Prawdziwe klawisze w oknie pobocznym
            przed = list(app._selected_list_keys)
            poboczne.focus_force()
            root.update()
            poboczne.event_generate("<Delete>")
            poboczne.event_generate("<Control-a>")
            root.update()
            assert app._selected_list_keys == przed, "klawisz w oknie skrótów zmienił wybór widm"
        finally:
            _teardown(root, app)


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - skroty klawiszowe dzialaja.")
