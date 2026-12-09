"""Elementy sterujące Analizy i Porównania, które dotąd myliły użytkownika.

Trzy usterki zgłoszone po pokazie programu:
  * wykres „Widma znormalizowane" dzielił przez maksimum niezależnie od tego,
    co wybrano w Przetwarzaniu — przełącznik normalizacji nic tam nie zmieniał,
  * przełącznik tła w barwach widma dawał się zaznaczyć także na wykresach,
    których oś pozioma nie jest długością fali, i nie działo się po tym nic,
  * wybór wzorca i eksporty tabel zostawały widoczne w Porównaniu nawet bez
    dwóch widm — z nazwami plików z poprzedniego zestawu.

Czwarty test pilnuje przybliżania kółkiem z klawiszem Ctrl.

Uruchomienie samodzielne:
    python tests/test_analysis_controls.py
"""
from __future__ import annotations

import sys
import tempfile
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

from matplotlib import colors  # noqa: E402

from spektrometryka.gui import SpektroMetrykaApp  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402

SIATKA = np.arange(380.0, 781.0, 2.0)


def _zbuduj(folder: Path, ile: int = 3):
    """Program z kilkoma syntetycznymi widmami, wszystkie wybrane."""
    set_language("pl")
    try:
        root = tk.Tk()
    except tk.TclError:
        print("POMINIETO - tkinter nie wstaje, test nic nie sprawdzil")
        return None
    root.withdraw()
    app = SpektroMetrykaApp(root)
    sciezki = []
    for indeks in range(ile):
        wartosci = 10.0 * np.exp(-((SIATKA - (450.0 + indeks * 40.0)) ** 2) / (2 * 30.0 ** 2)) + 0.5
        sciezka = folder / f"widmo-{indeks}.txt"
        sciezka.write_text(
            "\n".join(f"{wl:.1f}\t{v:.5f}" for wl, v in zip(SIATKA, wartosci)),
            encoding="utf-8",
        )
        sciezki.append(sciezka)
    app._load_paths(sciezki)
    app.select_all()
    for _ in range(4):
        root.update()
    return root, app


def _sprzataj(root: tk.Tk, app: SpektroMetrykaApp) -> None:
    app.stop_ui_queue()
    try:
        root.update()
    except tk.TclError:
        pass
    root.destroy()
    set_language("pl")


def _krzywe_widm(ax) -> list:
    """Linie samych widm — bez średniej, która ma własny opis w legendzie."""
    return [linia for linia in ax.get_lines()
            if linia.get_label() not in (t("legend_mean"), t("legend_std"))
            and not linia.get_label().startswith("_")]


def _calka(y, x) -> float:
    trapezoid = getattr(np, "trapezoid", None) or np.trapz
    return float(trapezoid(y, x))


def test_normalized_chart_follows_the_chosen_normalization() -> None:
    with tempfile.TemporaryDirectory() as folder:
        zbudowane = _zbuduj(Path(folder))
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            app.chart1_var.set(t("chart_normalized"))
            app.chart2_var.set(t("chart_none"))

            app.processing_normalize.set("max")
            app._odswiez_widok_analizy()
            for _ in range(3):
                root.update()
            krzywe = _krzywe_widm(app.analysis_figure.axes[0])
            assert krzywe, "wykres znormalizowany nie narysował żadnego widma"
            for linia in krzywe:
                szczyt = float(np.max(linia.get_ydata()))
                assert abs(szczyt - 1.0) < 1e-6, f"szczyt {szczyt}, oczekiwano 1"

            app.processing_normalize.set("area")
            app._odswiez_widok_analizy()
            for _ in range(3):
                root.update()
            krzywe = _krzywe_widm(app.analysis_figure.axes[0])
            assert krzywe, "wykres znormalizowany nie narysował żadnego widma"
            for linia in krzywe:
                pole = _calka(np.abs(linia.get_ydata()), linia.get_xdata())
                assert abs(pole - 1.0) < 1e-3, f"pole {pole}, oczekiwano 1"
        finally:
            _sprzataj(root, app)


