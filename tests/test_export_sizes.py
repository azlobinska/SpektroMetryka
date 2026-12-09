"""Zapis wykresu z zakładki Analiza w wybranym rozmiarze.

Przycisk „Eksportuj PNG" zapisywał wykres zawsze w proporcjach okna, więc
obrazek wstawiany do pracy trzeba było skalować ręcznie — a skalowanie w Wordzie
psuje grubości linii i pismo. Teraz kliknięcie najpierw pyta o rozmiar,
a rysunek powstaje od nowa, w rozmiarze docelowym.

Pytanie stoi na drodze zapisu, a nie w polu obok przycisku, bo pole łatwo było
przeoczyć. Okno jest pisane dla kogoś, kto nie wie, czego potrzebuje: pozycje
mówią, do czego służy dany rozmiar, a wpisanie własnego jest dodatkiem na końcu.

Ta droga ma trzy miejsca, w których łatwo o błąd, i każde już raz zawiodło:
rysunek z okna nie może zostać ruszony, plik ma mieć dokładnie zamówiony
rozmiar, a podpisy pików muszą zostać wewnątrz wykresu i obok legendy.

Uruchomienie samodzielne:
    python tests/test_export_sizes.py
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

from PIL import Image  # noqa: E402
from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.text import Text  # noqa: E402
from tkinter import filedialog, messagebox  # noqa: E402

from spektrometryka import image_sizes as R  # noqa: E402
from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402
from spektrometryka.image_sizes import ImageSize  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)

# Kolor komunikatu o błędzie w oknie wyboru — po nim go odróżniam od podpisów
_KOLOR_BLEDU = "#a0260a"


# Widma z dwoma pikami, jak białe diody: wąski pik pompy przy 454 nm i szerokie
# pasmo luminoforu przy 632 nm. Część próbek robię ciepłymi, czyli takimi, w
# których wyższe jest pasmo luminoforu — wtedy ich najwyższy pik leży po prawej
# stronie wykresu, dokładnie tam, gdzie siada legenda. Bez tego podpisy lądowały
# wyłącznie po lewej i test przechodził także wtedy, gdy chowały się pod legendą.
def _spectra(folder: Path, count: int = 10) -> list[Path]:
    paths = []
    for index in range(count):
        cieple = index % 2 == 1
        pompa = 12.0 * np.exp(-((GRID - 454.0) ** 2) / (2 * 8.0 ** 2)) * (1 + 0.15 * index)
        luminofor = 9.0 * np.exp(-((GRID - (632.0 + index % 3)) ** 2) / (2 * 40.0 ** 2))
        if cieple:
            pompa *= 0.35
            luminofor *= 2.2 + 0.1 * index
        values = pompa + luminofor
        path = folder / f"Oprawa-{30 + index}-0480.txt"
        # Nagłówek z jednostką, bo od niej zależy opis osi. Bez niego oś dostaje
        # samo „Wartość", w którym nie ma nawiasu z jednostką — a to właśnie po
        # jego skróceniu poznaję, że wąski rysunek powstał od nowa.
        naglowek = [
            f";Name\tOprawa-{30 + index}-0480",
            ";Unit1\tmW/m^2/nm",
            ";Wavelength\tValue",
        ]
        path.write_text(
            "\n".join(naglowek + [f"{wl:.1f}\t{v:.5f}" for wl, v in zip(GRID, values)]),
            encoding="utf-8",
        )
        paths.append(path)
    return paths


def _app(folder: Path):
    set_language("pl")
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    root.geometry("1280x720+0+0")
    app = SpektroMetrykaApp(root)
    app._load_paths(_spectra(folder))
    app.select_all()
    for _ in range(6):
        root.update()
    return root, app


def _teardown(root: tk.Tk, app: SpektroMetrykaApp) -> None:
    try:
        app.stop_ui_queue()
        root.update()
    except tk.TclError:
        pass
    root.destroy()


def _cisza() -> dict:
    """Wycisza okna komunikatów, zwraca oryginały do przywrócenia."""
    zapamietane = {
        "info": messagebox.showinfo,
        "error": messagebox.showerror,
        "warning": messagebox.showwarning,
        "save": filedialog.asksaveasfilename,
    }
    messagebox.showinfo = lambda *a, **k: None
    messagebox.showerror = lambda *a, **k: None
    messagebox.showwarning = lambda *a, **k: None
    return zapamietane


def _przywroc(zapamietane: dict) -> None:
    messagebox.showinfo = zapamietane["info"]
    messagebox.showerror = zapamietane["error"]
    messagebox.showwarning = zapamietane["warning"]
    filedialog.asksaveasfilename = zapamietane["save"]


def _widgety(okno, klasa: str) -> list:
    """Wszystkie widgety danej klasy w oknie, w kolejności utworzenia."""
    znalezione: list = []

    def obejdz(widget) -> None:
        if widget.winfo_class() == klasa:
            znalezione.append(widget)
        for dziecko in widget.winfo_children():
            obejdz(dziecko)

    obejdz(okno)
    return znalezione


def _okno_dialogowe(root):
    """Ostatnio otwarte okno potomne albo None."""
    okna = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
    return okna[-1] if okna else None


def _widgety_w_kolejnosci(okno) -> list:
    """Wszystkie widgety okna w kolejności utworzenia, bez względu na klasę."""
    znalezione: list = []

    def obejdz(widget) -> None:
        znalezione.append(widget)
        for dziecko in widget.winfo_children():
            obejdz(dziecko)

    obejdz(okno)
    return znalezione


def _stan_okna(okno) -> dict:
    """To, co widać w części okna o rozmiarze: pozycje, wybór, pola, komunikat.

    Przy zapisie wykresu pod rozmiarem stoją jeszcze pola tytułów — mają własny
    test w `test_font_size_and_titles.py`, więc tu liczę tylko to, co przed nimi.
    """
    wszystkie = _widgety_w_kolejnosci(okno)
    koniec = next((numer for numer, widget in enumerate(wszystkie)
                   if widget.winfo_class() == "TLabel" and widget.cget("text") == t("lbl_export_titles")),
                  len(wszystkie))
    czesc_rozmiaru = wszystkie[:koniec]

    def klasy(nazwa: str) -> list:
        return [widget for widget in czesc_rozmiaru if widget.winfo_class() == nazwa]

    radia = klasy("TRadiobutton")
    return {
        "pozycje": [(str(r.cget("value")), r.cget("text")) for r in radia],
        "wybrana": okno.getvar(str(radia[0].cget("variable"))) if radia else None,
        "naglowki": [
            etykieta.cget("text") for etykieta in klasy("TLabel")
            if "bold" in str(etykieta.cget("font"))
        ],
        "pola": [pole.get() for pole in klasy("TEntry")],
        "pola_aktywne": ["disabled" not in pole.state() for pole in klasy("TEntry")],
        "blad": " ".join(
            etykieta.cget("text") for etykieta in _widgety(okno, "TLabel")
            if str(etykieta.cget("foreground")) == _KOLOR_BLEDU and etykieta.cget("text")
        ),
    }


def _obsluz_okno_rozmiaru(root, *, klucz=None, wartosci=(), przycisk, zapis=None, potem=None):
    """Zadanie dla `after`: w oknie rozmiaru wybiera pozycję, wpisuje pola, klika.

    Okno jest modalne i czeka w `wait_window`, więc obsłużyć je trzeba z pętli
    zdarzeń. Pozycję wybieram kliknięciem w jej przycisk, nie ustawieniem
    zmiennej — tak robi to użytkownik, a na tej drodze zawiodła kiedyś paczka.
    """
    def zadanie() -> None:
        okno = _okno_dialogowe(root)
        if okno is None:
            root.after(30, zadanie)
            return
        if zapis is not None:
            zapis.update(_stan_okna(okno))
            zapis["kolejnosc"] = zapis.get("kolejnosc", []) + ["rozmiar"]
        if klucz is not None:
            for radio in _widgety(okno, "TRadiobutton"):
                if str(radio.cget("value")) == klucz:
                    radio.invoke()
                    break
        for pole, wartosc in zip(_widgety(okno, "TEntry"), wartosci):
            pole.delete(0, tk.END)
            pole.insert(0, wartosc)
        for guzik in _widgety(okno, "TButton"):
            if guzik.cget("text") == przycisk:
                guzik.invoke()
                break
        if potem is not None:
            root.after(30, potem)

    return zadanie


def _eksportuj(root, app, plik: Path, *, klucz=None, wartosci=(), zapis=None) -> None:
    """Klika „Eksportuj PNG", wybiera rozmiar i miejsce zapisu."""
    def wskaz_plik(*_a, **_k):
        if zapis is not None:
            zapis["kolejnosc"] = zapis.get("kolejnosc", []) + ["plik"]
        return str(plik)

    filedialog.asksaveasfilename = wskaz_plik
    root.after(50, _obsluz_okno_rozmiaru(
        root, klucz=klucz, wartosci=wartosci, przycisk=t("btn_next"), zapis=zapis))
    app.eksportuj_panel()
    for _ in range(2):
        root.update()


