"""Spójność słowników tłumaczeń.

Wykrywa trzy rodzaje usterek:
  * klucz używany w kodzie, którego brakuje w słowniku — `t()` zwróciłby wtedy
    surową nazwę klucza i użytkownik zobaczyłby ją w interfejsie,
  * klucz obecny w jednym języku, a brakujący w innym — cichy powrót do polskiego,
  * klucz w słowniku, do którego nikt się nie odwołuje — zwykle pozostałość po
    zmianie, myląca przy kolejnych poprawkach.

Uruchomienie samodzielne:
    python tests/test_i18n_integrity.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spektrometryka.i18n import _TRANSLATIONS  # noqa: E402

SOURCE_DIR = Path(__file__).resolve().parent.parent / "src" / "spektrometryka"

# Wywołania postaci t("klucz") — nazwy budowane dynamicznie wychwytujemy niżej
_LITERAL_CALL = re.compile(r"\bt\(\s*[\"']([a-z0-9_]+)[\"']")

# Klucze składane w czasie działania programu, np. z mapy operacji przetwarzania
_DYNAMIC_PREFIXES = (
    "rep_op_", "op_", "rep_col_", "rep_ra_", "rep_peak_", "rep_cct_", "rep_sam_",
    # Nazwy wielkości zestawianych ze sobą przy badaniu korelacji warunków
    # pomiaru z wynikami — podawane przez krotki `_CONDITION_FIELDS`
    # i `_RESULT_FIELDS` w module `conditions`
    "cond_field_", "cond_result_",
    # Podpisy rozmiarów zapisywanego obrazka — wyliczone w krotce
    # `_ROZMIARY_EKSPORTU` w module `gui` i stamtąd podawane do `t()`
    "export_size_",
    # Podpisy pól w oknie własnego rozmiaru — podawane przez krotkę, żeby
    # trzy takie same wiersze powstały w jednej pętli
    "lbl_custom_",
    # Nagłówki grup w menu rozmiarów — z krotki `_GRUPY_ROZMIAROW` w module `gui`
    "export_group_",
)


def _keys_used_in_sources() -> set[str]:
    used: set[str] = set()
    for path in SOURCE_DIR.glob("*.py"):
        if path.name == "i18n.py":
            continue
        used.update(_LITERAL_CALL.findall(path.read_text(encoding="utf-8")))
    return used


def _keys_referenced_indirectly(defined: set[str]) -> set[str]:
    """Klucze podawane pośrednio — przez stałe albo mapy nazw."""
    referenced: set[str] = set()
    for path in SOURCE_DIR.glob("*.py"):
        if path.name == "i18n.py":
            continue
        text = path.read_text(encoding="utf-8")
        for key in defined:
            if key.startswith(_DYNAMIC_PREFIXES) and f'"{key}"' in text:
                referenced.add(key)
    return referenced


def test_all_used_keys_exist_in_every_language() -> None:
    used = _keys_used_in_sources()
    assert used, "Nie znaleziono żadnych wywołań t() — sprawdź wyrażenie wyszukujące"

    for language, table in _TRANSLATIONS.items():
        missing = sorted(used - set(table))
        assert not missing, (
            f"Brakujące klucze w języku '{language}': {', '.join(missing)}"
        )


def test_languages_have_identical_key_sets() -> None:
    reference_language = "pl"
    reference_keys = set(_TRANSLATIONS[reference_language])

    for language, table in _TRANSLATIONS.items():
        if language == reference_language:
            continue
        keys = set(table)
        missing = sorted(reference_keys - keys)
        extra = sorted(keys - reference_keys)
        assert not missing, f"Język '{language}' nie ma kluczy: {', '.join(missing)}"
        assert not extra, f"Język '{language}' ma nadmiarowe klucze: {', '.join(extra)}"


def test_no_orphaned_keys() -> None:
    defined = set(_TRANSLATIONS["pl"])
    used = _keys_used_in_sources() | _keys_referenced_indirectly(defined)

    orphaned = sorted(defined - used)
    assert not orphaned, (
        f"Klucze bez odwołania w kodzie ({len(orphaned)}): {', '.join(orphaned)}"
    )


def test_placeholders_match_across_languages() -> None:
    """Ten sam klucz musi używać tych samych pól formatowania w każdym języku."""
    placeholder = re.compile(r"\{(\w+)")

    for key, polish in _TRANSLATIONS["pl"].items():
        expected = set(placeholder.findall(polish))
        for language, table in _TRANSLATIONS.items():
            if language == "pl" or key not in table:
                continue
            actual = set(placeholder.findall(table[key]))
            assert actual == expected, (
                f"Klucz '{key}' w języku '{language}' ma pola {sorted(actual)}, "
                f"a w polskim {sorted(expected)}"
            )


def test_plural_forms_have_the_right_count() -> None:
    """Zapis {n|…} ma trzy formy po polsku i dwie w pozostałych językach.

    Za mało form po polsku dałoby „2 widmo" albo „5 widma" — `t()` wybiera
    wtedy ostatnią dostępną formę i nikt by tego nie zauważył.
    """
    wzor = re.compile(r"\{\w+\|([^{}]*)\}")
    for language, table in _TRANSLATIONS.items():
        oczekiwane = 3 if language == "pl" else 2
        for key, text in table.items():
            for formy in wzor.findall(text):
                ile = len(formy.split("|"))
                assert ile == oczekiwane, (
                    f"Klucz '{key}' w języku '{language}' ma {ile} formy liczby "
                    f"zamiast {oczekiwane}: {formy}"
                )


def test_numbers_agree_with_nouns() -> None:
    """„1 widmo, 3 widma, 5 widm, 12 widm, 22 widma" — a nie wszędzie „widm"."""
    import spektrometryka.i18n as i18n

    poprzedni = i18n._current_lang
    try:
        i18n.set_language("pl")
        for liczba, oczekiwany in ((1, "1 widmo"), (3, "3 widma"), (5, "5 widm"),
                                   (12, "12 widm"), (22, "22 widma"), (0, "0 widm")):
            assert i18n.t("rep_analysed", n=liczba) == f"Przeanalizowano {oczekiwany}.", liczba
        assert i18n.t("rep_warn_weak", n=2, samples="a").startswith("2 próbki mają ")
        assert i18n.t("rep_warn_weak", n=1, samples="a").startswith("1 próbka ma ")
        assert i18n.t("cond_dates", first="a", last="b", days=1).endswith("rozpiętość 1 dzień.")
        i18n.set_language("en")
        assert i18n.t("preview_files_count", n=1) == "Spectrum Preview (1 file)"
        assert i18n.t("preview_files_count", n=2) == "Spectrum Preview (2 files)"
        i18n.set_language("de")
        assert i18n.t("rep_analysed", n=1) == "1 Spektrum analysiert."
        assert i18n.t("rep_analysed", n=4) == "4 Spektren analysiert."
    finally:
        i18n.set_language(poprzedni)


if __name__ == "__main__":
    test_all_used_keys_exist_in_every_language()
    test_languages_have_identical_key_sets()
    test_placeholders_match_across_languages()
    test_no_orphaned_keys()
    test_plural_forms_have_the_right_count()
    test_numbers_agree_with_nouns()
    print("OK - slowniki tlumaczen spojne.")