def test_spectral_background_is_greyed_out_where_it_does_nothing() -> None:
    with tempfile.TemporaryDirectory() as folder:
        zbudowane = _zbuduj(Path(folder))
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            def dostepny() -> bool:
                for _ in range(3):
                    root.update()
                return "disabled" not in app._tlo_analizy_chk.state()

            app.chart1_var.set(t("chart_overlay"))
            app.chart2_var.set(t("chart_none"))
            assert dostepny(), "tło powinno działać na nałożeniu widm"

            app.chart1_var.set(t("chart_cie1931"))
            assert dostepny(), "diagram CIE ma własną wersję tła"

            app.chart1_var.set(t("chart_ra_r9"))
            assert not dostepny(), "na słupkach Ra i R9 tło nic nie zmienia"

            # Drugi wykres wystarczy, żeby przełącznik znów miał sens
            app.chart2_var.set(t("chart_mean_std"))
            assert dostepny(), "drugi wykres używa tła, więc przełącznik działa"
        finally:
            _sprzataj(root, app)


def test_reference_row_disappears_without_two_spectra() -> None:
    with tempfile.TemporaryDirectory() as folder:
        zbudowane = _zbuduj(Path(folder))
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            app.odswiez_karte_porownania()
            for _ in range(3):
                root.update()
            # Pole wyboru wzorca stoi teraz w karcie „Względem wzorca", budowanej
            # od nowa przy każdym odświeżeniu - dlatego sięgamy po nie ponownie.
            assert app._comp_row_exports.winfo_manager(), "eksporty powinny być widoczne"
            assert len(app._reference_box.cget("values")) > 1, "lista wzorców powinna mieć widma"

            # Wzorzec wybrany, a potem zestaw opróżniony — tak powstawał stan,
            # w którym lista pokazywała nazwy plików, których już nie ma
            app.reference_var.set(app._reference_box.cget("values")[1])
            app.odswiez_karte_porownania()
            app._selected_list_keys.clear()
            app.selected_list.delete(0, tk.END)
            app.odswiez_karte_porownania()
            for _ in range(3):
                root.update()

            assert not app._comp_row_exports.winfo_manager(), "eksporty miały zniknąć"
            assert app._wybory_wzorca == [t("reference_none")], \
                "lista wzorców zatrzymała nazwy z poprzedniego zestawu"
            assert app.reference_var.get() == t("reference_none")
        finally:
            _sprzataj(root, app)


def test_ctrl_and_wheel_zoom_the_chart() -> None:
    with tempfile.TemporaryDirectory() as folder:
        zbudowane = _zbuduj(Path(folder))
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            app.chart1_var.set(t("chart_overlay"))
            app.chart2_var.set(t("chart_none"))
            app._odswiez_widok_analizy()
            app.analysis_canvas.draw()
            for _ in range(3):
                root.update()

            osie = app.analysis_figure.axes[0]
            ramka = osie.get_window_extent()
            # Ctrl rozpoznajemy po `modifiers`, bo tak zgłasza go matplotlib,
            # gdy wykres nie ma jeszcze kursora klawiatury — a tak jest, dopóki
            # użytkownik w niego nie kliknie
            srodek = SimpleNamespace(
                inaxes=osie, button="up", key=None, modifiers=frozenset({"ctrl"}),
                x=(ramka.x0 + ramka.x1) / 2.0, y=(ramka.y0 + ramka.y1) / 2.0,
                canvas=app.analysis_canvas,
            )

            def szerokosc() -> float:
                dol, gora = osie.get_xlim()
                return abs(gora - dol)

            przed = szerokosc()
            app._zoom_kolkiem(srodek)
            po_przyblizeniu = szerokosc()
            assert po_przyblizeniu < przed, "Ctrl i kółko w górę miały przybliżyć"

            srodek.button = "down"
            app._zoom_kolkiem(srodek)
            assert abs(szerokosc() - przed) < przed * 1e-6, "kółko w dół miało wrócić do punktu wyjścia"

            # Bez Ctrl kółko zostaje przy przewijaniu paneli
            bez_ctrl = SimpleNamespace(
                inaxes=osie, button="up", key=None, modifiers=frozenset(),
                x=srodek.x, y=srodek.y, canvas=app.analysis_canvas,
            )
            app._zoom_kolkiem(bez_ctrl)
            assert abs(szerokosc() - przed) < przed * 1e-6, "samo kółko nie powinno przybliżać"

            # Starsze wersje matplotlib podają tylko `key` — ta droga też działa
            stara_droga = SimpleNamespace(
                inaxes=osie, button="up", key="control",
                x=srodek.x, y=srodek.y, canvas=app.analysis_canvas,
            )
            app._zoom_kolkiem(stara_droga)
            assert szerokosc() < przed, "Ctrl zgłoszony w polu `key` też ma przybliżać"
        finally:
            _sprzataj(root, app)


