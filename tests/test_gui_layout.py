"""Czy wszystkie elementy sterujące mieszczą się w oknie.

Tkinter nie zgłasza błędu, gdy zabraknie miejsca — po prostu ścina widget do
kilku pikseli. Przyciski „Zaznacz wszystkie" i „Odznacz" bywały widoczne jako
wąski pasek, bo dwie listy plików żądały łącznie więcej wysokości, niż okno
mogło im dać na niskim ekranie.

Uruchomienie samodzielne:
    python tests/test_gui_layout.py
"""
from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402
from spektrometryka.i18n import t  # noqa: E402

# Klasy widgetów, których przycięcie użytkownik od razu zauważy
_INTERACTIVE = ("TButton", "TCheckbutton", "TEntry", "TCombobox", "TSpinbox")

# Tolerancja na zaokrąglenia układu
_SLACK = 2


def _build(geometry: str):
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    root.geometry(geometry)
    app = SpektroMetrykaApp(root)
    for _ in range(5):
        root.update()
    return root, app


def _teardown(root: tk.Tk, app: SpektroMetrykaApp) -> None:
    app.stop_ui_queue()
    try:
        root.update()
    except tk.TclError:
        pass
    root.destroy()


def _clipped_controls(root: tk.Tk) -> list[str]:
    """Widoczne elementy sterujące mniejsze, niż wynosi ich zapotrzebowanie."""
    found: list[str] = []

    def walk(widget: tk.Misc) -> None:
        for child in widget.winfo_children():
            # Nieaktywne zakładki mają wysokość jednego piksela z definicji
            if not child.winfo_ismapped():
                continue
            if child.winfo_class() in _INTERACTIVE:
                too_short = child.winfo_height() < child.winfo_reqheight() - _SLACK
                too_narrow = child.winfo_width() < child.winfo_reqwidth() - _SLACK
                if too_short or too_narrow:
                    found.append(
                        f"{child.winfo_class()} "
                        f"{child.winfo_reqwidth()}x{child.winfo_reqheight()} → "
                        f"{child.winfo_width()}x{child.winfo_height()}"
                    )
            walk(child)

    walk(root)
    return found


def test_no_control_is_clipped_at_minimum_size() -> None:
    """Przy najmniejszym dopuszczalnym oknie wszystko musi być widoczne."""
    built = _build("100x100")
    if built is None:
        print("POMINIETO - brak dostepnego pulpitu")
        return
    root, app = built
    try:
        clipped = _clipped_controls(root)
        assert not clipped, (
            f"Przycięte elementy przy oknie {root.winfo_width()}x{root.winfo_height()}: "
            + "; ".join(clipped[:6])
        )
    finally:
        _teardown(root, app)


def test_no_control_is_clipped_when_window_is_large() -> None:
    built = _build("1600x1000")
    if built is None:
        return
    root, app = built
    try:
        assert not _clipped_controls(root)
    finally:
        _teardown(root, app)


def test_minimum_size_never_exceeds_the_screen() -> None:
    """Okno musi dać się otworzyć także na małym wyświetlaczu."""
    built = _build("1200x800")
    if built is None:
        return
    root, app = built
    try:
        min_width, min_height = root.minsize()
        assert min_width <= root.winfo_screenwidth()
        assert min_height <= root.winfo_screenheight()
    finally:
        _teardown(root, app)


def test_both_file_lists_stay_visible() -> None:
    """Obie listy plików muszą być widoczne — jedna nie może zabrać całej wysokości."""
    built = _build("1200x700")
    if built is None:
        return
    root, app = built
    try:
        assert app.files_list.winfo_height() > 20, "Lista wczytanych plików jest ścięta"
        assert app.selected_list.winfo_height() > 20, "Lista wybranych plików jest ścięta"
    finally:
        _teardown(root, app)


def _button_labels(root: tk.Tk, only_mapped: bool) -> set[str]:
    labels: set[str] = set()

    def walk(widget: tk.Misc) -> None:
        for child in widget.winfo_children():
            if child.winfo_class() == "TButton":
                if not only_mapped or child.winfo_ismapped():
                    labels.add(str(child.cget("text")))
            walk(child)

    walk(root)
    return labels


def test_no_button_is_hidden_for_lack_of_room() -> None:
    """Żaden przycisk nie może zniknąć, gdy brakuje miejsca.

    Przy niedoborze wysokości `pack` nie zmniejsza widgetu — usuwa go z widoku
    w całości. Sprawdzanie samych rozmiarów tego nie wykrywa, bo ukrytego
    elementu w ogóle nie widać w układzie. Tak zniknęły „Zaznacz wszystkie"
    i „Odznacz" po przejściu list na siatkę.
    """
    built = _build("100x100")
    if built is None:
        return
    root, app = built
    try:
        # Zakładki nieaktywne są ukryte celowo, więc porównujemy w obrębie
        # widocznej zakładki: każdy przycisk mający rodzica w widocznym drzewie
        hidden = _button_labels(root, only_mapped=False) - _button_labels(root, only_mapped=True)
        # Te same przyciski są też w zakładce miniatur, gdzie ukrycie jest normalne.
        # Etykieta trafia do `hidden` dopiero wtedy, gdy żadna kopia nie jest widoczna.
        for key in ("btn_select_all", "btn_deselect"):
            label = t(key)
            assert label not in hidden, f"Przycisk {label!r} zniknął z widoku"
    finally:
        _teardown(root, app)


