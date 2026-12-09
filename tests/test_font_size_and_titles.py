"""Czcionka na wykresach i własne tytuły na zapisywanym obrazku.

Użytkowniczka pytała, czy da się dostosować wykresy — wybrała wielkość pisma
(mała / normalna / duża) i możliwość zmiany albo usunięcia tytułu przed
zapisem obrazka. Po przeklikaniu poprosiła o czcionkę jak w edytorze tekstu:
krój i wielkość w punktach, w ustawieniach i osobno dla zapisywanego obrazka.

Uruchomienie samodzielne:
    python tests/test_font_size_and_titles.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from test_file_list_buttons import _build, _teardown  # noqa: E402

import matplotlib  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.text import Text  # noqa: E402

import spektrometryka.pipeline as pipeline  # noqa: E402
from spektrometryka import image_sizes as rozmiary  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402
from spektrometryka.image_sizes import ImageSize  # noqa: E402
from spektrometryka.plotting import (  # noqa: E402
    DEFAULT_FONT_FAMILY,
    available_font_families,
    current_font_family,
    font_scale,
    font_scale_context,
    set_font_family,
    set_font_scale,
)
from spektrometryka.visualization import _lettering  # noqa: E402


def _w_oknie(ile: int, cialo) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        zbudowane = _build(Path(tmp), ile)
        if zbudowane is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app, sciezki = zbudowane
        try:
            cialo(root, app, sciezki, Path(tmp))
        finally:
            set_language("pl")
            set_font_family(DEFAULT_FONT_FAMILY)
            set_font_scale(1.0)
            _teardown(root, app)


def _inny_kroj() -> str | None:
    """Pierwszy krój z listy, który jest w systemie, poza domyślnym."""
    return next((kroj for kroj in available_font_families() if kroj != DEFAULT_FONT_FAMILY), None)


def _widgety(rodzic):
    for dziecko in rodzic.winfo_children():
        yield dziecko
        yield from _widgety(dziecko)


def test_font_scale_is_per_thread_and_restored() -> None:
    assert font_scale() == 1.0
    with font_scale_context(1.25):
        assert font_scale() == 1.25
        w_watku: list[float] = []
        watek = threading.Thread(target=lambda: w_watku.append(font_scale()))
        watek.start()
        watek.join()
        assert w_watku == [1.0], "mnożnik przeciekł do innego wątku"
        pismo = _lettering(None)
        assert pismo.title == 13.0 * 1.25 and pismo.tick == 10.0 * 1.25
        assert _lettering(rozmiary.PRESETS["export_size_word_full"]).label > \
            _lettering(None).label / 1.25 * 0.5
    assert font_scale() == 1.0


def test_font_size_setting_changes_window_charts_and_is_saved_in_session() -> None:
    def cialo(root, app, sciezki, tmp):
        app.select_all()
        app.chart1_var.set(t("chart_overlay"))
        root.update()

        def wielkosci():
            return (app.ax.title.get_fontsize(),
                    app.analysis_figure.axes[0].get_title(loc="left") and
                    app.analysis_figure.axes[0]._left_title.get_fontsize(),
                    app.ax.xaxis.get_ticklabels()[0].get_fontsize())

        normalne = wielkosci()
        app.font_size.set("12")
        app.odswiez_wykres()
        root.update()
        duze = wielkosci()
        for przed, po in zip(normalne, duze):
            assert abs(po - przed * 1.2) < 0.01, (normalne, duze)

        zapis = json.loads(json.dumps(app._zbuduj_zapis_widoku()))
        assert zapis["font_size"] == 12
        app.font_size.set("8")
        app._zastosuj_zapis_widoku(zapis)
        assert app.font_size.get() == "12" and abs(font_scale() - 1.2) < 1e-9

        # Sesje sprzed wyboru czcionki pamiętały trzy stopnie pisma
        for dawna, punkty in (("small", "9"), ("normal", "10"), ("large", "12")):
            app._zastosuj_zapis_widoku({**zapis, "font_size": dawna})
            assert app.font_size.get() == punkty, (dawna, app.font_size.get())
        # Zapis, którego nie da się odczytać, zostawia obecną wielkość
        for zepsuty in ([1, 2], 13, "duża", True):
            app._zastosuj_zapis_widoku({**zapis, "font_size": zepsuty})
            assert app.font_size.get() == "12", (zepsuty, app.font_size.get())
        app.font_size.set("10")
        assert font_scale() == 1.0

    _w_oknie(3, cialo)


def test_font_family_reaches_the_charts_and_the_session_and_waits_for_the_analysis() -> None:
    inny = _inny_kroj()
    if inny is None:
        print("POMINIETO - w systemie nie ma kroju poza domyslnym")
        return

    def cialo(root, app, sciezki, tmp):
        app.select_all()
        app.chart1_var.set(t("chart_overlay"))
        root.update()
        nazwy = root.tk.splitlist(app._pole_kroju.cget("values"))
        assert nazwy[0] == t("font_family_default", name=DEFAULT_FONT_FAMILY), nazwy
        assert inny in nazwy

        app.font_family.set(inny)
        app.odswiez_wykres()
        root.update()
        assert app.ax.title.get_fontname() == inny, app.ax.title.get_fontname()
        assert app.ax.xaxis.get_ticklabels()[0].get_fontname() == inny
        assert app.analysis_figure.axes[0]._left_title.get_fontname() == inny

        zapis = json.loads(json.dumps(app._zbuduj_zapis_widoku()))
        assert zapis["font_family"] == inny
        app.font_family.set(DEFAULT_FONT_FAMILY)
        app._zastosuj_zapis_widoku(zapis)
        assert app.font_family.get() == inny and current_font_family() == inny

        # Krój, którego na tym komputerze nie ma, zostawia obecny i mówi o tym
        wpisy: list[str] = []
        app.log = wpisy.append
        try:
            app._zastosuj_zapis_widoku({**zapis, "font_family": "Krój Z Innego Komputera"})
        finally:
            del app.log
        assert app.font_family.get() == inny
        assert any("Krój Z Innego Komputera" in wpis for wpis in wpisy), wpisy

        # W trakcie analizy krój stoi — analiza rysuje nim w tle swoje pliki
        app._analysis_running = True
        try:
            app._update_action_states()
            assert app._pole_kroju.instate(["disabled"]), "pole kroju aktywne w trakcie analizy"
            app.font_family.set(DEFAULT_FONT_FAMILY)
            assert current_font_family() == inny, "krój zmienił się w trakcie analizy"
        finally:
            app._analysis_running = False
        app._update_action_states()
        root.update()
        assert not app._pole_kroju.instate(["disabled"])
        assert current_font_family() == DEFAULT_FONT_FAMILY, "krój wybrany w trakcie analizy nie trafił do wykresów"
        assert app.ax.title.get_fontname() == DEFAULT_FONT_FAMILY

    _w_oknie(3, cialo)


def test_analysis_run_uses_the_scale_but_the_report_does_not() -> None:
    wywolania: list[tuple[str, float]] = []
    prawdziwe = {nazwa: getattr(pipeline, nazwa)
                 for nazwa in ("plot_all_spectra", "plot_set_averages", "plot_cie1931", "create_pdf_report")}

    def zapisujaca(nazwa):
        def funkcja(*_a, **_k):
            wywolania.append((nazwa, font_scale()))
            return []
        return funkcja

    for nazwa in prawdziwe:
        setattr(pipeline, nazwa, zapisujaca(nazwa))
    try:
        with tempfile.TemporaryDirectory() as tmp:
            import numpy as np
            siatka = np.arange(380.0, 781.0, 2.0)
            plik = Path(tmp) / "w.txt"
            plik.write_text("\n".join(f"{w:.1f}\t{np.exp(-((w - 520) / 40) ** 2):.5f}" for w in siatka),
                            encoding="utf-8")
            pipeline.run_pipeline([plik], Path(tmp) / "wynik", generate_plots=True, generate_pdf=True,
                                  generate_json=False, generate_svg=False, logger=lambda *_: None,
                                  font_scale=1.25)
            info = json.loads((Path(tmp) / "wynik" / "run_info.json").read_text(encoding="utf-8"))
    finally:
        for nazwa, funkcja in prawdziwe.items():
            setattr(pipeline, nazwa, funkcja)
    assert info["font_scale"] == 1.25
    assert info["font_family"] == current_font_family(), info
    pliki = [skala for nazwa, skala in wywolania[:3]]
    raport = [skala for nazwa, skala in wywolania[3:] if nazwa != "create_pdf_report"]
    assert pliki == [1.25, 1.25, 1.25], wywolania
    assert raport == [1.0, 1.0, 1.0], f"raport PDF dostał wykresy z innym pismem: {wywolania}"
    assert font_scale() == 1.0


def test_size_dialog_takes_chart_titles() -> None:
    def cialo(root, app, sciezki, tmp):
        def wypelnij():
            okno = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
            pola = [w for w in _widgety(okno) if isinstance(w, ttk.Entry)
                    and root.getvar(str(w.cget("textvariable"))) in ("Pierwszy", "Drugi")]
            assert len(pola) == 2, "brak pól tytułów w oknie rozmiaru"
            root.setvar(str(pola[0].cget("textvariable")), "  Mój tytuł  ")
            root.setvar(str(pola[1].cget("textvariable")), "")
            next(w for w in _widgety(okno) if isinstance(w, ttk.Button) and w.cget("text") == "Dalej").invoke()

        root.after(300, wypelnij)
        wybor = app._zapytaj_o_rozmiar_obrazka(
            tytul="x", podpowiedz="x", pierwszy_klucz=rozmiary.SCREEN_KEY,
            wybrany_klucz=rozmiary.SCREEN_KEY, wlasny=None, przycisk="Dalej",
            tytuly=["Pierwszy", "Drugi"])
        assert wybor == (rozmiary.SCREEN_KEY, None), wybor
        assert app._tytuly_z_okna == ["Mój tytuł", ""], app._tytuly_z_okna

        # Bez tytułów okno działa jak dotąd
        root.after(300, lambda: next(
            w for w in _widgety(next(o for o in root.winfo_children() if isinstance(o, tk.Toplevel)))
            if isinstance(w, ttk.Button) and w.cget("text") == "Dalej").invoke())
        app._zapytaj_o_rozmiar_obrazka(
            tytul="x", podpowiedz="x", pierwszy_klucz=rozmiary.SCREEN_KEY,
            wybrany_klucz=rozmiary.SCREEN_KEY, wlasny=None, przycisk="Dalej")
        assert app._tytuly_z_okna is None

    _w_oknie(2, cialo)


def test_size_dialog_font_starts_from_the_settings_and_keeps_only_a_different_choice() -> None:
    inny = _inny_kroj()
    if inny is None:
        print("POMINIETO - w systemie nie ma kroju poza domyslnym")
        return

    def cialo(root, app, sciezki, tmp):
        domyslny = t("font_family_default", name=DEFAULT_FONT_FAMILY)
        widziane: list[tuple[str, str]] = []

        def wybierz(kroj: str, pismo: str):
            def w_oknie() -> None:
                okno = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
                listy = [w for w in _widgety(okno) if isinstance(w, ttk.Combobox)]
                lista_krojow = next(w for w in listy if domyslny in root.tk.splitlist(w.cget("values")))
                lista_wielkosci = next(w for w in listy if "10 pt" in root.tk.splitlist(w.cget("values")))
                widziane.append((lista_krojow.get(), lista_wielkosci.get()))
                lista_krojow.set(kroj)
                lista_wielkosci.set(pismo)
                next(w for w in _widgety(okno)
                     if isinstance(w, ttk.Button) and w.cget("text") == "Dalej").invoke()
            return w_oknie

        def zapytaj() -> dict:
            app._zapytaj_o_rozmiar_obrazka(
                tytul="x", podpowiedz="x", pierwszy_klucz=rozmiary.SCREEN_KEY,
                wybrany_klucz=rozmiary.SCREEN_KEY, wlasny=None, przycisk="Dalej",
                wyglad=dict(app._wyglad_obrazka))
            return app._wyglad_z_okna

        root.after(300, wybierz(inny, "12 pt"))
        wybrane = zapytaj()
        assert widziane[-1] == (domyslny, "10 pt"), widziane
        assert (wybrane["czcionka"], wybrane["pismo"]) == (inny, 12), wybrane

        # Następne okno zaczyna od poprzedniego wyboru, a powrót do czcionki
        # z ustawień to znowu brak osobnego wyboru
        app._wyglad_obrazka = dict(wybrane)
        root.after(300, wybierz(domyslny, "10 pt"))
        wybrane = zapytaj()
        assert widziane[-1] == (inny, "12 pt"), widziane
        assert (wybrane["czcionka"], wybrane["pismo"]) == (None, None), wybrane

        # Bez osobnego wyboru okno idzie za ustawieniami
        app._wyglad_obrazka = dict(wybrane)
        app.font_size.set("11")
        root.after(300, wybierz(domyslny, "11 pt"))
        wybrane = zapytaj()
        assert widziane[-1] == (domyslny, "11 pt"), widziane
        assert wybrane["pismo"] is None, wybrane

    _w_oknie(2, cialo)


def test_exported_image_gets_the_typed_titles_and_the_window_keeps_its_own() -> None:
    prawdziwe_zapis = filedialog.asksaveasfilename
    prawdziwe_info = messagebox.showinfo

    def cialo(root, app, sciezki, tmp):
        app.select_all()
        app.chart1_var.set(t("chart_overlay"))
        app.chart2_var.set(t("chart_integral_fwhm"))
        root.update()
        pytania: list[dict] = []

        for klucz in ("export_size_word_full", rozmiary.SCREEN_KEY):
            widziane: list[list[str]] = []

            def okno(**k):
                pytania.append(k)
                app._tytuly_z_okna = ["Mój tytuł", ""]
                # Zapis zaczyna się od `_odswiez_widok_analizy`, więc zanim powstanie
                # obrazek, poprawki układu przechodzi jeszcze wykres w oknie — ze
                # swoimi tytułami. Liczą się dopiero przebiegi po tym pytaniu: na
                # nich rysuje się to, co trafia do pliku.
                widziane.clear()
                return klucz, None

            app._zapytaj_o_rozmiar_obrazka = okno
            prawdziwe_poprawki = type(app)._dopracuj_po_ulozeniu

            def poprawki(figura, rysownik, _p=prawdziwe_poprawki):
                widziane.append([osie.get_title(loc="left") for osie in figura.axes])
                return _p(app, figura, rysownik)

            app._dopracuj_po_ulozeniu = poprawki
            cel = tmp / f"{klucz}.png"
            filedialog.asksaveasfilename = lambda *a, **k: str(cel)
            messagebox.showinfo = lambda *a, **k: None
            app.eksportuj_panel()
            del app._dopracuj_po_ulozeniu
            root.update()

            assert pytania[-1]["tytuly"] == [t("chart_overlay"), t("chart_integral_fwhm")], pytania[-1]
            assert cel.is_file(), f"{klucz}: nie zapisano obrazka"
            assert widziane, f"{klucz}: rysunek nie przeszedł poprawek"
            assert [tytul for tytul in widziane[0] if tytul] == ["Mój tytuł"], widziane[0]
            w_oknie = [osie.get_title(loc="left") for osie in app.analysis_figure.axes]
            assert t("chart_overlay") in w_oknie and t("chart_integral_fwhm") in w_oknie, (
                f"{klucz}: wykres w oknie stracił swoje tytuły: {w_oknie}")

    try:
        _w_oknie(3, cialo)
    finally:
        filedialog.asksaveasfilename = prawdziwe_zapis
        messagebox.showinfo = prawdziwe_info


def test_font_chosen_for_the_image_changes_only_the_saved_image() -> None:
    inny = _inny_kroj()
    if inny is None:
        print("POMINIETO - w systemie nie ma kroju poza domyslnym")
        return
    prawdziwy_zapis = Figure.savefig
    prawdziwe_okna = (filedialog.asksaveasfilename, messagebox.showinfo)

    def cialo(root, app, sciezki, tmp):
        app.select_all()
        app.chart1_var.set(t("chart_overlay"))
        app.chart2_var.set(t("chart_integral_fwhm"))
        root.update()
        zapisane: list[dict] = []

        def podgladajacy(figura, *a, **k):
            napisy = [n for n in figura.findobj(Text) if n.get_visible() and n.get_text().strip()]
            zapisane.append({
                "kroje": {n.get_fontname() for n in napisy},
                "najwieksze": max(n.get_fontsize() for n in napisy),
                "w_programie": list(matplotlib.rcParams["font.family"]),
            })
            return prawdziwy_zapis(figura, *a, **k)

        rozmiar = ImageSize(24.0, 16.0, 100)
        Figure.savefig = podgladajacy
        try:
            app._zapisz_w_rozmiarze(tmp / "zwykly.png", rozmiar, wyglad=dict(app._wyglad_obrazka))
            app._zapisz_w_rozmiarze(tmp / "inny.png", rozmiar,
                                    wyglad={**app._wyglad_obrazka, "czcionka": inny, "pismo": 14})
            # W trakcie analizy krój dostają gotowe napisy — w całym programie
            # nie może się zmienić nawet na chwilę
            app._analysis_running = True
            try:
                app._zapisz_w_rozmiarze(tmp / "w_trakcie.png", rozmiar,
                                        wyglad={**app._wyglad_obrazka, "czcionka": inny})
            finally:
                app._analysis_running = False
        finally:
            Figure.savefig = prawdziwy_zapis
        zwykly, inny_obrazek, w_trakcie = zapisane
        assert zwykly["kroje"] == {DEFAULT_FONT_FAMILY}, zwykly["kroje"]
        assert inny_obrazek["kroje"] == {inny}, inny_obrazek["kroje"]
        assert inny_obrazek["najwieksze"] > zwykly["najwieksze"] * 1.3, (zwykly, inny_obrazek)
        assert inny_obrazek["w_programie"][0] == inny, "napisy nie powstawały od razu w wybranym kroju"
        assert w_trakcie["kroje"] == {inny}, w_trakcie["kroje"]
        assert w_trakcie["w_programie"][0] == DEFAULT_FONT_FAMILY, "krój zmienił się w programie w trakcie analizy"
        # Okno zostaje przy czcionce z ustawień
        assert current_font_family() == DEFAULT_FONT_FAMILY and font_scale() == 1.0
        app.odswiez_wykres()
        root.update()
        assert app.ax.title.get_fontname() == DEFAULT_FONT_FAMILY

        # „Tak jak w oknie" z inną czcionką to osobny rysunek w wymiarach wykresu z okna
        wymiary: list[ImageSize] = []

        def okno_rozmiaru(**_k):
            app._tytuly_z_okna = None
            app._wyglad_z_okna = {**app._wyglad_obrazka, "czcionka": inny, "pismo": None}
            return rozmiary.SCREEN_KEY, None

        app._zapytaj_o_rozmiar_obrazka = okno_rozmiaru
        app._zapisz_w_rozmiarze = lambda sciezka, rozmiar, **_k: wymiary.append(rozmiar)
        filedialog.asksaveasfilename = lambda *a, **k: str(tmp / "ekran.png")
        messagebox.showinfo = lambda *a, **k: None
        try:
            app.eksportuj_panel()
        finally:
            filedialog.asksaveasfilename, messagebox.showinfo = prawdziwe_okna
            del app._zapytaj_o_rozmiar_obrazka, app._zapisz_w_rozmiarze
        assert len(wymiary) == 1, wymiary
        szer, wys = (float(v) for v in app.analysis_figure.get_size_inches())
        assert wymiary[0].dpi == rozmiary.SCREEN_DPI, wymiary[0]
        assert abs(wymiary[0].inches[0] - szer) < 0.01 and abs(wymiary[0].inches[1] - wys) < 0.01, (
            wymiary[0], szer, wys)

    try:
        _w_oknie(3, cialo)
    finally:
        Figure.savefig = prawdziwy_zapis
        filedialog.asksaveasfilename, messagebox.showinfo = prawdziwe_okna


if __name__ == "__main__":
    test_font_scale_is_per_thread_and_restored()
    test_analysis_run_uses_the_scale_but_the_report_does_not()
    test_font_size_setting_changes_window_charts_and_is_saved_in_session()
    test_font_family_reaches_the_charts_and_the_session_and_waits_for_the_analysis()
    test_size_dialog_takes_chart_titles()
    test_size_dialog_font_starts_from_the_settings_and_keeps_only_a_different_choice()
    test_exported_image_gets_the_typed_titles_and_the_window_keeps_its_own()
    test_font_chosen_for_the_image_changes_only_the_saved_image()
    print("OK - czcionka i tytuly na obrazku dzialaja.")