def _siatka_widoczna(ax) -> bool:
    linie = list(ax.xaxis.get_gridlines()) + list(ax.yaxis.get_gridlines())
    return any(linia.get_visible() for linia in linie)


def test_grid_switch_reaches_every_analysis_chart() -> None:
    """Przełącznik siatki obowiązuje także w Analizie.

    Wykresy tej zakładki rysowały siatkę na sztywno, więc zdjęcie przełącznika
    w Ustawieniach zmieniało tylko podgląd.
    """
    with tempfile.TemporaryDirectory() as folder:
        zbudowane = _zbuduj(Path(folder))
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            for widok in (t("chart_overlay"), t("chart_mean_std"), t("chart_ra_r9"),
                          t("chart_integral_fwhm")):
                app.chart1_var.set(widok)
                app.chart2_var.set(t("chart_none"))

                app.show_grid.set(True)
                app._odswiez_widok_analizy()
                for _ in range(2):
                    root.update()
                assert _siatka_widoczna(app.analysis_figure.axes[0]), f"{widok}: brak siatki"

                app.show_grid.set(False)
                app._odswiez_widok_analizy()
                for _ in range(2):
                    root.update()
                for osie in app.analysis_figure.axes:
                    assert not _siatka_widoczna(osie), f"{widok}: siatka została mimo wyłączenia"
            app.show_grid.set(True)
        finally:
            _sprzataj(root, app)


def test_axis_range_and_scale_reach_the_spectral_charts() -> None:
    """Zakres osi i skala logarytmiczna obowiązują tam, gdzie oś X to długość fali.

    Na wykresach parametrów oś pozioma jest numerem próbki, więc zakres długości
    fali nie ma tam czego opisywać i celowo nie jest stosowany.
    """
    with tempfile.TemporaryDirectory() as folder:
        zbudowane = _zbuduj(Path(folder))
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            def narysuj(widok: str):
                app.chart1_var.set(widok)
                app.chart2_var.set(t("chart_none"))
                app._odswiez_widok_analizy()
                for _ in range(2):
                    root.update()
                return app.analysis_figure.axes[0]

            app.x_min.set("500")
            app.x_max.set("600")
            osie = narysuj(t("chart_overlay"))
            assert abs(osie.get_xlim()[0] - 500.0) < 1e-6 and abs(osie.get_xlim()[1] - 600.0) < 1e-6, \
                f"zakres osi X nie zadziałał: {osie.get_xlim()}"

            slupki = narysuj(t("chart_ra_r9"))
            assert slupki.get_xlim()[1] < 100.0, "zakres długości fali trafił na wykres słupkowy"
            app.x_min.set("")
            app.x_max.set("")

            # Widma syntetyczne z `_zbuduj` są wszędzie dodatnie, więc logarytm
            # da się zastosować — przy ujemnym szumie program zostaje przy skali
            # liniowej i mówi o tym w dzienniku
            app.y_scale.set("log")
            assert narysuj(t("chart_normalized")).get_yscale() == "log"
            assert narysuj(t("chart_ra_r9")).get_yscale() == "linear"
            app.y_scale.set("linear")
        finally:
            _sprzataj(root, app)


