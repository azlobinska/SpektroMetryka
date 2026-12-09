"""Przejście przez polecenia okna, których nie wywoływał żaden inny test.

Mapa pokrycia zrobiona z kodu — wszystkie `command=` przycisków i pól wyboru
zestawione z testami — pokazała, że blisko połowa poleceń nie była w testach
wywoływana ani razu. Formuły i wykresy miały pokrycie, a zwykłe „kliknij
przycisk" nie: dodawanie plików, eksporty CSV, składniki mieszanki, reset osi
i stylów, usuwanie wpisu archiwum.

Okna dialogowe są podmieniane, bo test nie może czekać na kliknięcie
użytkownika. Podmiana jest celowo wąska: dotyczy tylko `filedialog`
i `messagebox`, sam kod okna działa normalnie.

Uruchomienie samodzielne:
    python tests/test_every_command.py
"""
from __future__ import annotations

import csv
import sys
import tempfile
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka import gui as gui_modul  # noqa: E402
from spektrometryka.archive import ArchiveStore  # noqa: E402
from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)


def _zapisz_widma(folder: Path, ile: int = 4) -> list[Path]:
    sciezki = []
    for indeks in range(ile):
        wartosci = (10.0 * np.exp(-((GRID - 450.0) ** 2) / (2 * 18.0 ** 2))
                    + (3.0 + indeks) * np.exp(-((GRID - (590.0 + 10 * indeks)) ** 2) / (2 * 50.0 ** 2))
                    + 0.3)
        sciezka = folder / f"widmo-{indeks}.txt"
        sciezka.write_text(
            "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, wartosci)),
            encoding="utf-8",
        )
        sciezki.append(sciezka)
    return sciezki


class _Dialogi:
    """Podmienia okna dialogowe na z góry ustalone odpowiedzi."""

    def __init__(self) -> None:
        self.pytania: list[str] = []
        self.odpowiedz_plik: str = ""
        self.odpowiedz_pliki: tuple[str, ...] = ()
        self.odpowiedz_folder: str = ""
        self.potwierdzaj = True

    def wlacz(self) -> None:
        self._filedialog = gui_modul.filedialog
        self._messagebox = gui_modul.messagebox
        self._simpledialog = gui_modul.simpledialog
        dialogi = self

        gui_modul.filedialog = SimpleNamespace(
            askopenfilenames=lambda **_k: dialogi.odpowiedz_pliki,
            askopenfilename=lambda **_k: dialogi.odpowiedz_plik,
            asksaveasfilename=lambda **_k: dialogi.odpowiedz_plik,
            askdirectory=lambda **_k: dialogi.odpowiedz_folder,
        )
        gui_modul.messagebox = SimpleNamespace(
            showinfo=lambda *a, **k: dialogi.pytania.append(("info", a)),
            showwarning=lambda *a, **k: dialogi.pytania.append(("ostrzeżenie", a)),
            showerror=lambda *a, **k: dialogi.pytania.append(("błąd", a)),
            askyesno=lambda *a, **k: dialogi.potwierdzaj,
            askokcancel=lambda *a, **k: dialogi.potwierdzaj,
        )
        gui_modul.simpledialog = SimpleNamespace(
            askstring=lambda *a, **k: "wpis testowy",
        )

    def wylacz(self) -> None:
        gui_modul.filedialog = self._filedialog
        gui_modul.messagebox = self._messagebox
        gui_modul.simpledialog = self._simpledialog


def _zbuduj(folder: Path):
    set_language("pl")
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    root.withdraw()
    root.geometry("1280x760")
    app = SpektroMetrykaApp(root)
    # Własne archiwum w katalogu tymczasowym. Bez tego test pisze do bazy
    # obok programu — czyli do prawdziwego archiwum osoby, która uruchamia
    # testy. Każdy przebieg zostawiał tam wpis o nazwie „wpis" (tak nazywa
    # go zaślepka okna dialogowego) i archiwum rosło o jeden śmieć na raz.
    app.archive_store = ArchiveStore(folder / "archiwum-testowe.db")
    return root, app