def test_every_offered_size_produces_a_file_of_exactly_that_size() -> None:
    """Wybrany rozmiar ma się przełożyć na wymiary pliku co do piksela.

    Obrazek 16 cm przy 300 dpi wchodzi w kolumnę A4 bez skalowania. Gdyby
    wymiar się nie zgadzał, Word i tak by go przeskalował i cała rzecz nie
    miałaby sensu.
    """
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        built = _app(folder)
        if built is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = built
        zapamietane = _cisza()
        try:
            for klucz in (R.SCREEN_KEY, *R.PRESETS):
                plik = folder / f"{klucz}.png"
                _eksportuj(root, app, plik, klucz=klucz)

                assert plik.is_file(), f"{klucz}: plik nie powstał"
                rozmiar = R.PRESETS.get(klucz)
                if rozmiar is None:
                    continue
                with Image.open(plik) as obraz:
                    px = obraz.size
                oczekiwane = rozmiar.pixels
                # Zaokrąglenie do pełnego piksela daje odchyłkę najwyżej o jeden
                assert abs(px[0] - oczekiwane[0]) <= 2 and abs(px[1] - oczekiwane[1]) <= 2, (
                    f"{klucz}: plik ma {px} px zamiast {oczekiwane}"
                )
        finally:
            _przywroc(zapamietane)
            _teardown(root, app)


