"""Przegląd wszystkich zakładek we wszystkich językach.

Elementy sterujące potrafią zniknąć albo zwęzić się do kilku pikseli dopiero
w konkretnej zakładce i konkretnym języku — niemieckie napisy są najdłuższe,
więc rozsadzają układ jako pierwsze. Tak ujawnił się przycisk eksportu metryk
zwężony do trzech pikseli, niewidoczny w polskiej wersji.

Uruchomienie samodzielne:
    python tests/test_gui_all_tabs.py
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
from spektrometryka.i18n import set_language, t  # noqa: E402

LANGUAGES = ("pl", "en", "de")

# Elementy, których zniknięcie lub ścięcie użytkownik od razu zauważy.
# Listy pomijamy celowo: kurczą się z założenia i mają paski przewijania.
WATCHED = ("TButton", "TCheckbutton", "TRadiobutton", "TCombobox", "TSpinbox")

SLACK = 2


def _notebooks(widget: tk.Misc, found: list[tk.Misc]) -> list[tk.Misc]:
    if widget.winfo_class() == "TNotebook":
        found.append(widget)
    for child in widget.winfo_children():
        _notebooks(child, found)
    return found


def _dormant_prefixes(root: tk.Misc) -> set[str]:
    """Ścieżki zakładek nieaktywnych — ich zawartość jest ukryta z definicji."""
    prefixes: set[str] = set()
    for book in _notebooks(root, []):
        active = str(book.select())
        for tab in book.tabs():
            if str(tab) != active:
                prefixes.add(str(tab))
    return prefixes


def _problems(root: tk.Misc) -> list[str]:
    skip = _dormant_prefixes(root)

    def dormant(widget: tk.Misc) -> bool:
        name = str(widget)
        return any(name == p or name.startswith(p + ".") for p in skip)

    found: list[str] = []

    def walk(widget: tk.Misc) -> None:
        for child in widget.winfo_children():
            if child.winfo_class() in WATCHED and not dormant(child):
                label = f"{child.winfo_class()} {child.cget('text')!r}"
                if not child.winfo_ismapped():
                    found.append(f"{label} — zniknął z widoku")
                elif child.winfo_width() < child.winfo_reqwidth() - SLACK:
                    found.append(
                        f"{label} — {child.winfo_width()} px zamiast "
                        f"{child.winfo_reqwidth()} px"
                    )
                elif child.winfo_height() < child.winfo_reqheight() - SLACK:
                    found.append(
                        f"{label} — {child.winfo_height()} px wysokości zamiast "
                        f"{child.winfo_reqheight()} px"
                    )
            walk(child)

    walk(root)
    return found


def _wczytaj_dwa_widma(app: SpektroMetrykaApp, folder: Path) -> None:
    """Dwa widma w programie — stan, w którym widać komplet elementów.

    Porównanie wymaga dwóch widm: przy mniejszej liczbie chowa wybór wzorca
    i eksporty tabel, bo nie miałyby czego dotyczyć. Bez wczytania czegokolwiek
    test zgłaszałby ich brak jako usterkę układu.
    """
    siatka = np.arange(380.0, 781.0, 2.0)
    sciezki = []
    for indeks in range(2):
        wartosci = 10.0 * np.exp(-((siatka - (450.0 + indeks * 40.0)) ** 2) / (2 * 30.0 ** 2)) + 0.5
        sciezka = folder / f"widmo-{indeks}.txt"
        sciezka.write_text(
            "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(siatka, wartosci)),
            encoding="utf-8",
        )
        sciezki.append(sciezka)
    app._load_paths(sciezki)
    app.select_all()


def _check_language(language: str) -> list[str]:
    set_language(language)
    try:
        root = tk.Tk()
    except tk.TclError:
        return []
    app = SpektroMetrykaApp(root)
    katalog = tempfile.TemporaryDirectory()
    _wczytaj_dwa_widma(app, Path(katalog.name))
    for _ in range(6):
        root.update()

    complaints: list[str] = []
    try:
        for book in _notebooks(root, []):
            for tab in book.tabs():
                book.select(tab)
                for _ in range(4):
                    root.update()
                name = book.tab(tab, "text")
                for problem in _problems(root):
                    complaints.append(f"[{language}/{name}] {problem}")

        # Drugie przejście przez Analizę z wykresem, który nie używa tła
        # w barwach widma: obok wyszarzonego przełącznika dochodzi wtedy
        # wyjaśnienie, a to najdłuższy napis w tym rzędzie — po niemiecku
        # mógłby zepchnąć przyciski poza okno.
        app.chart1_var.set(t("chart_ra_r9"))
        app.chart2_var.set(t("chart_none"))
        for book in _notebooks(root, []):
            for tab in book.tabs():
                if book.tab(tab, "text") != t("tab_analysis"):
                    continue
                book.select(tab)
                for _ in range(4):
                    root.update()
                for problem in _problems(root):
                    complaints.append(f"[{language}/{t('tab_analysis')}+tło] {problem}")
    finally:
        app.stop_ui_queue()
        try:
            root.update()
        except tk.TclError:
            pass
        root.destroy()
        katalog.cleanup()
        set_language("pl")
    return complaints


def test_every_control_fits_in_every_tab_and_language() -> None:
    complaints: list[str] = []
    for language in LANGUAGES:
        complaints.extend(_check_language(language))
    assert not complaints, "Elementy nie mieszczą się:\n  " + "\n  ".join(complaints)


if __name__ == "__main__":
    test_every_control_fits_in_every_tab_and_language()
    print("OK - wszystkie zakladki i jezyki miesza sie w oknie.")
