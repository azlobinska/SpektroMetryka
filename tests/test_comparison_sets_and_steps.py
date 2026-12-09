"""Uzupełnienia analizy w oknie: tabela metryk, Δu′v′, karta Zestawy i łączone kroki przetwarzania.

Uruchomienie samodzielne:
    python tests/test_comparison_sets_and_steps.py
"""
from __future__ import annotations

import sys
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from test_settings_and_comparison import _build, _teardown  # noqa: E402

import pandas as pd  # noqa: E402

from spektrometryka.compare import spectrum_labels  # noqa: E402
from spektrometryka.gui import _kroki_z_zapisu  # noqa: E402
from spektrometryka.i18n import t  # noqa: E402


def _widgety(rodzic):
    for dziecko in rodzic.winfo_children():
        yield dziecko
        yield from _widgety(dziecko)


def _tabela(app, pierwszy_naglowek: str) -> ttk.Treeview:
    for widget in _widgety(app._comparison_notebook):
        if isinstance(widget, ttk.Treeview) and widget["columns"] and \
                widget.heading(widget["columns"][0], "text") == pierwszy_naglowek:
            return widget
    raise AssertionError(f"brak tabeli z kolumną „{pierwszy_naglowek}”")


def _naglowki(drzewo: ttk.Treeview) -> list[str]:
    return [drzewo.heading(kolumna, "text") for kolumna in drzewo["columns"]]


def _wiersze(drzewo: ttk.Treeview) -> list[dict[str, str]]:
    naglowki = _naglowki(drzewo)
    return [dict(zip(naglowki, (str(v) for v in drzewo.item(iid, "values")))) for iid in drzewo.get_children("")]


def _w_oknie(cialo) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        zbudowane = _build(Path(tmp))
        if zbudowane is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app = zbudowane
        try:
            cialo(root, app, Path(tmp))
        finally:
            _teardown(root, app)


def test_comparison_tables_show_white_led_metrics_uv_and_sets() -> None:
    prawdziwe = (filedialog.asksaveasfilename, messagebox.showinfo)

    def cialo(root, app, tmp):
        app.plot_notebook.select(2)
        for _ in range(6):
            root.update()

        metryki = _tabela(app, t("col_sample"))
        for naglowek in (t("rep_col_duv"), t("rep_col_ansi"), t("rep_col_ra"), t("rep_col_r9"),
                         t("rep_col_rf"), t("rep_col_rg"), t("rep_col_sp")):
            assert naglowek in _naglowki(metryki), (naglowek, _naglowki(metryki))
        pierwszy = _wiersze(metryki)[0]
        assert pierwszy[t("rep_col_duv")] != "-" and pierwszy[t("rep_col_ra")] != "-", pierwszy

        pary = _tabela(app, t("col_pair"))
        assert t("col_delta_uv") in _naglowki(pary)
        assert all(float(w[t("col_delta_uv")]) >= 0 for w in _wiersze(pary)), _wiersze(pary)

        zestawy = _tabela(app, t("col_set"))
        wiersze = _wiersze(zestawy)
        assert len(wiersze) == 1 and wiersze[0]["n"] == "4", wiersze
        assert "±" in wiersze[0][t("col_luminance")], wiersze[0]
        karty = app._comparison_notebook
        assert t("tab_sets") in [karty.tab(k, "text") for k in karty.tabs()]

        cel = tmp / "zestawy.csv"
        filedialog.asksaveasfilename = lambda *a, **k: str(cel)
        messagebox.showinfo = lambda *a, **k: None
        app._zapisz_csv_zestawow()
        zapis = pd.read_csv(cel)
        assert int(zapis.loc[0, "n"]) == 4 and "cct_K_sd" in zapis.columns

    try:
        _w_oknie(cialo)
    finally:
        filedialog.asksaveasfilename, messagebox.showinfo = prawdziwe


def test_processing_steps_are_combined_saved_and_read_from_old_sessions() -> None:
    def cialo(root, app, tmp):
        teksty = [w.cget("text") for w in _widgety(app.settings_inner) if isinstance(w, ttk.Checkbutton)]
        assert t("chk_baseline") in teksty and t("chk_smooth") in teksty, teksty

        nazwy = set(spectrum_labels(app._current_plot_records()))
        app.processing_baseline.set(True)
        app.processing_normalize.set("max")
        app.odswiez_wykres()
        root.update()
        assert app._current_processing_options().steps() == ("baseline_subtract", "normalize_max")
        szczyty = [float(linia.get_ydata().max()) for linia in app.ax.get_lines() if linia.get_label() in nazwy]
        assert szczyty and all(abs(s - 1.0) < 1e-9 for s in szczyty), szczyty

        zapis = app._zbuduj_zapis_widoku()
        assert (zapis["processing_baseline"], zapis["processing_smooth"], zapis["processing_normalize"]) == \
            (True, False, "max")
        # Dwa kroki naraz — starsza wersja programu dostaje „brak”, a nie połowę ustawień
        assert zapis["processing_operation"] == "none"

        app.processing_baseline.set(False)
        app.processing_normalize.set("none")
        app._zastosuj_zapis_widoku(zapis)
        assert (app.processing_baseline.get(), app.processing_smooth.get(), app.processing_normalize.get()) == \
            (True, False, "max")

        # Sesja sprzed łączenia kroków: jedna operacja
        dawna = {k: v for k, v in zapis.items() if not k.startswith("processing_")}
        dawna["processing_operation"] = "normalize_area"
        app._zastosuj_zapis_widoku(dawna)
        assert (app.processing_baseline.get(), app.processing_smooth.get(), app.processing_normalize.get()) == \
            (False, False, "area")

    _w_oknie(cialo)


def test_steps_read_from_saved_settings() -> None:
    assert _kroki_z_zapisu({}) is None
    assert _kroki_z_zapisu({"processing_operation": "smooth"}) == (False, True, "none")
    assert _kroki_z_zapisu({"processing_operation": "cos-dziwnego"}) is None
    assert _kroki_z_zapisu({"processing_baseline": True, "processing_normalize": "area",
                            "processing_operation": "smooth"}) == (True, False, "area")
    # Uszkodzony zapis nie włącza kroków po cichu
    assert _kroki_z_zapisu({"processing_smooth": "tak", "processing_normalize": "sepia"}) == (False, False, "none")


if __name__ == "__main__":
    test_steps_read_from_saved_settings()
    test_comparison_tables_show_white_led_metrics_uv_and_sets()
    test_processing_steps_are_combined_saved_and_read_from_old_sessions()
    print("OK - tabele porownania, zestawy i laczone kroki dzialaja w oknie.")