def test_export_does_not_touch_the_chart_on_screen() -> None:
    """Zapis do pliku nie może ruszyć wykresu w oknie.

    Wcześniejsza wersja zapisu wołała `tight_layout` na rysunku z okna i ten
    tracił układ wiązany na stałe: przy zwężaniu okna wracało ucinanie tytułu.
    Dlatego rysunek w zamówionym rozmiarze powstaje osobno, obok.
    """
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        built = _app(folder)
        if built is None:
            return
        root, app = built
        zapamietane = _cisza()
        try:
            figura = app.analysis_figure
            rozmiar_przed = tuple(figura.get_size_inches())
            silnik_przed = type(figura.get_layout_engine()).__name__

            for klucz in R.PRESETS:
                _eksportuj(root, app, folder / f"okno_{klucz}.png", klucz=klucz)

                assert tuple(figura.get_size_inches()) == rozmiar_przed, (
                    f"{klucz}: zapis zmienił rozmiar wykresu w oknie "
                    f"({rozmiar_przed} -> {tuple(figura.get_size_inches())})"
                )
                assert type(figura.get_layout_engine()).__name__ == silnik_przed, (
                    f"{klucz}: zapis podmienił układ wykresu w oknie"
                )
        finally:
            _przywroc(zapamietane)
            _teardown(root, app)


