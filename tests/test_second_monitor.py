"""Podpowiedzi i okno rozmiaru na monitorze, na którym jest program.

Po przeklikaniu na dwóch monitorach: podpowiedź nad przyciskiem pojawiała się
na małym monitorze głównym, choć program stał na dużym. Położenie przycinano
do szerokości monitora głównego (`winfo_screenwidth`).

Uruchomienie samodzielne:
    python tests/test_second_monitor.py
"""
from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import spektrometryka.gui as gui  # noqa: E402


def test_monitor_area_contains_the_point_and_placement_uses_it() -> None:
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - brak dostepnego pulpitu")
        return
    try:
        lewo, gora, prawo, dol = gui._obszar_monitora(root, 10, 10)
        assert lewo <= 10 < prawo and gora <= 10 < dol, (lewo, gora, prawo, dol)

        # Udaję drugi monitor po prawej: okno rozmiaru ma zostać na nim
        prawdziwy = gui._obszar_monitora
        gui._obszar_monitora = lambda _w, _x, _y: (1920, 0, 4480, 1400)
        app = gui.SpektroMetrykaApp(root)
        pozycje = []

        def zmierz():
            okno = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
            okno.update_idletasks()
            pozycje.append(okno.winfo_geometry())
            okno.destroy()

        try:
            root.after(300, zmierz)
            app._zapytaj_o_rozmiar_obrazka(
                tytul="x", podpowiedz="x", pierwszy_klucz=gui._rozmiary.SCREEN_KEY,
                wybrany_klucz=gui._rozmiary.SCREEN_KEY, wlasny=None, przycisk="OK")
        finally:
            gui._obszar_monitora = prawdziwy
            app.stop_ui_queue()
        x = int(pozycje[0].split("+")[1])
        assert x >= 1920, f"okno rozmiaru na {pozycje[0]} — poza drugim monitorem"
    finally:
        try:
            root.update()
        except tk.TclError:
            pass
        root.destroy()


if __name__ == "__main__":
    test_monitor_area_contains_the_point_and_placement_uses_it()
    print("OK - okna i podpowiedzi zostaja na monitorze programu.")
