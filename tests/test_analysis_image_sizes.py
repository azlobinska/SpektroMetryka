"""Rozmiar obrazków zapisywanych przez „Uruchom analizę".

Wykresy z przebiegu analizy powstawały zawsze w jednym rozmiarze, a program
nigdzie nie mówił, że da się inaczej. Przy „Plikach wyjściowych" jest teraz
przycisk ustawiania rozmiaru obrazków, a sam przebieg zapisuje wykresy PNG
i SVG w wybranym rozmiarze.

Te wykresy rysuje inny moduł niż wykres z okna i miał on na sztywno duże
pismo i legendę. Na obrazku kilkucentymetrowym wychodziła z tego plama, więc
sprawdzam nie tylko wymiary plików, ale i to, czy nic nie wystaje poza obrazek.

Uruchomienie samodzielne:
    python tests/test_analysis_image_sizes.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import tkinter as tk
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from PIL import Image  # noqa: E402
from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from tkinter import messagebox  # noqa: E402

import spektrometryka.gui as gui_module  # noqa: E402
import spektrometryka.pipeline as P  # noqa: E402
import spektrometryka.visualization as V  # noqa: E402
from spektrometryka import image_sizes as R  # noqa: E402
from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402
from spektrometryka.image_sizes import ImageSize  # noqa: E402
from spektrometryka.pipeline import run_pipeline  # noqa: E402

GRID = np.arange(380.0, 781.0, 2.0)

# Rozmiary plików standardowych: 12 × 7 cali i 10 × 9 cali przy 180 dpi
_STANDARD_SPECTRA_PX = (2160, 1260)
_STANDARD_CIE_PX = (1800, 1620)

_TIMEOUT_S = 90.0


def _spectra(folder: Path, count: int = 10) -> list[Path]:
    """Widma białych diod: pik pompy przy 454 nm i pasmo luminoforu przy 632 nm."""
    paths = []
    for index in range(count):
        cieple = index % 2 == 1
        pompa = 12.0 * np.exp(-((GRID - 454.0) ** 2) / (2 * 8.0 ** 2)) * (1 + 0.15 * index)
        luminofor = 9.0 * np.exp(-((GRID - (632.0 + index % 3)) ** 2) / (2 * 40.0 ** 2))
        if cieple:
            pompa *= 0.35
            luminofor *= 2.2 + 0.1 * index
        path = folder / f"Oprawa-{30 + index}-0480.txt"
        naglowek = [
            f";Name\tOprawa-{30 + index}-0480",
            ";Unit1\tmW/m^2/nm",
            ";Wavelength\tValue",
        ]
        path.write_text(
            "\n".join(naglowek + [f"{wl:.1f}\t{v:.5f}"
                                  for wl, v in zip(GRID, pompa + luminofor)]),
            encoding="utf-8",
        )
        paths.append(path)
    return paths


def _px(sciezka: Path) -> tuple[int, int]:
    with Image.open(sciezka) as obraz:
        return obraz.size


def _blisko(px, oczekiwane) -> bool:
    return abs(px[0] - oczekiwane[0]) <= 2 and abs(px[1] - oczekiwane[1]) <= 2


def _przebieg(folder: Path, pliki: list[Path], **opcje) -> Path:
    wynik = folder / "wynik"
    parametry = dict(generate_plots=True, generate_pdf=False, generate_json=False,
                     generate_svg=False, logger=lambda _s: None)
    parametry.update(opcje)
    run_pipeline(input_files=pliki, output_dir=wynik, **parametry)
    return wynik


def _ciemne_piksele_na_brzegu(sciezka: Path, szerokosc: int = 2) -> int:
    """Ile nie-białych pikseli leży w pasie przy krawędzi obrazka.

    Na wykresie z białym tłem nic nie powinno dotykać krawędzi. Tytuł, opis osi
    albo legenda ucięte przez brzeg zostawiają tam ciemne piksele.
    """
    with Image.open(sciezka) as obraz:
        tablica = np.asarray(obraz.convert("RGB"))
    pasy = np.concatenate([
        tablica[:szerokosc].reshape(-1, 3), tablica[-szerokosc:].reshape(-1, 3),
        tablica[:, :szerokosc].reshape(-1, 3), tablica[:, -szerokosc:].reshape(-1, 3),
    ])
    return int(np.count_nonzero((pasy < 235).any(axis=1)))


def test_default_run_keeps_the_standard_images() -> None:
    """Bez wyboru rozmiaru pliki mają dokładnie te wymiary, co dotąd."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        wynik = _przebieg(folder, _spectra(folder))

        assert _px(wynik / "spectra_overlay.png") == _STANDARD_SPECTRA_PX
        assert _px(wynik / "set_mean_spectra.png") == _STANDARD_SPECTRA_PX
        assert _px(wynik / "cie1931_xy.png") == _STANDARD_CIE_PX
        info = json.loads((wynik / "run_info.json").read_text(encoding="utf-8"))
        assert info["image_size"] is None, f"run_info zapisał rozmiar: {info['image_size']}"