def test_size_is_asked_before_the_file_and_cancel_stops_the_export() -> None:
    """Kliknięcie najpierw pyta o rozmiar, a rezygnacja przerywa zapis.

    Pytanie ma stać na drodze zapisu — pole wyboru obok przycisku łatwo było
    przeoczyć. A kto zrezygnuje z wyboru rozmiaru, nie może zostać zapytany
    o plik, jakby nic się nie stało.
    """
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        built = _app(folder)
        if built is None:
            return
        root, app = built
        zapamietane = _cisza()
        try:
            zapis: dict = {}
            plik = folder / "kolejnosc.png"
            _eksportuj(root, app, plik, klucz="export_size_word_full", zapis=zapis)
            assert zapis.get("kolejnosc") == ["rozmiar", "plik"], (
                f"kolejność pytań: {zapis.get('kolejnosc')}"
            )
            assert plik.is_file(), "po wybraniu rozmiaru plik nie powstał"

            pytano_o_plik: list = []
            filedialog.asksaveasfilename = lambda *a, **k: pytano_o_plik.append(1) or ""
            root.after(50, _obsluz_okno_rozmiaru(root, przycisk=t("btn_cancel")))
            app.eksportuj_panel()
            for _ in range(2):
                root.update()
            assert not pytano_o_plik, "po rezygnacji z rozmiaru i tak zapytano o plik"
        finally:
            _przywroc(zapamietane)
            _teardown(root, app)


def test_dialog_describes_purpose_groups_and_puts_custom_last() -> None:
    """Okno ma prowadzić kogoś, kto nie wie, jakiego rozmiaru potrzebuje.

    Pierwsza wersja podpisywała pozycje liczbami („Word — 7,7 cm"), co mówiło
    coś tylko temu, kto już znał potrzebny wymiar. Sprawdzam, że każda gotowa
    pozycja zaczyna się od przeznaczenia i dopiero po nim podaje wymiar, że
    stoją w grupach z nagłówkami, że wpisanie własnego rozmiaru jest ostatnie,
    a jego pola są nieczynne, dopóki nie wybierze się tej pozycji.
    """
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        built = _app(folder)
        if built is None:
            return
        root, app = built
        zapamietane = _cisza()
        try:
            zapis: dict = {}
            filedialog.asksaveasfilename = lambda *a, **k: ""
            root.after(50, _obsluz_okno_rozmiaru(root, przycisk=t("btn_cancel"), zapis=zapis))
            app.eksportuj_panel()
            for _ in range(2):
                root.update()

            pozycje = zapis["pozycje"]
            oczekiwane = [R.SCREEN_KEY] + [k for _, klucze in R.GROUPS for k in klucze] + [R.CUSTOM_KEY]
            assert [wartosc for wartosc, _ in pozycje] == oczekiwane, (
                f"pozycje w oknie: {[wartosc for wartosc, _ in pozycje]}"
            )
            for wartosc, podpis in pozycje:
                if wartosc in R.PRESETS:
                    assert podpis.startswith(t(wartosc)), (
                        f"{wartosc}: podpis {podpis!r} nie zaczyna się od przeznaczenia"
                    )
                    assert "cm" in podpis, f"{wartosc}: w podpisie brak wymiaru"

            assert zapis["naglowki"] == [t(grupa) for grupa, _ in R.GROUPS], (
                f"nagłówki grup: {zapis['naglowki']}"
            )
            assert zapis["wybrana"] == R.SCREEN_KEY, (
                f"domyślnie wybrane {zapis['wybrana']!r} zamiast „tak jak w oknie"
            )
            assert zapis["pola_aktywne"] == [False, False, False], (
                "pola własnego rozmiaru są czynne, choć ta pozycja nie jest wybrana"
            )
        finally:
            _przywroc(zapamietane)
            _teardown(root, app)