def test_scatter_type_reaches_the_spectral_charts() -> None:
    """Wybór wykresu punktowego obowiązuje też w Analizie."""
    with tempfile.TemporaryDirectory() as folder:
        zbudowane = _zbuduj(Path(folder))
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            app.chart1_var.set(t("chart_overlay"))
            app.chart2_var.set(t("chart_none"))

            app.plot_type.set("line")
            app._odswiez_widok_analizy()
            for _ in range(2):
                root.update()
            osie = app.analysis_figure.axes[0]
            nazwy = {linia.get_label() for linia in osie.get_lines()}
            assert any(n.startswith("widmo-") for n in nazwy), "brak widm narysowanych linią"

            app.plot_type.set("scatter")
            app._odswiez_widok_analizy()
            for _ in range(2):
                root.update()
            osie = app.analysis_figure.axes[0]
            nazwy_linii = {linia.get_label() for linia in osie.get_lines()}
            nazwy_punktow = {kolekcja.get_label() for kolekcja in osie.collections}
            assert any(n.startswith("widmo-") for n in nazwy_punktow), \
                "widma nie zostały narysowane punktami"
            assert not any(n.startswith("widmo-") for n in nazwy_linii), \
                "widma nadal są liniami mimo wyboru wykresu punktowego"
            app.plot_type.set("line")
        finally:
            _sprzataj(root, app)


def test_export_png_is_disabled_without_spectra() -> None:
    """Eksport obrazka bez wybranych widm zapisałby sam komunikat „brak plików"."""
    with tempfile.TemporaryDirectory() as folder:
        zbudowane = _zbuduj(Path(folder))
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            for _ in range(2):
                root.update()
            assert "disabled" not in app._btn_export_png.state(), \
                "przy wybranych widmach eksport ma być dostępny"

            app._selected_list_keys.clear()
            app.selected_list.delete(0, tk.END)
            app._update_action_states()
            for _ in range(2):
                root.update()
            assert "disabled" in app._btn_export_png.state(), \
                "eksport PNG pozostał aktywny bez wybranych widm"
        finally:
            _sprzataj(root, app)


def test_metrics_table_explains_what_normalisation_changed() -> None:
    """Po normalizacji tabela metryk musi wyjaśnić, czego normalizacja dotyczy.

    Wykresy pokazują wtedy widma w skali znormalizowanej, a tabela — wielkości
    fotometryczne w skali pomiaru, bo liczone są z widma sprzed normalizacji.
    Zestawienie jednego z drugim bez wyjaśnienia wyglądałoby na niezgodność.
    """
    with tempfile.TemporaryDirectory() as folder:
        zbudowane = _zbuduj(Path(folder))
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            def tekst_zakladki() -> str:
                app.odswiez_karte_porownania()
                for _ in range(3):
                    root.update()
                zebrane: list[str] = []

                def chodz(widget):
                    for dziecko in widget.winfo_children():
                        if dziecko.winfo_class() == "TLabel":
                            try:
                                zebrane.append(str(dziecko.cget("text")))
                            except tk.TclError:
                                pass
                        chodz(dziecko)

                chodz(app._comparison_container)
                return " ".join(zebrane)

            app.processing_normalize.set("none")
            assert t("rep_note_normalized") not in tekst_zakladki(), \
                "nota o normalizacji pojawia się, choć normalizacja jest wyłączona"

            for tryb in ("max", "area"):
                app.processing_normalize.set(tryb)
                assert t("rep_note_normalized") in tekst_zakladki(), \
                    f"brak noty o normalizacji przy ustawieniu {tryb}"
            app.processing_normalize.set("none")
        finally:
            _sprzataj(root, app)


