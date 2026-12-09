"""Uruchamianie analizy z okna aplikacji.

Przycisk był wyszarzany na czas liczenia, ale skróty Ctrl+R i F5 wywołują
`run_analysis` wprost, więc dawało się wystartować drugi przebieg w trakcie
pierwszego. Oba pisały do tego samego folderu wynikowego.

Uruchomienie samodzielne:
    python tests/test_analysis_run.py
"""
from __future__ import annotations

import sys
import tempfile
import threading
import time
import tkinter as tk
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from tkinter import messagebox, simpledialog  # noqa: E402

from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)

# Ile sekund czekamy na zakończenie przebiegu, zanim uznamy to za zawieszenie
_TIMEOUT_S = 90.0


class _Dialogs:
    """Zaślepki okien dialogowych na czas testu.

    Muszą obejmować także pytania, nie tylko komunikaty. `run_analysis` woła po
    drodze `_prepare_output_dir`, a to pyta `askyesno`, czy zmienić nazwę folderu
    wynikowego. Bez zaślepki otwiera się prawdziwe okno modalne i test stoi w
    nim bez końca — nie kończy się nawet po `_TIMEOUT_S`, bo licznik czasu jest
    dalej, w `_wait_for_finish`, i nigdy do niego nie dochodzi.
    """

    def __init__(self) -> None:
        self.messages: list[str] = []
        self._saved: dict = {}

    def __enter__(self) -> "_Dialogs":
        self._saved = {
            "info": messagebox.showinfo,
            "error": messagebox.showerror,
            "warning": messagebox.showwarning,
            "yesno": messagebox.askyesno,
            "string": simpledialog.askstring,
        }
        messagebox.showinfo = self._record
        messagebox.showerror = self._record
        messagebox.showwarning = self._record
        # Odpowiadam „nie", czyli zostawiam nazwę folderu wyliczoną domyślnie —
        # test sam ustawia `output_dir` i sprawdza, co powstało pod tą ścieżką
        messagebox.askyesno = lambda *_a, **_k: False
        # Na wypadek, gdyby kiedyś zapytano o nazwę mimo odpowiedzi „nie”
        simpledialog.askstring = lambda *_a, **_k: None
        return self

    def _record(self, title, message, **kwargs):
        self.messages.append(str(message))
        return "ok"

    def __exit__(self, *exc) -> None:
        messagebox.showinfo = self._saved["info"]
        messagebox.showerror = self._saved["error"]
        messagebox.showwarning = self._saved["warning"]
        messagebox.askyesno = self._saved["yesno"]
        simpledialog.askstring = self._saved["string"]


def _build(folder: Path, count: int = 5):
    set_language("pl")
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    app = SpektroMetrykaApp(root)

    paths = []
    for index in range(count):
        values = 10.0 * np.exp(-((GRID - (450.0 + index * 30.0)) ** 2) / (2 * 30.0 ** 2))
        path = folder / f"w{index}.txt"
        path.write_text(
            "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, values)),
            encoding="utf-8",
        )
        paths.append(path)

    app._load_paths(paths)
    app.select_all()
    app.output_dir.set(str(folder / "wyniki"))
    app.generate_pdf.set(False)
    app.generate_svg.set(False)
    for _ in range(3):
        root.update()
    return root, app


def _wait_for_finish(root: tk.Tk, app: SpektroMetrykaApp) -> bool:
    deadline = time.time() + _TIMEOUT_S
    while time.time() < deadline:
        root.update()
        app._drain_ui_queue()
        if not app._analysis_running:
            for _ in range(5):
                root.update()
                app._drain_ui_queue()
                time.sleep(0.05)
            return True
        time.sleep(0.05)
    return False


def _teardown(root: tk.Tk, app: SpektroMetrykaApp) -> None:
    app.stop_ui_queue()
    try:
        root.update()
    except tk.TclError:
        pass
    root.destroy()


def test_second_run_is_refused_while_the_first_is_working() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp))
        if built is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = built
        try:
            with _Dialogs() as okna:
                przed = threading.active_count()
                app.run_analysis()
                root.update()

                assert app._analysis_running, "Nie odnotowano trwającego przebiegu"
                assert "disabled" in app.run_button.state(), "Przycisk pozostał aktywny"

                # Tak działa skrót klawiszowy: wywołuje metodę z pominięciem przycisku
                app.run_analysis()
                root.update()

                assert threading.active_count() - przed <= 1, (
                    "Ruszył drugi przebieg analizy w trakcie pierwszego"
                )
                assert any(t("dlg_analysis_in_progress") in m for m in okna.messages), (
                    "Druga próba została zignorowana bez wyjaśnienia"
                )

                assert _wait_for_finish(root, app), "Analiza nie zakończyła się w czasie"
        finally:
            _teardown(root, app)


def test_run_produces_files_and_restores_the_button() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        built = _build(folder)
        if built is None:
            return
        root, app = built
        try:
            with _Dialogs():
                app.run_analysis()
                assert _wait_for_finish(root, app), "Analiza nie zakończyła się w czasie"

            wyniki = [p for p in (folder / "wyniki").rglob("*") if p.is_file()]
            assert wyniki, "Analiza nie wytworzyła żadnego pliku"

            assert "disabled" not in app.run_button.state(), (
                "Przycisk pozostał wyszarzony po zakończeniu"
            )
        finally:
            _teardown(root, app)


def test_button_stays_disabled_when_nothing_is_selected_after_a_run() -> None:
    """Po przebiegu stan przycisku ma nadal zależeć od zaznaczenia."""
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp))
        if built is None:
            return
        root, app = built
        try:
            with _Dialogs():
                app.run_analysis()
                assert _wait_for_finish(root, app), "Analiza nie zakończyła się w czasie"

            app.clear_selection()
            for _ in range(3):
                root.update()

            assert "disabled" in app.run_button.state(), (
                "Po odznaczeniu wszystkich widm przycisk pozostał aktywny"
            )
        finally:
            _teardown(root, app)


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - analiza w tle nie da sie uruchomic dwa razy naraz.")