def test_chosen_size_goes_into_png_svg_and_run_info() -> None:
    """Wybrany rozmiar ma trafić do wszystkich wykresów i do metryczki przebiegu."""
    rozmiar = R.PRESETS["export_size_word_full"]
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        wynik = _przebieg(folder, _spectra(folder), generate_svg=True, image_size=rozmiar)

        for nazwa in ("spectra_overlay", "set_mean_spectra", "cie1931_xy"):
            px = _px(wynik / f"{nazwa}.png")
            assert _blisko(px, rozmiar.pixels), f"{nazwa}.png ma {px} zamiast {rozmiar.pixels}"
            svg = wynik / f"{nazwa}.svg"
            assert svg.is_file() and svg.stat().st_size > 0, f"brak {nazwa}.svg"

        info = json.loads((wynik / "run_info.json").read_text(encoding="utf-8"))
        assert info["image_size"] == rozmiar.to_dict(), f"run_info: {info['image_size']}"


def test_report_keeps_standard_images_when_a_size_is_chosen() -> None:
    """Raport PDF ma dostać wykresy standardowe, nie te zamówione do dokumentu.

    Raport ma stały układ stron. Obrazek szeroki na 7,7 cm, z pismem dobranym
    pod ten wymiar, rozciągnięty na stronę raportu wyglądałby jak powiększony
    zrzut ekranu.
    """
    rozmiar = R.PRESETS["export_size_word_half"]
    zebrane: dict[str, tuple[int, int]] = {}
    oryginal = P.create_pdf_report

    def falszywy_raport(path, pairwise, png_paths, metrics, context=None):
        for sciezka in png_paths:
            zebrane[Path(sciezka).stem] = _px(Path(sciezka))

    P.create_pdf_report = falszywy_raport
    try:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            wynik = _przebieg(folder, _spectra(folder), generate_pdf=True, image_size=rozmiar)
            assert _blisko(_px(wynik / "spectra_overlay.png"), rozmiar.pixels), (
                "plik w folderze wynikowym nie ma zamówionego rozmiaru"
            )
    finally:
        P.create_pdf_report = oryginal

    assert zebrane, "raport nie dostał żadnych wykresów"
    assert zebrane.get("spectra_overlay") == _STANDARD_SPECTRA_PX, zebrane
    assert zebrane.get("set_mean_spectra") == _STANDARD_SPECTRA_PX, zebrane
    assert zebrane.get("cie1931_xy") == _STANDARD_CIE_PX, zebrane