def test_clearing_the_list_leaves_nothing_behind() -> None:
    """Po „Wyczyść listę" nic nie może zostać po poprzednim zestawie.

    Tak wyglądała usterka z wyborem wzorca: lista pokazywała nazwy plików,
    których program już nie miał. Sprawdzam wszystkie miejsca naraz —
    polecenia, listy i wykres.
    """
    with tempfile.TemporaryDirectory() as folder:
        zbudowane = _zbuduj(Path(folder))
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            app.odswiez_karte_porownania()
            app.chart1_var.set(t("chart_overlay"))
            app.chart2_var.set(t("chart_none"))
            app._odswiez_widok_analizy()
            for _ in range(3):
                root.update()
            assert "disabled" not in app._btn_export_png.state()

            app.clear_files()
            app.odswiez_karte_porownania()
            for _ in range(3):
                root.update()

            for nazwa, atrybut in (("Zaznacz wszystko", "_btn_select_all"),
                                   ("Odznacz", "_btn_deselect"),
                                   ("Wyczyść listę", "_btn_clear_list"),
                                   ("Zapisz do archiwum", "_btn_save_archive"),
                                   ("Eksportuj PNG", "_btn_export_png"),
                                   ("Uruchom analizę", "run_button")):
                widget = getattr(app, atrybut, None)
                if widget is None:
                    continue
                assert "disabled" in widget.state(), f"{nazwa}: aktywny po wyczyszczeniu listy"

            # Po wyczyszczeniu listy karty Porównania nie ma, więc nie ma też
            # pola wyboru wzorca - zostaje sama pamięć listy nazw.
            assert app._wybory_wzorca == [t("reference_none")], \
                "lista wzorców zatrzymała nazwy z wyczyszczonego zestawu"
            assert app._reference_box is None, "pole wyboru wzorca zostało po kartach"
            assert not app.selected_files and not app._selected_list_keys

            # Wykres ma powiedzieć, że nie ma czego rysować, a nie zostać
            # ze starymi krzywymi
            osie = app.analysis_figure.axes[0]
            napisy = " ".join(napis.get_text() for napis in osie.texts)
            assert t("no_files_analysis") in napisy, f"na wykresie zostało: {napisy!r}"
            assert not osie.get_lines(), "na wykresie zostały krzywe z poprzedniego zestawu"
        finally:
            _sprzataj(root, app)


def test_wheel_zoom_is_wired_on_every_chart_canvas() -> None:
    """Gest przybliżania ma działać na każdym wykresie, nie na wybranych dwóch.

    Przybliżanie kółkiem dopisaliśmy do podglądu i do Analizy, a karta
    Porównanie (macierz odległości) i Mieszanie zostały bez niego. Użytkownik
    uczy się gestu raz i próbuje go wszędzie; wykres, który jako jedyny nie
    reaguje, wygląda na zepsuty. Test sprawdza samo podpięcie zdarzenia, więc
    nowy wykres dodany bez tej linijki od razu się tu odezwie.
    """
    with tempfile.TemporaryDirectory() as folder:
        zbudowane = _zbuduj(Path(folder))
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            app.odswiez_karte_porownania()
            app.odswiez_karte_mieszania()
            for _ in range(4):
                root.update()

            def podpiete(canvas) -> bool:
                rejestr = getattr(canvas.callbacks, "callbacks", {})
                return bool(rejestr.get("scroll_event"))

            platna = {
                "podgląd": app.canvas,
                "Analiza": app.analysis_canvas,
                "Mieszanie": app._mix_canvas,
            }
            for nazwa, canvas in platna.items():
                assert podpiete(canvas), f"{nazwa}: brak obsługi kółka myszy"

            # Macierz odległości powstaje przy przebudowie karty Porównanie,
            # więc jej płótno trzeba znaleźć wśród widgetów
            znalezione = []

            def szukaj(widget) -> None:
                rysunek = getattr(widget, "figure", None)
                canvas = getattr(rysunek, "canvas", None)
                if canvas is not None and hasattr(canvas, "callbacks"):
                    znalezione.append(canvas)
                for dziecko in widget.winfo_children():
                    szukaj(dziecko)

            szukaj(root)
            bez_zoomu = [c for c in znalezione if not podpiete(c)
                         and c not in (app.canvas, app.analysis_canvas, app._mix_canvas)]
            # Miniatury służą do wybierania widm kliknięciem, nie do oglądania
            # szczegółów — przewijanie nad nimi zostaje przewijaniem panelu
            bez_zoomu = [c for c in bez_zoomu
                         if c.figure.get_size_inches()[0] > 3.0]
            assert not bez_zoomu, (
                f"{len(bez_zoomu)} wykres(y) bez obsługi kółka: "
                f"{[c.figure.get_size_inches().round(1).tolist() for c in bez_zoomu]}"
            )
        finally:
            _sprzataj(root, app)


