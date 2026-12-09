"""Klikalne znaki przy wpisach list plików.

Dodawanie do wybranych dwuklikiem i usuwanie klawiszem Delete były
nieintuicyjne — nic na liście ich nie zdradzało. Przy każdym wpisie stoi więc
✓ (lista wczytanych) albo ✕ (lista wybranych). Test klika w te znaki zdarzeniami
myszy, tak jak użytkownik, i pilnuje, żeby kolumna znaków nie rozjechała się
z listą: ten sam zestaw wierszy, to samo przewinięcie, to samo zaznaczenie.

Uruchomienie samodzielne:
    python tests/test_file_list_buttons.py
"""
from __future__ import annotations

import itertools
import sys
import tempfile
import tkinter as tk
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka.gui import (  # noqa: E402
    _ZNACZNIK_DODAJ,
    _ZNACZNIK_SPOCZYNEK,
    _TEKST_WYBRANEGO,
    SpektroMetrykaApp,
)
from spektrometryka.i18n import set_language, t  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)

# Każde kliknięcie dostaje czas o sekundę późniejszy od poprzedniego — inaczej
# Tk uznałby dwa kliknięcia w ten sam znak za dwuklik
_CZAS = itertools.count(1_000_000, 1_000)


def _build(folder: Path, ile: int):
    set_language("pl")
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    root.geometry("1400x900+0+0")
    app = SpektroMetrykaApp(root)
    sciezki = []
    for indeks in range(ile):
        values = 10.0 * np.exp(-((GRID - (450.0 + indeks * 7.0)) ** 2) / (2 * 30.0 ** 2))
        sciezka = folder / f"widmo-{indeks:02d}.txt"
        sciezka.write_text(
            "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, values)),
            encoding="utf-8",
        )
        sciezki.append(sciezka)
    app._load_paths(sciezki)
    for _ in range(5):
        root.update()
    return root, app, sciezki


def _teardown(root: tk.Tk, app: SpektroMetrykaApp) -> None:
    app.stop_ui_queue()
    try:
        root.update()
    except tk.TclError:
        pass
    root.destroy()


def _punkt(root: tk.Tk, lista, wiersz: int) -> tuple[int, int]:
    lista.see(wiersz)
    root.update()
    kolumna = lista.znaczniki
    ramka = kolumna.bbox(wiersz)
    assert ramka, f"Znak w wierszu {wiersz} nie jest widoczny"
    return kolumna.winfo_width() // 2, ramka[1] + ramka[3] // 2


def _kliknij(root: tk.Tk, lista, wiersz: int, puszczony: int | None = None) -> None:
    kolumna = lista.znaczniki
    x, y = _punkt(root, lista, wiersz)
    czas = next(_CZAS)
    kolumna.event_generate("<Motion>", x=x, y=y, time=czas)
    kolumna.event_generate("<Button-1>", x=x, y=y, time=czas + 10)
    if puszczony is not None:
        _x, y = _punkt(root, lista, puszczony)
    kolumna.event_generate("<ButtonRelease-1>", x=x, y=y, time=czas + 20)
    root.update()


def _kolor(lista, wiersz: int) -> str:
    return str(lista.znaczniki.itemcget(wiersz, "foreground"))


def _kolumny_zgodne(lista, znak: str) -> None:
    assert lista.size() == lista.znaczniki.size(), (
        f"Lista ma {lista.size()} wierszy, a kolumna znaków {lista.znaczniki.size()}"
    )
    znaki = set(lista.znaczniki.get(0, tk.END))
    assert znaki <= set(znak), f"W kolumnie znaków są {znaki}, a wolno tylko {znak!r}"