def test_small_images_keep_everything_inside_and_skip_peak_labels() -> None:
    """Na małym obrazku nic nie może wystawać poza krawędź ani zasłaniać danych.

    Sprawdzam trzy rzeczy: pas przy krawędzi obrazka jest biały, legenda (jeśli
    jest) mieści się w polu wykresu, a na ciasnym rysunku nie ma podpisów pików.
    """
    zebrane: dict[str, object] = {}
    oryginal = V._save

    def rejestruj(fig, output_dir, base_name, formats, dpi=V._STANDARD_DPI):
        sciezki = oryginal(fig, output_dir, base_name, formats, dpi)
        zebrane[base_name] = fig
        return sciezki

    V._save = rejestruj
    try:
        for rozmiar, ciasny in ((ImageSize(7.7, 6.0, 300), True),
                                (ImageSize(8.5, 6.5, 300), True),
                                (ImageSize(16.0, 10.0, 300), False)):
            zebrane.clear()
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                wynik = _przebieg(folder, _spectra(folder), image_size=rozmiar)

                for nazwa in ("spectra_overlay", "set_mean_spectra", "cie1931_xy"):
                    ciemne = _ciemne_piksele_na_brzegu(wynik / f"{nazwa}.png")
                    assert ciemne == 0, (
                        f"{rozmiar}: {nazwa}.png ma {ciemne} ciemnych pikseli przy "
                        f"krawędzi — coś zostało ucięte"
                    )

                    figura = zebrane[nazwa]
                    # `_save` zamyka rysunek, a zamknięty traci płótno Agg i nie
                    # ma już czym mierzyć — podpinam świeże
                    FigureCanvasAgg(figura)
                    figura.canvas.draw()
                    rysownik = figura.canvas.get_renderer()
                    os_wykresu = figura.axes[0]
                    legenda = os_wykresu.get_legend()
                    if legenda is not None:
                        ramka = legenda.get_window_extent(rysownik)
                        # Legenda diagramu może stać obok niego — ma wtedy
                        # zmieścić się w obrazku. Pozostałe leżą na wykresie.
                        pole = (figura.bbox if nazwa == "cie1931_xy"
                                else os_wykresu.get_window_extent(rysownik))
                        assert (ramka.x0 >= pole.x0 - 1 and ramka.x1 <= pole.x1 + 1
                                and ramka.y0 >= pole.y0 - 1 and ramka.y1 <= pole.y1 + 1), (
                            f"{rozmiar}: legenda {nazwa} wychodzi poza pole wykresu"
                        )

                podpisy_pikow = [
                    napis.get_text() for napis in zebrane["spectra_overlay"].axes[0].texts
                    if napis.get_text().endswith(" nm")
                ]
                if ciasny:
                    assert not podpisy_pikow, (
                        f"{rozmiar}: na ciasnym rysunku zostały podpisy pików {podpisy_pikow}"
                    )
                else:
                    assert podpisy_pikow, f"{rozmiar}: zniknęły podpisy pików"

        # Niemieckie tytuły i opisy są najdłuższe, więc rozsadzają mały obrazek
        # jako pierwsze. Tak wyszło przy 7,7 cm: polski tytuł nakładki widm był
        # szerszy niż cały rysunek i wystawał poza prawą krawędź.
        set_language("de")
        try:
            najmniejszy = ImageSize(7.7, 6.0, 300)
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                wynik = _przebieg(folder, _spectra(folder), image_size=najmniejszy)
                for nazwa in ("spectra_overlay", "set_mean_spectra", "cie1931_xy"):
                    ciemne = _ciemne_piksele_na_brzegu(wynik / f"{nazwa}.png")
                    assert ciemne == 0, (
                        f"[de] {najmniejszy}: {nazwa}.png ma {ciemne} ciemnych pikseli "
                        f"przy krawędzi — coś zostało ucięte"
                    )
        finally:
            set_language("pl")
    finally:
        V._save = oryginal


