"""Okno archiwum: układ, zamykanie i filtry.

Okno przez długi czas nie było w ogóle sprawdzane. Przy zwężeniu znikał pasek
przewijania tabeli oraz część przycisków — w wersji niemieckiej między innymi
„Usuń". Okno nie miało też minimalnego rozmiaru, więc dawało się zwinąć do
kilku pikseli.

Uruchomienie samodzielne:
    python tests/test_archive_window.py
"""
from __future__ import annotations

import sys
import tempfile
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka.archive import ArchiveStore  # noqa: E402
from spektrometryka.gui import SpektroMetrykaApp, _valid_date  # noqa: E402
from spektrometryka.i18n import set_language  # noqa: E402

LANGUAGES = ("pl", "en", "de")

# Rozmiar mniejszy niż domyślny — na nim ujawniały się zniknięcia
_CRAMPED = "560x300"

WATCHED = ("TButton", "TEntry", "TScrollbar")
SLACK = 2


def _open(language: str, entries: int = 2):
    set_language(language)
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    folder = tempfile.mkdtemp()
    app = SpektroMetrykaApp(root)
    app.archive_store = ArchiveStore(Path(folder) / "a.db")
    for index in range(entries):
        app.archive_store.save_measurement(
            name=f"Pomiar {index}", comment="opis", output_dir=folder,
            config={}, file_paths=["a.txt"], selected_paths=[],
        )
    for _ in range(3):
        root.update()
    app.open_archive_window()
    for _ in range(4):
        root.update()
    return root, app


def _teardown(root: tk.Tk, app: SpektroMetrykaApp) -> None:
    app.stop_ui_queue()
    try:
        root.update()
    except tk.TclError:
        pass
    root.destroy()
    set_language("pl")


def _hidden_or_clipped(window) -> list[str]:
    problems: list[str] = []

    def walk(widget) -> None:
        for child in widget.winfo_children():
            if child.winfo_class() in WATCHED:
                label = child.winfo_class()
                try:
                    if child.cget("text"):
                        label += f" {child.cget('text')!r}"
                except Exception:
                    pass
                if not child.winfo_ismapped():
                    problems.append(f"{label} — zniknął z widoku")
                elif child.winfo_width() < child.winfo_reqwidth() - SLACK:
                    problems.append(
                        f"{label} — {child.winfo_width()} px zamiast "
                        f"{child.winfo_reqwidth()} px")
            walk(child)

    walk(window)
    return problems


def test_nothing_disappears_when_the_window_is_cramped() -> None:
    complaints: list[str] = []
    for language in LANGUAGES:
        built = _open(language)
        if built is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = built
        try:
            window = app.archive_window
            window.geometry(_CRAMPED)
            for _ in range(4):
                root.update()
            complaints.extend(
                f"[{language}] {problem}" for problem in _hidden_or_clipped(window)
            )
        finally:
            _teardown(root, app)

    assert not complaints, "W oknie archiwum:\n  " + "\n  ".join(complaints)


def test_window_keeps_a_usable_minimum_size() -> None:
    built = _open("pl")
    if built is None:
        return
    root, app = built
    try:
        width, height = app.archive_window.minsize()
        assert width > 400 and height > 200, (
            f"Okno da się zwinąć do {width}x{height} px"
        )
    finally:
        _teardown(root, app)


def test_escape_closes_the_window_and_it_reopens() -> None:
    built = _open("pl")
    if built is None:
        return
    root, app = built
    try:
        window = app.archive_window
        window.focus_force()
        root.update()
        window.event_generate("<Escape>", when="now")
        root.update()
        assert app.archive_window is None, "Escape nie zamknął okna archiwum"

        app.open_archive_window()
        root.update()
        assert app.archive_window is not None, "Okna nie da się otworzyć ponownie"
        assert app.archive_tree is not None, "Tabela nie została odtworzona"
    finally:
        _teardown(root, app)


def test_unreadable_date_does_not_silently_empty_the_list() -> None:
    """Zła data pomijała wszystkie wpisy bez słowa wyjaśnienia."""
    built = _open("pl", entries=3)
    if built is None:
        return
    root, app = built
    try:
        assert len(app.archive_tree.get_children()) == 3

        app.archive_date_from.set("01/02/2024")
        app.odswiez_liste_archiwum()
        root.update()
        assert len(app.archive_tree.get_children()) == 3, (
            "Nieczytelna data wyczyściła listę zamiast zostać pominięta"
        )

        app.archive_date_from.set("2099-01-01")
        app.odswiez_liste_archiwum()
        root.update()
        assert len(app.archive_tree.get_children()) == 0, (
            "Poprawna data spoza zakresu powinna odfiltrować wpisy"
        )
    finally:
        _teardown(root, app)