def test_grid_and_background_reach_the_mixing_chart() -> None:
    """Siatka i kolor tła obowiązują także na wykresie karty Mieszanie.

    README obiecuje, że siatka, paleta, krój i wielkość pisma, tryb focus oraz
    kolor tła „działają na każdym wykresie". Karta Mieszanie miała jedno i
    drugie wpisane na stałe: rysunek zostawał biały i z siatką niezależnie od
    ustawień — ten sam rodzaj usterki co wykresy Analizy, które rysowały
    siatkę na sztywno.
    """
    with tempfile.TemporaryDirectory() as folder:
        zbudowane = _zbuduj(Path(folder))
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            app.odswiez_karte_mieszania()
            for _ in range(4):
                root.update()
            assert app._mix_stan is not None, (
                f"mieszanka się nie policzyła: {app._mix_komunikat}"
            )

            def osie_widm():
                # Pierwszy wykres karty to widma składników; drugi to diagram
                return app._mix_figura.axes[0]

            # Siatka: zdjęcie przełącznika ma ją usunąć
            app.show_grid.set(True)
            app._rysuj_mieszanke()
            for _ in range(2):
                root.update()
            assert _siatka_widoczna(osie_widm()), "siatka nie pojawiła się przy włączonym przełączniku"

            app.show_grid.set(False)
            app._rysuj_mieszanke()
            for _ in range(2):
                root.update()
            assert not _siatka_widoczna(osie_widm()), (
                "siatka została na wykresie Mieszania mimo zdjętego przełącznika"
            )

            # Kolor tła: rysunek i osie mają wziąć kolor z ustawień
            app._chart_bg_color.set("#ffe4b5")
            app._rysuj_mieszanke()
            for _ in range(2):
                root.update()
            tlo_rysunku = app._mix_figura.get_facecolor()
            oczekiwane = colors.to_rgba("#ffe4b5")
            assert tlo_rysunku == oczekiwane, (
                f"tło rysunku Mieszania to {tlo_rysunku}, a miało być {oczekiwane}"
            )
            assert osie_widm().get_facecolor() == oczekiwane, (
                "osie wykresu Mieszania zostały białe mimo wybranego koloru tła"
            )

            # Skala osi Y i zakres osi też tu obowiązują — oś pozioma jest
            # długością fali, więc znaczą to samo co w podglądzie
            app._chart_bg_color.set("#ffffff")
            app.y_scale.set("log")
            app._rysuj_mieszanke()
            for _ in range(2):
                root.update()
            assert osie_widm().get_yscale() == "log", (
                "skala logarytmiczna nie dotarła do wykresu Mieszania"
            )

            app.y_scale.set("linear")
            app.x_min.set("450")
            app.x_max.set("650")
            app._rysuj_mieszanke()
            for _ in range(2):
                root.update()
            lewo, prawo = osie_widm().get_xlim()
            assert abs(lewo - 450.0) < 0.5 and abs(prawo - 650.0) < 0.5, (
                f"zakres osi nie dotarł do wykresu Mieszania: {lewo}–{prawo}"
            )

            # Typ wykresu celowo NIE obowiązuje: rodzaj linii koduje tu rolę
            # serii (składnik, mieszanka, wskazany pomiar), więc punkty
            # zatarłyby, co jest czym
            app.x_min.set("")
            app.x_max.set("")
            app.plot_type.set("scatter")
            app._rysuj_mieszanke()
            for _ in range(2):
                root.update()
            assert osie_widm().get_lines(), (
                "wykres Mieszania stracił linie po przełączeniu na typ punktowy"
            )

            # Tło w barwach widma: oś pozioma jest tu długością fali, więc
            # przełącznik obowiązuje tak samo jak w podglądzie
            app.plot_type.set("line")
            app.spectral_background.set(False)
            app._rysuj_mieszanke()
            for _ in range(2):
                root.update()
            bez_tla = len(osie_widm().images)

            app.spectral_background.set(True)
            app._rysuj_mieszanke()
            for _ in range(2):
                root.update()
            assert len(osie_widm().images) > bez_tla, (
                "pas barw widmowych nie pojawił się na wykresie Mieszania"
            )
        finally:
            _sprzataj(root, app)