def test_small_cie_image_still_says_which_point_is_which() -> None:
    """Mały diagram chromatyczności ma mówić, który punkt jest którą próbką.

    Przy 7,7 cm legenda dziesięciu próbek nie mieściła się na diagramie, więc
    znikała — a razem z nią numery przy punktach, bo same numery niczego nie
    wyjaśniają. Zostawały anonimowe kółka. Obok diagramu jest miejsce: ma równe
    skale osi, więc na prostokątnym obrazku nie wypełnia szerokości.
    """
    zebrane: dict[str, object] = {}
    oryginal = V._save

    def rejestruj(fig, output_dir, base_name, formats, dpi=V._STANDARD_DPI):
        sciezki = oryginal(fig, output_dir, base_name, formats, dpi)
        zebrane[base_name] = fig
        return sciezki

    def znaczniki_czasu(folder: Path) -> list[Path]:
        # Tak nazywa próbki eksport z zestawu 3: piętnaście znaczników czasu
        # i jedna nazwa diody. Wspólnego początku nie ma, więc nazwy się nie
        # skracają, a legenda wychodzi szeroka — to ją najtrudniej zmieścić.
        pliki = _spectra(folder, count=15)
        for numer, plik in enumerate(pliki):
            nazwa = ("Oprawa-27-0480" if numer == 0
                     else f"2024-03-15T{11 + numer // 4:02d}:{(numer * 7) % 60:02d}:{(numer * 13) % 60:02d}")
            tresc = plik.read_text(encoding="utf-8").splitlines()
            tresc[0] = f";Name\t{nazwa}"
            plik.write_text("\n".join(tresc), encoding="utf-8")
        return pliki

    V._save = rejestruj
    try:
        przypadki = [(rozmiar, zestaw) for rozmiar in (ImageSize(7.7, 6.0, 300), ImageSize(8.5, 6.5, 300))
                     for zestaw in (_spectra, znaczniki_czasu)]
        for rozmiar, zestaw in przypadki:
            zebrane.clear()
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                pliki = zestaw(folder)
                wynik = _przebieg(folder, pliki, image_size=rozmiar)
                ciemne = _ciemne_piksele_na_brzegu(wynik / "cie1931_xy.png")
                assert ciemne == 0, f"{rozmiar}: diagram ucięty przy krawędzi ({ciemne} px)"

                figura = zebrane["cie1931_xy"]
                FigureCanvasAgg(figura)
                figura.canvas.draw()
                rysownik = figura.canvas.get_renderer()
                os_wykresu = figura.axes[0]
                legenda = os_wykresu.get_legend()
                assert legenda is not None, f"{rozmiar}: diagram bez legendy próbek"
                wpisy = [n.get_text() for n in legenda.get_texts()]
                assert len(wpisy) == len(pliki), f"{rozmiar}: legenda ma {len(wpisy)} wpisów"
                ramka = legenda.get_window_extent(rysownik)
                brzeg = figura.bbox
                assert (ramka.x0 >= brzeg.x0 and ramka.x1 <= brzeg.x1
                        and ramka.y0 >= brzeg.y0 and ramka.y1 <= brzeg.y1), (
                    f"{rozmiar}: legenda wychodzi poza obrazek"
                )
                numery = [n.get_text() for n in os_wykresu.texts
                          if n.get_text().replace(",", "").replace(" ", "").isdigit()]
                assert numery, f"{rozmiar}: punkty diagramu nie mają numerów"
    finally:
        V._save = oryginal


def test_cie_title_stays_inside_small_images_with_the_largest_font() -> None:
    """Tytuł diagramu przy czcionce 14 pt nie może wystawać poza mały obrazek.

    Legenda postawiona obok diagramu dosuwa go do lewego brzegu, a wyśrodkowany
    nad nim tytuł wystawał poza obrazek szeroki na 7,7 i 8,5 cm — o 2 do 6 pikseli
    na danych z zestawu 1. Tytuł dopasowywał się tylko raz, zanim legenda
    stanęła na swoim miejscu.
    """
    dane = Path(__file__).resolve().parent.parent.parent / "zestaw 1"
    pliki = [p for p in sorted(dane.glob("*.txt")) if not p.name.startswith("CK")]
    if not pliki:
        print("POMINIETO - brak danych pomiarowych")
        return
    from spektrometryka.analysis import compute_metrics
    from spektrometryka.parser import parse_spectrosoft_txt
    from spektrometryka.plotting import font_scale_context

    metryki = [compute_metrics(parse_spectrosoft_txt(plik)) for plik in pliki]
    rysunki: list = []
    oryginal = V._save
    V._save = lambda fig, *_a, **_k: (rysunki.append(fig), [])[1]
    try:
        with tempfile.TemporaryDirectory() as tmp, font_scale_context(1.4):
            for rozmiar in (ImageSize(7.7, 6.0, 300), ImageSize(8.5, 6.5, 300)):
                for ile in (3, len(metryki)):
                    rysunki.clear()
                    V.plot_cie1931(metryki[:ile], Path(tmp), size=rozmiar)
                    figura = rysunki[0]
                    # Tak jak `_save` przed zapisem
                    V._layout(figura)
                    figura.canvas.draw()
                    obrys = figura.axes[0].title.get_window_extent(figura.canvas.get_renderer())
                    brzeg = figura.bbox
                    assert obrys.x0 >= brzeg.x0 and obrys.x1 <= brzeg.x1, (
                        f"{rozmiar}, {ile} próbek: tytuł od {obrys.x0:.0f} do {obrys.x1:.0f} px "
                        f"na obrazku szerokim na {brzeg.width:.0f} px"
                    )
    finally:
        V._save = oryginal


