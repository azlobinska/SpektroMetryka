"""Start przez ekran powitalny — tak, jak uruchamia się zbudowany program.

Wszystkie pozostałe testy tworzą okno wprost przez `tk.Tk()`. Zbudowany program
robi to inaczej: najpierw pokazuje ekran wyboru języka, dopiero potem buduje
okno główne i zamyka ten pierwszy. Ekran powitalny powstaje pierwszy, więc jest
dla biblioteki tkinter oknem domyślnym, a jego zamknięcie kasuje ten wskaźnik.
Każda zmienna tworzona później — a tworzy je zakładka Styl przy każdym wczytanym
widmie, karta porównania i okno archiwum — kończyła się wtedy błędem
„Too early to create variable: no default root window". Program otwierał się
poprawnie i psuł dopiero przy pierwszym wczytaniu plików, więc żaden test
działający na jednym oknie nie mógł tego zobaczyć.

Uruchomienie samodzielne:
    python tests/test_startup_path.py
"""
from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import spektrometryka.gui as gui  # noqa: E402
from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402
from spektrometryka.startup import close_splash  # noqa: E402

_DANE = Path(__file__).resolve().parent.parent.parent / "zestaw 1"


def _spektra(ile: int) -> list[Path]:
    return [p for p in sorted(_DANE.glob("*.txt")) if not p.name.startswith("CK")][:ile]


def _jak_program():
    """Odtwarza kolejność z `run_gui.py`: ekran powitalny, okno główne, zamknięcie."""
    try:
        splash = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    splash.withdraw()
    root = tk.Tk()
    app = SpektroMetrykaApp(root)
    close_splash(splash)
    gui._ustaw_okno_domyslne(root)
    return root, app


def test_loading_files_works_after_the_splash_screen_closes() -> None:
    built = _jak_program()
    if built is None:
        print("POMINIETO - brak dostepnego pulpitu")
        return
    root, app = built
    try:
        pliki = _spektra(3)
        assert pliki, "brak danych pomiarowych do testu"

        # To wywołanie tworzy zmienne tkinter dla każdego widma w zakładce Styl
        wczytane = app._load_paths(pliki)
        for _ in range(3):
            root.update()
        assert wczytane == len(pliki), f"wczytano {wczytane} z {len(pliki)}"
        assert len(app._files_list_keys) == len(pliki), "lista plików pusta"
    finally:
        app.stop_ui_queue()
        try:
            root.update()
        except tk.TclError:
            pass
        root.destroy()


def test_the_whole_window_still_works_after_the_splash_closes() -> None:
    """Zakładki tworzące zmienne po starcie: Styl, Porównanie, wykresy."""
    built = _jak_program()
    if built is None:
        return
    root, app = built
    try:
        app._load_paths(_spektra(4))
        app.select_all()
        for _ in range(3):
            root.update()

        app.odswiez_wykres()
        app._odswiez_widok_analizy()
        app.odswiez_karte_porownania()
        app.chart2_var.set(t("chart_integral_fwhm"))
        for _ in range(3):
            root.update()

        assert len(app.analysis_figure.axes) >= 1, "panel Analiza nic nie narysował"
        assert app._comparison_body is not None, "karta Porównanie się nie zbudowała"
    finally:
        app.stop_ui_queue()
        try:
            root.update()
        except tk.TclError:
            pass
        root.destroy()


def _znajdz_widget(root, klasa: str, zmienna) -> object | None:
    """Szuka widgetu powiązanego z podaną zmienną."""
    znalezione = []

    def obejdz(widget) -> None:
        if widget.winfo_class() == klasa:
            try:
                if str(widget.cget("variable" if klasa == "TCheckbutton"
                                   else "textvariable")) == str(zmienna):
                    znalezione.append(widget)
            except tk.TclError:
                pass
        for dziecko in widget.winfo_children():
            obejdz(dziecko)

    obejdz(root)
    return znalezione[0] if znalezione else None


