"""Widoki nadążające za wyborem widm i archiwum bez gubienia danych.

Usterki znalezione w przeglądzie kodu okna, każda potwierdzona w działającym
programie przed poprawką:
  * po „Wyczyść listę" miniatury zostawały z kafelkami usuniętych plików,
  * po usunięciu ostatniego wybranego widma jego kafelek dalej miał „Usuń",
  * przy wpisanym filtrze „Wybierz" na miniaturze zdejmowało zaznaczenie
    z plików, których filtr akurat nie pokazywał,
  * „Zaznacz wszystkie" przebudowywało miniatury dwa razy,
  * tytuł podglądu mówił „focus:" w każdym języku,
  * sesja z niedokończonym wpisem w polu wygładzania nie dawała się zapisać,
  * wpis archiwum trzymał widma dwa razy — w ustawieniach i we własnej kolumnie,
  * „Porównaj" z wpisem z innego komputera nie dodawało żadnego widma, choć
    ich dane leżały w archiwum.

Uruchomienie samodzielne:
    python tests/test_views_follow_selection.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from tkinter import simpledialog, ttk

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from test_archive_roundtrip import _Kolejno, _podstaw_dialogi, _przywroc_dialogi  # noqa: E402
from test_file_list_buttons import _build, _teardown  # noqa: E402

from spektrometryka.archive import ArchiveStore  # noqa: E402
from spektrometryka.gui import _zakres_slupkow  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402


def _widgety(rodzic):
    for dziecko in rodzic.winfo_children():
        yield dziecko
        yield from _widgety(dziecko)


def _przyciski_usun(app) -> int:
    return sum(1 for w in _widgety(app.thumbnails_inner)
               if isinstance(w, ttk.Button) and w.cget("text") == t("btn_thumbnail_remove"))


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
            _teardown(root, app)


def test_clearing_the_list_clears_the_thumbnails() -> None:
    def cialo(root, app, sciezki, _tmp):
        app.select_all()
        root.update()
        assert app.thumbnail_widgets, "przed czyszczeniem miniatury powinny być"
        app.clear_files()
        root.update()
        assert not app.thumbnail_widgets, (
            f"po „Wyczyść listę” zostało {len(app.thumbnail_widgets)} kafelków")

    _w_oknie(3, cialo)


def test_removing_the_last_selected_spectrum_updates_its_tile() -> None:
    def cialo(root, app, sciezki, _tmp):
        app.clear_selection()
        app._przelacz_wybor_wczytanego(0)
        root.update()
        assert _przyciski_usun(app) == 1
        app._usun_z_wybranych(0)
        root.update()
        assert _przyciski_usun(app) == 0, "kafelek niewybranego widma dalej ma „Usuń”"

    _w_oknie(2, cialo)


def test_filter_does_not_drop_the_hidden_selection() -> None:
    def cialo(root, app, sciezki, _tmp):
        app.select_all()
        app._usun_z_wybranych(2)
        app.file_filter.set("widmo-01")
        root.update()
        app._wybierz_sciezki_i_odswiez({str(sciezki[2])}, additive=True)
        root.update()
        assert sorted(app._selected_list_keys) == sorted(str(s) for s in sciezki), (
            f"przy filtrze zostało wybranych {len(app._selected_list_keys)} z 4")

    _w_oknie(4, cialo)


def test_select_all_builds_the_thumbnails_once() -> None:
    def cialo(root, app, sciezki, _tmp):
        app.clear_selection()
        root.update()
        licznik = [0]
        prawdziwa = app.odswiez_miniatury

        def liczaca() -> None:
            licznik[0] += 1
            prawdziwa()

        app.odswiez_miniatury = liczaca
        for auto in (True, False):
            app.auto_refresh_plot.set(auto)
            licznik[0] = 0
            app.select_all()
            assert licznik[0] == 1, f"auto={auto}: miniatury zbudowane {licznik[0]} razy"
            app.clear_selection()

    _w_oknie(4, cialo)


def test_preview_title_speaks_the_window_language() -> None:
    def cialo(root, app, sciezki, _tmp):
        app.select_all()
        app.focused_path = str(sciezki[0])
        app.odswiez_wykres()
        assert app.ax.get_title() == "Podgląd widm (3 pliki) | wyróżnione: widmo-00", app.ax.get_title()
        set_language("en")
        app.odswiez_wykres()
        assert app.ax.get_title() == "Spectrum Preview (3 files) | highlighted: widmo-00", app.ax.get_title()

    _w_oknie(3, cialo)


def test_session_saves_with_an_unfinished_smoothing_entry() -> None:
    def cialo(root, app, sciezki, _tmp):
        app.smooth_window_nm.set("1.")
        app.smooth_window_nm.set("abc")
        config = app._zbuduj_zapis_widoku()
        assert config["smooth_window_nm"] > 0
        json.dumps(config)

    _w_oknie(2, cialo)


def test_archive_keeps_spectra_once_and_restores_them_without_files() -> None:
    prawdziwe = _podstaw_dialogi()

    def cialo(root, app, sciezki, tmp):
        app.archive_store = ArchiveStore(tmp / "archiwum.db")
        app.select_all()
        simpledialog.askstring = _Kolejno("seria", "")
        app.zapisz_w_archiwum()
        wpis = app.archive_store.list_measurements()[0]
        assert "spectra_data" not in json.loads(wpis.config_json), "widma zapisane drugi raz w ustawieniach"
        assert len(json.loads(wpis.spectra_data_json)) == 3

        # Plików już nie ma — widma muszą wrócić z samego wpisu
        for sciezka in sciezki:
            sciezka.unlink()
        app.open_archive_window()
        root.update()
        app.archive_tree.selection_set(app.archive_tree.get_children()[0])
        app.load_from_archive()
        root.update()
        assert len(app.records_by_path) == 3, f"przywrócono {len(app.records_by_path)} z 3 widm"
        assert len(app._selected_list_keys) == 3

    try:
        _w_oknie(3, cialo)
    finally:
        _przywroc_dialogi(prawdziwe)


def test_compare_uses_the_spectra_stored_in_the_entry() -> None:
    prawdziwe = _podstaw_dialogi()

    def cialo(root, app, sciezki, tmp):
        app.archive_store = ArchiveStore(tmp / "archiwum.db")
        obcy = str(tmp / "inny_komputer" / "pomiar.txt")
        app.archive_store.save_measurement(
            name="z innego komputera", comment="", output_dir="", config={},
            file_paths=[obcy], selected_paths=[obcy],
            spectra_data={obcy: app.records_by_path[str(sciezki[0])].to_dict()},
        )
        app.clear_selection()
        app._przelacz_wybor_wczytanego(1)
        app.open_archive_window()
        root.update()
        app.archive_tree.selection_set(app.archive_tree.get_children()[0])
        app.compare_with_archive()
        root.update()
        assert obcy in app.records_by_path, "widmo z wpisu nie trafiło do okna"
        assert set(app._selected_list_keys) == {str(sciezki[1]), obcy}, app._selected_list_keys

    try:
        _w_oknie(2, cialo)
    finally:
        _przywroc_dialogi(prawdziwe)


def test_session_restores_view_settings_in_another_language() -> None:
    """Tło, tryb wyróżniania i wykresy Analizy wracają z sesji — także w innym języku.

    Siatka i odświeżanie z tego samego panelu wracały, a tło i wyróżnianie
    wracały domyślne. Wykresy zakładki Analiza zawsze wracały do „Nałożenie
    widm" i „Brak".
    """
    def cialo(root, app, sciezki, _tmp):
        app.select_all()
        app.focus_mode.set(False)
        app._chart_bg_color.set("#ffeedd")
        app.chart1_var.set(t("chart_cie1931"))
        app.chart2_var.set(t("chart_integral_fwhm"))
        zapis = json.loads(json.dumps(app._zbuduj_zapis_widoku()))

        app.focus_mode.set(True)
        app._chart_bg_color.set("#ffffff")
        app.chart1_var.set(t("chart_overlay"))
        app.chart2_var.set(t("chart_none"))
        set_language("en")
        app._zastosuj_zapis_widoku(zapis)
        root.update()
        assert app.focus_mode.get() is False
        assert app._chart_bg_color.get() == "#ffeedd"
        assert app._bg_swatch.cget("bg") == "#ffeedd"
        assert app.chart1_var.get() == t("chart_cie1931") == "CIE 1931 Chromaticity", app.chart1_var.get()
        assert app.chart2_var.get() == t("chart_integral_fwhm"), app.chart2_var.get()

        # Uszkodzony kolor nie może zablokować sesji
        app._zastosuj_zapis_widoku({**zapis, "chart_background": "nie-kolor"})
        assert app._chart_bg_color.get() == "#ffeedd"

    _w_oknie(2, cialo)


def test_bar_ranges_always_have_a_scale() -> None:
    assert _zakres_slupkow([0.0, 0.0]) == (1.0, 0.0)
    assert _zakres_slupkow([]) == (1.0, 0.0)
    assert _zakres_slupkow([None, float("nan"), 3.0]) == (3.0, 0.0)
    assert _zakres_slupkow([-2.0, 5.0]) == (5.0, -2.0)
    assert _zakres_slupkow([-2.0, -1.0]) == (0.0, -2.0)


if __name__ == "__main__":
    test_bar_ranges_always_have_a_scale()
    test_clearing_the_list_clears_the_thumbnails()
    test_removing_the_last_selected_spectrum_updates_its_tile()
    test_filter_does_not_drop_the_hidden_selection()
    test_select_all_builds_the_thumbnails_once()
    test_preview_title_speaks_the_window_language()
    test_session_saves_with_an_unfinished_smoothing_entry()
    test_archive_keeps_spectra_once_and_restores_them_without_files()
    test_compare_uses_the_spectra_stored_in_the_entry()
    test_session_restores_view_settings_in_another_language()
    print("OK - widoki nadążają za wyborem, archiwum niczego nie gubi.")