def test_neither_list_is_starved_by_the_other() -> None:
    """Listy plików mają dzielić wysokość, a nie odbierać ją sobie nawzajem.

    Przy układzie `pack` z expand=True brakujące miejsce odejmowane było wyłącznie
    od dolnej ramki, bo górna wymaga więcej (filtr, podsumowanie, przyciski).
    Lista wybranych plików spadała przez to do jednego wiersza.
    """
    built = _build("1200x700")
    if built is None:
        return
    root, app = built
    try:
        # Mierzę pole listy w ramce, tak jak widzi je użytkownik. Ramkę rysował
        # kiedyś sam `Listbox` i wliczała się do jego wysokości; od kiedy przy
        # wpisach stoją znaki ✓/✕, ramkę rysuje pojemnik obejmujący listę razem
        # z kolumną znaków, a sama lista to już wyłącznie wiersze.
        loaded = app.files_list.master.winfo_height()
        selected = app.selected_list.master.winfo_height()

        # Próg dotyczy najciaśniejszego przypadku: okno zeszło do swojego minimum,
        # bo ekran ma tylko 720 px wysokości. Dwa i pół wiersza wystarczą, żeby
        # było widać, że lista ma zawartość — resztę pokazuje pasek przewijania.
        assert selected >= 45, f"Lista wybranych plików ma tylko {selected} px"
        assert loaded >= 45, f"Lista wczytanych plików ma tylko {loaded} px"

        larger, smaller = max(loaded, selected), min(loaded, selected)
        assert larger <= 2 * smaller, (
            f"Listy rozjechały się nierówno: {loaded} px i {selected} px"
        )
    finally:
        _teardown(root, app)


def test_file_lists_can_be_scrolled() -> None:
    """Listy plików muszą mieć pasek przewijania.

    Bez niego przy kilkunastu plikach widać było tylko trzy pierwsze pozycje,
    a pozostałych nie dało się w żaden widoczny sposób osiągnąć.
    """
    built = _build("1200x700")
    if built is None:
        return
    root, app = built
    try:
        for name, listbox in (("wczytanych", app.files_list), ("wybranych", app.selected_list)):
            siblings = listbox.master.winfo_children()
            bars = [w for w in siblings if w.winfo_class() == "TScrollbar"]
            assert bars, f"Lista plików {name} nie ma paska przewijania"
            assert listbox.cget("yscrollcommand"), (
                f"Pasek listy {name} nie jest podpięty pod widok"
            )
    finally:
        _teardown(root, app)


def test_divider_gives_the_left_panel_what_it_needs() -> None:
    built = _build("1400x900")
    if built is None:
        return
    root, app = built
    try:
        assert app._body.sashpos(0) >= app._left_panel.winfo_reqwidth() - _SLACK, (
            "Podział odcina część lewego panelu"
        )
    finally:
        _teardown(root, app)


def test_saving_a_chart_does_not_break_the_layout_of_the_one_on_screen() -> None:
    """Zapis wykresu nie może odebrać rysunkowi układu wiązanego.

    Eksport wołał wcześniej `tight_layout()`, a ten na rysunku z układem
    wiązanym podmienia mechanizm układu na stałe. Zapisany plik miał inne
    marginesy niż wykres w oknie, a samo okno od tego momentu przestawało
    dopasowywać układ i przy zwężaniu ucinało tytuł.
    """
    import tempfile
    import warnings

    built = _build("1400x900")
    if built is None:
        return
    root, app = built
    try:
        app._odswiez_widok_analizy()
        figure = app.analysis_figure
        before = figure.get_layout_engine().__class__.__name__

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "wykres.png"
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                # To samo wywołanie, którym zapisuje przycisk „Eksportuj PNG"
                figure.savefig(target, dpi=180, bbox_inches="tight")
            layout_warnings = [w for w in caught if "layout" in str(w.message).lower()]
            assert not layout_warnings, (
                f"zapis ostrzega o zmianie układu: {[str(w.message) for w in layout_warnings]}"
            )
            assert target.stat().st_size > 5000, "zapisany plik jest podejrzanie mały"

        after = figure.get_layout_engine().__class__.__name__
        assert before == after, f"układ rysunku zmienił się z {before} na {after}"
    finally:
        _teardown(root, app)


if __name__ == "__main__":
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()
    print("OK - nic sie nie chowa poza oknem.")