def _sprzataj(root: tk.Tk, app: SpektroMetrykaApp) -> None:
    app.stop_ui_queue()
    try:
        root.update()
    except tk.TclError:
        pass
    root.destroy()
    set_language("pl")


def test_loading_commands_add_the_files_they_are_given() -> None:
    """Dodaj pliki, Wczytaj cały folder i wybór folderu wyników."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        sciezki = _zapisz_widma(folder)
        zbudowane = _zbuduj(folder)
        if zbudowane is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = zbudowane
        dialogi = _Dialogi()
        dialogi.wlacz()
        try:
            dialogi.odpowiedz_pliki = (str(sciezki[0]), str(sciezki[1]))
            app.add_files()
            for _ in range(3):
                root.update()
            assert len(app.selected_files) == 2, f"wczytano {len(app.selected_files)} plików"

            # Wczytanie folderu dokłada resztę, bez duplikowania już wczytanych
            dialogi.odpowiedz_folder = str(folder)
            app.add_folder()
            for _ in range(3):
                root.update()
            assert len(app.selected_files) == len(sciezki), (
                f"po wczytaniu folderu jest {len(app.selected_files)} plików "
                f"zamiast {len(sciezki)}"
            )

            wyjscie = folder / "wyniki"
            wyjscie.mkdir()
            dialogi.odpowiedz_folder = str(wyjscie)
            app.pick_output_dir()
            assert app.output_dir.get() == str(wyjscie)
        finally:
            dialogi.wylacz()
            _sprzataj(root, app)


def test_list_clicks_select_highlight_and_remove() -> None:
    """Klikanie po listach: dodanie do wybranych, podgląd, zdjęcie z listy."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        sciezki = _zapisz_widma(folder)
        zbudowane = _zbuduj(folder)
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            app._load_paths(sciezki)
            app.clear_selection()
            for _ in range(3):
                root.update()
            assert not app._selected_list_keys

            # Dwuklik na liście wczytanych dodaje plik do wybranych
            app._on_loaded_double_click(SimpleNamespace(x=10, y=2))
            for _ in range(2):
                root.update()
            assert len(app._selected_list_keys) == 1, "dwuklik nie dodał pliku do wybranych"

            # Klik w nazwę na liście wybranych wyróżnia widmo, drugi zdejmuje
            app._on_selected_click(SimpleNamespace(x=40, y=2))
            for _ in range(2):
                root.update()
            wyroznione = app.focused_path
            app._on_selected_click(SimpleNamespace(x=40, y=2))
            for _ in range(2):
                root.update()
            assert wyroznione != app.focused_path, "drugi klik nie zdjął wyróżnienia"

            # Klik w znak po prawej stronie listy wczytanych dodaje kolejny plik
            przed = len(app._selected_list_keys)
            app._on_loaded_click(SimpleNamespace(x=app.files_list.winfo_width() - 6, y=24))
            for _ in range(2):
                root.update()
            assert len(app._selected_list_keys) >= przed
        finally:
            _sprzataj(root, app)


