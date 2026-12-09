"""Karta Mieszanie: składniki dokładane przyciskiem do sześciu i usuwane znakiem ✕.

Stałe trzy pola nie wystarczały na oprawy z czterema i więcej kanałami.
Użytkowniczka wybrała: na starcie dwa pola, „+ Dodaj składnik" do sześciu,
dołożone pola z możliwością usunięcia.

Uruchomienie samodzielne:
    python tests/test_mixing_components.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from tkinter import ttk

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from test_file_list_buttons import _build, _teardown  # noqa: E402

from spektrometryka.compare import spectrum_labels  # noqa: E402
from spektrometryka.i18n import set_language, t  # noqa: E402


def _przyciski(komorka) -> list:
    return [w for w in komorka.winfo_children() if isinstance(w, ttk.Button)]


def test_components_are_added_up_to_six_and_removed() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        zbudowane = _build(Path(tmp), 6)
        if zbudowane is None:
            print("POMINIETO - brak dostepnego pulpitu")
            return
        root, app, _sciezki = zbudowane
        try:
            set_language("pl")
            app.select_all()
            app.plot_notebook.select(3)
            root.update()
            app.odswiez_karte_mieszania()
            nazwy_widm = spectrum_labels(app._current_plot_records())

            assert len(app._mix_nazwy) == 2, f"pól na starcie: {len(app._mix_nazwy)}"
            assert [n.get() for n in app._mix_nazwy] == nazwy_widm[:2]
            assert all(not _przyciski(k) for k in app._mix_komorki), "startowe pola dają się usunąć"

            for _ in range(10):
                app._mix_dodaj.invoke()
            root.update()
            assert len(app._mix_nazwy) == 6, f"pól po dokładaniu: {len(app._mix_nazwy)}"
            assert "disabled" in app._mix_dodaj.state(), "przycisk dokładania aktywny przy sześciu polach"
            assert [k._etykieta.cget("text") for k in app._mix_komorki] == \
                [t("lbl_mix_component", n=numer) for numer in range(1, 7)]
            assert set(app._mix_pola[5].cget("values")) >= set(nazwy_widm), "nowe pole bez listy widm"

            for nazwa, widmo in zip(app._mix_nazwy, nazwy_widm):
                nazwa.set(widmo)
            app._przelicz_mieszanke()
            assert len(app._mix_stan["rekordy"]) == 6, "mieszanka nie wzięła sześciu składników"

            _przyciski(app._mix_komorki[3])[0].invoke()
            root.update()
            assert len(app._mix_nazwy) == 5 and "disabled" not in app._mix_dodaj.state()
            assert [k._etykieta.cget("text") for k in app._mix_komorki] == \
                [t("lbl_mix_component", n=numer) for numer in range(1, 6)], "numery po usunięciu środkowego"
            assert len(app._mix_stan["rekordy"]) == 5
            assert nazwy_widm[3] not in app._mix_stan["nazwy"], "usunięty składnik został w mieszance"

            # Dopasowanie wag do pomiaru przy pięciu składnikach
            app._mix_cel.set(nazwy_widm[0])
            app._dopasuj_mieszanke()
            root.update()
            assert app._mix_stan is not None and len(app._mix_stan["wagi"]) == 5
        finally:
            _teardown(root, app)


if __name__ == "__main__":
    test_components_are_added_up_to_six_and_removed()
    print("OK - skladniki mieszania dokladane do szesciu i usuwane.")