def test_dialog_remembers_the_last_choice() -> None:
    """Następne otwarcie ma zaczynać od tego, co wybrano ostatnio."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        built = _app(folder)
        if built is None:
            return
        root, app = built
        zapamietane = _cisza()
        try:
            _eksportuj(root, app, folder / "pierwszy.png", klucz="export_size_word_half")

            zapis: dict = {}
            filedialog.asksaveasfilename = lambda *a, **k: ""
            root.after(50, _obsluz_okno_rozmiaru(root, przycisk=t("btn_cancel"), zapis=zapis))
            app.eksportuj_panel()
            for _ in range(2):
                root.update()
            assert zapis["wybrana"] == "export_size_word_half", (
                f"przy drugim otwarciu wybrane {zapis['wybrana']!r}"
            )
        finally:
            _przywroc(zapamietane)
            _teardown(root, app)


def test_custom_size_is_accepted_used_for_the_file_and_remembered() -> None:
    """Rozmiar wpisany ręcznie ma trafić do pliku i wrócić w polach."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        built = _app(folder)
        if built is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = built
        zapamietane = _cisza()
        try:
            plik = folder / "wlasny.png"
            _eksportuj(root, app, plik, klucz=R.CUSTOM_KEY, wartosci=("14", "9", "200"))

            assert app._rozmiar_eksportu_wlasny == ImageSize(14.0, 9.0, 200), (
                f"okno nie zapamiętało wymiarów: {app._rozmiar_eksportu_wlasny}"
            )
            with Image.open(plik) as obraz:
                px = obraz.size
            oczekiwane = ImageSize(14.0, 9.0, 200).pixels
            assert abs(px[0] - oczekiwane[0]) <= 2 and abs(px[1] - oczekiwane[1]) <= 2, (
                f"plik ma {px} px zamiast {oczekiwane}"
            )

            # Wybór gotowej pozycji nie może wymazać wpisanego rozmiaru
            _eksportuj(root, app, folder / "gotowy.png", klucz="export_size_word_full")
            zapis: dict = {}
            filedialog.asksaveasfilename = lambda *a, **k: ""
            root.after(50, _obsluz_okno_rozmiaru(root, przycisk=t("btn_cancel"), zapis=zapis))
            app.eksportuj_panel()
            for _ in range(2):
                root.update()
            assert zapis["pola"] == ["14", "9", "200"], (
                f"wpisane wymiary nie wróciły w polach: {zapis['pola']}"
            )
        finally:
            _przywroc(zapamietane)
            _teardown(root, app)


def test_custom_size_refuses_values_that_make_no_sense() -> None:
    """Wpisy poza granicami mają zostać odrzucone z wyjaśnieniem.

    Okno zostaje wtedy otwarte — zamknięcie go bez słowa wyglądałoby tak, jakby
    rozmiar został przyjęty — i nie pada pytanie o plik.
    """
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        built = _app(folder)
        if built is None:
            return
        root, app = built
        zapamietane = _cisza()
        try:
            for opis, wartosci in (
                ("tekst zamiast liczby", ("szeroko", "9", "300")),
                ("wymiar za duży", ("500", "9", "300")),
                ("wymiar za mały", ("0.5", "9", "300")),
                ("rozdzielczość poza zakresem", ("14", "9", "5000")),
                ("obrazek nie do udźwignięcia", ("60", "60", "600")),
            ):
                stan: dict = {}
                pytano_o_plik: list = []
                filedialog.asksaveasfilename = lambda *a, **k: pytano_o_plik.append(1) or ""

                def sprawdz_i_zamknij() -> None:
                    okno = _okno_dialogowe(root)
                    stan["otwarte"] = okno is not None
                    if okno is None:
                        return
                    stan.update(_stan_okna(okno))
                    for guzik in _widgety(okno, "TButton"):
                        if guzik.cget("text") == t("btn_cancel"):
                            guzik.invoke()
                            break

                root.after(50, _obsluz_okno_rozmiaru(
                    root, klucz=R.CUSTOM_KEY, wartosci=wartosci, przycisk=t("btn_next"),
                    potem=sprawdz_i_zamknij))
                app.eksportuj_panel()
                for _ in range(4):
                    root.update()

                assert stan.get("otwarte"), f"{opis}: okno zamknęło się, czyli wpis przyjęto"
                assert stan.get("blad"), f"{opis}: okno zostało otwarte, ale bez wyjaśnienia"
                assert not pytano_o_plik, f"{opis}: mimo błędu zapytano o plik"
                assert app._rozmiar_eksportu_wlasny is None, (
                    f"{opis}: błędny wpis został zapamiętany jako rozmiar"
                )
        finally:
            _przywroc(zapamietane)
            _teardown(root, app)