def test_every_entry_has_its_mark_and_the_columns_stay_in_step() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp), 3)
        if built is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app, _sciezki = built
        try:
            _kolumny_zgodne(app.files_list, "✓+")
            assert app.files_list.size() == 3
            _kolumny_zgodne(app.selected_list, "✕")

            app.select_all()
            root.update()
            _kolumny_zgodne(app.selected_list, "✕")
            assert app.selected_list.size() == 3
            assert all(_kolor(app.files_list, w) == _ZNACZNIK_DODAJ for w in range(3)), (
                "Po „Zaznacz wszystkie” haczyki wczytanych nie pokazują, że pliki są wybrane"
            )
            # Sam kolor małego znaku łatwo przeoczyć — wybrany plik ma ✓ i zieloną nazwę
            assert list(app.files_list.znaczniki.get(0, tk.END)) == ["✓"] * 3, (
                "Wybrane pliki nie mają haczyka ✓"
            )
            assert all(str(app.files_list.itemcget(w, "foreground")) == _TEKST_WYBRANEGO
                       for w in range(3)), "Nazwy wybranych plików nie są zielone"
            assert not any(str(app.files_list.itemcget(w, "background")) for w in range(3)), (
                "Wiersze wybranych plików mają własne tło, a miały zostać bez tła"
            )
            assert str(app.selected_list.cget("foreground")) == _TEKST_WYBRANEGO, (
                "Nazwy na liście wybranych nie są zielone"
            )

            app.clear_selection()
            root.update()
            _kolumny_zgodne(app.selected_list, "✕")
            assert app.selected_list.size() == 0
            assert all(_kolor(app.files_list, w) == _ZNACZNIK_SPOCZYNEK for w in range(3))
            assert list(app.files_list.znaczniki.get(0, tk.END)) == ["+"] * 3, (
                "Niewybrane pliki nie mają znaku +"
            )
            assert all(str(app.files_list.itemcget(w, "foreground")) != _TEKST_WYBRANEGO
                       for w in range(3)), "Odznaczone pliki zostały z zieloną nazwą"

            # Filtr przebudowuje listę wczytanych — znaki muszą przebudować się z nią
            app.file_filter.set("widmo-01")
            root.update()
            _kolumny_zgodne(app.files_list, "✓+")
            assert app.files_list.size() == 1
            app.file_filter.set("")
            root.update()
            _kolumny_zgodne(app.files_list, "✓+")
        finally:
            _teardown(root, app)


def test_tick_adds_the_file_and_a_second_click_takes_it_back() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp), 3)
        if built is None:
            return
        root, app, sciezki = built
        try:
            _kliknij(root, app.files_list, 1)
            assert app._selected_list_keys == [str(sciezki[1])], (
                f"Haczyk nie dodał pliku: {app._selected_list_keys}"
            )
            assert list(app.selected_list.get(0, tk.END)) == [sciezki[1].name]
            # Zaraz po kliknięciu, z kursorem wciąż nad znakiem, kolor ma już
            # pokazywać nowy stan
            assert _kolor(app.files_list, 1) == _ZNACZNIK_DODAJ, (
                "Po kliknięciu haczyk nie zmienił koloru — wygląda, jakby nic się nie stało"
            )
            assert _kolor(app.files_list, 0) == _ZNACZNIK_SPOCZYNEK

            _kliknij(root, app.files_list, 1)
            assert app._selected_list_keys == [], "Drugie kliknięcie nie zdjęło pliku"
            assert _kolor(app.files_list, 1) == _ZNACZNIK_SPOCZYNEK

            # Wciśnięcie nad jednym znakiem i puszczenie nad innym niczego nie robi
            _kliknij(root, app.files_list, 0, puszczony=2)
            assert app._selected_list_keys == [], "Zjechanie kursorem nie odwołało kliknięcia"
        finally:
            _teardown(root, app)