def _widgety(okno, klasa: str) -> list:
    znalezione: list = []

    def obejdz(widget) -> None:
        if widget.winfo_class() == klasa:
            znalezione.append(widget)
        for dziecko in widget.winfo_children():
            obejdz(dziecko)

    obejdz(okno)
    return znalezione


def _obsluz_okno_rozmiaru(root, *, klucz=None, wartosci=(), przycisk):
    """Zadanie dla `after`: w modalnym oknie rozmiaru wybiera pozycję i klika."""
    def zadanie() -> None:
        okna = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
        if not okna:
            root.after(30, zadanie)
            return
        okno = okna[-1]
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

    return zadanie


def _app(folder: Path):
    set_language("pl")
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    app = SpektroMetrykaApp(root)
    app._load_paths(_spectra(folder, count=3))
    app.select_all()
    app.output_dir.set(str(folder / "wyniki"))
    for _ in range(4):
        root.update()
    return root, app


def _teardown(root, app) -> None:
    try:
        app.stop_ui_queue()
        root.update()
    except tk.TclError:
        pass
    root.destroy()


def _poczekaj_na_koniec(root, app) -> bool:
    koniec = time.time() + _TIMEOUT_S
    while time.time() < koniec:
        root.update()
        app._drain_ui_queue()
        if not app._analysis_running:
            for _ in range(5):
                root.update()
                app._drain_ui_queue()
                time.sleep(0.03)
            return True
        time.sleep(0.05)
    return False


def test_run_asks_for_the_size_and_passes_it_to_the_analysis() -> None:
    """„Uruchom analizę" pyta o rozmiar wykresów i przekazuje go przebiegowi.

    Rezygnacja w oknie rozmiaru nie uruchamia analizy. Bez zapisu wykresów okno
    się nie pojawia, a przebieg nie dostaje żadnego rozmiaru.
    """
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        built = _app(folder)
        if built is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = built

        wywolania: list[dict] = []

        def falszywy_przebieg(**kwargs):
            wywolania.append(kwargs)

        zapamietane = {
            "pipeline": gui_module.run_pipeline,
            "yesno": messagebox.askyesno,
            "info": messagebox.showinfo,
        }
        gui_module.run_pipeline = falszywy_przebieg
        messagebox.askyesno = lambda *a, **k: False
        messagebox.showinfo = lambda *a, **k: None
        try:
            # Rezygnacja w oknie rozmiaru: analiza nie rusza
            root.after(50, _obsluz_okno_rozmiaru(root, przycisk=t("btn_cancel")))
            app.run_button.invoke()
            for _ in range(5):
                root.update()
            assert not wywolania and not app._analysis_running, "rezygnacja uruchomiła analizę"

            root.after(50, _obsluz_okno_rozmiaru(
                root, klucz="export_size_word_full", przycisk=t("btn_start_run")))
            app.run_button.invoke()
            assert _poczekaj_na_koniec(root, app), "analiza nie skończyła się w czasie"
            assert wywolania and wywolania[-1].get("image_size") == R.PRESETS["export_size_word_full"], (
                f"przebieg dostał rozmiar {wywolania[-1].get('image_size') if wywolania else None}"
            )
            assert app._rozmiar_analizy_klucz == "export_size_word_full", "wybór nie został zapamiętany"

            # Bez zapisu wykresów o rozmiar nie ma co pytać
            pytania: list[dict] = []
            app._zapytaj_o_rozmiar_obrazka = lambda **k: pytania.append(k)
            app.generate_plots.set(False)
            root.update()
            app.run_button.invoke()
            assert _poczekaj_na_koniec(root, app), "druga analiza nie skończyła się w czasie"
            assert not pytania, "analiza bez wykresów zapytała o rozmiar obrazków"
            assert len(wywolania) == 2 and wywolania[-1].get("image_size") is None, (
                "przebieg bez wykresów dostał rozmiar obrazków"
            )
        finally:
            gui_module.run_pipeline = zapamietane["pipeline"]
            messagebox.askyesno = zapamietane["yesno"]
            messagebox.showinfo = zapamietane["info"]
            _teardown(root, app)