def test_background_colour_reaches_the_analysis_panel() -> None:
    """Kolor tła obejmuje też pole wykresu Analizy, nie tylko ramę rysunku.

    Pole miało wpisaną na stałe jasną barwę. Po wybraniu ciemnego tła ciemniała
    sama rama, a wnętrze wykresu zostawało prawie białe — ten sam rodzaj
    usterki co w Mieszaniu wyżej, tylko w zakładce, na którą patrzy się
    najdłużej. README nie robi dla niej wyjątku.
    """
    with tempfile.TemporaryDirectory() as folder:
        zbudowane = _zbuduj(Path(folder))
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            app._chart_bg_color.set("#2b2b3c")
            app.chart1_var.set(t("chart_normalized"))
            app.chart2_var.set(t("chart_none"))
            app._odswiez_widok_analizy()
            for _ in range(4):
                root.update()
            oczekiwane = colors.to_rgba("#2b2b3c")
            assert app.analysis_figure.get_facecolor() == oczekiwane, (
                f"rama rysunku Analizy to {app.analysis_figure.get_facecolor()}"
            )
            osie = app.analysis_figure.axes[0]
            assert osie.get_facecolor() == oczekiwane, (
                "pole wykresu Analizy zostało jasne mimo wybranego koloru tła: "
                f"{osie.get_facecolor()}"
            )
        finally:
            _sprzataj(root, app)


def test_reference_export_is_greyed_out_until_a_reference_is_chosen() -> None:
    """Eksport wzorca ma być wyszarzony, dopóki nie ma wzorca.

    Pozostałe trzy eksporty w tym rzędzie dotyczą tabel, które istnieją zawsze,
    gdy rząd jest widoczny. Ten jeden zależy od wyboru w selektorze obok.
    Program wszędzie indziej mówi „nie teraz" wyglądem kontrolki; ten przycisk
    pozwalał kliknąć i dopiero potem tłumaczył w okienku, czego brakuje.
    """
    with tempfile.TemporaryDirectory() as folder:
        zbudowane = _zbuduj(Path(folder))
        if zbudowane is None:
            return
        root, app = zbudowane
        try:
            app.odswiez_karte_porownania()
            for _ in range(4):
                root.update()
            # Przycisk mieszka w karcie „Względem wzorca", która przy każdym
            # odświeżeniu powstaje od nowa - dlatego czytamy go za każdym razem,
            # zamiast trzymać wskazanie na widget z poprzedniej przebudowy.
            def stan_eksportu() -> tuple:
                return app._btn_export_reference.state()

            assert "disabled" in stan_eksportu(), (
                "bez wybranego wzorca eksport wzorca powinien być wyszarzony"
            )

            wybory = list(app._reference_box["values"])
            assert len(wybory) > 1, f"selektor wzorca nie ma z czego wybierać: {wybory}"
            app.reference_var.set(wybory[1])
            app.odswiez_karte_porownania()
            for _ in range(4):
                root.update()
            assert "disabled" not in stan_eksportu(), (
                "po wybraniu wzorca eksport powinien być czynny"
            )

            app.reference_var.set(wybory[0])
            app.odswiez_karte_porownania()
            for _ in range(4):
                root.update()
            assert "disabled" in stan_eksportu(), (
                "po zdjęciu wzorca eksport powinien znów być wyszarzony"
            )
        finally:
            _sprzataj(root, app)


if __name__ == "__main__":
    for nazwa, funkcja in sorted(globals().items()):
        if nazwa.startswith("test_") and callable(funkcja):
            funkcja()
    print("OK - ustawienia widoku obowiazuja takze w Analizie.")