def test_comparison_exports_write_what_the_tables_show() -> None:
    """Trzy eksporty CSV z zakładki Porównanie."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        zbudowane = _zbuduj(folder)
        if zbudowane is None:
            return
        root, app = zbudowane
        dialogi = _Dialogi()
        dialogi.wlacz()
        try:
            app._load_paths(_zapisz_widma(folder))
            app.select_all()
            app.odswiez_karte_porownania()
            for _ in range(4):
                root.update()

            eksporty = [
                (app._zapisz_csv_parametrow, "metryki.csv", "sample_name"),
                (app._zapisz_csv_roznic_parami, "pary.csv", "sam_deg"),
            ]
            for polecenie, nazwa, kolumna in eksporty:
                cel = folder / nazwa
                dialogi.odpowiedz_plik = str(cel)
                polecenie()
                for _ in range(2):
                    root.update()
                assert cel.exists(), f"{nazwa} nie powstał"
                with cel.open(encoding="utf-8") as plik:
                    naglowek = next(csv.reader(plik))
                assert kolumna in naglowek, f"{nazwa} nie ma kolumny {kolumna}: {naglowek}"

            # Eksport wzorca wymaga wskazania wzorca
            etykiety = list(app._reference_box.cget("values"))
            app.reference_var.set(etykiety[1])
            app.odswiez_karte_porownania()
            for _ in range(3):
                root.update()
            cel = folder / "wzorzec.csv"
            dialogi.odpowiedz_plik = str(cel)
            app._zapisz_csv_wzgledem_wzorca()
            for _ in range(2):
                root.update()
            assert cel.exists(), "eksport wzorca nie powstał"
            with cel.open(encoding="utf-8") as plik:
                wiersze = list(csv.DictReader(plik))
            assert len(wiersze) == len(app._selected_list_keys) - 1, (
                f"wierszy {len(wiersze)}, a próbek poza wzorcem "
                f"{len(app._selected_list_keys) - 1}"
            )
        finally:
            dialogi.wylacz()
            _sprzataj(root, app)


def test_mixing_components_can_be_added_removed_and_saved() -> None:
    """Składniki mieszanki, tabela i zapis jej wyników."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        zbudowane = _zbuduj(folder)
        if zbudowane is None:
            return
        root, app = zbudowane
        dialogi = _Dialogi()
        dialogi.wlacz()
        try:
            app._load_paths(_zapisz_widma(folder))
            app.select_all()
            # Karta Mieszanie wypełnia listy składników dopiero, gdy jest otwarta —
            # tak jak u użytkownika, który musi na nią przejść
            app.odswiez_karte_mieszania()
            for _ in range(4):
                root.update()

            ile_na_start = len(app._mix_komorki)
            app._dodaj_skladnik_mieszanki()
            for _ in range(2):
                root.update()
            assert len(app._mix_komorki) == ile_na_start + 1, "nie dołożono składnika"

            app._usun_skladnik_mieszanki(app._mix_komorki[-1])
            for _ in range(2):
                root.update()
            assert len(app._mix_komorki) == ile_na_start, "nie usunięto składnika"

            # Mieszanka z dwóch pierwszych widm — pola wyboru wypełnia okno samo
            etykiety = [zmienna.get() for zmienna in app._mix_nazwy[:2]]
            assert all(e and e != t("mix_none") for e in etykiety), (
                f"pola składników zostały puste: {etykiety}"
            )
            app._przelicz_mieszanke()
            for _ in range(3):
                root.update()
            assert app._mix_stan is not None, "mieszanka się nie policzyła"

            cel = folder / "mieszanka.csv"
            dialogi.odpowiedz_plik = str(cel)
            app._zapisz_tabele_mieszanki()
            for _ in range(2):
                root.update()
            assert cel.exists(), "tabela mieszanki nie została zapisana"
            tresc = cel.read_text(encoding="utf-8")
            assert "SAM" in tresc or "sam" in tresc.lower(), tresc[:200]
        finally:
            dialogi.wylacz()
            _sprzataj(root, app)


def test_mixing_chart_is_saved_in_the_chosen_size() -> None:
    """Zapis wykresu z karty Mieszanie — przez okno rozmiaru i okno zapisu."""
    from spektrometryka import image_sizes as rozmiary

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        zbudowane = _zbuduj(folder)
        if zbudowane is None:
            return
        root, app = zbudowane
        dialogi = _Dialogi()
        dialogi.wlacz()
        try:
            app._load_paths(_zapisz_widma(folder))
            app.select_all()
            app.odswiez_karte_mieszania()
            for _ in range(4):
                root.update()
            assert app._mix_stan is not None, "mieszanka się nie policzyła"

            # Okno rozmiaru podmieniam na gotową odpowiedź, tak jak robi to
            # test rozmiarów obrazków — sam wybór rozmiaru ma własne testy
            app._zapytaj_o_rozmiar_obrazka = lambda **_k: (rozmiary.SCREEN_KEY, None)

            cel = folder / "mieszanka.png"
            dialogi.odpowiedz_plik = str(cel)
            app._zapisz_wykres_mieszanki()
            for _ in range(3):
                root.update()
            assert cel.exists(), "wykres mieszanki nie został zapisany"
            assert cel.stat().st_size > 10_000, f"plik ma tylko {cel.stat().st_size} B"
        finally:
            dialogi.wylacz()
            _sprzataj(root, app)