def test_clicking_the_controls_actually_changes_what_the_program_sees() -> None:
    """Kliknięcie w widget musi zmieniać zmienną, którą czyta program.

    Zmienne tkinter tworzone bez wskazania okna trafiały do okna domyślnego,
    czyli do ekranu powitalnego — a widgety powstawały w oknie głównym. To dwa
    osobne interpretery Tcl, więc widget zmieniał swoją kopię zmiennej, a program
    czytał tę drugą, która nigdy się nie ruszała. Wybór wykresu i przełącznik tła
    nie robiły wtedy nic, a nie było po tym żadnego śladu: żadnego wyjątku,
    żadnego komunikatu, po prostu stary rysunek.
    """
    built = _jak_program()
    if built is None:
        return
    root, app = built
    try:
        app._load_paths(_spektra(4))
        app.select_all()
        app.plot_notebook.select(1)
        for _ in range(4):
            root.update()

        pole = _znajdz_widget(root, "TCombobox", app.chart1_var)
        assert pole is not None, "nie znalazłam listy wyboru pierwszego wykresu"

        docelowy = t("chart_ra_r9")
        pole.current(list(pole.cget("values")).index(docelowy))
        pole.event_generate("<<ComboboxSelected>>")
        for _ in range(4):
            root.update()

        assert app.chart1_var.get() == docelowy, (
            f"program nie widzi wyboru z listy: widget ma {pole.get()!r}, "
            f"a zmienna {app.chart1_var.get()!r}"
        )
        tytuly = [a.get_title(loc="left") for a in app.analysis_figure.axes]
        assert docelowy in tytuly, f"wykres się nie zmienił, tytuły: {tytuly}"

        # Przełącznik tła — ta sama pułapka
        przelacznik = _znajdz_widget(root, "TCheckbutton", app.spectral_background)
        assert przelacznik is not None, "nie znalazłam przełącznika tła"
        przed = app.spectral_background.get()
        przelacznik.invoke()
        for _ in range(4):
            root.update()
        assert app.spectral_background.get() != przed, (
            "kliknięcie w przełącznik tła nie zmieniło stanu widzianego przez program"
        )
    finally:
        app.stop_ui_queue()
        try:
            root.update()
        except tk.TclError:
            pass
        root.destroy()


def test_every_variable_belongs_to_the_main_window() -> None:
    """Każda zmienna tkinter musi należeć do okna głównego.

    To jest ta zasada, której złamanie kosztowało najwięcej: zmienna bez
    wskazanego okna trafia do okna domyślnego, a przy starcie przez ekran
    powitalny jest nim ten ekran. Widget z okna głównego zmieniał wtedy swoją
    kopię zmiennej, program czytał drugą i nic nie działało — bez śladu w logu.
    Sprawdzam wprost, do którego interpretera Tcl należy każda z nich.
    """
    built = _jak_program()
    if built is None:
        return
    root, app = built
    try:
        app._load_paths(_spektra(2))
        for _ in range(2):
            root.update()

        obce = []
        for nazwa, wartosc in vars(app).items():
            if isinstance(wartosc, tk.Variable) and wartosc._tk is not root.tk:
                obce.append(nazwa)
        assert not obce, (
            "te zmienne należą do innego okna niż główne, więc widgety nie będą "
            f"ich zmieniać: {obce}"
        )

        # Okno główne przejmuje też rolę domyślnego — dla kodu bibliotek,
        # który tworzy własne zmienne bez wskazania okna
        assert getattr(tk, "_default_root", None) is root, (
            "okno główne nie zostało oknem domyślnym"
        )
    finally:
        app.stop_ui_queue()
        try:
            root.update()
        except tk.TclError:
            pass
        root.destroy()


if __name__ == "__main__":
    set_language("pl")
    test_loading_files_works_after_the_splash_screen_closes()
    test_the_whole_window_still_works_after_the_splash_closes()
    test_clicking_the_controls_actually_changes_what_the_program_sees()
    test_every_variable_belongs_to_the_main_window()
    print("OK - start przez ekran powitalny dziala.")
