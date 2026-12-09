"""Analiza w tle nie może wywracać programu z oknem.

Wykresy i raport rysowane były przez `pyplot`. W programie z oknem matplotlib
wybiera wtedy zaplecze okienkowe i przy każdym rysunku zakłada ukryte okno Tk —
w wątku analizy, nie w wątku okna. Obiekty Tk sprzątane potem z niewłaściwego
wątku kończyły proces komunikatem „Tcl_AsyncDelete: async handler deleted by
the wrong thread", zwykle przy drugim uruchomieniu analizy. Testy tego nie
widziały, bo same wybierają zaplecze Agg.

Test uruchamia osobny proces, bo awaria zabija cały interpreter: zaplecze
wybiera tam matplotlib tak jak w programie, analiza idzie dwa razy w wątku,
a potem wątek okna sprząta pamięć.

Uruchomienie samodzielne:
    python tests/test_analysis_thread_safety.py
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"

_SKRYPT = r'''
import gc, sys, tempfile, threading, time
from pathlib import Path
import numpy as np
sys.path.insert(0, SRC)
import tkinter as tk
try:
    root = tk.Tk()
except tk.TclError:
    print("BRAK PULPITU")
    sys.exit(0)
root.withdraw()

# Tak jak w programie: najpierw moduł okna, zaplecze wybiera sam matplotlib
import spektrometryka.gui  # noqa: F401
import matplotlib
from spektrometryka.pipeline import run_pipeline

print("ZAPLECZE", matplotlib.get_backend())
folder = Path(tempfile.mkdtemp())
siatka = np.arange(380.0, 781.0, 2.0)
pliki = []
for i, srodek in enumerate((450.0, 530.0, 600.0)):
    wartosci = 10.0 * np.exp(-((siatka - srodek) ** 2) / (2 * 35.0 ** 2)) + 1.0
    plik = folder / f"widmo-{i}.txt"
    plik.write_text("\n".join(f"{w:.1f}\t{v:.5f}" for w, v in zip(siatka, wartosci)),
                    encoding="utf-8")
    pliki.append(plik)

bledy = []

def analiza(numer):
    try:
        run_pipeline(input_files=pliki, output_dir=folder / f"wyniki{numer}",
                     generate_pdf=True, generate_svg=True, logger=lambda _s: None)
    except Exception as exc:
        bledy.append(repr(exc))

for numer in range(2):
    watek = threading.Thread(target=analiza, args=(numer,), daemon=True)
    watek.start()
    while watek.is_alive():
        root.update()
        time.sleep(0.02)
    for _ in range(10):
        gc.collect()
        root.update()

print("BLEDY", bledy)
# Sam `pyplot` wczytuje biblioteka `colour` przy liczeniu chromatyczności i to
# niczego nie psuje. Awarię powodowały dopiero rysunki zakładane przez `pyplot`.
pyplot = sys.modules.get("matplotlib.pyplot")
print("RYSUNKI_PYPLOT", list(pyplot.get_fignums()) if pyplot is not None else [])
print("KONIEC")
root.destroy()
'''


def test_analysis_in_a_thread_does_not_crash_the_window() -> None:
    srodowisko = dict(os.environ, PYTHONIOENCODING="utf-8")
    wynik = subprocess.run(
        [sys.executable, "-c", f"SRC = {str(SRC)!r}\n" + _SKRYPT],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=600, env=srodowisko,
    )
    if "BRAK PULPITU" in wynik.stdout:
        print("POMINIETO - brak dostepnego pulpitu")
        return

    ogon = (wynik.stdout + wynik.stderr)[-1500:]
    assert wynik.returncode == 0 and "KONIEC" in wynik.stdout, (
        f"Proces z analizą w tle zakończył się awarią (kod {wynik.returncode}):\n{ogon}"
    )
    assert "BLEDY []" in wynik.stdout, f"Analiza zgłosiła błąd:\n{ogon}"
    assert "outside of the main thread" not in wynik.stderr, (
        f"Wykresy nadal zakładają okna poza wątkiem okna:\n{ogon}"
    )
    assert "main thread is not in main loop" not in wynik.stderr, (
        f"Obiekty Tk sprzątane z niewłaściwego wątku:\n{ogon}"
    )
    assert "RYSUNKI_PYPLOT []" in wynik.stdout, (
        f"Analiza zakłada rysunki przez `pyplot`, a z nimi okna Tk:\n{ogon}"
    )


if __name__ == "__main__":
    test_analysis_in_a_thread_does_not_crash_the_window()
    print("OK - analiza w tle nie wywraca programu z oknem.")