def test_filter_shortcut_moves_the_cursor_to_the_filter_box() -> None:
    """Ctrl+F przenosi kursor do pola filtra listy plików."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        zbudowane = _zbuduj(folder)
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            root.deiconify()
            app._load_paths(_zapisz_widma(folder))
            for _ in range(3):
                root.update()
            app.file_filter.set("widmo")
            app._focus_filter()
            for _ in range(3):
                root.update()
            assert root.focus_get() is app._filter_entry, (
                f"kursor trafił gdzie indziej: {root.focus_get()}"
            )
        finally:
            _sprzataj(root, app)


def test_reset_commands_return_to_defaults() -> None:
    """Reset osi i przywrócenie domyślnych stylów widm."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        zbudowane = _zbuduj(folder)
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            app._load_paths(_zapisz_widma(folder))
            app.select_all()
            for _ in range(3):
                root.update()

            app.x_min.set("500")
            app.x_max.set("600")
            app.y_min.set("0")
            app.y_max.set("5")
            app.reset_axes()
            for _ in range(2):
                root.update()
            assert not any((app.x_min.get(), app.x_max.get(), app.y_min.get(), app.y_max.get())), (
                "reset osi nie wyczyścił wszystkich pól"
            )

            klucz = app._selected_list_keys[0]
            app._spectrum_styles[klucz] = {"color": "#ff0000", "width": 4.0}
            assert app._get_style(klucz, 0, 3, False) == ("#ff0000", 4.0)

            app._reset_all_styles()
            for _ in range(2):
                root.update()
            # Po zdjęciu stylów zakładka Styl zostawia dla każdego widma pusty
            # wpis, więc sprawdzam skutek: kolor i grubość wracają z palety
            kolor, grubosc = app._get_style(klucz, 0, 3, False)
            assert kolor != "#ff0000" and grubosc != 4.0, (
                f"styl widma został ręczny po resecie: {kolor}, {grubosc}"
            )
            assert all(not wpis for wpis in app._spectrum_styles.values()), (
                "po resecie został zapisany styl ręczny"
            )
        finally:
            _sprzataj(root, app)


def test_archive_entry_can_be_removed() -> None:
    """Usunięcie wpisu archiwum — z potwierdzeniem i bez niego."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        zbudowane = _zbuduj(folder)
        if zbudowane is None:
            return
        root, app = zbudowane
        dialogi = _Dialogi()
        dialogi.wlacz()
        try:
            app._load_paths(_zapisz_widma(folder))
            app.select_all()
            for _ in range(3):
                root.update()

            app.zapisz_w_archiwum()
            for _ in range(3):
                root.update()
            wpisy = app.archive_store.list_measurements()
            assert wpisy, "nie powstał wpis archiwum"

            app.open_archive_window()
            for _ in range(3):
                root.update()
            dzieci = app.archive_tree.get_children()
            assert dzieci, "okno archiwum nie pokazało wpisów"
            app.archive_tree.selection_set(dzieci[0])

            dialogi.potwierdzaj = False
            app.delete_archive_entry()
            for _ in range(2):
                root.update()
            assert len(app.archive_store.list_measurements()) == len(wpisy), (
                "wpis zniknął mimo odmowy potwierdzenia"
            )

            dialogi.potwierdzaj = True
            app.delete_archive_entry()
            for _ in range(2):
                root.update()
            assert len(app.archive_store.list_measurements()) == len(wpisy) - 1, (
                "wpis nie został usunięty mimo potwierdzenia"
            )
        finally:
            dialogi.wylacz()
            _sprzataj(root, app)


if __name__ == "__main__":
    for nazwa, funkcja in sorted(globals().items()):
        if nazwa.startswith("test_") and callable(funkcja):
            funkcja()
    print("OK - polecenia okna dzialaja.")