def test_cross_removes_exactly_one_entry() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp), 4)
        if built is None:
            return
        root, app, sciezki = built
        try:
            app.select_all()
            app.focused_path = str(sciezki[2])
            root.update()

            _kliknij(root, app.selected_list, 0)
            assert app._selected_list_keys == [str(p) for p in sciezki[1:]], (
                f"✕ nie usunął pierwszego wpisu: {app._selected_list_keys}"
            )
            _kolumny_zgodne(app.selected_list, "✕")
            assert app.focused_path == str(sciezki[2]), (
                "Usunięcie innego widma zdjęło wyróżnienie"
            )
            assert _kolor(app.files_list, 0) == _ZNACZNIK_SPOCZYNEK, (
                "Usunięty z wybranych plik nadal ma zielony haczyk"
            )

            # Dwuklik w ✕: po pierwszym kliknięciu na miejsce usuniętego wskakuje
            # następny wpis, więc drugie kliknięcie nie może go zabrać
            x, y = _punkt(root, app.selected_list, 0)
            kolumna = app.selected_list.znaczniki
            czas = next(_CZAS)
            kolumna.event_generate("<Button-1>", x=x, y=y, time=czas)
            kolumna.event_generate("<ButtonRelease-1>", x=x, y=y, time=czas + 30)
            kolumna.event_generate("<Button-1>", x=x, y=y, time=czas + 120)
            kolumna.event_generate("<ButtonRelease-1>", x=x, y=y, time=czas + 150)
            root.update()
            assert app._selected_list_keys == [str(p) for p in sciezki[2:]], (
                f"Dwuklik w ✕ usunął więcej niż jeden wpis: {app._selected_list_keys}"
            )

            # Klik poniżej ostatniego wiersza nie jest kliknięciem w żaden znak
            ostatni = app.selected_list.size() - 1
            ramka = kolumna.bbox(ostatni)
            ponizej = ramka[1] + ramka[3] + 15
            if ponizej < kolumna.winfo_height():
                czas = next(_CZAS)
                kolumna.event_generate("<Button-1>", x=x, y=ponizej, time=czas)
                kolumna.event_generate("<ButtonRelease-1>", x=x, y=ponizej, time=czas + 20)
                root.update()
                assert len(app._selected_list_keys) == 2, "Klik w puste miejsce usunął wpis"
        finally:
            _teardown(root, app)


def test_marks_scroll_together_with_the_list() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp), 40)
        if built is None:
            return
        root, app, sciezki = built
        try:
            lista = app.files_list
            lista.yview_moveto(0.5)
            root.update()
            assert abs(lista.znaczniki.yview()[0] - lista.yview()[0]) < 1e-6, (
                "Kolumna znaków nie przewinęła się razem z listą"
            )

            # Kółko myszy nad samą kolumną znaków — lista ma pójść za nią
            lista.znaczniki.yview_moveto(0.25)
            root.update()
            assert abs(lista.znaczniki.yview()[0] - lista.yview()[0]) < 1e-6, (
                "Lista nie poszła za przewiniętą kolumną znaków"
            )

            # Po przewinięciu znak musi dotyczyć wpisu z tego samego wiersza
            widoczny = int(lista.nearest(lista.winfo_height() // 2))
            _kliknij(root, lista, widoczny)
            assert app._selected_list_keys == [app._files_list_keys[widoczny]], (
                "Po przewinięciu haczyk dodał inny plik niż ten w jego wierszu"
            )
        finally:
            _teardown(root, app)


def test_selection_highlight_spans_the_mark() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp), 3)
        if built is None:
            return
        root, app, _sciezki = built
        try:
            app.select_all()
            root.update()
            app.selected_list.selection_set(1)
            assert app.selected_list.znaczniki.curselection() == (1,), (
                "Podświetlenie wiersza urywa się przed znakiem ✕"
            )
            app.selected_list.selection_clear(0, tk.END)
            assert app.selected_list.znaczniki.curselection() == ()

            # Klawisz Delete działa jak dotąd
            app.selected_list.selection_set(0)
            app._on_selected_delete(None)
            assert app.selected_list.size() == app.selected_list.znaczniki.size() == 2
        finally:
            _teardown(root, app)