def test_shortcut_inside_the_size_dialog_does_not_open_another() -> None:
    """F5 wciśnięte w otwartym oknie rozmiaru nie otwiera drugiego takiego okna.

    Okno przejmuje klawiaturę, ale skróty są przypięte do całego programu.
    """
    with tempfile.TemporaryDirectory() as tmp:
        built = _app(Path(tmp))
        if built is None:
            return
        root, app = built
        zapamietane = (gui_module.run_pipeline, messagebox.showinfo)
        gui_module.run_pipeline = lambda **kw: None
        messagebox.showinfo = lambda *a, **k: None
        liczby: list[int] = []

        def okna() -> list:
            return [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]

        def w_oknie() -> None:
            if not okna():
                root.after(30, w_oknie)
                return
            okno = okna()[-1]
            root.after(100, policz_i_zamknij)
            (okno.focus_get() or okno).event_generate("<F5>")

        def policz_i_zamknij() -> None:
            liczby.append(len(okna()))
            for okno in reversed(okna()):
                for guzik in _widgety(okno, "TButton"):
                    if guzik.cget("text") == t("btn_cancel"):
                        guzik.invoke()
                        break

        try:
            root.after(50, w_oknie)
            app.uruchom_analize()
            for _ in range(5):
                root.update()
            assert liczby == [1], f"po F5 w oknie rozmiaru otwartych okien: {liczby}"
        finally:
            gui_module.run_pipeline, messagebox.showinfo = zapamietane
            _teardown(root, app)


def test_session_brings_back_the_analysis_image_size() -> None:
    """Rozmiar obrazków z analizy ma wrócić razem z sesją, jak przełączniki PNG i SVG.

    Zapis, którego nie da się odczytać, nie może z kolei zablokować wczytania
    całej sesji — wtedy zostaje rozmiar standardowy.
    """
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        built = _app(folder)
        if built is None:
            return
        root, app = built
        try:
            app._rozmiar_analizy_klucz = R.CUSTOM_KEY
            app._rozmiar_analizy_wlasny = ImageSize(13.0, 9.0, 250)

            payload = json.loads(json.dumps(app._zbuduj_zapis_widoku()))
            app._rozmiar_analizy_klucz = R.STANDARD_KEY
            app._rozmiar_analizy_wlasny = None
            app._zastosuj_zapis_widoku(payload)
            root.update()

            assert app._rozmiar_analizy_klucz == R.CUSTOM_KEY, app._rozmiar_analizy_klucz
            assert app._rozmiar_analizy_wlasny == ImageSize(13.0, 9.0, 250)

            payload["image_size"] = {"key": R.CUSTOM_KEY, "custom": {"width_cm": "szeroko"}}
            app._zastosuj_zapis_widoku(payload)
            root.update()
            assert app._rozmiar_analizy_klucz == R.STANDARD_KEY, (
                f"nieczytelny zapis dał {app._rozmiar_analizy_klucz!r} zamiast standardowego"
            )
        finally:
            _teardown(root, app)


if __name__ == "__main__":
    for nazwa, funkcja in sorted(globals().items()):
        if nazwa.startswith("test_") and callable(funkcja):
            funkcja()
    print("OK - analiza zapisuje obrazki w wybranym rozmiarze, raport zostaje standardowy.")