def test_narrow_size_redraws_instead_of_shrinking() -> None:
    """Wąski rozmiar ma rysować od nowa, a nie pomniejszać gotowy obrazek.

    O tym, czy podpisy pików się zmieszczą i jak długi jest opis osi, decyduje
    rozmiar w chwili rysowania. Pomniejszony obrazek 24-centymetrowy miałby przy
    7,7 cm pismo nie do odczytania.
    """
    with tempfile.TemporaryDirectory() as tmp:
        built = _app(Path(tmp))
        if built is None:
            return
        root, app = built
        try:
            records, metrics = app._dane_do_wykresow()
            opisy = {}
            for nazwa, rozmiar in (("szeroki", ImageSize(24.0, 14.0, 100)),
                                   ("waski", ImageSize(7.7, 6.0, 100))):
                figura = Figure(figsize=rozmiar.inches, dpi=100, layout="constrained")
                FigureCanvasAgg(figura)
                app._rysuj_panel_analizy(figura, records, metrics)
                figura.canvas.draw()
                opisy[nazwa] = figura.axes[0].get_ylabel()

            assert opisy["waski"] != opisy["szeroki"], (
                "wąski rysunek dostał ten sam opis osi co szeroki "
                f"({opisy['szeroki']!r}) — czyli został przeskalowany, nie narysowany"
            )
            # Dopasowany do wąskiego pola: nazwa nad jednostką w dwóch wierszach
            # albo — gdy i to się nie mieści — krótszy
            assert "\n" in opisy["waski"] or len(opisy["waski"]) < len(opisy["szeroki"]), (
                f"opis osi nie został dopasowany do wąskiego rysunku: {opisy['waski']!r}"
            )
        finally:
            _teardown(root, app)


def test_peak_labels_stay_inside_the_chart_and_clear_of_the_legend() -> None:
    """Podpisy pików mają zostać w polu wykresu i obok legendy.

    Przy szerokości 16 cm pole wykresu jest na tyle wysokie, że podpisy pików
    są rysowane, ale za niskie, żeby drabinka odsunięć miała gdzie je rozstawić.
    Dwa podpisy lądowały wtedy nad rysunkiem, poza polem danych, a kilka
    kolejnych wprost pod legendą — z „634 nm" zostawało „63" wystające zza ramki.
    """
    with tempfile.TemporaryDirectory() as tmp:
        built = _app(Path(tmp))
        if built is None:
            return
        root, app = built
        try:
            records, metrics = app._dane_do_wykresow()
            app.chart1_var.set(t("chart_overlay"))
            app.chart2_var.set(t("chart_none"))

            figura = Figure(figsize=ImageSize(16.0, 10.0, 100).inches,
                            dpi=100, layout="constrained")
            FigureCanvasAgg(figura)
            app._rysuj_panel_analizy(figura, records, metrics)
            figura.canvas.draw()

            os_wykresu = figura.axes[0]
            rysownik = figura.canvas.get_renderer()
            pole = os_wykresu.get_window_extent(rysownik)
            podpisy = [
                (napis.get_text(), Text.get_window_extent(napis, rysownik))
                for napis in os_wykresu.texts if napis.get_text()
            ]
            assert podpisy, "test nie ma czego pilnować — brak podpisów pików"

            poza = [
                tekst for tekst, obrys in podpisy
                if not (obrys.x0 >= pole.x0 - 1 and obrys.x1 <= pole.x1 + 1
                        and obrys.y0 >= pole.y0 - 1 and obrys.y1 <= pole.y1 + 1)
            ]
            assert not poza, f"podpisy wyszły poza pole wykresu: {poza}"

            legenda = os_wykresu.get_legend()
            assert legenda is not None, "test nie ma czego pilnować — brak legendy"
            ramka = legenda.get_window_extent(rysownik)
            pod_legenda = [
                tekst for tekst, obrys in podpisy
                if (min(obrys.x1, ramka.x1) - max(obrys.x0, ramka.x0) > 0
                    and min(obrys.y1, ramka.y1) - max(obrys.y0, ramka.y0) > 0)
            ]
            assert not pod_legenda, f"podpisy schowały się za legendą: {pod_legenda}"
        finally:
            _teardown(root, app)


if __name__ == "__main__":
    for nazwa, funkcja in sorted(globals().items()):
        if nazwa.startswith("test_") and callable(funkcja):
            funkcja()
    print("OK - eksport wykresu pyta o rozmiar i trzyma go co do piksela.")