def test_unreadable_file_list_shows_a_question_mark_not_zero() -> None:
    """Wpis z uszkodzoną listą plików nie może pokazywać „0 plików".

    Zero w tej kolumnie czyta się jako stwierdzenie: ten przebieg nie miał
    plików. Gdy listy nie da się odczytać, nikt tego nie policzył — kolumna ma
    o tym mówić, a sam wpis zostać na liście, bo widma trzyma osobno i wciąż
    może się otworzyć.
    """
    built = _open("pl", entries=2)
    if built is None:
        return
    root, app = built
    try:
        import sqlite3

        with sqlite3.connect(app.archive_store.db_path) as conn:
            conn.execute(
                "UPDATE measurements SET file_paths_json = ? WHERE id = "
                "(SELECT MIN(id) FROM measurements)",
                ("[to nie jest JSON",),
            )
        app.odswiez_liste_archiwum()
        root.update()

        wiersze = app.archive_tree.get_children()
        assert len(wiersze) == 2, (
            f"uszkodzony wpis wypadł z listy zamiast zostać: {len(wiersze)} wierszy"
        )
        kolumna_plikow = [str(app.archive_tree.item(w)["values"][4]) for w in wiersze]
        assert "?" in kolumna_plikow, (
            f"uszkodzona lista plików pokazuje {kolumna_plikow}, a nie znak zapytania"
        )
    finally:
        _teardown(root, app)


def test_selection_survives_a_refresh() -> None:
    """Po zmianie nazwy wpis ma pozostać zaznaczony.

    Odświeżenie budowało tabelę od nowa z pustym zaznaczeniem, więc kolejne
    polecenie wykonane na „tym samym" wpisie po cichu nic nie robiło —
    użytkownik zmieniał nazwę, klikał „Edytuj komentarz" i nic się nie działo.
    """
    from tkinter import messagebox, simpledialog

    built = _open("pl", entries=3)
    if built is None:
        return
    root, app = built

    prawdziwy_info = messagebox.showinfo
    prawdziwy_string = simpledialog.askstring
    messagebox.showinfo = lambda *a, **k: "ok"
    try:
        wiersze = app.archive_tree.get_children()
        app.archive_tree.selection_set(wiersze[1])
        przed = app._selected_archive_entry()
        assert przed is not None

        simpledialog.askstring = lambda *a, **k: "Nazwa po zmianie"
        app.rename_archive_entry()
        root.update()

        po = app._selected_archive_entry()
        assert po is not None, "Zaznaczenie zniknęło po zmianie nazwy"
        assert po.id == przed.id, "Zaznaczenie przeskoczyło na inny wpis"
        assert po.name == "Nazwa po zmianie"

        simpledialog.askstring = lambda *a, **k: "Komentarz po zmianie"
        app.edit_archive_comment()
        root.update()

        zapisane = {w.id: w.comment for w in app.archive_store.list_measurements()}
        assert zapisane[przed.id] == "Komentarz po zmianie", (
            "Edycja komentarza nie zadziałała po wcześniejszej zmianie nazwy"
        )
    finally:
        messagebox.showinfo = prawdziwy_info
        simpledialog.askstring = prawdziwy_string
        _teardown(root, app)


def test_selection_disappears_when_the_entry_is_filtered_out() -> None:
    """Wpis odfiltrowany nie może pozostać zaznaczony — nie ma go na liście."""
    built = _open("pl", entries=3)
    if built is None:
        return
    root, app = built
    try:
        # Wiersz wybieram po nazwie, nie po numerze: lista zaczyna się od
        # najnowszego wpisu, więc numer wiersza nic nie mówi o tym, który to wpis
        do_zaznaczenia = [
            wiersz for wiersz in app.archive_tree.get_children()
            if app.archive_tree.item(wiersz)["values"][2] != "Pomiar 0"
        ]
        assert do_zaznaczenia, "brak wpisu, który filtr mógłby odrzucić"
        app.archive_tree.selection_set(do_zaznaczenia[0])

        app.archive_search.set("Pomiar 0")
        app.odswiez_liste_archiwum()
        root.update()

        assert len(app.archive_tree.get_children()) == 1
        assert not app.archive_tree.selection(), (
            "Zaznaczenie wskazuje wpis, którego nie ma na liście"
        )
    finally:
        _teardown(root, app)


def test_details_are_translated() -> None:
    """Okno szczegółów miało etykiety wpisane po polsku na sztywno."""
    from tkinter import messagebox

    zebrane: list[str] = []
    prawdziwy = messagebox.showinfo
    messagebox.showinfo = lambda title, message, **k: zebrane.append(message) or "ok"
    try:
        for language, obce in (("en", "Nazwa:"), ("de", "Komentarz:")):
            built = _open(language, entries=1)
            if built is None:
                return
            root, app = built
            try:
                app.archive_tree.selection_set(app.archive_tree.get_children()[0])
                zebrane.clear()
                app.show_archive_details()
                assert zebrane, "Okno szczegółów nic nie pokazało"
                assert obce not in zebrane[0], (
                    f"W wersji '{language}' pojawia się polska etykieta {obce!r}"
                )
            finally:
                _teardown(root, app)
    finally:
        messagebox.showinfo = prawdziwy


def test_date_validation_accepts_only_the_documented_format() -> None:
    assert _valid_date("") == ("", True)
    assert _valid_date("  ") == ("", True)
    assert _valid_date("2024-03-15") == ("2024-03-15", True)
    assert _valid_date(" 2024-03-15 ") == ("2024-03-15", True)
    assert _valid_date("15.03.2024")[1] is False
    assert _valid_date("2024-13-01")[1] is False
    assert _valid_date("wczoraj")[1] is False


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - okno archiwum trzyma sie kupy.")
