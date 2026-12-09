"""Analiza uruchamiana w tle a równoczesne zmiany w interfejsie.

Obliczenia idą w osobnym wątku, żeby okno pozostało responsywne. Wątek roboczy
nie może jednak sięgać po zmienne interfejsu: biblioteka tkinter wymaga, by
wszystkie odwołania szły z wątku, który utworzył okno.

Uruchomienie samodzielne:
    python tests/test_gui_threading.py
"""
from __future__ import annotations

import sys
import tempfile
import threading
import tkinter as tk
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka import gui as gui_module  # noqa: E402
from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)


def _write_spectrum(folder: Path, name: str) -> Path:
    values = 10.0 * np.exp(-((GRID - 550.0) ** 2) / (2 * 40.0 ** 2))
    path = folder / f"{name}.txt"
    path.write_text(
        "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, values)) + "\n",
        encoding="utf-8",
    )
    return path


def _build_app() -> tuple[tk.Tk, SpektroMetrykaApp] | None:
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    root.withdraw()
    return root, SpektroMetrykaApp(root)


def _teardown(root: tk.Tk, app: SpektroMetrykaApp | None = None) -> None:
    if app is not None:
        app.stop_ui_queue()
    try:
        root.update()
    except tk.TclError:
        pass
    root.destroy()


def test_settings_are_frozen_when_analysis_starts() -> None:
    """Zmiana ustawień w trakcie liczenia nie może wpłynąć na trwający przebieg.

    Gdyby wątek roboczy odczytywał zmienne interfejsu dopiero w chwili użycia,
    przesunięcie suwaka podczas analizy zmieniłoby jej parametry w połowie drogi —
    a przy okazji byłoby odwołaniem do tkinter spoza wątku okna.
    """
    built = _build_app()
    if built is None:
        print("POMINIETO - brak dostepnego pulpitu")
        return
    root, app = built

    captured: dict[str, object] = {}
    release = threading.Event()
    started = threading.Event()

    def fake_pipeline(**kwargs):
        captured.update(kwargs)
        started.set()
        # Trzymamy „analizę" otwartą, żeby zdążyć zmienić ustawienia
        release.wait(timeout=5.0)

        class Result:
            parsed_files = 1
            parse_errors = 0
            outputs: list = []

        return Result()

    original_pipeline = gui_module.run_pipeline
    original_askyesno = gui_module.messagebox.askyesno
    original_showinfo = gui_module.messagebox.showinfo

    try:
        gui_module.run_pipeline = fake_pipeline
        gui_module.messagebox.askyesno = lambda *_a, **_k: False
        gui_module.messagebox.showinfo = lambda *_a, **_k: None

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            app._load_paths([_write_spectrum(folder, "widmo")])
            app.select_all()

            app.smooth_window_nm.set(10.0)
            app.generate_pdf.set(True)
            app.output_dir.set(str(folder / "wynik"))

            app.run_analysis()

            assert started.wait(timeout=5.0), "Analiza nie wystartowała"

            # Symulujemy użytkownika zmieniającego ustawienia w trakcie liczenia
            app.smooth_window_nm.set(99.0)
            app.generate_pdf.set(False)
            release.set()

            options = captured.get("processing_options")
            assert options is not None, "Nie przekazano ustawień przetwarzania"
            assert options.smooth_window_nm == 10.0, (
                f"Analiza użyła okna {options.smooth_window_nm} nm zamiast zamrożonych 10 nm"
            )
            assert captured["generate_pdf"] is True, (
                "Analiza podchwyciła zmianę ustawienia w trakcie działania"
            )
    finally:
        release.set()
        gui_module.run_pipeline = original_pipeline
        gui_module.messagebox.askyesno = original_askyesno
        gui_module.messagebox.showinfo = original_showinfo
        _teardown(root, app)


def test_logging_from_worker_thread_never_touches_tkinter() -> None:
    """Zapis do dziennika z wątku roboczego nie może odwoływać się do okna.

    Wcześniej `log` wywoływało `after` bezpośrednio z wątku roboczego. Tkinter
    zgłasza wtedy „main thread is not in main loop" — błąd zależny od tego, czy
    pętla główna akurat obsługuje zdarzenia, więc ujawniający się nieregularnie.
    Komunikaty trafiają teraz do kolejki, którą opróżnia wątek okna.
    """
    built = _build_app()
    if built is None:
        return
    root, app = built

    try:
        failures: list[BaseException] = []

        def worker() -> None:
            try:
                for index in range(20):
                    app.log(f"komunikat {index}")
            except BaseException as exc:  # noqa: BLE001 - test ma zgłosić każdy błąd
                failures.append(exc)

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join(timeout=5.0)

        assert not thread.is_alive(), "Wątek nie zakończył się"
        assert not failures, f"Zapis do dziennika z wątku zgłosił błąd: {failures[0]!r}"

        # Zadania czekają w kolejce, aż zajmie się nimi wątek okna
        app._drain_ui_queue()
        root.update()
        assert "komunikat 19" in app.log_text.get("1.0", tk.END), (
            "Komunikaty nie dotarły do dziennika"
        )
    finally:
        _teardown(root, app)


def test_queued_actions_survive_window_shutdown() -> None:
    """Zadanie zlecone tuż przed zamknięciem okna nie może wywalić aplikacji."""
    built = _build_app()
    if built is None:
        return
    root, app = built

    app._run_on_ui_thread(lambda: app.log_text.insert(tk.END, "spoznione\n"))
    _teardown(root, app)

    # Okno już nie istnieje — opróżnianie kolejki ma to znieść bez wyjątku
    app._drain_ui_queue()


if __name__ == "__main__":
    test_settings_are_frozen_when_analysis_starts()
    test_logging_from_worker_thread_never_touches_tkinter()
    test_queued_actions_survive_window_shutdown()
    print("OK - analiza w tle nie siega po zmienne interfejsu.")