def test_spectrum_keeps_its_colour_when_others_come_and_go() -> None:
    """Kolor widma nie może zależeć od tego, co jeszcze jest wybrane.

    Kolor brał się z miejsca na liście wybranych, więc po usunięciu jednego
    widma wszystkie za nim zmieniały barwę, a po ponownym dodaniu wracało ono
    na koniec listy w innym kolorze niż przedtem. Na wykresie trudno wtedy
    śledzić, które widmo jest które.
    """
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp), 5)
        if built is None:
            return
        root, app, sciezki = built
        try:
            def kolory() -> dict[str, str]:
                app.odswiez_wykres()
                root.update()
                return {linia.get_label(): matplotlib.colors.to_hex(linia.get_color())
                        for linia in app.ax.get_lines()}

            # Wyróżnione widmo zawsze jest czerwone, a dodanie pliku haczykiem
            # je wyróżnia — tu sprawdzam wyłącznie kolory z palety
            app.focus_mode.set(False)
            app.select_all()
            przedtem = kolory()
            assert len(set(przedtem.values())) == 5, f"widma nie mają różnych kolorów: {przedtem}"

            kliknij_w = app._selected_list_keys.index(str(sciezki[1]))
            _kliknij(root, app.selected_list, kliknij_w)
            po_usunieciu = kolory()
            for sciezka in sciezki[2:]:
                assert po_usunieciu[sciezka.stem] == przedtem[sciezka.stem], (
                    f"{sciezka.stem} zmieniło kolor po usunięciu innego widma"
                )

            _kliknij(root, app.files_list, app._files_list_keys.index(str(sciezki[1])))
            po_powrocie = kolory()
            assert po_powrocie == przedtem, (
                f"po ponownym dodaniu kolory się rozjechały: {przedtem} -> {po_powrocie}"
            )

            # Te same kolory na wykresach zakładki Analiza
            from matplotlib.backends.backend_agg import FigureCanvasAgg
            from matplotlib.figure import Figure

            records = app._current_plot_records()
            figura = Figure(figsize=(6, 4))
            FigureCanvasAgg(figura)
            osie = figura.add_subplot(111)
            # Słupki natężenia oświetlenia mają kolory próbek (wyróżnianie wyłączone wyżej)
            app._rysuj_wykres_o_nazwie(osie, t("chart_luminance_cct"), records,
                                  app._metrics_for(records))
            slupki = [matplotlib.colors.to_hex(p.get_facecolor()) for p in osie.patches]
            oczekiwane = [przedtem[r.file_path.stem] for r in records]
            assert slupki == oczekiwane, (
                f"słupki w Analizie mają inne kolory niż widma w podglądzie: "
                f"{slupki} vs {oczekiwane}"
            )
        finally:
            _teardown(root, app)


def test_hints_name_the_marks_in_every_language() -> None:
    try:
        for jezyk in ("pl", "en", "de"):
            set_language(jezyk)
            assert "✓" in t("hint_file_list"), f"[{jezyk}] podpowiedź nie mówi o ✓"
            assert "+" in t("hint_file_list"), f"[{jezyk}] podpowiedź nie mówi o +"
            assert "✕" in t("hint_selected_list"), f"[{jezyk}] podpowiedź nie mówi o ✕"
    finally:
        set_language("pl")


def test_thumbnail_click_highlights_instead_of_removing() -> None:
    """Klik w miniaturę podświetla widmo, a wyboru nie zmienia — do tego są przyciski.

    Klik przełączał wybór, więc kliknięcie w miniaturę wybranego widma po cichu
    zdejmowało je z wykresu.
    """
    with tempfile.TemporaryDirectory() as tmp:
        built = _build(Path(tmp), 3)
        if built is None:
            return
        root, app, sciezki = built
        try:
            app.select_all()
            app.odswiez_miniatury()
            root.update()
            wybrane = list(app._selected_list_keys)
            klucz = str(sciezki[1])

            _plotno, widget = app.thumbnail_widgets[1]
            widget.event_generate("<Button-1>", x=5, y=5)
            root.update()
            assert app._selected_list_keys == wybrane, "klik w miniaturę zmienił wybór"
            assert app.focused_path == klucz, f"klik nie podświetlił widma: {app.focused_path}"
            assert app.selected_list.curselection() == (1,), (
                "lista wybranych nie pokazuje podświetlonego widma"
            )

            _plotno, widget = app.thumbnail_widgets[1]
            widget.event_generate("<Button-1>", x=5, y=5)
            root.update()
            assert app._selected_list_keys == wybrane, "drugi klik zmienił wybór"
            assert app.focused_path is None, "drugi klik nie zdjął podświetlenia"
        finally:
            _teardown(root, app)


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - znaki przy wpisach list dodaja i usuwaja widma.")
