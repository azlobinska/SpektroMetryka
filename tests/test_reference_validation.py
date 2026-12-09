"""Walidacja metryk aplikacji względem referencji z oprogramowania przyrządu.

Porównuje wartości wyliczone przez aplikację z wartościami wyeksportowanymi przez
oprogramowanie producenta spektrofotometru dla tych samych pomiarów.

Uruchomienie samodzielne:
    python tests/test_reference_validation.py
Uruchomienie przez pytest:
    pytest tests/
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from reference_data import collect_references  # noqa: E402

from spektrometryka.analysis import compute_metrics  # noqa: E402
from spektrometryka.parser import parse_spectrosoft_txt  # noqa: E402

# Folder z zestawami pomiarowymi (rodzic katalogu projektu)
DATA_ROOT = Path(__file__).resolve().parent.parent.parent

# (kolumna w tabeli referencyjnej, atrybut SpectrumMetrics, tolerancja)
#
# Tolerancje odpowiadają precyzji zapisu w pliku referencyjnym oraz różnicom
# zaokrągleń przy całkowaniu numerycznym — nie maskują błędów metodycznych.
COMPARISONS: list[tuple[str, str, float]] = [
    ("x", "chroma_x", 0.002),
    ("y", "chroma_y", 0.002),
    ("Y", "illuminance_lux", 2.0),
    # Tolerancja zacieśniona z 20 K po przejściu na metodę Ohno (2013).
    # Największa rzeczywista różnica na 55 próbkach to 3,7 K; wcześniejszy wzór
    # McCamy'ego mylił się do 11,3 K.
    ("CCT", "cct_K", 5.0),
    ("Peak Wavelength", "peak_wavelength_nm", 0.5),
    ("Peak Value", "peak_value", 0.05),
    ("FWHM", "fwhm_nm", 2.0),
    ("Dominant Wavelength", "dominant_wavelength_nm", 2.0),
    ("Purity", "purity", 0.02),
    ("Ra", "cri_ra", 0.2),
    ("R₉", "cri_r9", 0.6),
    # Rf i Rg mają szerszą tolerancję niż pozostałe wielkości, bo referencja
    # podaje je mniej dokładnie: w całych jednostkach (żadna z 55 wartości nie ma
    # części dziesiętnej), podczas gdy Ra i R₁–R₁₄ są zapisane z jednym miejscem
    # po przecinku. Samo zaokrąglenie dopuszcza więc różnicę do 0,5.
    #
    # Zmierzone odchylenia: Rf najwyżej 0,81 (średnia z modułów 0,36), Rg
    # najwyżej 0,97 (0,32). Różnice nie układają się w jedną stronę: średnia
    # ZE ZNAKIEM to −0,17 dla Rf i +0,01 dla Rg, czyli wyraźnie mniej niż krok
    # zaokrąglenia 0,5. Samo policzenie, ile razy wynik wypadł niżej, a ile
    # wyżej (Rf 36 do 19, Rg 26 do 29), niczego by nie rozstrzygnęło — dwie
    # różne metody dają odchylenia w obie strony. Wcześniejszy komentarz mówił o „konsekwentnie o 0,6–1,0 niższych"
    # wartościach i wiązał to z wersją normy TM-30; pomiar tego nie potwierdza.
    ("Rf", "tm30_rf", 1.1),
    ("Rg", "tm30_rg", 1.1),
    ("Centroid Wavelength", "centroid_wavelength_nm", 2.0),
    ("u'", "cie1976_u", 0.002),
    ("v'", "cie1976_v", 0.002),
    # Wskaźniki szczegółowe. Referencja zapisuje je z jednym miejscem po przecinku,
    # więc tolerancja odpowiada samemu zaokrągleniu.
    ("R₁", "cri_r1", 0.2),
    ("R₂", "cri_r2", 0.2),
    ("R₃", "cri_r3", 0.2),
    ("R₄", "cri_r4", 0.2),
    ("R₅", "cri_r5", 0.2),
    ("R₆", "cri_r6", 0.2),
    ("R₇", "cri_r7", 0.2),
    ("R₈", "cri_r8", 0.2),
    ("R₁₀", "cri_r10", 0.2),
    ("R₁₁", "cri_r11", 0.2),
    ("R₁₂", "cri_r12", 0.2),
    ("R₁₃", "cri_r13", 0.2),
    ("R₁₄", "cri_r14", 0.2),
    # Referencja podaje S/P z dokładnością do dwóch miejsc
    ("S/P", "scotopic_photopic_ratio", 0.01),
    ("Scotopic", "scotopic_lux", 2.0),
]

# Referencja podaje Duv jako wartość bezwzględną, natomiast aplikacja zachowuje
# znak (dodatni nad krzywą Plancka, ujemny pod nią) — porównujemy więc moduły.
ABSOLUTE_COMPARISONS: list[tuple[str, str, float]] = [
    ("Duv", "duv", 0.0002),
]


def _iter_deviations():
    """Zwraca odchylenia przekraczające tolerancję, liczbę porównań i statystykę.

    Statystyka mówi, ile dla każdej wielkości wynosi **rzeczywista** różnica
    względem eksportu producenta — największa i średnia — obok przyjętej
    tolerancji. Sama tolerancja mówi tylko, ile dopuszczamy; dokumentacja
    podawała ją dla wszystkich wielkości, a rzeczywistą różnicę jedynie dla
    Rf i Rg, przez co te dwie wyglądały na wyjątek od idealnej zgodności.
    """
    deviations: list[str] = []
    comparisons = 0
    statystyka: dict[str, dict[str, float]] = {}

    for folder in sorted(DATA_ROOT.glob("zestaw *")):
        reference = collect_references(folder)
        if not reference:
            continue

        for spectrum_path in sorted(folder.glob("*.txt")):
            if spectrum_path.name.startswith("CK"):
                continue
            try:
                record = parse_spectrosoft_txt(spectrum_path)
            except ValueError:
                continue

            expected_row = reference.get(record.sample_name)
            if expected_row is None:
                continue

            metrics = compute_metrics(record)

            checks = (
                [(c, a, tol, False) for c, a, tol in COMPARISONS]
                + [(c, a, tol, True) for c, a, tol in ABSOLUTE_COMPARISONS]
            )

            for column, attribute, tolerance, compare_magnitude in checks:
                if column not in expected_row:
                    continue
                actual = getattr(metrics, attribute)
                if actual is None:
                    continue

                comparisons += 1
                expected = expected_row[column]
                delta = (
                    abs(abs(float(actual)) - abs(expected))
                    if compare_magnitude
                    else abs(float(actual) - expected)
                )

                wpis = statystyka.setdefault(
                    column, {"tolerancja": tolerance, "maks": 0.0, "suma": 0.0, "n": 0.0})
                wpis["maks"] = max(wpis["maks"], delta)
                wpis["suma"] += delta
                wpis["n"] += 1.0

                if delta > tolerance:
                    deviations.append(
                        f"{folder.name}/{record.sample_name} · {column}: "
                        f"referencja={expected:g}, obliczono={float(actual):g}, "
                        f"różnica={delta:g} (tolerancja {tolerance:g})"
                    )

    return deviations, comparisons, statystyka


# Indeksy dolne i prim z nazw kolumn referencji na odpowiedniki ASCII. Zamiana
# przed kodowaniem, bo inaczej „R₉" i „R₁₄" wypisywały się na polskiej konsoli
# jako „R?" i „R??" — nie do odróżnienia.
_NA_ASCII = str.maketrans("₀₁₂₃₄₅₆₇₈₉′", "0123456789'")


def _bezpiecznie(tekst: str) -> str:
    """Tekst możliwy do wypisania na konsoli w stronie kodowej 1250."""
    kodowanie = getattr(sys.stdout, "encoding", None) or "ascii"
    zwykly = tekst.translate(_NA_ASCII)
    return zwykly.encode(kodowanie, "replace").decode(kodowanie, "replace")


def _wypisz_tabele(statystyka: dict[str, dict[str, float]]) -> None:
    """Tabela zgodności: tolerancja obok rzeczywistej różnicy, wielkość po wielkości."""
    print()
    print(f"{'wielkosc':<22}{'tolerancja':>12}{'maks. roznica':>16}"
          f"{'srednia':>16}{'porownan':>10}")
    print("-" * 76)
    for kolumna, wpis in statystyka.items():
        srednia = wpis["suma"] / wpis["n"] if wpis["n"] else 0.0
        print(f"{_bezpiecznie(kolumna):<22}{wpis['tolerancja']:>12g}"
              f"{wpis['maks']:>16.3g}{srednia:>16.3g}{int(wpis['n']):>10}")


# Liczba porównań przy komplecie danych: 55 próbek × 32 wielkości. Wartość jest
# wpisana wprost, bo pętla pomija po cichu każdą wielkość, której nie udało się
# policzyć (`actual is None`). Bez tej kontroli błąd wyłączający całą metrykę —
# na przykład temperaturę barwową dla wszystkich próbek — nie zgłosiłby żadnego
# odchylenia i test przeszedłby na mniejszej liczbie porównań.
EXPECTED_COMPARISONS = 1760


def test_metrics_match_manufacturer_reference() -> None:
    deviations, comparisons, _statystyka = _iter_deviations()

    assert comparisons > 0, (
        "Nie znaleziono danych referencyjnych — sprawdź czy foldery 'zestaw *' "
        f"znajdują się w {DATA_ROOT}"
    )
    assert comparisons == EXPECTED_COMPARISONS, (
        f"Wykonano {comparisons} porównań zamiast {EXPECTED_COMPARISONS}. "
        "Albo ubyło danych referencyjnych, albo któraś wielkość przestała się "
        "liczyć i została pominięta bez zgłoszenia odchylenia."
    )
    assert not deviations, (
        f"{len(deviations)} z {comparisons} porównań poza tolerancją:\n  "
        + "\n  ".join(deviations)
    )


if __name__ == "__main__":
    found, count, stats = _iter_deviations()
    if found:
        print(f"ODCHYLENIA ({len(found)} z {count} porownan):")
        for item in found:
            print(_bezpiecznie(f"  {item}"))
        raise SystemExit(1)
    if count != EXPECTED_COMPARISONS:
        print(f"BLAD: wykonano {count} porownan zamiast {EXPECTED_COMPARISONS}.")
        raise SystemExit(1)
    print(f"OK — {count} porownan zgodnych z referencja przyrzadu (100%).")
    # Tabela idzie do dokumentacji, więc liczby biorą się z tego samego
    # przebiegu, który sprawdza zgodność — nie z osobnego skryptu
    _wypisz_tabele(stats)
